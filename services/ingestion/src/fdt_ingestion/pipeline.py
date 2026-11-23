"""``ingest_paths``: expand -> sniff -> sidecars -> parse. Never raises on bad input files."""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Iterable

from . import archives
from .context import Ctx, Item, json_safe
from .dicom_image import classify, ingest_dicom_series_groups, read_header
from .dicom_seg import ingest_dicom_seg
from .meshes import ingest_mesh_file
from .sniff import sha256_file, sniff
from .synthetic_detect import truthy
from .loaded import IngestionResult
from .volumes import _parse_error, ingest_image_file

MAX_ARCHIVE_DEPTH = 3
_ARCHIVE_KEYS = ("zip", "tar")
_MESH_KEYS = ("glb", "gltf", "obj", "ply", "stl", "vtk", "vtu", "vtp", "msh")
_IMAGE_KEYS = ("nifti", "nrrd", "mha", "gipl")


def _expand(ctx: Ctx, paths: Iterable[Path]) -> list[tuple[Item, str]]:
    out: list[tuple[Item, str]] = []
    counter = [0]

    def add(item: Item):
        key = sniff(item.path)
        if key in _ARCHIVE_KEYS:
            _expand_archive(item)
        else:
            out.append((item, key))

    def _expand_archive(item: Item):
        sha = sha256_file(item.path)
        size = item.path.stat().st_size
        fmt_dir = ctx.workdir / "extracted" / f"{counter[0]:03d}_{sha[:12]}"
        counter[0] += 1
        if item.depth >= MAX_ARCHIVE_DEPTH:
            rec = ctx.add_source(filename=item.display, format="ARCHIVE", sha256=sha, size_bytes=size,
                                 kind="METADATA", warnings=["nested archive depth limit reached"])
            ctx.issue("ERROR", "ARCHIVE_TOO_DEEP", f"{item.base}: nested archive depth limit exceeded", rec.id)
            return
        try:
            members = archives.extract_archive(item.path, fmt_dir)
        except archives.ArchiveError as e:
            shutil.rmtree(fmt_dir, ignore_errors=True)
            rec = ctx.add_source(filename=item.display, format="ARCHIVE", sha256=sha, size_bytes=size,
                                 kind="METADATA", warnings=[str(e)[:300]])
            ctx.issue("ERROR", e.code, f"{item.base}: {e}", rec.id)
            return
        except Exception as e:
            shutil.rmtree(fmt_dir, ignore_errors=True)
            rec = ctx.add_source(filename=item.display, format="ARCHIVE", sha256=sha, size_bytes=size,
                                 kind="METADATA", warnings=["unreadable"])
            ctx.issue("ERROR", "PARSE_ERROR", f"{item.base}: archive failed: {type(e).__name__}: {e}"[:400], rec.id)
            return
        rec = ctx.add_source(filename=item.display, format="ARCHIVE", sha256=sha, size_bytes=size,
                             kind="METADATA", member_files=members, metadata={"n_members": len(members)})
        for m in sorted(members):
            add(Item(path=fmt_dir / m, display=m, archive_id=rec.id, depth=item.depth + 1))

    def walk(p: Path):
        if p.is_dir():
            for child in sorted(p.rglob("*")):
                if child.is_file():
                    rel = child.relative_to(p).as_posix()
                    add(Item(path=child, display=rel))
        elif p.is_file():
            add(Item(path=p, display=p.name))
        else:
            ctx.issue("ERROR", "FILE_NOT_FOUND", f"{p}: path does not exist")

    for p in paths:
        try:
            walk(Path(p))
        except Exception as e:
            ctx.issue("ERROR", "PARSE_ERROR", f"{Path(p).name}: {type(e).__name__}: {e}"[:400])
    return out


def _ingest_json(ctx: Ctx, item: Item, key: str) -> None:
    sha = sha256_file(item.path)
    size = item.path.stat().st_size
    try:
        data = json.loads(item.path.read_text(encoding="utf-8"))
    except Exception as e:
        _parse_error(ctx, item, "JSON", sha, size, e)
        return
    if isinstance(data, dict) and data.get("fdt_sidecar"):
        ctx.result.sidecars.append(data)
        meta = {"fdt_sidecar": data.get("fdt_sidecar"), "files": sorted((data.get("files") or {}).keys()),
                "labels": sorted((data.get("labels") or {}).keys()),
                "landmarks": json_safe(data.get("landmarks")), "measurements": json_safe(data.get("measurements"))}
        if truthy(data.get("synthetic")):  # finalize_synthetic() propagates it to every source of the batch
            ctx.synthetic_sidecars.append(item.base)
        ctx.add_source(filename=item.display, format="JSON", sha256=sha, size_bytes=size, kind="METADATA",
                       metadata=meta)
    else:
        keys = sorted(data.keys()) if isinstance(data, dict) else f"<{type(data).__name__}>"
        evidence = [f"JSON file {item.base} declares synthetic data"]             if isinstance(data, dict) and truthy(data.get("synthetic")) else []  # e.g. landmark files
        ctx.add_source(filename=item.display, format="JSON", sha256=sha, size_bytes=size, kind="METADATA",
                       metadata={"opaque": True, "top_level_keys": keys if isinstance(keys, list) else [keys]},
                       synthetic_evidence=evidence)


def ingest_paths(paths: list[Path], workdir: Path) -> IngestionResult:
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    ctx = Ctx(workdir)
    try:
        items = _expand(ctx, [Path(p) for p in paths])
    except Exception as e:  # pragma: no cover
        ctx.issue("ERROR", "PARSE_ERROR", f"input expansion failed: {type(e).__name__}: {e}"[:400])
        return ctx.result

    def guard(fn, item, *a):
        try:
            fn(ctx, item, *a)
        except Exception as e:  # last-resort guard: a bad file never raises out
            ctx.issue("ERROR", "PARSE_ERROR", f"{item.base}: {type(e).__name__}: {e}"[:400])

    # 1. sidecars
    for item, key in items:
        if key == "json":
            guard(_ingest_json, item, key)
    # 2. DICOM
    dicoms = []
    for item, key in items:
        if key in ("dicom", "dicom-nopreamble"):
            try:
                dicoms.append((item, read_header(item.path)))
            except Exception as e:
                if key == "dicom":
                    sha = sha256_file(item.path)
                    _parse_error(ctx, item, "DICOM", sha, item.path.stat().st_size, e)
                else:
                    ctx.issue("ERROR", "UNSUPPORTED_FORMAT", f"{item.base}: unrecognised file type")
    if dicoms:
        try:
            images, segs = classify(ctx, dicoms)
            ingest_dicom_series_groups(ctx, images)
            for item, _ds in segs:
                guard(ingest_dicom_seg, item)
        except Exception as e:
            ctx.issue("ERROR", "PARSE_ERROR", f"DICOM processing failed: {type(e).__name__}: {e}"[:400])
    # 3. everything else
    has_header_img = any(k == "mha" and i.path.suffix.lower() == ".mhd" for i, k in items)
    for item, key in items:
        if key in _IMAGE_KEYS:
            guard(ingest_image_file, item, key)
        elif key in _MESH_KEYS:
            guard(ingest_mesh_file, item, key)
        elif key == "raw-companion" and has_header_img:
            continue
        elif key in ("json", "dicom", "dicom-nopreamble"):
            continue
        else:
            ctx.issue("ERROR", "PARSE_ERROR" if key in ("gzip-corrupt", "unreadable") else "UNSUPPORTED_FORMAT",
                      f"{item.base}: unsupported or unreadable file type ({key})")
    ctx.finalize_synthetic()
    return ctx.result
