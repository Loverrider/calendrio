"""FastAPI application: ``uvicorn fdt_api.app:app``.

SCOPE (read before deploying): no encryption at rest, no multi-user isolation, no real authentication or
authorisation. ``FDT_API_TOKEN`` is one shared bearer token. Research prototype; not a medical device.
"""
from __future__ import annotations

import logging
import secrets
import uuid
from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fdt_planning import GenioplastyPlan as PlanModel
from fdt_schema import ENGINE_VERSION, GenioplastyPlan, SimulationSummary, StudyManifest
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from . import pipelines
from .config import Settings
from .jobs import JobManager
from .store import Store, new_id, write_json_atomic
from .uploads import receive_files

log = logging.getLogger("fdt_api")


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


class CreateStudyOut(BaseModel):
    study_id: str
    job_id: str


class StudyListItem(BaseModel):
    study_id: str
    created_at: str
    n_sources: int
    n_layers: int
    status: str


class JobOut(BaseModel):
    job_id: str
    kind: Literal["ingestion", "simulation", "registration"]
    status: Literal["queued", "running", "succeeded", "failed", "cancelled"]
    progress: float
    stage: str
    error: Optional[str] = None
    result: Optional[dict] = None


class CreateSimulationOut(BaseModel):
    simulation_id: str
    job_id: str


class DefaultsOut(BaseModel):
    available: bool
    reason: Optional[str] = None
    plan: Optional[GenioplastyPlan] = None
    basis: str = "HEURISTIC_UNREVIEWED"
    rationale: Optional[str] = None


def _uid(value: str, what: str) -> str:
    try:
        return str(uuid.UUID(value))
    except ValueError:
        raise HTTPException(404, f"unknown {what}") from None


def create_app(settings: Optional[Settings] = None) -> FastAPI:
    st = settings or Settings()
    store = Store(st.data_dir)
    jobs = JobManager(store.jobs_dir, sim_workers=st.workers, ingest_workers=st.ingest_workers)
    app = FastAPI(title="Facial digital twin API (research prototype)", version=ENGINE_VERSION,
                  docs_url="/api/docs", redoc_url=None, openapi_url="/api/openapi.json")
    app.state.settings, app.state.store, app.state.jobs = st, store, jobs

    app.add_middleware(CORSMiddleware, allow_origins=[st.cors_origin], allow_methods=["GET", "POST", "DELETE"],
                       allow_headers=["Authorization", "Content-Type"], max_age=600)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        resp = await call_next(request)
        h = resp.headers
        h.setdefault("X-Content-Type-Options", "nosniff")
        h.setdefault("X-Frame-Options", "DENY")
        h.setdefault("Referrer-Policy", "no-referrer")
        h.setdefault("Cross-Origin-Resource-Policy", "same-origin")
        path = request.url.path
        if path.startswith("/api/") and not path.startswith("/api/docs"):
            h.setdefault("Cache-Control", "no-store")
            h.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
        elif not path.startswith("/api/"):
            h.setdefault("Content-Security-Policy",
                         "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
                         "connect-src 'self' blob: data:; worker-src 'self' blob:; frame-ancestors 'none'")
        return resp

    def remote(request: Request) -> Optional[str]:
        return request.client.host if request.client else None

    def require_token(request: Request) -> None:
        if not st.api_token:
            return
        auth = request.headers.get("authorization", "")
        scheme, _, tok = auth.partition(" ")
        if scheme.lower() != "bearer" or not secrets.compare_digest(tok.encode(), st.api_token.encode()):
            raise HTTPException(401, "missing or invalid bearer token", headers={"WWW-Authenticate": "Bearer"})

    api = APIRouter(prefix="/api/v1")
    prot = APIRouter(prefix="/api/v1", dependencies=[Depends(require_token)])

    def study_or_404(study_id: str) -> str:
        sid = _uid(study_id, "study")
        if not store.exists(sid):
            raise HTTPException(404, "study not found")
        return sid

    @api.get("/health", response_model=HealthOut)
    def health():
        return {"status": "ok", "engine_version": ENGINE_VERSION}

    # ------------------------------------------------------------------ studies
    @prot.post("/studies", status_code=202, response_model=CreateStudyOut)
    async def create_study(request: Request):
        study_id, job_id = new_id(), new_id()
        d = store.create_study(study_id, job_id)
        try:
            records, names = await receive_files(request, d / "originals", st.max_upload_mb * (1 << 20))
        except BaseException:
            try:
                store.delete_study(study_id)
            except OSError:
                pass
            raise
        meta = store.study_meta(study_id)
        meta["files"] = names
        write_json_atomic(d / "study.json", meta)
        store.audit("upload", study_id, remote(request), job_id=job_id, n_files=len(records),
                    total_bytes=sum(r["size"] for r in records))
        jobs.submit("ingestion", lambda ctx: pipelines.run_ingestion(ctx, store, study_id), study_id, job_id)
        return {"study_id": study_id, "job_id": job_id}

    @prot.get("/studies", response_model=list[StudyListItem])
    def list_studies():
        out = []
        for sid in store.list_study_ids():
            meta = store.study_meta(sid)
            m = store.read_manifest(sid)
            if m is not None:
                status = "ready"
            else:
                j = jobs.get(meta.get("ingestion_job_id", ""))
                status = {"queued": "processing", "running": "processing"}.get(j["status"], "failed") if j else "failed"
            out.append({"study_id": sid, "created_at": meta["created_at"], "n_sources": len(m.sources) if m else 0,
                        "n_layers": len(m.layers) if m else 0, "status": status})
        out.sort(key=lambda x: x["created_at"], reverse=True)
        return out

    @prot.get("/studies/{study_id}", response_model=StudyManifest)
    def get_study(study_id: str, request: Request):
        sid = study_or_404(study_id)
        m = store.read_manifest(sid)
        if m is None:
            raise HTTPException(404, "manifest not available yet: the ingestion job has not finished (see /jobs/{job_id})")
        store.audit("manifest_read", sid, remote(request))
        return m

    @prot.delete("/studies/{study_id}", status_code=204)
    def delete_study(study_id: str, request: Request):
        sid = study_or_404(study_id)
        for j in jobs.jobs_of_study(sid):
            if j["status"] in ("queued", "running"):
                jobs.cancel(j["job_id"])
        import time
        t0 = time.time()
        while time.time() - t0 < 30 and any(j["status"] in ("queued", "running") for j in jobs.jobs_of_study(sid)):
            time.sleep(0.1)
        store.audit("study_deleted", sid, remote(request))
        with store.lock(sid):
            store.delete_study(sid)
        return Response(status_code=204)

    # ------------------------------------------------------------------ jobs
    @prot.get("/jobs/{job_id}", response_model=JobOut)
    def get_job(job_id: str):
        j = jobs.public(_uid(job_id, "job"))
        if j is None:
            raise HTTPException(404, "job not found")
        return j

    @prot.post("/jobs/{job_id}/cancel", response_model=JobOut)
    def cancel_job(job_id: str):
        jid = _uid(job_id, "job")
        if jobs.cancel(jid) is None:
            raise HTTPException(404, "job not found")
        return jobs.public(jid)

    # ------------------------------------------------------------------ layers
    @prot.get("/studies/{study_id}/layers/{layer_id}/mesh")
    def layer_mesh(study_id: str, layer_id: str, request: Request):
        sid = study_or_404(study_id)
        lid = _uid(layer_id, "layer")
        m = store.read_manifest(sid)
        if m is None:
            raise HTTPException(404, "manifest not available yet")
        layer = next((l for l in m.layers if l.id == lid), None)
        if layer is None:
            raise HTTPException(404, "layer not found")
        if layer.artifact is None:
            raise HTTPException(404, f"layer '{layer.name}' is {layer.data_status.value}: no mesh exists for it")
        path = store.study_dir(sid) / "layers" / f"{lid}.glb"
        if not path.is_file():
            raise HTTPException(404, "mesh artifact missing on disk")
        store.audit("mesh_download", sid, remote(request), layer_id=lid)
        return FileResponse(path, media_type="model/gltf-binary", filename=f"{lid}.glb")

    # ------------------------------------------------------------------ genioplasty
    @prot.get("/studies/{study_id}/procedures/genioplasty/defaults", response_model=DefaultsOut)
    def genioplasty_defaults(study_id: str):
        sid = study_or_404(study_id)
        m = store.read_manifest(sid)
        if m is None:
            raise HTTPException(404, "manifest not available yet")
        return pipelines.genioplasty_defaults(store, m)

    @prot.post("/studies/{study_id}/simulations", status_code=202, response_model=CreateSimulationOut)
    def create_simulation(study_id: str, body: SimulationRequest, request: Request):
        sid = study_or_404(study_id)
        m = store.read_manifest(sid)
        if m is None:
            raise HTTPException(409, "the study's ingestion has not finished")
        try:  # same guards as the solver (|translation| <= 20 mm, |rotation| <= 30 deg, finite, non-zero normal)
            PlanModel(tuple(body.plan.plane_point_mm), tuple(body.plan.plane_normal), tuple(body.plan.translation_mm),
                      tuple(body.plan.rotation_deg), body.plan.roi_radius_mm)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        inp, reason = pipelines.find_genioplasty_inputs(store, m)
        if inp is None:
            raise HTTPException(409, f"genioplasty is not available for this study: {reason}")
        sim_id, job_id = new_id(), new_id()
        req = body.model_dump()
        store.audit("simulation_requested", sid, remote(request), simulation_id=sim_id, job_id=job_id,
                    material_model=body.material_model, ensemble_samples=body.ensemble_samples)
        jobs.submit("simulation", lambda ctx: pipelines.run_simulation(ctx, store, st, sid, sim_id, req), sid, job_id)
        return {"simulation_id": sim_id, "job_id": job_id}

    @prot.get("/studies/{study_id}/simulations/{simulation_id}", response_model=SimulationSummary)
    def get_simulation(study_id: str, simulation_id: str):
        sid = study_or_404(study_id)
        p = store.sim_dir(sid, _uid(simulation_id, "simulation")) / "summary.json"
        if not p.is_file():
            raise HTTPException(404, "simulation not found or not finished (poll its job)")
        return SimulationSummary.model_validate_json(p.read_text())

    @prot.get("/studies/{study_id}/simulations/{simulation_id}/layers/{layer_id}/mesh")
    def simulation_layer_mesh(study_id: str, simulation_id: str, layer_id: str, request: Request):
        sid = study_or_404(study_id)
        sdir = store.sim_dir(sid, _uid(simulation_id, "simulation"))
        lid = _uid(layer_id, "layer")
        if not (sdir / "summary.json").is_file():
            raise HTTPException(404, "simulation not found or not finished")
        summ = SimulationSummary.model_validate_json((sdir / "summary.json").read_text())
        path = sdir / "layers" / f"{lid}.glb"
        if summ.status != "succeeded" or lid not in summ.deformed_layer_ids or not path.is_file():
            raise HTTPException(404, "no deformed mesh exists for this layer in this simulation")
        store.audit("mesh_download", sid, remote(request), simulation_id=str(uuid.UUID(simulation_id)), layer_id=lid)
        return FileResponse(path, media_type="model/gltf-binary", filename=f"{lid}.glb")

    from .registration import install_routes
    install_routes(prot, store, jobs)

    app.include_router(api)
    app.include_router(prot)

    @app.exception_handler(ValueError)
    async def _value_error(_req, exc):  # pragma: no cover - defensive
        return JSONResponse({"detail": str(exc)}, status_code=422)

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


_default_app: Optional[FastAPI] = None


def __getattr__(name: str):
    """``fdt_api.app:app`` is built lazily on first access (so importing the module has no side effects)."""
    global _default_app
    if name == "app":
        if _default_app is None:
            _default_app = create_app()
        return _default_app
    raise AttributeError(name)
