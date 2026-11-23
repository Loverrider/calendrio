"""De-identified export of a study's DERIVED data as a zip (see deident.py for the DICOM pass and the residual risks)."""
from __future__ import annotations

import hashlib
import json
import re
import zipfile
from pathlib import Path
from typing import Optional

from . import deident
from .store import Store

KEEP_META = ("Modality", "modality", "SliceThickness", "PixelSpacing", "Rows", "Columns", "SpacingBetweenSlices", "KVP",
             "ConvolutionKernel", "ImageType", "n_slices", "n_files", "units", "unit", "frame", "orientation")


def _scrub(text: str, names: list[str], label: str) -> str:
    for n in sorted({n for n in names if n and len(n) > 2}, key=len, reverse=True):
        text = text.replace(n, label)
    return text


def sanitize_manifest(manifest: dict) -> dict:
    m = json.loads(json.dumps(manifest))
    names_by_src: dict[str, tuple[str, list[str]]] = {}
    for k, s in enumerate(m.get("sources", []), 1):
        label = f"source-{k}"
        names = [s.get("filename", "")] + [Path(x).name for x in s.get("member_files", [])] + list(s.get("member_files", []))
        names += [Path(s.get("filename", "")).name]
        names_by_src[s["id"]] = (label, names)
        s["filename"] = label
        s["member_files"] = [f"{label}/member-{i + 1}" for i in range(len(s.get("member_files", [])))]
        s["metadata"] = {k2: v for k2, v in (s.get("metadata") or {}).items() if k2 in KEEP_META}
    all_names = [n for _l, ns in names_by_src.values() for n in ns]

    def scrub_any(o):
        if isinstance(o, str):
            return _scrub(o, all_names, "[source]")
        if isinstance(o, list):
            return [scrub_any(x) for x in o]
        if isinstance(o, dict):
            return {k: scrub_any(v) for k, v in o.items()}
        return o

    for s in m.get("sources", []):
        s["warnings"] = scrub_any(s.get("warnings", []))
        s["synthetic_evidence"] = scrub_any(s.get("synthetic_evidence", []))
    m["qc"] = scrub_any(m.get("qc", {}))
    for l in m.get("layers", []):
        l["provenance"] = scrub_any(l.get("provenance", []))
        if isinstance(l.get("notes"), (str, list)):
            l["notes"] = scrub_any(l["notes"])
    return m


def _add_stream(zf: zipfile.ZipFile, name: str, chunks) -> str:
    h = hashlib.sha256()
    with zf.open(zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0)), "w", force_zip64=True) as w:
        for c in chunks:
            h.update(c)
            w.write(c)
    return h.hexdigest()


def _file_chunks(p: Path):
    with open(p, "rb") as f:
        yield from iter(lambda: f.read(1 << 20), b"")


def _add_bytes(zf: zipfile.ZipFile, name: str, data: bytes) -> str:
    return _add_stream(zf, name, [data])


def build_export(store: Store, study_id: str, work: Path, include_originals: bool = False) -> dict:
    """Write ``work/export.zip``. Raises deident.DeidentificationRefused (burned-in annotation risk, no DICOM...)."""
    manifest = store.read_manifest(study_id)
    if manifest is None:
        raise ValueError("the study has no manifest yet")
    out = work / "export.zip"
    sums: dict[str, str] = {}
    contents = ["`manifest.json`: PHI-free study manifest", "`layers/*.glb`: reconstructed layer surface meshes (LPS mm)",
                "`labels/*.nii.gz`: label volumes (uint8) the layers were made from",
                "`simulations/<id>/summary.json`: simulation summaries (ESTIMATED, not clinically validated)"]
    if any(s.synthetic for s in manifest.sources) or any(l.synthetic for l in manifest.layers):
        contents.append("**SYNTHETIC DATA**: this study contains synthetic/phantom data (`synthetic: true` on the sources "
                        "and layers concerned, `synthetic_input` on simulations/registrations); it is NOT patient "
                        "measurements")
    dicom_report: Optional[dict] = None
    dicom_dir: Optional[Path] = None
    if include_originals:  # refuse BEFORE writing anything if the originals cannot be de-identified safely
        meta = store.study_meta(study_id)
        srcs = []
        for i, rec in enumerate(meta["originals"]):
            p = work / "orig" / f"o{i:05d}"
            store.get_to(study_id, rec["file"], p)
            srcs.append((rec["relpath"], p))
        dicom_dir = work / "dicom"
        dicom_report = deident.deidentify_originals(srcs, dicom_dir, work / "tmp")
        contents.append("`originals_deidentified/series-*/IM-*.dcm`: DICOM originals after the de-identification pass")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        sums["manifest.json"] = _add_bytes(zf, "manifest.json", json.dumps(sanitize_manifest(json.loads(manifest.model_dump_json())),
                                                                           indent=1).encode())
        for sub in ("layers", "labels"):
            for rel in store.list_files(study_id, sub):
                sums[rel] = _add_stream(zf, rel, store.iter_chunks(study_id, rel))
        for s in manifest.simulations:
            rel = f"{store.sim_rel(s.simulation_id)}/summary.json"
            if store.has_file(study_id, rel):
                sums[rel] = _add_stream(zf, rel, store.iter_chunks(study_id, rel))
        if dicom_dir is not None:
            for p in sorted(dicom_dir.rglob("*.dcm")):
                name = "originals_deidentified/" + p.relative_to(dicom_dir).as_posix()
                sums[name] = _add_stream(zf, name, _file_chunks(p))
        sums["DEIDENTIFICATION.md"] = _add_bytes(zf, "DEIDENTIFICATION.md",
                                                 deident.deid_markdown(contents, list(KEEP_META), dicom_report).encode())
        _add_bytes(zf, "SHA256SUMS.json", json.dumps(sums, indent=1, sort_keys=True).encode())
    return {"path": out, "files": len(sums) + 1, "include_originals": include_originals, "dicom": dicom_report}
