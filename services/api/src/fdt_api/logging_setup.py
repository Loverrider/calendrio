"""Structured JSON logging without PHI: one JSON object per line; messages are written by our code and contain ids only."""
from __future__ import annotations

import json
import logging
import os
import sys
from datetime import datetime, timezone

_STD = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {"message", "asctime"}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        d = {"ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
             "level": record.levelname, "logger": record.name, "msg": record.getMessage(), "pid": os.getpid()}
        for k, v in record.__dict__.items():
            if k not in _STD:
                d[k] = v
        if record.exc_info and record.exc_info[0] is not None:
            # exception TYPE and stack frames only: exception messages may quote file content / names
            import traceback
            tb = traceback.extract_tb(record.exc_info[2])
            d["exc_type"] = record.exc_info[0].__name__
            d["exc_frames"] = [f"{os.path.basename(f.filename)}:{f.lineno}:{f.name}" for f in tb[-8:]]
        return json.dumps(d, ensure_ascii=False, default=str)


def configure_logging(level: str | None = None) -> None:
    root = logging.getLogger()
    if any(getattr(h, "_fdt", False) for h in root.handlers):
        return
    h = logging.StreamHandler(sys.stderr)
    h.setFormatter(JsonFormatter())
    h._fdt = True  # type: ignore[attr-defined]
    root.handlers[:] = [h]
    root.setLevel((level or os.environ.get("FDT_LOG_LEVEL", "INFO")).upper())
    for name in ("uvicorn", "uvicorn.error"):
        lg = logging.getLogger(name)
        lg.handlers[:] = []
        lg.propagate = True
    logging.getLogger("uvicorn.access").handlers[:] = []
    logging.getLogger("uvicorn.access").propagate = True
    logging.getLogger("httpx").setLevel(logging.WARNING)
