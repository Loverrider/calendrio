"""FastAPI application: ``uvicorn fdt_api.app:app`` (or ``python -m uvicorn fdt_api.app:app``).

Research prototype, NOT a medical device. See docs/SECURITY.md for the threat model, the controls and what is NOT covered
(TLS must be terminated by a reverse proxy; no MFA/SSO; no KMS/HSM; single-node SQLite).
"""
from __future__ import annotations

import asyncio
import atexit
import hashlib
import logging
import os
import shutil
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response, StreamingResponse
from fdt_planning import GenioplastyPlan as PlanModel
from fdt_schema import ENGINE_VERSION, GenioplastyPlan, SimulationSummary, StudyManifest
from pydantic import BaseModel, ConfigDict, Field
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from . import crypto, deident, pipelines
from .audit import Actor
from .auth import (AuthError, AuthService, LoginFailed, LoginLocked, PasswordPolicyError, Principal)
from .config import ConfigError, Settings
from .export import build_export
from .jobs import JobQueue, WorkerSupervisor, read_job_log
from .logging_setup import configure_logging
from .store import Store, StudyErased, StudyForbidden, StudyNotFound, new_id
from .uploads import receive_files

log = logging.getLogger("fdt_api")
VERIFY_FULL_MAX = 128 << 20  # files up to this size are fully authenticated before the first byte is sent


class PlanIn(GenioplastyPlan):
    """Request plan: tolerant of extra keys (e.g. 'basis' echoed from the defaults)."""
    model_config = ConfigDict(extra="ignore")


class SimulationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    procedure: Literal["genioplasty"] = "genioplasty"
    plan: PlanIn
    material_model: Literal["linear", "neo_hookean"] = "neo_hookean"
    ensemble_samples: int = Field(0, ge=0, le=64)
    target_edge_mm: float = Field(4.0, ge=0.5, le=30.0)
    domain_margin_mm: Optional[float] = Field(60.0, ge=0.0, le=500.0)


class HealthOut(BaseModel):
    status: str
    engine_version: str
    auth: str = "required"
    encryption: str = "required"


class CreateStudyOut(BaseModel):
    study_id: str
    job_id: str


class StudyListItem(BaseModel):
    study_id: str
    created_at: str
    n_sources: int
    n_layers: int
    status: str
    access: Optional[str] = None
    owner: Optional[str] = None
    retain_until: Optional[str] = None
    parent_study_id: Optional[str] = None


class JobOut(BaseModel):
    job_id: str
    kind: Literal["ingestion", "simulation", "registration"]
    status: Literal["queued", "running", "succeeded", "failed", "cancelled"]
    progress: float
    stage: str
    error: Optional[str] = None
    result: Optional[dict] = None
    queue_position: Optional[int] = None  # only while queued (1 = next)
    attempts: Optional[int] = None  # only after a re-queue
    max_attempts: Optional[int] = None
    cancel_requested: Optional[bool] = None  # only while a cancellation is in progress


class CreateSimulationOut(BaseModel):
    simulation_id: str
    job_id: str


class DefaultsOut(BaseModel):
    available: bool
    reason: Optional[str] = None
    plan: Optional[GenioplastyPlan] = None
    basis: str = "HEURISTIC_UNREVIEWED"
    rationale: Optional[str] = None


class LoginIn(BaseModel):
    username: str = Field(max_length=128)
    password: str = Field(max_length=512)


class PasswordIn(BaseModel):
    current_password: str = Field(max_length=512)
    new_password: str = Field(max_length=512)


class NewUserIn(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=512)
    role: Literal["admin", "clinician", "viewer"] = "clinician"


class ShareIn(BaseModel):
    username: str = Field(max_length=64)
    permission: Literal["read", "write"] = "read"


class RetentionIn(BaseModel):
    retain_until: Optional[str] = None


def _uid(value: str, what: str) -> str:
    try:
        return str(uuid.UUID(value))
    except ValueError:
        raise HTTPException(404, f"unknown {what}") from None


class BodyLimitMiddleware:
    """Pure ASGI: reject non-upload request bodies above ``max_bytes`` (Content-Length or counted while streaming)."""

    def __init__(self, app, max_bytes: int):
        self.app, self.max_bytes = app, max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or (scope["method"] == "POST" and scope["path"] == "/api/v1/studies"):
            return await self.app(scope, receive, send)
        hdrs = dict(scope["headers"])
        cl = hdrs.get(b"content-length")
        if cl and cl.isdigit() and int(cl) > self.max_bytes:
            return await self._reject(send)
        seen = 0
        started = False

        async def counting_receive():
            nonlocal seen
            msg = await receive()
            if msg["type"] == "http.request":
                seen += len(msg.get("body", b""))
                if seen > self.max_bytes:
                    raise _TooLarge()
            return msg

        async def tracking_send(msg):
            nonlocal started
            if msg["type"] == "http.response.start":
                started = True
            await send(msg)

        try:
            await self.app(scope, counting_receive, tracking_send)
        except _TooLarge:
            if not started:
                await self._reject(send)

    async def _reject(self, send):
        body = b'{"detail":"request body too large"}'
        await send({"type": "http.response.start", "status": 413,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})


class _TooLarge(Exception):
    pass


def create_app(settings: Optional[Settings] = None) -> FastAPI:
    configure_logging()
    st = settings or Settings()
    st.check()  # ConfigError with actionable messages
    store = Store(st)
    auth = AuthService(store.db, st)
    audit = store.audit
    queue = JobQueue(store.db, st)
    supervisor = WorkerSupervisor(st, store, queue, spawn=st.embed_workers)

    if st.auth_mode == "disabled":
        log.warning("*** AUTH DISABLED (FDT_AUTH_MODE=disabled): every request acts as one built-in user; NO ACCESS CONTROL. "
                    "Demo/local use only. ***")
    if st.encryption == "disabled":
        log.warning("*** ENCRYPTION DISABLED (FDT_ENCRYPTION=disabled): new studies are stored in PLAINTEXT. Demo/dev use only. ***")
    if st.auth_mode == "required" and auth.count_users() == 0:
        try:
            if auth.bootstrap_admin():
                log.info("bootstrap admin created from FDT_BOOTSTRAP_ADMIN_USER")
            else:
                log.warning("no users exist: create the first admin with `python scripts/fdt_admin.py create-user --role admin` "
                            "or set FDT_BOOTSTRAP_ADMIN_USER / FDT_BOOTSTRAP_ADMIN_PASSWORD")
        except AuthError as e:
            raise ConfigError(f"cannot create the bootstrap admin: {e}") from None
    swept = store.sweep_scratch()
    if swept:
        log.info("swept %d stale scratch dir(s) at startup", swept)

    @asynccontextmanager
    async def lifespan(_app):
        supervisor.ensure_started()
        try:
            yield
        finally:
            await run_in_threadpool(supervisor.stop)

    app = FastAPI(title="Facial digital twin API (research prototype)", version=ENGINE_VERSION, lifespan=lifespan,
                  docs_url="/api/docs", redoc_url=None, openapi_url="/api/openapi.json")
    app.state.settings, app.state.store, app.state.jobs = st, store, queue
    app.state.auth, app.state.audit, app.state.supervisor = auth, audit, supervisor
    closed = {"v": False}

    def close() -> None:
        if not closed["v"]:
            closed["v"] = True
            supervisor.stop()
            store.close()

    app.state.close = close
    atexit.register(close)

    app.add_middleware(CORSMiddleware, allow_origins=[st.cors_origin], allow_methods=["GET", "POST", "PUT", "DELETE"],
                       allow_headers=["Authorization", "Content-Type"], max_age=600)
    app.add_middleware(BodyLimitMiddleware, max_bytes=st.max_json_kb * 1024)

    @app.middleware("http")
    async def common(request: Request, call_next):
        rid = uuid.uuid4().hex[:12]
        request.state.rid = rid
        t0 = time.monotonic()
        is_upload = request.method == "POST" and request.url.path == "/api/v1/studies"
        try:
            if is_upload:
                resp = await call_next(request)
            else:
                resp = await asyncio.wait_for(call_next(request), timeout=st.request_timeout_s)
        except asyncio.TimeoutError:
            resp = JSONResponse({"detail": "request timed out", "request_id": rid}, status_code=504)
        h = resp.headers
        h.setdefault("X-Content-Type-Options", "nosniff")
        h.setdefault("X-Frame-Options", "DENY")
        h.setdefault("Referrer-Policy", "no-referrer")
        h.setdefault("Cross-Origin-Resource-Policy", "same-origin")
        h.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        h.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=(), usb=()")
        h.setdefault("X-Request-ID", rid)
        if st.hsts or (st.trust_proxy and request.headers.get("x-forwarded-proto") == "https"):
            h.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        path = request.url.path
        if path.startswith("/api/docs"):
            h.setdefault("Content-Security-Policy", "default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
                         "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; img-src 'self' data: https://fastapi.tiangolo.com; "
                         "connect-src 'self'; frame-ancestors 'none'")
        elif path.startswith("/api/"):
            h.setdefault("Cache-Control", "no-store")
            h.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
        else:
            h.setdefault("Content-Security-Policy", CSP_APP)
        log.info("request", extra={"rid": rid, "method": request.method, "path": _route_path(request), "status": resp.status_code,
                                   "ms": round((time.monotonic() - t0) * 1000, 1)})
        return resp

    def _route_path(request: Request) -> str:
        r = request.scope.get("route")
        return getattr(r, "path", request.url.path if not request.url.path.startswith("/api/") else "/api/*")

    @app.exception_handler(crypto.IntegrityError)
    async def _integrity(request: Request, exc: crypto.IntegrityError):
        log.error("integrity failure on stored data", extra={"rid": getattr(request.state, "rid", None)})
        audit.log(None, "integrity_failure", outcome="error", object_type="request", remote=remote(request),
                  path=_route_path(request))
        return JSONResponse({"detail": "stored data failed its integrity check (modified, truncated or corrupt)"}, status_code=500)

    @app.exception_handler(StudyErased)
    async def _erased(request: Request, exc: StudyErased):
        return JSONResponse({"detail": "study not found"}, status_code=404)

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception):
        from .jobs import dump_exception_site
        log.error("unhandled error", extra={"rid": getattr(request.state, "rid", None), "exc_type": type(exc).__name__,
                                            "site": dump_exception_site(exc)})
        return JSONResponse({"detail": "internal server error", "request_id": getattr(request.state, "rid", None)}, status_code=500)

    def remote(request: Request) -> Optional[str]:
        if st.trust_proxy:
            xff = request.headers.get("x-forwarded-for")
            if xff:
                return xff.split(",")[-1].strip()[:64]
        return request.client.host if request.client else None

    # ------------------------------------------------------------------ authentication dependency
    def current(request: Request) -> Principal:
        if st.auth_mode == "disabled":
            p = auth.demo_principal()
        else:
            hdr = request.headers.get("authorization", "")
            scheme, _, tok = hdr.partition(" ")
            p = auth.principal_for_token(tok.strip()) if scheme.lower() == "bearer" else None
            if p is None:
                raise HTTPException(401, "authentication required: missing, invalid or expired session token",
                                    headers={"WWW-Authenticate": "Bearer"})
        request.state.principal = p
        return p

    def actor(p: Principal) -> Actor:
        return Actor(p.user_id, p.username, p.role)

    api = APIRouter(prefix="/api/v1")
    prot = APIRouter(prefix="/api/v1", dependencies=[Depends(current)])

    def study_access(request: Request, study_id: str, p: Principal, need: str = "read", action: str = "access") -> tuple[dict, str, str]:
        """Resolve + authorise. 404 for unknown AND for not-authorised (no existence leak); 403 if visible but not allowed."""
        sid = _uid(study_id, "study")
        try:
            row, lvl = store.require(sid, p, need)
        except StudyNotFound:
            audit.log(actor(p), action, outcome="denied", study_id=None, object_type="study", object_id=sid, remote=remote(request))
            raise HTTPException(404, "study not found") from None
        except StudyForbidden as e:
            audit.log(actor(p), action, outcome="forbidden", study_id=sid, object_type="study", object_id=sid, remote=remote(request))
            raise HTTPException(403, str(e)) from None
        return row, lvl, sid

    def audit_study(request: Request, p: Principal, action: str, sid: str, lvl: str, **detail) -> None:
        """Audit a content access; an admin acting on a study that is not theirs is recorded as ``admin:<action>``."""
        if lvl == "admin":
            audit.log(actor(p), f"admin:{action}", study_id=sid, object_type="study", object_id=sid, remote=remote(request),
                      admin_access=True, **detail)
        else:
            audit.log(actor(p), action, study_id=sid, object_type="study", object_id=sid, remote=remote(request), **detail)

    def require_writer(p: Principal) -> None:
        if not p.can_write:
            raise HTTPException(403, "your role (viewer) is read-only")

    def require_admin(p: Principal) -> None:
        if not p.is_admin:
            raise HTTPException(403, "administrator role required")

    # ------------------------------------------------------------------ health / ready (open)
    @api.get("/health", response_model=HealthOut)
    def health():
        return {"status": "ok", "engine_version": ENGINE_VERSION, "auth": st.auth_mode, "encryption": st.encryption}

    @api.get("/ready")
    def ready():
        checks: dict[str, str] = {}
        try:
            store.db.one("SELECT 1")
            checks["database"] = f"ok (schema v{store.db.schema_version()})"
        except Exception:
            checks["database"] = "FAIL"
        if st.encryption == "required":
            try:
                dk = crypto.DataKey.new()
                blob, kid = crypto.wrap_key(store.master, dk, "ready-probe")  # type: ignore[arg-type]
                assert crypto.unwrap_key(store.master, blob, "ready-probe", kid).key == dk.key  # type: ignore[arg-type]
                checks["key"] = f"ok (master key id {crypto.master_kid(store.master)[:8]})"  # type: ignore[arg-type]
            except Exception:
                checks["key"] = "FAIL"
        else:
            checks["key"] = "n/a (encryption disabled)"
        try:
            probe = store.scratch_root / f".ready-{os.getpid()}"
            probe.write_text("x")
            probe.unlink()
            checks["scratch"] = "ok"
        except OSError:
            checks["scratch"] = "FAIL"
        if st.embed_workers:
            if supervisor._thread is None:
                checks["workers"] = "FAIL (not started)"
            else:
                al = supervisor.alive()
                checks["workers"] = "ok" if al and all(al.values()) and len(al) == len(supervisor.slots()) else "FAIL"
        else:
            checks["workers"] = "n/a (external workers)"
        counts = queue.counts()
        ok = not any(v.startswith("FAIL") for v in checks.values())
        return JSONResponse({"ready": ok, "checks": checks, "jobs": counts}, status_code=200 if ok else 503)

    # ------------------------------------------------------------------ auth
    @api.post("/auth/login")
    def login(body: LoginIn, request: Request):
        if st.auth_mode == "disabled":
            raise HTTPException(400, "authentication is disabled on this server (demo mode)")
        who = hashlib.sha256(body.username.strip().lower().encode()).hexdigest()[:12]  # never log what was typed
        try:
            token, exp, p = auth.login(body.username, body.password, remote(request))
        except LoginLocked as e:
            audit.log(None, "login_locked", outcome="denied", object_type="login", object_id=who, remote=remote(request))
            raise HTTPException(429, "too many failed attempts: try again later", headers={"Retry-After": str(e.retry_after)}) from None
        except LoginFailed:
            audit.log(None, "login_failed", outcome="denied", object_type="login", object_id=who, remote=remote(request))
            raise HTTPException(401, "invalid username or password", headers={"WWW-Authenticate": "Bearer"}) from None
        audit.log(actor(p), "login", object_type="session", object_id=p.session_id, remote=remote(request))
        return {"token": token, "token_type": "bearer", "expires_at": datetime.fromtimestamp(exp, timezone.utc).isoformat(),
                "user": {"user_id": p.user_id, "username": p.username, "role": p.role}}

    @prot.get("/auth/me")
    def me(p: Principal = Depends(current)):
        return {"user_id": p.user_id, "username": p.username, "role": p.role, "auth": st.auth_mode}

    @prot.post("/auth/logout", status_code=204)
    def logout(request: Request, p: Principal = Depends(current)):
        if p.session_id:
            auth.revoke_session(p.session_id)
        audit.log(actor(p), "logout", object_type="session", object_id=p.session_id, remote=remote(request))
        return Response(status_code=204)

    @prot.post("/auth/password")
    def change_password(body: PasswordIn, request: Request, p: Principal = Depends(current)):
        if st.auth_mode == "disabled":
            raise HTTPException(400, "authentication is disabled")
        try:
            auth.change_password(p.user_id, body.current_password, body.new_password)
        except PasswordPolicyError as e:
            raise HTTPException(422, str(e)) from None
        except LoginFailed:
            audit.log(actor(p), "password_change", outcome="denied", remote=remote(request))
            raise HTTPException(403, "current password is incorrect") from None
        audit.log(actor(p), "password_change", object_type="user", object_id=p.user_id, remote=remote(request), sessions_revoked=True)
        token, exp, _p = auth.login(p.username, body.new_password, remote(request))  # fresh session; all old ones are revoked
        return {"token": token, "token_type": "bearer", "expires_at": datetime.fromtimestamp(exp, timezone.utc).isoformat()}

    @prot.get("/admin/users")
    def admin_list_users(p: Principal = Depends(current)):
        require_admin(p)
        return auth.list_users()

    @prot.post("/admin/users", status_code=201)
    def admin_create_user(body: NewUserIn, request: Request, p: Principal = Depends(current)):
        require_admin(p)
        try:
            uid = auth.create_user(body.username, body.password, body.role)
        except PasswordPolicyError as e:
            raise HTTPException(422, str(e)) from None
        except AuthError as e:
            raise HTTPException(409 if "exists" in str(e) else 422, str(e)) from None
        audit.log(actor(p), "user_created", object_type="user", object_id=uid, remote=remote(request), role=body.role)
        return {"user_id": uid, "username": body.username, "role": body.role}

    @prot.get("/admin/audit/verify")
    def admin_audit_verify(p: Principal = Depends(current)):
        require_admin(p)
        return audit.verify()

    # ------------------------------------------------------------------ studies
    @prot.post("/studies", status_code=202, response_model=CreateStudyOut)
    async def create_study(request: Request, p: Principal = Depends(current)):
        require_writer(p)
        job_id = new_id()
        sid = store.create_study(p.user_id, job_id=job_id)
        try:
            recs = await receive_files(request, store, sid, st.max_upload_mb * (1 << 20), st.upload_timeout_s)
        except BaseException:
            try:
                await run_in_threadpool(store.erase_study, sid, actor(p), reason="upload_failed")
            except Exception:
                pass
            raise
        row = store.study_row(sid)
        store.write_study_meta(sid, {"study_id": sid, "created_at": row["created_at"], "ingestion_job_id": job_id, "originals": recs,
                                  "files": {r["file"]: r["relpath"] for r in recs}})
        store.set_status(sid, "processing")
        queue.submit("ingestion", study_id=sid, owner_id=p.user_id, job_id=job_id)
        audit.log(actor(p), "upload", study_id=sid, object_type="study", object_id=sid, remote=remote(request), job_id=job_id,
                  n_files=len(recs), total_bytes=sum(r["size"] for r in recs))
        supervisor.ensure_started()
        return {"study_id": sid, "job_id": job_id}

    @prot.get("/studies", response_model=list[StudyListItem])
    def list_studies(request: Request, p: Principal = Depends(current)):
        items = store.list_studies(p)
        if p.is_admin:
            audit.log(actor(p), "admin:list_studies", remote=remote(request), n=len(items))
        return items

    @prot.get("/studies/{study_id}", response_model=StudyManifest)
    def get_study(study_id: str, request: Request, p: Principal = Depends(current)):
        _row, lvl, sid = study_access(request, study_id, p, "read", "manifest_read")
        m = store.read_manifest(sid)
        if m is None:
            raise HTTPException(404, "manifest not available yet: the ingestion job has not finished (see /jobs/{job_id})")
        audit_study(request, p, "manifest_read", sid, lvl)
        return m

    @prot.delete("/studies/{study_id}", status_code=204)
    def delete_study(study_id: str, request: Request, p: Principal = Depends(current)):
        _row, lvl, sid = study_access(request, study_id, p, "delete", "study_delete")
        store.erase_study(sid, actor(p), reason="admin_delete" if lvl == "admin" else "delete", remote=remote(request))
        return Response(status_code=204)

    # --- sharing / retention / export
    @prot.get("/studies/{study_id}/shares")
    def list_shares(study_id: str, request: Request, p: Principal = Depends(current)):
        _row, _lvl, sid = study_access(request, study_id, p, "manage", "share_list")
        return store.shares(sid)

    @prot.post("/studies/{study_id}/shares", status_code=201)
    def add_share(study_id: str, body: ShareIn, request: Request, p: Principal = Depends(current)):
        row, _lvl, sid = study_access(request, study_id, p, "manage", "share_grant")
        target = auth.user_by_name(body.username)
        if target is None or target["id"] == row["owner_id"] or target["username"] == "demo":
            raise HTTPException(404, "user not found")
        store.share(sid, target["id"], body.permission, p.user_id)
        audit.log(actor(p), "share_granted", study_id=sid, object_type="user", object_id=target["id"], remote=remote(request),
                  permission=body.permission)
        return {"user_id": target["id"], "username": target["username"], "permission": body.permission}

    @prot.delete("/studies/{study_id}/shares/{user_id}", status_code=204)
    def remove_share(study_id: str, user_id: str, request: Request, p: Principal = Depends(current)):
        _row, _lvl, sid = study_access(request, study_id, p, "manage", "share_revoke")
        uid = _uid(user_id, "user")
        if not store.unshare(sid, uid):
            raise HTTPException(404, "share not found")
        audit.log(actor(p), "share_revoked", study_id=sid, object_type="user", object_id=uid, remote=remote(request))
        return Response(status_code=204)

    @prot.put("/studies/{study_id}/retention")
    def set_retention(study_id: str, body: RetentionIn, request: Request, p: Principal = Depends(current)):
        _row, _lvl, sid = study_access(request, study_id, p, "manage", "retention_set")
        until = None
        if body.retain_until:
            try:
                dt = datetime.fromisoformat(body.retain_until.replace("Z", "+00:00"))
            except ValueError:
                raise HTTPException(422, "retain_until must be an ISO-8601 date/time or null") from None
            until = (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).isoformat()
        store.set_retention(sid, until)
        audit.log(actor(p), "retention_set", study_id=sid, object_type="study", object_id=sid, remote=remote(request),
                  retain_until=until)
        return {"study_id": sid, "retain_until": until}

    @prot.get("/studies/{study_id}/export")
    def export_study(study_id: str, request: Request, include_originals: bool = Query(False), p: Principal = Depends(current)):
        _row, lvl, sid = study_access(request, study_id, p, "export", "export")
        work = store.new_scratch(f"req-{uuid.uuid4().hex}")
        try:
            info = build_export(store, sid, work, include_originals)
        except deident.DeidentificationRefused as e:
            shutil.rmtree(work, ignore_errors=True)
            audit.log(actor(p), "export", outcome="refused", study_id=sid, object_type="study", object_id=sid, remote=remote(request),
                      include_originals=include_originals)
            raise HTTPException(422, f"de-identification refused: {e}") from None
        except ValueError as e:
            shutil.rmtree(work, ignore_errors=True)
            raise HTTPException(409, str(e)) from None
        except BaseException:
            shutil.rmtree(work, ignore_errors=True)
            raise
        audit_study(request, p, "export", sid, lvl, include_originals=include_originals)
        return FileResponse(info["path"], media_type="application/zip", filename=f"fdt-export-{sid[:8]}.zip",
                            background=BackgroundTask(shutil.rmtree, work, True))

    # ------------------------------------------------------------------ jobs
    def job_access(request: Request, job_id: str, p: Principal, need: str = "read") -> dict:
        jid = _uid(job_id, "job")
        j = queue.get(jid)
        ok = False
        if j is not None:
            if j["study_id"]:
                lvl = store.access_level(j["study_id"], p)
                if need == "read":
                    ok = lvl is not None
                else:  # cancel / retry
                    ok = lvl in ("owner", "write", "admin") or (j["owner_id"] == p.user_id and lvl is not None and p.can_write)
            else:
                ok = j["owner_id"] == p.user_id
        if not ok:
            audit.log(actor(p), f"job_{need}", outcome="denied", object_type="job", object_id=jid, remote=remote(request))
            raise HTTPException(404, "job not found")
        return j  # type: ignore[return-value]

    @prot.get("/jobs/{job_id}", response_model=None, responses={200: {"model": JobOut}})
    def get_job(job_id: str, request: Request, p: Principal = Depends(current)):
        j = job_access(request, job_id, p, "read")
        return queue.public(j["job_id"])

    @prot.post("/jobs/{job_id}/cancel", response_model=None, responses={200: {"model": JobOut}})
    def cancel_job(job_id: str, request: Request, p: Principal = Depends(current)):
        j = job_access(request, job_id, p, "cancel")
        queue.cancel(j["job_id"])
        audit.log(actor(p), "job_cancel", study_id=j["study_id"], object_type="job", object_id=j["job_id"], remote=remote(request))
        return queue.public(j["job_id"])

    @prot.post("/jobs/{job_id}/retry", response_model=None, responses={200: {"model": JobOut}})
    def retry_job(job_id: str, request: Request, p: Principal = Depends(current)):
        j = job_access(request, job_id, p, "retry")
        if not queue.retry(j["job_id"]):
            raise HTTPException(409, "only failed jobs can be retried")
        audit.log(actor(p), "job_retry", study_id=j["study_id"], object_type="job", object_id=j["job_id"], remote=remote(request))
        supervisor.ensure_started()
        return queue.public(j["job_id"])

    @prot.get("/jobs/{job_id}/log")
    def job_log(job_id: str, request: Request, tail: int = Query(200, ge=1, le=5000), p: Principal = Depends(current)):
        j = job_access(request, job_id, p, "read")
        text = read_job_log(store, j["job_id"], j["study_id"], tail)
        lvl = store.access_level(j["study_id"], p) if j["study_id"] else "owner"
        if j["study_id"]:
            audit_study(request, p, "job_log_read", j["study_id"], lvl or "owner", job_id=j["job_id"])
        return PlainTextResponse(text)

    # ------------------------------------------------------------------ streaming of stored files
    def stream_stored(sid: str, rel: str, media_type: str, filename: str) -> StreamingResponse:
        if not store.has_file(sid, rel):
            raise HTTPException(404, "artifact missing on disk")
        size = store.plain_size(sid, rel)
        if store.study_row(sid)["encrypted"]:
            if size <= VERIFY_FULL_MAX:
                store.verify_stored(sid, rel)  # whole file authenticated (constant memory) before any byte is sent
            it = store.iter_chunks(sid, rel)
        else:
            it = store.iter_chunks(sid, rel)
        first = next(it, b"")  # authenticates the first chunk for files too large to pre-verify

        def gen():
            yield first
            yield from it

        return StreamingResponse(gen(), media_type=media_type, headers={
            "Content-Length": str(size), "Content-Disposition": f'attachment; filename="{filename}"'})

    @prot.get("/studies/{study_id}/layers/{layer_id}/mesh")
    def layer_mesh(study_id: str, layer_id: str, request: Request, p: Principal = Depends(current)):
        _row, lvl, sid = study_access(request, study_id, p, "read", "mesh_download")
        lid = _uid(layer_id, "layer")
        m = store.read_manifest(sid)
        if m is None:
            raise HTTPException(404, "manifest not available yet")
        layer = next((l for l in m.layers if l.id == lid), None)
        if layer is None:
            raise HTTPException(404, "layer not found")
        if layer.artifact is None:
            raise HTTPException(404, f"layer '{layer.name}' is {layer.data_status.value}: no mesh exists for it")
        resp = stream_stored(sid, f"layers/{lid}.glb", "model/gltf-binary", f"{lid}.glb")
        audit_study(request, p, "mesh_download", sid, lvl, layer_id=lid)
        return resp

    # ------------------------------------------------------------------ genioplasty
    @prot.get("/studies/{study_id}/procedures/genioplasty/defaults", response_model=DefaultsOut)
    def genioplasty_defaults(study_id: str, request: Request, p: Principal = Depends(current)):
        _row, _lvl, sid = study_access(request, study_id, p, "read", "defaults_read")
        m = store.read_manifest(sid)
        if m is None:
            raise HTTPException(404, "manifest not available yet")
        return pipelines.genioplasty_defaults(store, m)

    @prot.post("/studies/{study_id}/simulations", status_code=202, response_model=CreateSimulationOut)
    def create_simulation(study_id: str, body: SimulationRequest, request: Request, p: Principal = Depends(current)):
        _row, _lvl, sid = study_access(request, study_id, p, "write", "simulation_requested")
        m = store.read_manifest(sid)
        if m is None:
            raise HTTPException(409, "the study's ingestion has not finished")
        try:  # same guards as the solver (|translation| <= 20 mm, |rotation| <= 30 deg, finite, non-zero normal)
            PlanModel(tuple(body.plan.plane_point_mm), tuple(body.plan.plane_normal), tuple(body.plan.translation_mm),
                      tuple(body.plan.rotation_deg), body.plan.roi_radius_mm)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        with store.request_scratch() as work:
            inp, reason = pipelines.find_genioplasty_inputs(store, m, work)
        if inp is None:
            raise HTTPException(409, f"genioplasty is not available for this study: {reason}")
        sim_id, job_id = new_id(), new_id()
        req = body.model_dump()
        audit.log(actor(p), "simulation_requested", study_id=sid, object_type="simulation", object_id=sim_id, remote=remote(request),
                  job_id=job_id, material_model=body.material_model, ensemble_samples=body.ensemble_samples)
        queue.submit("simulation", study_id=sid, owner_id=p.user_id, job_id=job_id,
                     params={"simulation_id": sim_id, "request": req, "max_dofs": st.max_dofs(body.material_model)})
        supervisor.ensure_started()
        return {"simulation_id": sim_id, "job_id": job_id}

    @prot.get("/studies/{study_id}/simulations/{simulation_id}", response_model=SimulationSummary)
    def get_simulation(study_id: str, simulation_id: str, request: Request, p: Principal = Depends(current)):
        _row, lvl, sid = study_access(request, study_id, p, "read", "simulation_read")
        rel = f"{store.sim_rel(_uid(simulation_id, 'simulation'))}/summary.json"
        if not store.has_file(sid, rel):
            raise HTTPException(404, "simulation not found or not finished (poll its job)")
        s = SimulationSummary.model_validate_json(store.read_bytes(sid, rel))
        audit_study(request, p, "simulation_read", sid, lvl, simulation_id=s.simulation_id)
        return s

    @prot.get("/studies/{study_id}/simulations/{simulation_id}/layers/{layer_id}/mesh")
    def simulation_layer_mesh(study_id: str, simulation_id: str, layer_id: str, request: Request, p: Principal = Depends(current)):
        _row, lvl, sid = study_access(request, study_id, p, "read", "mesh_download")
        base = store.sim_rel(_uid(simulation_id, "simulation"))
        lid = _uid(layer_id, "layer")
        if not store.has_file(sid, f"{base}/summary.json"):
            raise HTTPException(404, "simulation not found or not finished")
        summ = SimulationSummary.model_validate_json(store.read_bytes(sid, f"{base}/summary.json"))
        rel = f"{base}/layers/{lid}.glb"
        if summ.status != "succeeded" or lid not in summ.deformed_layer_ids or not store.has_file(sid, rel):
            raise HTTPException(404, "no deformed mesh exists for this layer in this simulation")
        resp = stream_stored(sid, rel, "model/gltf-binary", f"{lid}.glb")
        audit_study(request, p, "mesh_download", sid, lvl, simulation_id=summ.simulation_id, layer_id=lid)
        return resp

    from .registration import install_routes
    install_routes(prot, store=store, queue=queue, supervisor=supervisor, audit=audit, current=current,
                   study_access=study_access, actor=actor, remote=remote)

    app.include_router(api)
    app.include_router(prot)

    @app.exception_handler(ValueError)
    async def _value_error(_req, exc):  # pragma: no cover - defensive; never echoes internals
        return JSONResponse({"detail": "invalid request"}, status_code=422)

    # ------------------------------------------------------------------ static web + SPA fallback
    dist = Path(st.web_dist).resolve() if st.web_dist else None
    if dist is not None and (dist / "index.html").is_file():

        @app.get("/{full_path:path}", include_in_schema=False)
        def spa(full_path: str):
            if full_path.startswith("api/") or full_path == "api":
                raise HTTPException(404, "not found")
            cand = (dist / full_path).resolve()
            if full_path and cand.is_file() and dist in cand.parents:
                return FileResponse(cand)
            return FileResponse(dist / "index.html")

    return app


# CSP for the bundled web app: no inline script, no eval, no external origins. Verified against the built app in the e2e run
# (three.js parses GLB ArrayBuffers in-memory: no blob:/wasm needed; see docs/SECURITY.md).
CSP_APP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; "
           "base-uri 'none'; form-action 'self'; frame-ancestors 'none'; object-src 'none'")

_default_app: Optional[FastAPI] = None


def __getattr__(name: str):
    """``fdt_api.app:app`` is built lazily on first access (so importing the module has no side effects)."""
    global _default_app
    if name == "app":
        if _default_app is None:
            try:
                _default_app = create_app()
            except ConfigError as e:
                import sys
                print(f"fdt_api: {e}", file=sys.stderr)
                raise SystemExit(2) from None
        return _default_app
    raise AttributeError(name)
