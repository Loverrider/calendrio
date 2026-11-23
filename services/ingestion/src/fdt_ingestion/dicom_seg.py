"""DICOM Segmentation (SOPClassUID 1.2.840.10008.5.1.4.1.1.66.4) -> label volume.

Geometry is rebuilt only from the per-frame plane positions/orientation stored in the SEG itself.
If that cannot be done reliably an ERROR issue is emitted (no guessing)."""
from __future__ import annotations

import numpy as np
import pydicom

from .context import Ctx, Item, hash8
from .sniff import sha256_file
from .synthetic_detect import dicom_evidence
from .volumes import _parse_error


class SegGeometryError(Exception):
    pass


def read_seg(path):
    ds = pydicom.dcmread(str(path), force=True)
    nfr = int(getattr(ds, "NumberOfFrames", 1) or 1)
    rows, cols = int(ds.Rows), int(ds.Columns)
    pa = np.asarray(ds.pixel_array)
    pa = pa.reshape(nfr, rows, cols)
    if str(getattr(ds, "SegmentationType", "BINARY")).upper() == "FRACTIONAL":
        mx = float(getattr(ds, "MaximumFractionalValue", 255) or 255)
        masks = pa.astype(float) >= 0.5 * mx
    else:
        masks = pa != 0
    shared = getattr(ds, "SharedFunctionalGroupsSequence", None)
    shared = shared[0] if shared else None
    per = getattr(ds, "PerFrameFunctionalGroupsSequence", None)
    if per is None or len(per) != nfr:
        raise SegGeometryError("per-frame functional groups missing; cannot reconstruct geometry")

    def fg(frame, seq):
        for src in (per[frame], shared):
            if src is not None:
                v = getattr(src, seq, None)
                if v is not None and len(v):
                    return v[0]
        return None

    ipps, segs, iops = [], [], []
    for i in range(nfr):
        pp = fg(i, "PlanePositionSequence")
        po = fg(i, "PlaneOrientationSequence")
        si = fg(i, "SegmentIdentificationSequence")
        if pp is None or po is None or si is None:
            raise SegGeometryError("frame lacks PlanePosition/PlaneOrientation/SegmentIdentification")
        ipps.append([float(x) for x in pp.ImagePositionPatient])
        iops.append([float(x) for x in po.ImageOrientationPatient])
        segs.append(int(si.ReferencedSegmentNumber))
    ipps, iops = np.array(ipps), np.array(iops)
    if not np.allclose(iops, iops[0], atol=1e-3):
        raise SegGeometryError("frames have inconsistent orientation")
    rvec, cvec = iops[0][:3], iops[0][3:]
    nrm = np.cross(rvec, cvec)
    pm = fg(0, "PixelMeasuresSequence")
    if pm is None or "PixelSpacing" not in pm:
        raise SegGeometryError("PixelSpacing missing")
    ps = [float(x) for x in pm.PixelSpacing]  # [row spacing (y), column spacing (x)]
    sx, sy = ps[1], ps[0]
    z = ipps @ nrm
    inplane = ipps - np.outer(z, nrm)
    if np.max(np.linalg.norm(inplane - inplane[0], axis=1)) > 0.05:
        raise SegGeometryError("frame positions are not stacked along the slice normal")
    uz = np.unique(np.round(z, 4))
    if uz.size > 1:
        diffs = np.diff(uz)
        hints = [float(getattr(pm, "SpacingBetweenSlices", 0) or 0), float(getattr(pm, "SliceThickness", 0) or 0)]
        dz = None
        for h in hints:
            if h > 0 and np.all(np.abs(diffs / h - np.round(diffs / h)) < 0.05) and np.all(np.round(diffs / h) >= 1):
                dz = h
                break
        if dz is None:
            dmin = float(diffs.min())
            if np.all(np.abs(diffs / dmin - np.round(diffs / dmin)) < 0.05):
                dz = dmin
            else:
                raise SegGeometryError("slice positions are not on a regular grid")
        zmin = float(uz[0])
        nz = int(round((uz[-1] - zmin) / dz)) + 1
    else:
        dz = float(getattr(pm, "SliceThickness", 0) or 0)
        if dz <= 0:
            raise SegGeometryError("single plane and no SliceThickness: z spacing unknown")
        zmin, nz = float(uz[0]), 1
    maxseg = max(segs)
    lab = np.zeros((nz, rows, cols), dtype=np.uint8 if maxseg < 256 else np.uint16)
    overlap = False
    for i in range(nfr):
        k = int(round((z[i] - zmin) / dz))
        if abs((z[i] - zmin) / dz - k) > 0.05:
            raise SegGeometryError("frame not on regular z grid")
        m = masks[i]
        cur = lab[k]
        if np.any((cur != 0) & (cur != segs[i]) & m):
            overlap = True
        cur[m] = segs[i]
    origin = ipps[int(np.argmin(z))]
    direction = np.stack([rvec, cvec, nrm], axis=1)
    names = {}
    for sd in getattr(ds, "SegmentSequence", []):
        names[int(sd.SegmentNumber)] = str(getattr(sd, "SegmentLabel", f"Segment {int(sd.SegmentNumber)}"))
    info = {}
    for sd in getattr(ds, "SegmentSequence", []):
        e = {"label": str(getattr(sd, "SegmentLabel", ""))}
        pc = getattr(sd, "SegmentedPropertyCategoryCodeSequence", None)
        pt = getattr(sd, "SegmentedPropertyTypeCodeSequence", None)
        if pt:
            e["property_type"] = str(getattr(pt[0], "CodeMeaning", ""))
        if pc:
            e["property_category"] = str(getattr(pc[0], "CodeMeaning", ""))
        info[int(sd.SegmentNumber)] = e
    return ds, lab, (sx, sy, dz), tuple(origin), direction, names, info, overlap


def ingest_dicom_seg(ctx: Ctx, item: Item) -> None:
    sha = sha256_file(item.path)
    size = item.path.stat().st_size
    try:  # evidence is taken from the raw header, before any metadata whitelist and even if the geometry fails
        synth = dicom_evidence([pydicom.dcmread(str(item.path), stop_before_pixels=True, force=True)])
    except Exception:
        synth = []
    try:
        ds, lab, spacing, origin, direction, names, info, overlap = read_seg(item.path)
    except SegGeometryError as e:
        rec = ctx.add_source(filename=item.display, format="DICOM_SEG", sha256=sha, size_bytes=size,
                             kind="METADATA", modality="SEG", warnings=[f"geometry not reconstructed: {e}"],
                             synthetic_evidence=synth)
        ctx.issue("ERROR", "SEG_GEOMETRY_UNRELIABLE",
                  f"{item.base}: DICOM SEG geometry cannot be reliably reconstructed ({e}); not loaded", rec.id)
        return
    except Exception as e:
        _parse_error(ctx, item, "DICOM_SEG", sha, size, e, synth)
        return
    meta = {
        "SOPClassUID": "1.2.840.10008.5.1.4.1.1.66.4",
        "SegmentationType": str(getattr(ds, "SegmentationType", "")),
        "n_segments": len(names),
        "segments": {str(k): v for k, v in info.items()},
        "series_uid_hash": hash8(str(getattr(ds, "SeriesInstanceUID", ""))),
        "frame_of_reference_hash": hash8(str(getattr(ds, "FrameOfReferenceUID", ""))),
        "Manufacturer": str(getattr(ds, "Manufacturer", "")) or None,
        "geometry_basis": "per-frame plane positions in the SEG file; not cross-checked against the referenced image series",
    }
    sid = ctx.register_volume(filename=item.display, fmt="DICOM_SEG", sha256=sha, size_bytes=size, array=lab,
                              spacing=spacing, origin=origin, direction=direction, is_label=True, modality="SEG",
                              metadata=meta, label_names=names or None,
                              label_info={k: {"structure": v.get("label", "")} for k, v in info.items()},
                              synthetic_evidence=synth)
    ctx.issue("INFO", "SEG_GRID_INFERRED", f"{item.base}: label grid reconstructed from SEG per-frame positions", sid)
    if overlap:
        ctx.issue("WARNING", "SEG_OVERLAP", f"{item.base}: overlapping segments; later segments overwrite earlier ones", sid)
