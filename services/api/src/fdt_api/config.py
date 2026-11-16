"""Settings, read from the environment (``FDT_*``)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

REPO_ROOT = Path(__file__).resolve().parents[4]


def _int(name: str, default: int) -> int:
    v = os.environ.get(name)
    try:
        return int(v) if v not in (None, "") else default
    except ValueError:
        raise ValueError(f"{name} must be an integer, got {v!r}") from None


@dataclass
class Settings:
    data_dir: Path = field(default_factory=lambda: Path(os.environ.get("FDT_DATA_DIR", "./data")))
    max_upload_mb: int = field(default_factory=lambda: _int("FDT_MAX_UPLOAD_MB", 4096))
    workers: int = field(default_factory=lambda: _int("FDT_WORKERS", 1))  # simulation pool size
    ingest_workers: int = field(default_factory=lambda: _int("FDT_INGEST_WORKERS", 2))
    api_token: Optional[str] = field(default_factory=lambda: os.environ.get("FDT_API_TOKEN") or None)
    cors_origin: str = field(default_factory=lambda: os.environ.get("FDT_CORS_ORIGIN", "http://localhost:5173"))
    web_dist: Optional[Path] = None
    # dof guard: FDT_MAX_DOFS applies to the linear model; neo-Hookean (Newton, ~10x slower) gets one third.
    max_dofs_linear: int = field(default_factory=lambda: _int("FDT_MAX_DOFS", 90000))

    def __post_init__(self):
        self.data_dir = Path(self.data_dir)
        if self.web_dist is None:
            env = os.environ.get("FDT_WEB_DIST")
            cand = Path(env) if env else REPO_ROOT / "apps" / "web" / "dist"
            self.web_dist = cand if (cand / "index.html").is_file() else None
        else:
            self.web_dist = Path(self.web_dist)

    @property
    def max_dofs_neo_hookean(self) -> int:
        return max(1, self.max_dofs_linear // 3)

    def max_dofs(self, model: str) -> int:
        return self.max_dofs_linear if model == "linear" else self.max_dofs_neo_hookean
