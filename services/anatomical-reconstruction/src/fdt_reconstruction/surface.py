"""Surface extraction and GLB writing. All meshes returned are in canonical LPS mm with outward winding."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

import numpy as np
import trimesh
from scipy import ndimage as ndi
from skimage import measure

from fdt_schema import GeometryStats


def signed_volume(vertices: np.ndarray, faces: np.ndarray) -> float:
    a, b, c = vertices[faces[:, 0]], vertices[faces[:, 1]], vertices[faces[:, 2]]
    return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0)


def index_to_world_matrix(spacing, origin, direction) -> np.ndarray:
    """4x4 matrix mapping voxel index (i=x, j=y, k=z) to LPS mm."""
    M = np.eye(4)
    M[:3, :3] = np.asarray(direction, float).reshape(3, 3) @ np.diag(np.asarray(spacing, float))
    M[:3, 3] = np.asarray(origin, float)
    return M


def extract_surface(mask: np.ndarray, spacing, origin, direction, smoothing_mm: Optional[float] = None,
                    level: float = 0.5):
    """Marching cubes on a mildly smoothed binary field.

    mask: [z, y, x]; spacing/origin: (x, y, z) mm; direction: ITK 3x3 (columns = axis directions).
    Voxel (i, j, k) has its centre at origin + direction @ (i*sx, j*sy, k*sz). The array is zero-padded by one
    voxel so structures touching the volume border still produce closed surfaces.
    Returns (vertices (N,3) float64 LPS mm, faces (M,3) int64) with outward-facing winding;
    empty arrays when nothing is found."""
    sx, sy, sz = (float(s) for s in spacing)
    mask = np.asarray(mask).astype(np.float32)
    if smoothing_mm is None:
        smoothing_mm = 0.5 * min(sx, sy, sz)
    pad = 2
    field = np.pad(mask, pad, mode="constant")
    if smoothing_mm > 0:
        field = ndi.gaussian_filter(field, sigma=(smoothing_mm / sz, smoothing_mm / sy, smoothing_mm / sx),
                                    mode="constant")
    if field.max() <= level or field.min() >= level:
        return np.zeros((0, 3)), np.zeros((0, 3), dtype=np.int64)
    verts, faces, _n, _v = measure.marching_cubes(field, level=level, spacing=(sz, sy, sx))
    verts = verts - np.array([pad * sz, pad * sy, pad * sx])
    vx = verts[:, ::-1]  # (z, y, x) -> (x, y, z): an odd permutation, reverses winding
    faces = faces[:, ::-1]
    D = np.asarray(direction, float).reshape(3, 3)
    world = np.asarray(origin, float) + vx @ D.T
    if np.linalg.det(D) < 0:
        faces = faces[:, ::-1]
    faces = np.ascontiguousarray(faces, dtype=np.int64)
    # safety net: closed surfaces must have positive signed volume
    if signed_volume(world, faces) < 0:
        faces = np.ascontiguousarray(faces[:, ::-1])
    return world, faces


def tet_boundary(nodes: np.ndarray, tets: np.ndarray):
    """Boundary triangles of a tet mesh, oriented outward. Returns (nodes, faces) compacted to used nodes."""
    combos = ((0, 2, 1, 3), (0, 1, 3, 2), (1, 2, 3, 0), (0, 3, 2, 1))
    tri = np.concatenate([tets[:, list(c[:3])] for c in combos])
    opp = np.concatenate([tets[:, c[3]] for c in combos])
    key = np.sort(tri, axis=1)
    _u, inv, cnt = np.unique(key, axis=0, return_inverse=True, return_counts=True)
    inv = inv.ravel()
    sel = cnt[inv] == 1
    tri, opp = tri[sel], opp[sel]
    a, b, c = nodes[tri[:, 0]], nodes[tri[:, 1]], nodes[tri[:, 2]]
    n = np.cross(b - a, c - a)
    toward_inside = nodes[opp] - (a + b + c) / 3.0
    flip = np.einsum("ij,ij->i", n, toward_inside) > 0
    tri[flip] = tri[flip][:, ::-1]
    used, inv2 = np.unique(tri.ravel(), return_inverse=True)
    return nodes[used], inv2.reshape(-1, 3).astype(np.int64)


def maybe_decimate(vertices, faces, max_faces: int, target: int):
    """Returns (vertices, faces, note|None). Decimates only if faces > max_faces and the optional backend exists."""
    if len(faces) <= max_faces:
        return vertices, faces, None
    try:
        m = trimesh.Trimesh(vertices=vertices, faces=faces, process=False)
        d = m.simplify_quadric_decimation(face_count=target)
        return np.asarray(d.vertices), np.asarray(d.faces, dtype=np.int64), (
            f"decimated with quadric decimation from {len(faces)} to {len(d.faces)} faces (limit {max_faces})")
    except Exception as e:  # missing optional backend or failure
        return vertices, faces, (f"mesh has {len(faces)} faces (> {max_faces}) but decimation was NOT applied: "
                                 f"{type(e).__name__}: {e}")


def write_glb(vertices: np.ndarray, faces: np.ndarray, path: Path, vertex_attributes: Optional[dict] = None,
              normals: Optional[np.ndarray] = None) -> GeometryStats:
    """Write GLB (float32 positions, vertex normals, optional custom per-vertex attributes such as ``_THICKNESS``)
    and return stats computed from exactly what was written. ``normals`` (area-weighted by the caller) override
    trimesh's default vertex normals."""
    v32 = np.asarray(vertices, dtype=np.float32)
    m = trimesh.Trimesh(vertices=v32, faces=np.asarray(faces, dtype=np.int64), process=False)
    if normals is not None:
        m.vertex_normals = np.asarray(normals, dtype=np.float32)
    else:
        _ = m.vertex_normals
    for k, a in (vertex_attributes or {}).items():
        m.vertex_attributes[k] = np.asarray(a, dtype=np.float32)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    m.export(str(path), file_type="glb")
    v = v32.astype(np.float64)
    wt = bool(m.is_watertight)
    return GeometryStats(
        n_vertices=int(len(v)), n_faces=int(len(faces)), bbox_min_mm=v.min(0).tolist(), bbox_max_mm=v.max(0).tolist(),
        surface_area_mm2=float(m.area), volume_mm3=float(signed_volume(v, np.asarray(faces))) if wt else None,
        watertight=wt)
