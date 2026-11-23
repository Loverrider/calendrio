"""Detection of synthetic / phantom input. Conservative: a false "synthetic" is acceptable, a miss is not.

Only short evidence strings are kept (field name + matched keyword); the PHI-bearing field values themselves are
never stored."""
from __future__ import annotations

import re
from typing import Any, Optional

_WORDS = re.compile(r"synthetic|phantom|simulated", re.I)
_GENERATOR = re.compile(r"fakemed", re.I)  # manufacturer prefix written by fdt_ingestion.synthetic

_DICOM_FIELDS = ("SeriesDescription", "StudyDescription", "ImageComments", "Manufacturer", "ManufacturerModelName")
_NIFTI_FIELDS = ("descrip", "intent_name")


def truthy(v: Any) -> bool:
    """A sidecar ``synthetic`` flag: true / "true" / "yes" / 1 (anything else, including absent, is not a claim)."""
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        return v.strip().lower() in ("true", "yes", "1")
    if isinstance(v, (int, float)):
        return v == 1
    return False


def text_evidence(kind: str, field: str, value: Any) -> list[str]:
    """Evidence for one text field, e.g. ``DICOM SeriesDescription contains 'SYNTHETIC'``."""
    if value is None:
        return []
    text = value if isinstance(value, str) else " ".join(str(x) for x in value) if isinstance(value, (list, tuple)) \
        else str(value)
    out = []
    seen = set()
    for m in _WORDS.finditer(text):
        w = m.group(0).upper()
        if w not in seen:
            seen.add(w)
            out.append(f"{kind} {field} contains '{w}'")
    if _GENERATOR.search(text):
        out.append(f"{kind} {field} contains 'FakeMed' (synthetic data generator)")
    return out


def dicom_evidence(datasets) -> list[str]:
    """Evidence from one or more pydicom datasets (header is enough). Call BEFORE PHI filtering."""
    out: list[str] = []
    for ds in datasets:
        for f in _DICOM_FIELDS:
            for e in text_evidence("DICOM", f, getattr(ds, f, None)):
                if e not in out:
                    out.append(e)
    return out


def nifti_header_evidence(hdr) -> list[str]:
    """Evidence from a nibabel NIfTI header (``descrip``, ``intent_name``)."""
    out: list[str] = []
    for f in _NIFTI_FIELDS:
        try:
            raw = hdr[f]
            text = bytes(raw).split(b"\0", 1)[0].decode("latin-1") if not isinstance(raw, str) else raw
        except Exception:
            continue
        out += [e for e in text_evidence("NIfTI", f, text) if e not in out]
    return out


def merge(evidence: list[str], extra: Optional[list[str]]) -> list[str]:
    return evidence + [e for e in (extra or []) if e not in evidence]
