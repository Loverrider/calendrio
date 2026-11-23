"""DICOM image series (CT, CBCT, MR): grouping, QC, PHI-filtered metadata."""
from __future__ import annotations

import hashlib
from collections import defaultdict
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pydicom
import SimpleITK as sitk

from .context import Ctx, Item, hash8
from .sniff import sha256_file
from .synthetic_detect import dicom_evidence

SEG_SOP = "1.2.840.10008.5.1.4.1.1.66.4"
CBCT_MAKERS = ("planmeca", "carestream", "sirona", "dentsply", "morita", "vatech", "newtom", "kavo",
               "imaging sciences", "gendex", "cefla", "soredex", "villa", "asahi", "owandy", "acteon",
               "genoray", "trophy", "instrumentarium", "dentimax", "ray co", "air techniques")


def read_header(path: Path):
    ds = pydicom.dcmread(str(path), stop_before_pixels=True, force=True)
    if "SOPClassUID" not in ds and "Rows" not in ds:
        raise ValueError("not a DICOM object")
    return ds


def _f(v: Any) -> Optional[float]:
    try:
        return float(v)
    except Exception:
        return None


def _s(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, (list, tuple, pydicom.multival.MultiValue)):
        return [str(x) for x in v]
    return str(v)


def detect_modality(ds) -> tuple[str, str]:
    """Returns (modality, note). CBCT only when clearly indicated."""
    mod = str(getattr(ds, "Modality", "") or "").upper()
    if mod != "CT":
        return mod or "UNKNOWN", ""
    manu = str(getattr(ds, "Manufacturer", "") or "").lower()
    model = str(getattr(ds, "ManufacturerModelName", "") or "").lower()
    itype = " ".join(str(x) for x in (getattr(ds, "ImageType", None) or [])).lower()
    desc = str(getattr(ds, "SeriesDescription", "") or "").lower()
    reasons = []
    if any(m in manu for m in CBCT_MAKERS):
        reasons.append(f"manufacturer '{getattr(ds, 'Manufacturer', '')}'")
    if "cbct" in model or "cone" in model or "cbct" in desc or "cbct" in itype:
        reasons.append("model/description/ImageType mentions CBCT/cone beam")
    if reasons:
        return "CBCT", "Modality=CT in the file; classified as CBCT because of " + "; ".join(reasons)
    return "CT", ("Modality=CT; no clear CBCT indication found (manufacturer/model/ImageType), kept as "
                  "diagnostic CT - HU values assumed calibrated")


def phi_filtered_metadata(ds, n_slices: int) -> dict:
    """Whitelist only; no patient name/ID/birth date/institution/physician. UIDs are hashed."""
    sd = str(getattr(ds, "StudyDate", "") or "")
    meta = {
        "Modality": _s(getattr(ds, "Modality", None)),
        "Manufacturer": _s(getattr(ds, "Manufacturer", None)),
        "ManufacturerModelName": _s(getattr(ds, "ManufacturerModelName", None)),
        "KVP": _f(getattr(ds, "KVP", None)),
        "SliceThickness": _f(getattr(ds, "SliceThickness", None)),
        "PixelSpacing": [float(x) for x in getattr(ds, "PixelSpacing", [])] or None,
        "ConvolutionKernel": _s(getattr(ds, "ConvolutionKernel", None)),
        "StudyYear": sd[:4] if len(sd) >= 4 and sd[:4].isdigit() else None,
        "Rows": int(getattr(ds, "Rows", 0) or 0),
        "Columns": int(getattr(ds, "Columns", 0) or 0),
        "n_slices": n_slices,
        "RescaleSlope": _f(getattr(ds, "RescaleSlope", None)),
        "RescaleIntercept": _f(getattr(ds, "RescaleIntercept", None)),
        "ImageType": _s(getattr(ds, "ImageType", None)),
        "series_uid_hash": hash8(str(getattr(ds, "SeriesInstanceUID", ""))),
        "study_uid_hash": hash8(str(getattr(ds, "StudyInstanceUID", ""))),
        "frame_of_reference_hash": hash8(str(getattr(ds, "FrameOfReferenceUID", ""))),
    }
    return {k: v for k, v in meta.items() if v is not None}


def classify(ctx: Ctx, items_ds: list[tuple[Item, Any]]) -> tuple[list, list, ]:
    images, segs = [], []
    for item, ds in items_ds:
        sop = str(getattr(ds, "SOPClassUID", ""))
        if sop == SEG_SOP:
            segs.append((item, ds))
        elif "Rows" in ds and "ImagePositionPatient" in ds and "ImageOrientationPatient" in ds \
                and int(getattr(ds, "NumberOfFrames", 1) or 1) == 1:
            images.append((item, ds))
        else:
            reason = "multi-frame image" if int(getattr(ds, "NumberOfFrames", 1) or 1) > 1 else "not an image slice with position/orientation"
            ctx.issue("WARNING", "UNSUPPORTED_FORMAT",
                      f"{item.base}: DICOM object (SOPClass {sop or 'unknown'}) skipped: {reason}")
    return images, segs


def ingest_dicom_series_groups(ctx: Ctx, images: list[tuple[Item, Any]]) -> None:
    groups: dict[str, list] = defaultdict(list)
    for item, ds in images:
        groups[str(getattr(ds, "SeriesInstanceUID", "unknown"))].append((item, ds))
    for uid, entries in groups.items():
        try:
            _process_series(ctx, uid, entries)
        except Exception as e:  # never raise out
            ctx.issue("ERROR", "PARSE_ERROR", f"DICOM series {hash8(uid)} could not be read: "
                      f"{type(e).__name__}: {e}"[:500])


def _process_series(ctx: Ctx, uid: str, entries: list) -> None:
    tag = hash8(uid)[:8]
    first_ds = entries[0][1]
    rows, cols = int(first_ds.Rows), int(first_ds.Columns)
    if any(int(ds.Rows) != rows or int(ds.Columns) != cols for _, ds in entries):
        ctx.issue("ERROR", "INCONSISTENT_GEOMETRY", f"DICOM series {tag}: slices have different Rows/Columns; skipped")
        return
    iop0 = np.array([float(x) for x in first_ds.ImageOrientationPatient])
    for _, ds in entries:
        if not np.allclose(np.array([float(x) for x in ds.ImageOrientationPatient]), iop0, atol=1e-3):
            ctx.issue("ERROR", "INCONSISTENT_ORIENTATION",
                      f"DICOM series {tag}: ImageOrientationPatient differs between slices; series skipped")
            return
    r, c = iop0[:3], iop0[3:]
    n = np.cross(r, c)
    recs = []
    for item, ds in entries:
        ipp = np.array([float(x) for x in ds.ImagePositionPatient])
        recs.append((float(ipp @ n), ipp, item, ds))
    recs.sort(key=lambda t: t[0])
    # duplicates
    kept = [recs[0]]
    ndup = 0
    for rec in recs[1:]:
        if abs(rec[0] - kept[-1][0]) < 1e-3:
            ndup += 1
        else:
            kept.append(rec)
    recs = kept
    if ndup:
        ctx.issue("WARNING", "DUPLICATE_SLICES", f"DICOM series {tag}: {ndup} slice(s) at duplicate positions dropped")
    pos = np.array([t[0] for t in recs])
    nsl = len(recs)
    issues_pending: list[tuple[str, str, str]] = []
    zspacing = None
    if nsl > 1:
        diffs = np.diff(pos)
        med = float(np.median(diffs))
        if med <= 1e-6:
            ctx.issue("ERROR", "INCONSISTENT_GEOMETRY", f"DICOM series {tag}: degenerate slice positions")
            return
        ratio = diffs / med
        n_missing = int(sum(int(round(x)) - 1 for x in ratio if x > 1.5))
        if n_missing > 0:
            issues_pending.append(("WARNING", "MISSING_SLICES",
                                   f"about {n_missing} slice(s) missing (gaps in slice positions, median spacing "
                                   f"{med:.3f} mm). The volume is stacked as stored; z spacing is the mean "
                                   f"({(pos[-1]-pos[0])/(nsl-1):.3f} mm) and geometry is approximate across gaps"))
        elif float(np.max(np.abs(diffs - med))) > 0.05 * med:
            issues_pending.append(("WARNING", "NONUNIFORM_SLICE_SPACING",
                                   f"slice spacing varies between {diffs.min():.3f} and {diffs.max():.3f} mm"))
        zspacing = float((pos[-1] - pos[0]) / (nsl - 1))
        # gantry tilt / shear: in-plane offset of IPP must be constant
        off = np.array([t[1] - t[0] * n for t in recs])
        if float(np.max(np.linalg.norm(off - off[0], axis=1))) > 0.1:
            issues_pending.append(("WARNING", "NON_ORTHOGONAL_DIRECTION",
                                   "slice positions are not stacked along the slice normal (gantry tilt/shear); "
                                   "shear is not corrected"))
    else:
        zspacing = float(getattr(first_ds, "SliceThickness", 1.0) or 1.0)
        issues_pending.append(("INFO", "SINGLE_SLICE", "series contains a single slice"))

    files = [str(t[2].path) for t in recs]
    reader = sitk.ImageSeriesReader()
    reader.SetFileNames(files)
    img = reader.Execute()
    if img.GetDimension() != 3:
        raise ValueError("series did not load as 3D")
    sp = list(img.GetSpacing())
    if nsl > 1:
        sp[2] = zspacing
        img.SetSpacing(sp)
    arr = sitk.GetArrayFromImage(img)
    if arr.dtype.kind == "f":
        if np.all(np.isfinite(arr)) and np.all(arr == np.round(arr)) and arr.min() >= -32768 and arr.max() <= 32767:
            arr = arr.astype(np.int16)
        else:
            arr = arr.astype(np.float32)
    modality, note = detect_modality(first_ds)
    synth = dicom_evidence([t[3] for t in recs])  # BEFORE PHI filtering: only the evidence string is kept
    meta = phi_filtered_metadata(first_ds, nsl)
    meta["modality_note"] = note
    meta["slice_positions_range_mm"] = [float(pos[0]), float(pos[-1])]
    hashes = [sha256_file(t[2].path) for t in recs]
    combined = hashlib.sha256("".join(hashes).encode()).hexdigest()
    size = sum(t[2].path.stat().st_size for t in recs)
    sid = ctx.register_volume(
        filename=f"dicom_series_{modality}_{tag}", fmt="DICOM", sha256=combined, size_bytes=size, array=arr,
        spacing=img.GetSpacing(), origin=img.GetOrigin(), direction=img.GetDirection(), is_label=False,
        modality=modality, metadata=meta, member_files=[t[2].display for t in recs],
        warnings=[m for s, _c, m in issues_pending if s == "WARNING"], synthetic_evidence=synth)
    for sev, code, msg in issues_pending:
        ctx.issue(sev, code, f"DICOM series {tag}: {msg}", sid)
    if modality == "CT" and "no clear CBCT" in note:
        ctx.issue("INFO", "CBCT_NOT_DETECTED", f"DICOM series {tag}: {note}", sid)
    if modality == "CBCT":
        ctx.issue("INFO", "CBCT_DETECTED", f"DICOM series {tag}: {note}", sid)
