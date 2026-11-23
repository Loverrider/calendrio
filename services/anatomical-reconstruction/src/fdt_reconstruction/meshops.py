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


def _edge_keys(f, n_vertices):
    """Undirected edge key (min * n + max) of the 3 edges of every face, shape (3M,) (faces are interleaved by edge
    slot: [edges of the 0-1 slot for all faces, 1-2 slot, 2-0 slot])."""
    e = np.sort(np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=1)  # sort WITHIN each edge
    return e[:, 0].astype(np.int64) * np.int64(n_vertices) + e[:, 1]


def edge_manifold_stats(f):
    """(closed, manifold): closed = every undirected edge has exactly two faces; manifold = no edge has more."""
    f = np.asarray(f, dtype=np.int64)
    key = _edge_keys(f, int(f.max()) + 1 if len(f) else 1)
    _u, cnt = np.unique(key, return_counts=True)
    return bool((cnt == 2).all()), bool((cnt <= 2).all())


def face_components(f, n_vertices):
    a = np.concatenate([f[:, 0], f[:, 1]])
    b = np.concatenate([f[:, 1], f[:, 2]])
    g = sparse.coo_matrix((np.ones(len(a)), (a, b)), shape=(n_vertices, n_vertices))
    _n, lab = csgraph.connected_components(g, directed=False)
    return lab[f[:, 0]]


def winding_number(points, v, f, chunk: int = 200000):
    """Generalised winding number of closed triangle surface (v, f) at each point (Van Oosterom-Strackee solid angle
    of every triangle, summed, / 4 pi): +-1 inside (sign = orientation), 0 outside. Returns (len(points),)."""
    pts = np.atleast_2d(np.asarray(points, float))
    w = np.zeros(len(pts))
    for s in range(0, len(f), chunk):
        t = f[s:s + chunk]
        a = v[t[:, 0]][None, :, :] - pts[:, None, :]
        b = v[t[:, 1]][None, :, :] - pts[:, None, :]
        c = v[t[:, 2]][None, :, :] - pts[:, None, :]
        la, lb, lc = (np.linalg.norm(x, axis=2) for x in (a, b, c))
        num = np.einsum("pnk,pnk->pn", a, np.cross(b, c))
        den = (la * lb * lc + np.einsum("pnk,pnk->pn", a, b) * lc + np.einsum("pnk,pnk->pn", b, c) * la
               + np.einsum("pnk,pnk->pn", c, a) * lb)
        w += 2.0 * np.arctan2(num, den).sum(axis=1)
    return w / (4.0 * np.pi)


def orient_nested(v, f):
    """Nesting-aware orientation. A closed component (every edge shared by exactly two of its faces) must have a
    POSITIVE signed volume when it is nested inside an even number of other closed components (an outer shell) and a
    NEGATIVE one when the depth is odd (an enclosed cavity: marrow, sinus, mastoid cells, a label wrapped by another
    label), so that the sum of the signed volumes of a mesh is the volume of the material it encloses. Containment of
    a component's vertices in another closed component is decided with the generalised winding number
    (|w| > 0.5, independent of orientation) after an axis-aligned bounding-box prefilter. Components that are not
    closed are left untouched (orientation unknown) and counted.
    Returns (faces, report) with report keys components_flipped_outward, n_cavity_shells, n_open_components."""
    f = np.asarray(f, dtype=np.int64)
    rep = {"components_flipped_outward": 0, "n_cavity_shells": 0, "n_open_components": 0}
    if len(f) == 0:
        return f, rep
    comp = face_components(f, len(v))
    _ids, cid = np.unique(comp, return_inverse=True)
    cid = cid.ravel()
    nc = int(cid.max()) + 1
    # closed components
    key = _edge_keys(f, len(v))
    fidx = np.tile(np.arange(len(f)), 3)
    _u, inv, cnt = np.unique(key, return_inverse=True, return_counts=True)
    bad_face = np.zeros(len(f), bool)
    bad_face[fidx[cnt[inv.ravel()] != 2]] = True
    is_open = np.bincount(cid[bad_face], minlength=nc) > 0
    # signed volume per component
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    sv = np.bincount(cid, weights=np.einsum("ij,ij->i", a, np.cross(b, c)) / 6.0, minlength=nc)
    closed = np.flatnonzero(~is_open)
    order = np.argsort(cid, kind="stable")
    bounds = np.searchsorted(cid[order], np.arange(nc + 1))
    cfaces = {int(k): f[order[bounds[k]:bounds[k + 1]]] for k in closed}
    cverts = {k: np.unique(fk) for k, fk in cfaces.items()}
    lo = {k: v[vk].min(0) for k, vk in cverts.items()}
    hi = {k: v[vk].max(0) for k, vk in cverts.items()}
    depth = {k: 0 for k in cfaces}
    for i, vi in cverts.items():
        sel = vi[np.unique(np.linspace(0, len(vi) - 1, 3).astype(int))]  # up to 3 probe vertices
        for j, fj in cfaces.items():
            if j == i or np.any(lo[i] < lo[j]) or np.any(hi[i] > hi[j]):
                continue  # a component can only be inside j if its bounding box is inside j's
            w0 = abs(winding_number(v[sel[:1]], v, fj)[0])
            if 0.25 < w0 < 0.75 and len(sel) > 1:  # probe on / very near the surface: majority vote of the probes
                inside = int((np.abs(winding_number(v[sel], v, fj)) > 0.5).sum()) * 2 > len(sel)
            else:
                inside = w0 > 0.5
            depth[i] += int(inside)
    flip = np.zeros(nc, bool)
    for k, d in depth.items():
        want_negative = d % 2 == 1
        rep["n_cavity_shells"] += int(want_negative)
        flip[k] = (sv[k] < 0) != want_negative and sv[k] != 0
    rep["n_open_components"] = int(is_open.sum())
    rep["components_flipped_outward"] = int(flip.sum())
    ff = f.copy()
    fm = flip[cid]
    ff[fm] = ff[fm][:, ::-1]
    return ff, rep


def orient_outward(v, f):
    """Backward-compatible wrapper of :func:`orient_nested`. Returns (faces, n_components_flipped)."""
    f2, rep = orient_nested(v, f)
    return f2, rep["components_flipped_outward"]


def hygiene(v, f):
    """clean + nesting-aware orientation. Returns (v, f, report dict)."""
    v, f, st = clean_mesh(v, f)
    closed, manifold = edge_manifold_stats(f) if len(f) else (False, False)
    f, rep = orient_nested(v, f) if len(f) else (f, {"components_flipped_outward": 0, "n_cavity_shells": 0,
                                                     "n_open_components": 0})
    st.update({"edge_manifold": manifold, "closed": closed, **rep,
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
