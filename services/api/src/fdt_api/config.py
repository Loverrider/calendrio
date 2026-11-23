"""Settings, read from the environment (``FDT_*``), with startup validation.

``Settings`` is a plain dataclass so tests can build one explicitly. ``to_env()`` renders the effective values back
into ``FDT_*`` variables: that is how the API process hands its configuration to the worker processes it launches.
The master key is never stored in ``Settings`` as text; only its source (env value or file path) is.
"""
from __future__ import annotations

import base64
import os
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Optional

REPO_ROOT = Path(__file__).resolve().parents[4]


class ConfigError(Exception):
    """Invalid configuration. The message is actionable and printed at startup."""


def _env(name: str, default: Optional[str] = None) -> Optional[str]:
    v = os.environ.get(name)
    return v if v not in (None, "") else default


def _int(name: str, default: int) -> int:
    v = _env(name)
    try:
        return int(v) if v is not None else default
    except ValueError:
        raise ConfigError(f"{name} must be an integer, got {v!r}") from None


def _float(name: str, default: float) -> float:
    v = _env(name)
    try:
        return float(v) if v is not None else default
    except ValueError:
        raise ConfigError(f"{name} must be a number, got {v!r}") from None


def _flag(name: str, default: bool) -> bool:
    v = _env(name)
    if v is None:
        return default
    return v.strip().lower() in ("1", "true", "yes", "on")


def _opt_int(name: str) -> Optional[int]:
    return _int(name, 0) or None if _env(name) is not None else None


@dataclass
class Settings:
    data_dir: Path = field(default_factory=lambda: Path(_env("FDT_DATA_DIR", "./data")))
    db_path: Optional[Path] = field(default_factory=lambda: Path(_env("FDT_DB_PATH")) if _env("FDT_DB_PATH") else None)
    scratch_dir: Optional[Path] = field(default_factory=lambda: Path(_env("FDT_SCRATCH_DIR")) if _env("FDT_SCRATCH_DIR") else None)
    max_upload_mb: int = field(default_factory=lambda: _int("FDT_MAX_UPLOAD_MB", 4096))
    max_json_kb: int = field(default_factory=lambda: _int("FDT_MAX_JSON_KB", 1024))
    request_timeout_s: float = field(default_factory=lambda: _float("FDT_REQUEST_TIMEOUT_S", 120.0))
    upload_timeout_s: float = field(default_factory=lambda: _float("FDT_UPLOAD_TIMEOUT_S", 3600.0))
    # --- jobs / workers
    workers: int = field(default_factory=lambda: _int("FDT_WORKERS", 1))  # simulation slots
    ingest_workers: int = field(default_factory=lambda: _int("FDT_INGEST_WORKERS", 1))  # ingestion slots
    embed_workers: bool = field(default_factory=lambda: _flag("FDT_EMBED_WORKERS", True))  # API launches workers
    worker_threads: int = field(default_factory=lambda: _int("FDT_WORKER_THREADS", 0))  # BLAS threads/worker (0 = auto)
    lease_s: float = field(default_factory=lambda: _float("FDT_LEASE_S", 30.0))
    heartbeat_s: float = field(default_factory=lambda: _float("FDT_HEARTBEAT_S", 0.5))
    ingest_timeout_s: float = field(default_factory=lambda: _float("FDT_JOB_TIMEOUT_INGESTION_S", 1800.0))
    sim_timeout_s: float = field(default_factory=lambda: _float("FDT_JOB_TIMEOUT_SIMULATION_S", 7200.0))
    ingest_max_attempts: int = field(default_factory=lambda: _int("FDT_INGEST_MAX_ATTEMPTS", 3))
    allow_test_jobs: bool = field(default_factory=lambda: _flag("FDT_ALLOW_TEST_JOBS", False))
    # --- auth
    auth_mode: str = field(default_factory=lambda: (_env("FDT_AUTH_MODE", "required") or "required").lower())
    bootstrap_admin_user: Optional[str] = field(default_factory=lambda: _env("FDT_BOOTSTRAP_ADMIN_USER"))
    session_idle_min: float = field(default_factory=lambda: _float("FDT_SESSION_IDLE_MIN", 30.0))
    session_max_hours: float = field(default_factory=lambda: _float("FDT_SESSION_MAX_HOURS", 12.0))
    login_max_failures: int = field(default_factory=lambda: _int("FDT_LOGIN_MAX_FAILURES", 5))
    login_window_s: float = field(default_factory=lambda: _float("FDT_LOGIN_WINDOW_S", 900.0))
    login_ip_max_failures: int = field(default_factory=lambda: _int("FDT_LOGIN_IP_MAX_FAILURES", 30))
    trust_proxy: bool = field(default_factory=lambda: _flag("FDT_TRUST_PROXY", False))
    hsts: bool = field(default_factory=lambda: _flag("FDT_HSTS", False))
    # --- encryption / retention
    encryption: str = field(default_factory=lambda: (_env("FDT_ENCRYPTION", "required") or "required").lower())
    master_key_env: Optional[str] = field(default_factory=lambda: _env("FDT_MASTER_KEY"))
    master_key_file: Optional[Path] = field(default_factory=lambda: Path(_env("FDT_MASTER_KEY_FILE")) if _env("FDT_MASTER_KEY_FILE") else None)
    retention_days: Optional[int] = field(default_factory=lambda: _opt_int("FDT_RETENTION_DAYS"))
    retention_sweep_s: float = field(default_factory=lambda: _float("FDT_RETENTION_SWEEP_S", 3600.0))
    # --- misc
    cors_origin: str = field(default_factory=lambda: _env("FDT_CORS_ORIGIN", "http://localhost:5173"))
    web_dist: Optional[Path] = None
    # dof guard: FDT_MAX_DOFS applies to the linear model; neo-Hookean (Newton, ~10x slower) gets one third.
    max_dofs_linear: int = field(default_factory=lambda: _int("FDT_MAX_DOFS", 90000))

    def __post_init__(self):
        self.data_dir = Path(self.data_dir)
        for n in ("db_path", "scratch_dir", "master_key_file"):
            v = getattr(self, n)
            setattr(self, n, Path(v) if v is not None else None)
        self.auth_mode = str(self.auth_mode).lower()
        self.encryption = str(self.encryption).lower()
        if self.web_dist is None:
            env = _env("FDT_WEB_DIST")
            cand = Path(env) if env else REPO_ROOT / "apps" / "web" / "dist"
            self.web_dist = cand if (cand / "index.html").is_file() else None
        else:
            self.web_dist = Path(self.web_dist)

    # ------------------------------------------------------------------ derived
    @property
    def database_path(self) -> Path:
        return self.db_path or (self.data_dir / "fdt.sqlite3")

    @property
    def scratch_path(self) -> Path:
        return self.scratch_dir or (self.data_dir / "scratch")

    @property
    def max_dofs_neo_hookean(self) -> int:
        return max(1, self.max_dofs_linear // 3)

    def max_dofs(self, model: str) -> int:
        return self.max_dofs_linear if model == "linear" else self.max_dofs_neo_hookean

    def timeout_for(self, kind: str) -> float:
        return self.ingest_timeout_s if kind == "ingestion" else self.sim_timeout_s

    def blas_threads(self) -> int:
        if self.worker_threads > 0:
            return self.worker_threads
        slots = max(1, self.workers + self.ingest_workers)
        return max(1, (os.cpu_count() or 1) // slots)

    # ------------------------------------------------------------------ validation
    def validate(self, *, for_server: bool = True) -> list[str]:
        """Return a list of actionable error strings (empty = valid)."""
        errs: list[str] = []
        if self.auth_mode not in ("required", "disabled"):
            errs.append(f"FDT_AUTH_MODE must be 'required' or 'disabled', got {self.auth_mode!r}.")
        if self.encryption not in ("required", "disabled"):
            errs.append(f"FDT_ENCRYPTION must be 'required' or 'disabled', got {self.encryption!r}.")
        if self.encryption == "required":
            try:
                self.load_master_key()
            except ConfigError as e:
                errs.append(str(e))
        for n, lo in (("max_upload_mb", 1), ("workers", 0), ("ingest_workers", 0), ("login_max_failures", 1),
                      ("ingest_max_attempts", 1), ("max_json_kb", 1)):
            if getattr(self, n) < lo:
                errs.append(f"FDT_{n.upper()} must be >= {lo}, got {getattr(self, n)}.")
        if self.lease_s <= self.heartbeat_s * 2:
            errs.append("FDT_LEASE_S must be more than twice FDT_HEARTBEAT_S.")
        if self.session_idle_min <= 0 or self.session_max_hours <= 0:
            errs.append("FDT_SESSION_IDLE_MIN and FDT_SESSION_MAX_HOURS must be positive.")
        if self.retention_days is not None and self.retention_days < 1:
            errs.append("FDT_RETENTION_DAYS must be >= 1 (unset = keep forever).")
        if for_server:
            try:
                self.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
                probe = self.data_dir / f".w{os.getpid()}"
                probe.write_text("x")
                probe.unlink()
            except OSError as e:
                errs.append(f"FDT_DATA_DIR {self.data_dir} is not writable ({e.strerror}). Mount a writable volume there.")
        return errs

    def check(self, *, for_server: bool = True) -> None:
        errs = self.validate(for_server=for_server)
        if errs:
            raise ConfigError("Invalid configuration:\n  - " + "\n  - ".join(errs))

    def load_master_key(self) -> bytes:
        """The 32-byte master key from FDT_MASTER_KEY (base64) or FDT_MASTER_KEY_FILE (base64 text)."""
        raw: Optional[str] = None
        if self.master_key_env:
            raw = self.master_key_env
            src = "FDT_MASTER_KEY"
        elif self.master_key_file:
            src = f"FDT_MASTER_KEY_FILE ({self.master_key_file})"
            try:
                raw = Path(self.master_key_file).read_text().strip()
            except OSError as e:
                raise ConfigError(f"cannot read FDT_MASTER_KEY_FILE {self.master_key_file}: {e.strerror}") from None
        if not raw:
            raise ConfigError(
                "FDT_ENCRYPTION=required but no master key is configured. Set FDT_MASTER_KEY (base64 of 32 random bytes) "
                "or FDT_MASTER_KEY_FILE. Generate one with:  python scripts/fdt_admin.py gen-key  "
                "(or set FDT_ENCRYPTION=disabled explicitly for a throw-away demo).")
        try:
            key = base64.b64decode(raw, validate=True)
        except Exception:
            raise ConfigError(f"{src} is not valid base64.") from None
        if len(key) != 32:
            raise ConfigError(f"{src} must decode to exactly 32 bytes, got {len(key)}.")
        return key

    def bootstrap_admin_password(self) -> Optional[str]:
        f = _env("FDT_BOOTSTRAP_ADMIN_PASSWORD_FILE")
        if f:
            try:
                return Path(f).read_text().strip()
            except OSError as e:
                raise ConfigError(f"cannot read FDT_BOOTSTRAP_ADMIN_PASSWORD_FILE: {e.strerror}") from None
        return _env("FDT_BOOTSTRAP_ADMIN_PASSWORD")

    # ------------------------------------------------------------------ hand-over to worker processes
    def to_env(self) -> dict[str, str]:
        e: dict[str, str] = {
            "FDT_DATA_DIR": str(self.data_dir), "FDT_DB_PATH": str(self.database_path),
            "FDT_SCRATCH_DIR": str(self.scratch_path), "FDT_MAX_UPLOAD_MB": str(self.max_upload_mb),
            "FDT_WORKERS": str(self.workers), "FDT_INGEST_WORKERS": str(self.ingest_workers),
            "FDT_WORKER_THREADS": str(self.blas_threads()), "FDT_LEASE_S": str(self.lease_s),
            "FDT_HEARTBEAT_S": str(self.heartbeat_s), "FDT_JOB_TIMEOUT_INGESTION_S": str(self.ingest_timeout_s),
            "FDT_JOB_TIMEOUT_SIMULATION_S": str(self.sim_timeout_s),
            "FDT_INGEST_MAX_ATTEMPTS": str(self.ingest_max_attempts),
            "FDT_ALLOW_TEST_JOBS": "1" if self.allow_test_jobs else "0",
            "FDT_AUTH_MODE": self.auth_mode, "FDT_ENCRYPTION": self.encryption,
            "FDT_MAX_DOFS": str(self.max_dofs_linear),
        }
        if self.master_key_env:
            e["FDT_MASTER_KEY"] = self.master_key_env
        if self.master_key_file:
            e["FDT_MASTER_KEY_FILE"] = str(self.master_key_file)
        return e


def settings_field_names() -> list[str]:  # pragma: no cover - introspection helper
    return [f.name for f in fields(Settings)]
