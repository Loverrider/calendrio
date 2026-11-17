"""Accuracy benchmark utilities against the analytic ground truth of the SYNTHETIC face phantom
(``fdt_ingestion.synthetic_face``). Used by tests and by ``benchmarks/accuracy.py``.

Metrics are surface distances between a reconstructed mesh and the exact zero set of the phantom's implicit function:
  recon -> GT : area-weighted samples of the reconstructed mesh, Newton-projected onto the analytic surface;
  GT -> recon : analytic surface samples (``sample_surface``), exact point-to-triangle distance to the mesh;
  symmetric   : both sets together. Reported mean / RMS / p95 / max in mm and in voxels (geometric-mean spacing),
  plus the signed bias (+ = reconstruction outside the true surface). Only samples inside ``roi`` (a world box
  that must lie inside the field of view, away from the cut planes) are used."""
from __future__ import annotations

import hashlib

import numpy as np
import trimesh

from fdt_ingestion.loaded import IngestionResult, LoadedVolume
from fdt_schema import SourceFormat, SourceKind, SourceRecord


def result_from_array(arr, geometry, modality="CT", is_label=False, label_names=None, label_info=None) -> IngestionResult:
    rec = SourceRecord(filename="phantom.nii.gz", format=SourceFormat.NIFTI,
                       sha256=hashlib.sha256(np.ascontiguousarray(arr).tobytes()[:1 << 20]).hexdigest(),
                       size_bytes=int(arr.nbytes), modality=None if is_label else modality,
                       kind=SourceKind.LABEL_VOLUME if is_label else SourceKind.VOLUME)
    vol = LoadedVolume(array=arr, spacing=tuple(geometry.spacing), origin=tuple(geometry.origin),
                       direction=np.asarray(geometry.direction), is_label=is_label, label_names=label_names,
                       label_info=label_info or {}, modality=None if is_label else modality, source_id=rec.id)
    r = IngestionResult(sources=[rec], volumes={rec.id: vol})
    return r


def result_from_phantom(ph, modality=None) -> IngestionResult:
    return result_from_array(ph.volume, ph.geometry, modality or ("CT" if ph.modality == "CT" else "MR"))


def load_layer_mesh(out_dir, layer, lod: int = 0):
    art = layer.artifact if lod == 0 else layer.artifact.replace(".glb", f".lod{lod}.glb")
    m = trimesh.load(str(out_dir / art), file_type="glb", process=False)
    if isinstance(m, trimesh.Scene):
        m = list(m.geometry.values())[0]
    return np.asarray(m.vertices, float), np.asarray(m.faces, np.int64)


def _stats(d, signed=None, h=1.0):
    d = np.asarray(d)
    out = {"mean_mm": float(d.mean()), "rms_mm": float(np.sqrt((d ** 2).mean())), "p95_mm": float(np.percentile(d, 95)),
           "max_mm": float(d.max()), "n": int(len(d)),
           "mean_vox": float(d.mean() / h), "p95_vox": float(np.percentile(d, 95) / h), "rms_vox": float(np.sqrt((d ** 2).mean()) / h)}
    if signed is not None:
        out["bias_mm"] = float(np.mean(signed))
    return out


def surface_error(ph, structure, verts, faces, roi, spacing, n=40000, seed=0):
    """One-sided and symmetric surface distances (see module docstring)."""
    lo, hi = (np.asarray(x, float) for x in roi)
    h = float(np.prod(spacing) ** (1 / 3))
    rng = np.random.default_rng(seed)
    a, b, c = verts[faces[:, 0]], verts[faces[:, 1]], verts[faces[:, 2]]
    area = 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1)
    pick = rng.choice(len(faces), size=n, p=area / area.sum())
    r1, r2 = rng.random(n), rng.random(n)
    s1 = np.sqrt(r1)
    P = a[pick] * (1 - s1)[:, None] + b[pick] * (s1 * (1 - r2))[:, None] + c[pick] * (s1 * r2)[:, None]
    P = P[np.all((P >= lo) & (P <= hi), axis=1)]
    proj, d_rg = ph.project_to_surface(structure, P)
    ok = d_rg < 3.0  # nearest-surface convergence guard
    sgn = np.sign(ph.field_value(structure, P))[ok] * d_rg[ok]
    G, _ = ph.sample_surface(structure, n, seed=seed + 1, roi=(lo, hi), h=0.5)
    mesh = trimesh.Trimesh(verts, faces, process=False)
    d_gr = np.concatenate([trimesh.proximity.closest_point(mesh, G[s:s + 20000])[1] for s in range(0, len(G), 20000)])
    return {"recon_to_gt": _stats(d_rg[ok], sgn, h), "gt_to_recon": _stats(d_gr, None, h),
            "symmetric": _stats(np.concatenate([d_rg[ok], d_gr]), None, h)}


def volume_error(ph, mesh_volume_mm3, label_names) -> float:
    """Relative volume error of a closed mesh against the sum of the phantom's fractional occupancies."""
    gt = float(sum(ph.occupancy(l).sum() for l in label_names) * np.prod(ph.geometry.spacing))
    return (mesh_volume_mm3 - gt) / gt
