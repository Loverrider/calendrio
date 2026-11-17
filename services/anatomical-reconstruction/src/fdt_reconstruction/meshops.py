"""Mesh hygiene, normals, levels of detail with measured deviation, and soft-tissue thickness maps.

All meshes are (vertices (N, 3) float64 LPS mm, faces (M, 3) int64)."""
from __future__ import annotations

import numpy as np
import trimesh
from scipy import sparse
from scipy.sparse import csgraph
from scipy.spatial import cKDTree


def face_areas(v, f):
    return 0.5 * np.linalg.norm(np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]]), axis=1)


def vertex_normals_area(v, f):
    """Area-weighted smooth vertex normals (sum of un-normalised face normals = 2 x area x unit normal)."""
    fn = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    n = np.zeros_like(v)
    for k in range(3):
        np.add.at(n, f[:, k], fn)
    ln = np.linalg.norm(n, axis=1, keepdims=True)
    return n / np.maximum(ln, 1e-20)


def clean_mesh(v, f, min_area: float = 1e-10):
    """Drop degenerate (repeated index or ~zero area) and duplicate faces, then unreferenced vertices.
    Returns (v, f, stats)."""
    f = np.asarray(f, dtype=np.int64)
    n0 = len(f)
    ok = (f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 0] != f[:, 2])
    f = f[ok]
    f = f[face_areas(v, f) > min_area]
    n_deg = n0 - len(f)
    key = np.sort(f, axis=1)
    _u, first = np.unique(key, axis=0, return_index=True)
    n_dup = len(f) - len(first)
    f = f[np.sort(first)]
    used, inv = np.unique(f.ravel(), return_inverse=True)
    return v[used], inv.reshape(-1, 3).astype(np.int64), {"degenerate_faces_removed": int(n_deg),
                                                         "duplicate_faces_removed": int(n_dup)}


def edge_manifold_stats(f):
    """(closed, manifold): closed = every undirected edge has exactly two faces; manifold = no edge has more."""
    e = np.sort(np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=0)
    _u, cnt = np.unique(e, axis=0, return_counts=True)
    return bool((cnt == 2).all()), bool((cnt <= 2).all())


def face_components(f, n_vertices):
    a = np.concatenate([f[:, 0], f[:, 1]])
    b = np.concatenate([f[:, 1], f[:, 2]])
    g = sparse.coo_matrix((np.ones(len(a)), (a, b)), shape=(n_vertices, n_vertices))
    _n, lab = csgraph.connected_components(g, directed=False)
    return lab[f[:, 0]]


def orient_outward(v, f):
    """Flip every closed component whose signed volume is negative. Returns (faces, n_components_flipped)."""
    comp = face_components(f, len(v))
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    vol = np.einsum("ij,ij->i", a, np.cross(b, c)) / 6.0
    ids, inv = np.unique(comp, return_inverse=True)
    sv = np.bincount(inv, weights=vol)
    flip = sv[inv] < 0
    f = f.copy()
    f[flip] = f[flip][:, ::-1]
    return f, int((sv < 0).sum())


def hygiene(v, f):
    """clean + orient. Returns (v, f, report dict)."""
    v, f, st = clean_mesh(v, f)
    closed, manifold = edge_manifold_stats(f) if len(f) else (False, False)
    f, nflip = orient_outward(v, f) if len(f) else (f, 0)
    st.update({"edge_manifold": manifold, "closed": closed, "components_flipped_outward": nflip,
               "n_components": int(len(np.unique(face_components(f, len(v))))) if len(f) else 0})
    return v, f, st


# ------------------------------------------------------------------------------------------------ LOD
def decimate(v, f, target_faces: int):
    """Quadric decimation (fast_simplification). Returns (v, f) or raises."""
    import fast_simplification as fs
    red = 1.0 - float(target_faces) / float(len(f))
    v2, f2 = fs.simplify(np.asarray(v, np.float32), np.asarray(f, np.int32), target_reduction=float(np.clip(red, 0, 0.999)))
    return np.asarray(v2, np.float64), np.asarray(f2, np.int64)


def _closest_dist(mesh: trimesh.Trimesh, pts, chunk=20000):
    out = np.empty(len(pts))
    for s in range(0, len(pts), chunk):
        _c, d, _t = trimesh.proximity.closest_point(mesh, pts[s:s + chunk])
        out[s:s + chunk] = d
    return out


def surface_deviation(vref, fref, v, f, max_ref_samples: int = 40000, seed: int = 0):
    """Measured deviation between a reference mesh and a simplified one (mm).

    A -> B: all vertices + a subsample of face centroids of the simplified mesh to the reference SURFACE (exact
    point-to-triangle). B -> A: a random subsample (<= max_ref_samples) of reference vertices + centroids to the
    simplified surface. ``hausdorff_mm`` is the max over both directions, i.e. a SAMPLED Hausdorff distance (a lower
    bound of the true one; sampling density is recorded)."""
    rng = np.random.default_rng(seed)
    mref = trimesh.Trimesh(vref, fref, process=False)
    mlod = trimesh.Trimesh(v, f, process=False)
    cen_l = v[f].mean(1)
    pa = np.concatenate([v, cen_l[rng.choice(len(cen_l), size=min(len(cen_l), max_ref_samples), replace=False)]])
    da = _closest_dist(mref, pa)
    pool = np.concatenate([vref, vref[fref].mean(1)])
    pb = pool[rng.choice(len(pool), size=min(len(pool), max_ref_samples), replace=False)]
    db = _closest_dist(mlod, pb)
    both = np.concatenate([da, db])
    return {"hausdorff_mm": float(both.max()), "mean_mm": float(both.mean()), "p95_mm": float(np.percentile(both, 95)),
            "rms_mm": float(np.sqrt((both ** 2).mean())), "n_samples_lod_to_ref": int(len(pa)),
            "n_samples_ref_to_lod": int(len(pb)), "hausdorff_lod_to_ref_mm": float(da.max()),
            "hausdorff_ref_to_lod_mm": float(db.max())}


# ------------------------------------------------------------------------------------------------ thickness
def soft_tissue_thickness(skin_v, skin_f, bone_v, bone_f, max_mm: float = 60.0, sentinel: float = -1.0,
                          chunk: int = 20000):
    """Per skin-vertex distance to the bone surface.

    Returns dict: ``normal`` (float32, first hit of the ray from the vertex along the INWARD smooth normal, sentinel
    where no bone is hit within max_mm), ``closest`` (float32, closest-point distance to the bone surface),
    ``n_no_hit`` and ``skin_normals``."""
    nrm = vertex_normals_area(skin_v, skin_f)
    bone = trimesh.Trimesh(bone_v, bone_f, process=False)
    closest = _closest_dist(bone, skin_v, chunk)
    inter = trimesh.ray.ray_triangle.RayMeshIntersector(bone)
    d_n = np.full(len(skin_v), np.nan)
    for s in range(0, len(skin_v), chunk):
        org = skin_v[s:s + chunk] - 1e-3 * nrm[s:s + chunk]
        drn = -nrm[s:s + chunk]
        tri, ray, loc = inter.intersects_id(org, drn, multiple_hits=False, return_locations=True)
        if len(ray):
            d_n[s + ray] = np.linalg.norm(loc - org[ray], axis=1)
    miss = ~np.isfinite(d_n) | (d_n > max_mm)
    out = np.where(miss, sentinel, d_n).astype(np.float32)
    return {"normal": out, "closest": np.where(closest > max_mm, sentinel, closest).astype(np.float32),
            "n_no_hit": int(miss.sum()), "skin_normals": nrm}


def transfer_vertex_attr(v_src, attr, v_dst):
    """Nearest-vertex transfer (used for the LOD meshes)."""
    _d, i = cKDTree(v_src).query(v_dst)
    return attr[i]
