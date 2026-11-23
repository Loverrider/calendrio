"""NIfTI / NRRD / MetaImage via SimpleITK (canonical LPS)."""
from __future__ import annotations

import gzip
import shutil
import tempfile
from pathlib import Path

import numpy as np
import SimpleITK as sitk

from .context import LABEL_HINT, Ctx, Item
from .sniff import sha256_file
from .synthetic_detect import nifti_header_evidence, truthy

# fdt_schema.SourceFormat has no GIPL member: GIPL files are labelled METAIMAGE (a generic ITK-readable single-file
# volume) and keep ``native_format: "GIPL"`` in their metadata plus an INFO issue GIPL_FORMAT_LABEL.
_FMT = {"nifti": "NIFTI", "nrrd": "NRRD", "mha": "METAIMAGE", "gipl": "METAIMAGE"}


def _is_gzip(path: Path) -> bool:
    with path.open("rb") as f:
        return f.read(2) == b"\x1f\x8b"


def read_sitk(path: Path, fmt_key: str | None = None, *, workdir: Path | None = None) -> sitk.Image:
    if fmt_key != "gipl":
        return sitk.ReadImage(str(path))
    if not _is_gzip(path):
        return sitk.ReadImage(str(path), imageIO="GiplImageIO")
    if path.name.lower().endswith(".gipl.gz"):
        return sitk.ReadImage(str(path))
    # Give ITK a plain file. Its Windows gzip reader may keep the file open past ReadImage.
    with tempfile.TemporaryDirectory(prefix="gipl-", dir=workdir) as td:
        plain = Path(td) / "input.gipl"
        with gzip.open(path, "rb") as source, plain.open("wb") as target:
            shutil.copyfileobj(source, target, length=1 << 20)
        return sitk.ReadImage(str(plain), imageIO="GiplImageIO")


def _gipl_payload_bytes(path: Path) -> int:
    """Decompressed file size minus the 256-byte GIPL header (ITK does not detect a truncated payload)."""
    if _is_gzip(path):
        n = 0
        with gzip.open(path, "rb") as f:
            while chunk := f.read(1 << 24):
                n += len(chunk)
    else:
        n = path.stat().st_size
    return n - 256


def _gipl_meta(path: Path) -> dict:
    """Header fields of a (gzipped) GIPL file: dims, voxel size (mm), ITK image type code."""
    import struct

    op = gzip.open if _is_gzip(path) else open
    with op(path, "rb") as f:
        h = f.read(256)
    dims = struct.unpack(">4H", h[0:8])
    img_type = struct.unpack(">H", h[8:10])[0]
    vox = struct.unpack(">4f", h[10:26])
    return {"native_format": "GIPL", "gipl_dims": list(dims), "gipl_image_type": img_type,
            "gipl_voxel_size_mm": [round(float(v), 6) for v in vox]}


def _nifti_meta(path: Path, ctx: Ctx, sid_holder: list) -> tuple[dict, list[str]]:
    import nibabel as nib

    img = nib.load(str(path))
    hdr = img.header
    q = int(hdr["qform_code"])
    s = int(hdr["sform_code"])
    meta = {
        "original_space": "RAS (nibabel affine)",
        "qform_code": q,
        "sform_code": s,
        "original_affine": np.asarray(img.affine).tolist(),
        "original_shape": [int(v) for v in img.shape],
        "datatype": str(hdr.get_data_dtype()),
    }
    warns = []
    if q == 0 and s == 0:
        warns.append("NIfTI qform_code and sform_code are both 0: spatial orientation is not defined by the file")
    return meta, warns


def _nifti_synthetic_evidence(path: Path) -> list[str]:
    """Synthetic/phantom marker in the NIfTI header text fields (descrip, intent_name)."""
    import nibabel as nib

    try:
        return nifti_header_evidence(nib.load(str(path)).header)
    except Exception:
        return []


def _mha_header(path: Path) -> dict:
    out: dict = {}
    with open(path, "rb") as f:
        raw = f.read(8192)
    for line in raw.split(b"\n")[:80]:
        try:
            t = line.decode("ascii").strip()
        except UnicodeDecodeError:
            break
        if "=" not in t:
            continue
        k, v = (x.strip() for x in t.split("=", 1))
        out[k] = v
        if k == "ElementDataFile":
            break
    return out


def _nrrd_meta(path: Path) -> dict:
    import nrrd

    h = nrrd.read_header(str(path))
    keep = {}
    for k in ("space", "space dimension", "space directions", "space origin", "type", "encoding", "sizes",
              "kinds", "dimension"):
        if k in h:
            keep[k.replace(" ", "_")] = h[k]
    return keep


def ingest_image_file(ctx: Ctx, item: Item, fmt_key: str) -> None:
    path = item.path
    sha = sha256_file(path)
    size = path.stat().st_size
    fmt = _FMT[fmt_key]
    try:
        img = read_sitk(path, fmt_key, workdir=ctx.workdir)
        warnings: list[str] = []
        meta: dict = {}
        members: list[str] = []
        synth: list[str] = []
        if fmt_key == "nifti":
            meta, warns = _nifti_meta(path, ctx, [])
            warnings += warns
            synth = _nifti_synthetic_evidence(path)
        elif fmt_key == "nrrd":
            meta = _nrrd_meta(path)
            if "space" not in meta and "space_directions" not in meta:
                ctx.issue("INFO", "NRRD_SPACE_MISSING", f"{item.base}: NRRD has no space declaration; "
                          "reader convention (LPS) assumed")
        elif fmt_key == "gipl":
            meta = _gipl_meta(path)
            have, need = _gipl_payload_bytes(path), int(sitk.GetArrayViewFromImage(img).nbytes)
            if have < need:
                raise ValueError(f"truncated GIPL payload: {have} bytes present, {need} expected")
            ctx.issue("INFO", "GIPL_FORMAT_LABEL", f"{item.base}: GIPL has no schema enum value; labelled METAIMAGE "
                      "(native_format=GIPL kept in metadata)")
            ctx.issue("WARNING", "GIPL_ORIENTATION_ASSUMED", f"{item.base}: GIPL stores no direction/origin; ITK "
                      "convention (identity direction, LPS, origin as stored) is assumed, so the physical frame is "
                      "arbitrary and is NOT registered to any other scan")
        else:
            meta = _mha_header(path)
            edf = meta.get("ElementDataFile")
            if edf and edf != "LOCAL":
                members.append(edf)
        if img.GetNumberOfComponentsPerPixel() != 1:
            raise ValueError("multi-component (vector/RGB) images are not supported")
        dim = img.GetDimension()
        if dim == 4 and img.GetSize()[3] == 1:
            img = img[:, :, :, 0]
        elif dim != 3:
            raise ValueError(f"{dim}-dimensional image is not supported (3D volumes only)")
        arr = sitk.GetArrayFromImage(img)
        spacing, origin = img.GetSpacing(), img.GetOrigin()
        direction = img.GetDirection()
    except Exception as e:
        _parse_error(ctx, item, fmt, sha, size, e)
        return

    # label decision
    sidecar_labels = ctx.sidecar_lookup("labels", item.display)
    file_entry = ctx.sidecar_lookup("files", item.display) or {}
    is_int = np.issubdtype(arr.dtype, np.integer) or arr.dtype == np.bool_
    label_names = None
    label_info = {}
    is_label = False
    n_unique = None
    note_id = None
    if is_int:
        uniq = np.unique(arr)
        n_unique = int(uniq.size)
        hint = bool(LABEL_HINT.search(item.base)) or bool(sidecar_labels) or bool(file_entry.get("is_label"))
        if n_unique <= 64 and hint:
            is_label = True
        elif n_unique <= 64:
            note_id = True
    if sidecar_labels:
        for k, v in sidecar_labels.items():
            try:
                lid = int(k)
            except ValueError:
                continue
            if isinstance(v, dict):
                label_info[lid] = v
                nm = v.get("structure") or v.get("name")
                if nm:
                    label_names = label_names or {}
                    label_names[lid] = str(nm)
            elif isinstance(v, str):
                label_names = label_names or {}
                label_names[lid] = v
    if is_label:
        arr = arr.astype(np.uint8 if int(arr.max()) < 256 and int(arr.min()) >= 0 else np.int32, copy=False)
    modality = file_entry.get("modality") if isinstance(file_entry.get("modality"), str) else None
    if truthy(file_entry.get("synthetic")):
        synth.append(f"sidecar entry for {item.base} declares synthetic data")
    meta["dtype"] = str(arr.dtype)
    if n_unique is not None:
        meta["n_unique_values"] = n_unique
    sid = ctx.register_volume(filename=item.display, fmt=fmt, sha256=sha, size_bytes=size, array=arr,
                              spacing=spacing, origin=origin, direction=direction, is_label=is_label,
                              modality=modality, metadata=meta, label_names=label_names, label_info=label_info,
                              member_files=members, warnings=warnings, synthetic_evidence=synth)
    for w in warnings:
        code = "QFORM_SFORM_MISSING" if "qform" in w else "SOURCE_WARNING"
        ctx.issue("WARNING", code, f"{item.base}: {w}", sid)
    if note_id:
        ctx.issue("INFO", "LABEL_AMBIGUOUS", f"{item.base}: integer volume with {n_unique} distinct values but no "
                  "seg/label/mask filename hint or sidecar declaration; treated as an intensity image", sid)
    if modality is None and not is_label:
        ctx.issue("INFO", "MODALITY_UNKNOWN", f"{item.base}: modality is not stored in this format and was not "
                  "declared in a sidecar", sid)


def _parse_error(ctx: Ctx, item: Item, fmt: str, sha: str, size: int, e: Exception, synthetic_evidence=None) -> None:
    msg = f"{item.base}: could not be parsed as {fmt}: {type(e).__name__}: {e}"
    rec = ctx.add_source(filename=item.display, format=fmt, sha256=sha, size_bytes=size, kind="METADATA",
                         warnings=[msg[:500]], synthetic_evidence=list(synthetic_evidence or []))
    ctx.issue("ERROR", "PARSE_ERROR", msg[:500], rec.id)
