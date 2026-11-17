"""Boundary-conforming multi-material tetrahedral meshes from label volumes (smooth, not staircase).

Route (and why)
---------------
External meshers were evaluated first (see ``docs/modules/biomechanics.md``): gmsh 4.15.2 cannot be loaded here
(system library libGLU.so.1 missing, no root/apt use on the shared machine) and pytetwild 0.4.2 needs pyvista/vtk,
is envelope-based (no exact multi-material interfaces).  The mesher below is therefore a self-contained,
deterministic implementation of the DistMesh idea (Persson & Strang, SIAM Review 2004) extended to several
materials with guarded post-optimisation:

1. smooth signed-distance fields from the labels (EDT of the label masks, Gaussian-smoothed, trilinear
   interpolation): ``phi_D`` (union of ``label_ids``), ``phi_l`` per label, material = argmax phi_l, interface
   function ``psi_ab = phi_a - phi_b``; the array box is a CSG intersection so cropped volumes keep flat cut faces;
2. points: Poisson-thinned marching-cubes vertices on the outer surface and on every material interface
   (constrained to these surfaces), box-face/edge seeds, and a (graded) BCC lattice for the interior;
3. force-based equilibration with Delaunay re-triangulation, constrained nodes slide on their surfaces
   (Newton projection onto ``phi = 0``), size field ``h(x)`` from ``target_edge_mm`` and an optional
   spherical refinement zone with linear grading;
4. tets whose centroid is outside the domain are removed, materials are assigned by centroid, boundary slivers are
   trimmed, boundary/interface nodes are snapped onto the isosurfaces and all nodes are smoothed with a
   *quality guard* (a move is accepted only if the worst scaled Jacobian of the incident tets does not drop below
   ``min(old worst, q_good)``), inverted tets are never accepted;
5. the largest face-connected component is kept; the result is checked (no inverted tets, conformity, quality);
   on any failure the staircase mesher is used and an explicit warning is recorded in ``mesh.info['warnings']``.
"""
from __future__ import annotations

import time
import warnings as _warnings
from typing import Optional, Sequence

import numpy as np
from scipy import ndimage
from scipy.spatial import Delaunay, cKDTree

from .mesh import TetMesh, build_tet_mesh_from_labels
from .quality import check_mesh_quality, signed_volumes

_E = np.array([(0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3)])


# --------------------------------------------------------------------------------------------------
# fields
# --------------------------------------------------------------------------------------------------
class _Fields:
    """Smooth signed-distance fields on the label grid (axis-aligned 'grid-mm' frame: p = spacing * index)."""

    def __init__(self, lab, spacing, label_ids, sigma_mm, margin_vox=3):
        self.spacing = np.asarray(spacing, float)  # (x,y,z)
        self.label_ids = list(label_ids)
        nz, ny, nx = lab.shape
        self.shape_zyx = lab.shape
        self.box_lo = -0.5 * self.spacing
        self.box_hi = (np.array([nx, ny, nz]) - 0.5) * self.spacing
        maskD = np.isin(lab, self.label_ids)
        if not maskD.any():
            raise ValueError(f"no voxel has a label in {self.label_ids}")
        zz, yy, xx = np.nonzero(maskD.any(axis=(1, 2))), np.nonzero(maskD.any(axis=(0, 2))), np.nonzero(maskD.any(axis=(0, 1)))
        lo = np.array([xx[0][0], yy[0][0], zz[0][0]]) - margin_vox
        hi = np.array([xx[0][-1], yy[0][-1], zz[0][-1]]) + margin_vox + 1
        lo = np.maximum(lo, 0)
        hi = np.minimum(hi, [nx, ny, nz])
        self.off = lo  # (x,y,z) index of the crop origin
        sl = (slice(lo[2], hi[2]), slice(lo[1], hi[1]), slice(lo[0], hi[0]))
        crop = lab[sl]
        self.crop_shape = crop.shape
        s_zyx = self.spacing[::-1]
        sig = sigma_mm / s_zyx

        def sdf(mask):
            if mask.all():
                return np.full(mask.shape, 1e3 * float(self.spacing.max()), np.float32)
            if not mask.any():
                return np.full(mask.shape, -1e3 * float(self.spacing.max()), np.float32)
            d = ndimage.distance_transform_edt(mask, sampling=s_zyx) - ndimage.distance_transform_edt(~mask, sampling=s_zyx)
            return ndimage.gaussian_filter(d, sig, mode="nearest").astype(np.float32)

        self.phiD = sdf(np.isin(crop, self.label_ids))
        self.phiL = {l: sdf(crop == l) for l in self.label_ids} if len(self.label_ids) > 1 else {}
        self._grad_cache = {}
        self.pairs = []
        if len(self.label_ids) > 1:
            ids = self.label_ids
            sm = float(self.spacing.mean())
            for i in range(len(ids)):
                for j in range(i + 1, len(ids)):
                    a, b = ids[i], ids[j]
                    near = (self.phiL[a] > -0.75 * sm) & (self.phiL[b] > -0.75 * sm)
                    if near.sum() > 8:
                        self.pairs.append((a, b))

    # ---- trilinear evaluation
    def _coords(self, p):
        idx = p / self.spacing - self.off
        return np.stack([idx[:, 2], idx[:, 1], idx[:, 0]])

    def _interp(self, arr, p):
        return ndimage.map_coordinates(arr, self._coords(p), order=1, mode="nearest")

    def _grad_arrays(self, key, arr):
        if key not in self._grad_cache:
            self._grad_cache[key] = np.gradient(arr, *self.spacing[::-1])  # (gz, gy, gx)
        return self._grad_cache[key]

    def val_grad(self, key, arr, p):
        c = self._coords(p)
        v = ndimage.map_coordinates(arr, c, order=1, mode="nearest")
        gz, gy, gx = self._grad_arrays(key, arr)
        g = np.stack([ndimage.map_coordinates(gx, c, order=1, mode="nearest"),
                      ndimage.map_coordinates(gy, c, order=1, mode="nearest"),
                      ndimage.map_coordinates(gz, c, order=1, mode="nearest")], axis=1)
        return v, g

    # ---- derived
    def phi_box(self, p):
        return np.minimum(p - self.box_lo, self.box_hi - p).min(axis=1)

    def inside(self, p):
        """Signed 'depth' of the domain D = {phi_D > 0} intersect box (positive inside)."""
        return np.minimum(self._interp(self.phiD, p), self.phi_box(p))

    def material(self, p):
        if not self.phiL:
            return np.full(len(p), self.label_ids[0], dtype=int)
        vals = np.stack([self._interp(self.phiL[l], p) for l in self.label_ids], axis=1)
        return np.asarray(self.label_ids)[np.argmax(vals, axis=1)]

    def psi(self, pair_index, p, want_grad=True):
        a, b = self.pairs[pair_index]
        va, ga = self.val_grad(("L", a), self.phiL[a], p)
        vb, gb = self.val_grad(("L", b), self.phiL[b], p)
        return va - vb, ga - gb

    def label_volume(self):
        return None


# --------------------------------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------------------------------
def _min_sj(x):
    """Minimum (over the 4 corners) scaled Jacobian of tets x (K,4,3); <=0 for flat/inverted."""
    out = np.full(len(x), np.inf)
    for c in range(4):
        o = [i for i in range(4) if i != c]
        if c % 2:
            o = [o[0], o[2], o[1]]
        e = [x[:, i] - x[:, c] for i in o]
        det = np.einsum("ij,ij->i", e[0], np.cross(e[1], e[2]))
        nrm = np.linalg.norm(e[0], axis=1) * np.linalg.norm(e[1], axis=1) * np.linalg.norm(e[2], axis=1)
        with np.errstate(divide="ignore", invalid="ignore"):
            sj = np.where(nrm > 0, np.sqrt(2.0) * det / nrm, 0.0)
        out = np.minimum(out, sj)
    return out


def _orient(p, tets):
    v = signed_volumes(p, tets)
    t = tets.copy()
    neg = v < 0
    t[neg] = t[neg][:, [0, 2, 1, 3]]
    return t, np.abs(v)


def _bcc(lo, hi, a):
    """BCC lattice points of cube side ``a`` inside the box [lo, hi]."""
    g = [np.arange(l - a, h + a, a) for l, h in zip(lo, hi)]
    X, Y, Z = np.meshgrid(*g, indexing="ij")
    P1 = np.stack([X.ravel(), Y.ravel(), Z.ravel()], axis=1)
    P2 = P1 + 0.5 * a
    P = np.concatenate([P1, P2])
    ok = np.all((P >= np.asarray(lo) - 1e-9) & (P <= np.asarray(hi) + 1e-9), axis=1)
    return P[ok]


def _thin(points, radius, order_key=None):
    """Deterministic greedy blue-noise thinning: keep points at pairwise distance >= radius(point)."""
    if len(points) == 0:
        return points
    # cell decimation first (vectorised), then exact greedy filtering with a KD-tree on the survivors
    r = np.asarray(radius, float)
    key = np.lexsort((points[:, 2], points[:, 1], points[:, 0])) if order_key is None else order_key
    pts = points[key]
    rr = r[key]
    keep = np.zeros(len(pts), bool)
    cell = np.floor(pts / (0.6 * rr[:, None])).astype(np.int64)
    _, first = np.unique(cell, axis=0, return_index=True)
    keep[first] = True
    pts, rr = pts[keep], rr[keep]
    tree = cKDTree(pts)
    alive = np.ones(len(pts), bool)
    for i in range(len(pts)):
        if not alive[i]:
            continue
        nb = tree.query_ball_point(pts[i], 0.85 * rr[i])
        for j in nb:
            if j > i:
                alive[j] = False
    return pts[alive]


class _Size:
    def __init__(self, h0, center, radius, h_fine, grading):
        self.h0, self.c, self.R, self.hf, self.gr = h0, center, radius, h_fine, grading

    def __call__(self, p):
        if self.c is None:
            return np.full(len(p), self.h0)
        d = np.linalg.norm(p - self.c, axis=1)
        return np.clip(self.hf + self.gr * np.maximum(d - self.R, 0.0), self.hf, self.h0)

    @property
    def hmin(self):
        return self.h0 if self.c is None else self.hf


# --------------------------------------------------------------------------------------------------
class _Project:
    """Constraint bookkeeping and Newton projection onto the surfaces."""

    def __init__(self, fields: _Fields, n):
        self.f = fields
        self.cD = np.zeros(n, bool)
        self.cI = -np.ones(n, np.int64)  # interface pair index or -1
        self.cB = np.zeros((n, 6), bool)  # box planes: lo x,y,z then hi x,y,z

    def extend(self, n_new):
        self.cD = np.concatenate([self.cD, np.zeros(n_new, bool)])
        self.cI = np.concatenate([self.cI, -np.ones(n_new, np.int64)])
        self.cB = np.concatenate([self.cB, np.zeros((n_new, 6), bool)])

    @property
    def constrained(self):
        return self.cD | (self.cI >= 0) | self.cB.any(axis=1)

    def __call__(self, p, sweeps=4, only=None):
        f = self.f
        idx_all = np.flatnonzero(self.constrained) if only is None else only
        for _ in range(sweeps):
            for ax in range(3):
                m = self.cB[:, ax]
                p[m, ax] = f.box_lo[ax]
                m = self.cB[:, 3 + ax]
                p[m, ax] = f.box_hi[ax]
            sel = idx_all[self.cD[idx_all]]
            if len(sel):
                v, g = f.val_grad("D", f.phiD, p[sel])
                p[sel] -= (v / np.maximum((g * g).sum(1), 1e-12))[:, None] * g
            for k in range(len(f.pairs)):
                sel = idx_all[self.cI[idx_all] == k]
                if len(sel):
                    v, g = f.psi(k, p[sel])
                    p[sel] -= (v / np.maximum((g * g).sum(1), 1e-12))[:, None] * g
        return p


def _bars(tets):
    e = np.sort(tets[:, _E].reshape(-1, 2), axis=1)
    return np.unique(e, axis=0)


def _boundary_faces(tets):
    f = np.concatenate([tets[:, [1, 2, 3]], tets[:, [0, 3, 2]], tets[:, [0, 1, 3]], tets[:, [0, 2, 1]]])
    fs = np.sort(f, axis=1)
    _, inv, cnt = np.unique(fs, axis=0, return_inverse=True, return_counts=True)
    inv = inv.reshape(-1)
    return f[cnt[inv] == 1], np.flatnonzero(cnt[inv] == 1) % len(tets)


def _largest_component(tets):
    """Boolean mask of tets in the largest face-connected component."""
    K = len(tets)
    f = np.concatenate([tets[:, [1, 2, 3]], tets[:, [0, 3, 2]], tets[:, [0, 1, 3]], tets[:, [0, 2, 1]]])
    fs = np.sort(f, axis=1)
    _, inv = np.unique(fs, axis=0, return_inverse=True)
    inv = inv.reshape(-1)
    owner = np.tile(np.arange(K), 4)
    order = np.argsort(inv, kind="stable")
    i2, o2 = inv[order], owner[order]
    same = i2[1:] == i2[:-1]
    a, b = o2[:-1][same], o2[1:][same]
    import scipy.sparse as sp
    from scipy.sparse.csgraph import connected_components
    g = sp.coo_matrix((np.ones(len(a)), (a, b)), shape=(K, K))
    n, lab = connected_components(g, directed=False)
    if n == 1:
        return np.ones(K, bool), 1
    big = np.argmax(np.bincount(lab))
    return lab == big, int(n)


# --------------------------------------------------------------------------------------------------
def _guarded_move(p, tets, inc_ptr, inc_tet, nodes_idx, target, q_good, sj_tet):
    """Try to move ``nodes_idx`` (independent set) to ``target`` (m,3); accept per node if the worst scaled
    Jacobian of the incident tets stays >= min(old worst, q_good) and > 0. Returns accepted mask."""
    m = len(nodes_idx)
    cnt = inc_ptr[nodes_idx + 1] - inc_ptr[nodes_idx]
    start = np.repeat(inc_ptr[nodes_idx], cnt) + (np.arange(cnt.sum()) - np.repeat(np.cumsum(cnt) - cnt, cnt))
    tid = inc_tet[start]
    who = np.repeat(np.arange(m), cnt)
    old_min = np.minimum.reduceat(sj_tet[tid], np.cumsum(cnt) - cnt)
    x = p[tets[tid]].copy()
    slot = tets[tid] == nodes_idx[who][:, None]
    x[slot] = target[who]
    new = _min_sj(x)
    new_min = np.minimum.reduceat(new, np.cumsum(cnt) - cnt)
    ok = (new_min > 1e-3) & (new_min >= np.minimum(old_min, q_good) - 1e-12)
    return ok, new, tid, who


def _incidence(tets, n):
    flat = tets.ravel()
    order = np.argsort(flat, kind="stable")
    inc_tet = (order // 4).astype(np.int64)
    ptr = np.r_[0, np.cumsum(np.bincount(flat, minlength=n))].astype(np.int64)
    return ptr, inc_tet


def _color_nodes(tets, n, candidates):
    """Greedy colouring of ``candidates`` such that no two nodes of one colour share a tet."""
    # conflict graph via tet membership: process by repeated rounds
    color = -np.ones(n, np.int64)
    used = np.zeros((n, 0), bool)
    cand = np.zeros(n, bool)
    cand[candidates] = True
    # simple scheme: colour = (running pass) using an independent-set peel with tet 'taken' flags
    remaining = candidates.copy()
    c = 0
    while len(remaining):
        taken = np.zeros(len(tets), bool)
        chosen = []
        # nodes in index order; vectorised acceptance is not safe, use rounds of random-priority MIS
        ptr, inc = _incidence(tets, n)
        prio = np.random.default_rng(c).permutation(len(remaining))
        order = remaining[np.argsort(prio)]
        rem_mask = np.zeros(n, bool)
        rem_mask[order] = True
        tet_best = np.full(len(tets), np.iinfo(np.int64).max)
        rank = np.empty(n, np.int64)
        rank[order] = np.arange(len(order))
        # a node wins if its rank is the minimum among remaining nodes of all its tets
        t_rank = np.where(rem_mask[tets], rank[tets], np.iinfo(np.int64).max).min(axis=1)
        win = np.all(np.where(rem_mask[tets], rank[tets] == t_rank[:, None], True), axis=1)  # tets where this node...
        # per-node: wins if for every incident tet, t_rank == own rank
        node_ok = rem_mask.copy()
        bad = (rank[tets] != t_rank[:, None]) & rem_mask[tets]
        np.logical_and.at(node_ok, tets[bad], False)
        sel = np.flatnonzero(node_ok)
        color[sel] = c
        remaining = np.setdiff1d(remaining, sel)
        c += 1
        if c > 200:
            color[remaining] = c
            break
    return color


def _optimise(p, tets, proj: _Project, movable, f: _Fields, q_good=0.3, iters=15, free_interior=True):
    """Guarded smoothing/snapping with fixed topology. ``movable``: nodes allowed to move."""
    n = len(p)
    ptr, inc_tet = _incidence(tets, n)
    nbr_a = np.concatenate([tets[:, _E[:, 0]].ravel(), tets[:, _E[:, 1]].ravel()])
    nbr_b = np.concatenate([tets[:, _E[:, 1]].ravel(), tets[:, _E[:, 0]].ravel()])
    cons = proj.constrained
    cand = np.flatnonzero(movable)
    color = _color_nodes(tets, n, cand)
    ncol = color.max() + 1 if len(cand) else 0
    classes = [cand[color[cand] == c] for c in range(ncol)]
    for it in range(iters):
        sj = _min_sj(p[tets])
        nacc = 0
        for cl in classes:
            if len(cl) == 0:
                continue
            # neighbour average (constrained nodes only average over neighbours with a common constraint kind)
            sel = np.isin(nbr_a, cl)
            a, b = nbr_a[sel], nbr_b[sel]
            ok_nb = np.ones(len(a), bool)
            c_a = cons[a]
            if c_a.any():
                same = (proj.cD[a] & proj.cD[b]) | ((proj.cI[a] >= 0) & (proj.cI[a] == proj.cI[b])) | \
                       (proj.cB[a] & proj.cB[b]).any(axis=1)
                ok_nb = np.where(c_a, same, True)
            a, b = a[ok_nb], b[ok_nb]
            s = np.zeros((n, 3))
            cnt = np.zeros(n)
            np.add.at(s, a, p[b])
            np.add.at(cnt, a, 1.0)
            has = cnt[cl] > 0
            cl2 = cl[has]
            if len(cl2) == 0:
                continue
            avg = s[cl2] / cnt[cl2][:, None]
            for omega in (1.0, 0.5):
                tgt = p[cl2] + omega * (avg - p[cl2])
                cm = cons[cl2]
                if cm.any():
                    pp = p.copy()
                    pp[cl2] = tgt
                    pp = proj(pp, sweeps=3, only=cl2[cm])
                    tgt = pp[cl2]
                ok, _, _, _ = _guarded_move(p, tets, ptr, inc_tet, cl2, tgt, q_good, sj)
                p[cl2[ok]] = tgt[ok]
                nacc += int(ok.sum())
                cl2 = cl2[~ok]
                if len(cl2) == 0:
                    break
                avg = avg[~ok]
            sj = _min_sj(p[tets])
        if nacc == 0:
            break
    return p


def _fix_slivers(p, tets, proj, size, thr=0.12, rounds=6, ntrial=14):
    """Guarded random-perturbation repair of low-quality tets: the free nodes of every tet with scaled Jacobian
    below ``thr`` are moved by trial displacements (fixed RNG) and a move is kept only if the worst quality of the
    incident tets does not decrease (``q_good = 1``), constrained nodes are re-projected."""
    n = len(p)
    ptr, inc_tet = _incidence(tets, n)
    rng = np.random.default_rng(12345)
    cons = proj.constrained
    for r in range(rounds):
        sj = _min_sj(p[tets])
        bad = np.flatnonzero(sj < thr)
        if len(bad) == 0:
            break
        cand = np.unique(tets[bad])
        cand = cand[~proj.cB[cand].any(axis=1)]
        color = _color_nodes(tets, n, cand)
        classes = [cand[color[cand] == c] for c in range(color[cand].max() + 1)]
        for t in range(ntrial):
            for cl in classes:
                sj = _min_sj(p[tets])
                # only nodes still touching a bad tet
                cnt = ptr[cl + 1] - ptr[cl]
                if len(cl) == 0:
                    continue
                d = rng.standard_normal((len(cl), 3))
                d /= np.linalg.norm(d, axis=1, keepdims=True)
                tgt = p[cl] + d * (0.3 * size(p[cl]))[:, None] * rng.uniform(0.2, 1.0, (len(cl), 1))
                cm = cons[cl]
                if cm.any():
                    pp = p.copy()
                    pp[cl] = tgt
                    pp = proj(pp, sweeps=3, only=cl[cm])
                    tgt = pp[cl]
                ok, _, _, _ = _guarded_move(p, tets, ptr, inc_tet, cl, tgt, 1.0, sj)
                p[cl[ok]] = tgt[ok]
    return p


# --------------------------------------------------------------------------------------------------
def build_smooth_tet_mesh_from_labels(
    labels_zyx: np.ndarray,
    spacing,
    origin,
    direction,
    label_ids,
    target_edge_mm: float,
    *,
    refine_center=None,
    refine_radius_mm: Optional[float] = None,
    refine_edge_mm: Optional[float] = None,
    grading: float = 0.35,
    smoothing_mm: Optional[float] = None,
    max_iterations: int = 80,
    min_scaled_jacobian: float = 0.03,
    seed: int = 0,
    fallback: bool = True,
    verbose: bool = False,
) -> TetMesh:
    """Boundary-conforming multi-material tetrahedral mesh whose outer surface and material interfaces follow
    the *smooth* isosurfaces of the label field (see module docstring for the algorithm).

    ``labels_zyx`` (nz,ny,nx); ``spacing`` (x,y,z) mm; ``origin`` (x,y,z); ``direction`` 3x3 (same convention as
    ``build_tet_mesh_from_labels``: node = origin + direction @ (spacing * continuous voxel index)).
    ``label_ids``: labels that are meshed (each keeps its own ``cell_label``; nodes on the shared interface are
    shared by both materials). ``refine_center`` (LPS mm), ``refine_radius_mm``, ``refine_edge_mm``: optional
    spherical refinement zone (edge ``refine_edge_mm`` inside the sphere, growing at slope ``grading`` outside).

    Returns a ``TetMesh`` (same type/helpers as the staircase mesher). ``mesh.info`` holds ``mesh_type``, ``quality``
    (min/mean scaled Jacobian, max aspect ratio, n_inverted), ``volume_error_by_label`` and ``warnings``. If the
    smooth mesher fails (exception, inverted/degenerate tets, minimum scaled Jacobian below
    ``min_scaled_jacobian``), and ``fallback`` is True, the staircase mesh is returned with
    ``info['mesh_type']`` saying so and an explicit warning in ``info['warnings']``.
    """
    t_start = time.perf_counter()
    lab = np.asarray(labels_zyx)
    if lab.ndim != 3:
        raise ValueError("labels_zyx must be 3-D")
    label_ids = [int(l) for l in np.atleast_1d(label_ids)]
    if target_edge_mm <= 0:
        raise ValueError("target_edge_mm must be > 0")
    try:
        mesh = _build_smooth(lab, spacing, origin, direction, label_ids, float(target_edge_mm), refine_center,
                             refine_radius_mm, refine_edge_mm, grading, smoothing_mm, max_iterations,
                             min_scaled_jacobian, seed, verbose)
        mesh.info["build_time_s"] = time.perf_counter() - t_start
        return mesh
    except Exception as exc:  # noqa: BLE001
        if not fallback:
            raise
        msg = (f"SMOOTH MESHER FAILED ({type(exc).__name__}: {exc}); fell back to the voxel-conforming "
               "staircase mesh (boundary error up to about half a cell)")
        _warnings.warn(msg)
        stair = build_tet_mesh_from_labels(lab, spacing, origin, direction, label_ids, target_edge_mm)
        stair.info["warnings"] = [msg]
        stair.info["smooth_mesher_failed"] = True
        stair.info["build_time_s"] = time.perf_counter() - t_start
        return stair


def _build_smooth(lab, spacing, origin, direction, label_ids, h0, rc, rr, rh, grading, smoothing_mm, max_iter,
                  min_sj, seed, verbose):
    spacing = np.asarray(spacing, float).reshape(3)
    origin = np.asarray(origin, float).reshape(3)
    direction = np.asarray(direction, float).reshape(3, 3)
    sigma = float(smoothing_mm) if smoothing_mm is not None else 0.7 * float(spacing.mean())
    F = _Fields(lab, spacing, label_ids, sigma)
    # size field (refinement centre given in LPS mm -> grid frame)
    center = None
    if rc is not None:
        if rr is None or rh is None:
            raise ValueError("refine_center needs refine_radius_mm and refine_edge_mm")
        center = np.linalg.solve(direction, np.asarray(rc, float) - origin)  # = spacing * index
    size = _Size(h0, center, float(rr or 0.0), float(rh or h0), grading)
    hmin = size.hmin
    rng = np.random.default_rng(seed)

    # ---- domain bounding box of the field crop (grid frame)
    lo = np.maximum(F.off * spacing - 0.5 * spacing, F.box_lo)
    hi = np.minimum((F.off + np.array(F.crop_shape[::-1])) * spacing - 0.5 * spacing, F.box_hi)

    # ---- surface seeds
    from skimage.measure import marching_cubes

    pts_list, cD_list, cI_list, cB_list = [], [], [], []

    def add(points, cD=False, cI=-1, cB=None):
        n = len(points)
        if n == 0:
            return
        pts_list.append(points)
        cD_list.append(np.full(n, cD))
        cI_list.append(np.full(n, cI, dtype=np.int64))
        cB_list.append(np.zeros((n, 6), bool) if cB is None else np.broadcast_to(cB, (n, 6)).copy())

    def mc_pts(vol, mask=None):
        try:
            v, f, nrm, _ = marching_cubes(vol, 0.0, spacing=tuple(spacing[::-1]), mask=mask)
        except (ValueError, RuntimeError):
            return np.zeros((0, 3))
        return v[:, ::-1] + F.off * spacing  # (z,y,x)->(x,y,z); crop index 0 is voxel (off) centre

    # outer surface
    phiD = F.phiD
    pad = np.pad(phiD, 1, mode="constant", constant_values=-1.0)  # close the surface at the crop border
    vD = marching_cubes_safe(marching_cubes, pad, spacing[::-1])
    vD = vD[:, ::-1] + F.off * spacing - spacing  # undo the 1-voxel pad
    # keep only the part that belongs to the real domain: inside the box (crop touching the array border)
    vD = vD[F.phi_box(vD) > -1e-6]
    rD = size(vD)
    sD = _thin(vD, rD)
    add(sD, cD=True)
    # interfaces
    for k, (a, b) in enumerate(F.pairs):
        psi = F.phiL[a] - F.phiL[b]
        mask = (F.phiL[a] > -0.75 * spacing.mean()) & (F.phiL[b] > -0.75 * spacing.mean())
        v = mc_pts(psi, mask)
        v = v[F.inside(v) > 0.25 * float(size(v).min() if len(v) else 1.0)] if len(v) else v
        if len(v):
            add(_thin(v, size(v)), cI=k)
    # box seeds (flat cut faces): faces, edges, corners of the array box, kept where inside the domain
    box_pts = _box_seeds(F, lo, hi, size)
    for pts, cb in box_pts:
        add(pts, cB=cb)

    P_seed = np.concatenate(pts_list) if pts_list else np.zeros((0, 3))
    n_seed = len(P_seed)

    # ---- interior lattice (graded BCC, piecewise uniform with factor-2 levels)
    levels = 0 if center is None else int(np.ceil(np.log2(max(h0 / hmin, 1.0))))
    inner = []
    a0 = h0 / 0.93
    for lv in range(levels + 1):
        a = a0 / 2**lv
        P = _bcc(lo, hi, a)
        hl = size(P)
        want = np.clip(np.round(np.log2(h0 / hl)), 0, levels).astype(int) == lv
        P = P[want]
        inner.append(P)
    P_in = np.concatenate(inner)
    depth = F.inside(P_in)
    P_in = P_in[depth > 0.6 * size(P_in)]  # keep clear of the surface seeds
    p = np.concatenate([P_seed, P_in])
    # drop near-duplicates
    tree = cKDTree(p)
    pairs = tree.query_pairs(0.35 * hmin, output_type="ndarray")
    drop = np.zeros(len(p), bool)
    if len(pairs):
        # keep the lower index (seeds come first)
        drop[pairs.max(axis=1)] = True
    keep = np.flatnonzero(~drop)
    remap = -np.ones(len(p), np.int64)
    remap[keep] = np.arange(len(keep))
    p = p[keep]
    proj = _Project(F, len(p))
    cD = np.concatenate(cD_list) if cD_list else np.zeros(0, bool)
    cI = np.concatenate(cI_list) if cI_list else np.zeros(0, np.int64)
    cB = np.concatenate(cB_list) if cB_list else np.zeros((0, 6), bool)
    sel = keep[keep < n_seed]
    proj.cD[: len(sel)] = cD[sel]
    proj.cI[: len(sel)] = cI[sel]
    proj.cB[: len(sel)] = cB[sel]
    # snap seeds exactly onto their constraints
    proj(p, sweeps=3)

    # ---- DistMesh iterations
    def triangulate(pts):
        tri = Delaunay(pts).simplices
        c = pts[tri].mean(axis=1)
        tri = tri[F.inside(c) > -1e-9 * hmin]
        tri, vol = _orient(pts, tri)
        tri = tri[vol > 1e-12 * hmin**3]
        return tri

    fscale, dt = 1.1, 0.1
    ttol, dptol = 0.1, 0.004
    p_last = None
    tets = None
    for it in range(max_iter):
        if p_last is None or np.linalg.norm(p - p_last, axis=1).max() > ttol * hmin:
            tets = triangulate(p)
            p_last = p.copy()
            bars = _bars(tets)
        b0, b1 = bars[:, 0], bars[:, 1]
        vec = p[b0] - p[b1]
        L = np.maximum(np.linalg.norm(vec, axis=1), 1e-12)
        hb = size(0.5 * (p[b0] + p[b1]))
        L0 = hb * fscale * (np.sum(L**3) / np.sum(hb**3)) ** (1.0 / 3.0)
        Fm = np.maximum(L0 - L, 0.0)[:, None] * vec / L[:, None]
        Ft = np.zeros_like(p)
        for ax in range(3):
            Ft[:, ax] = np.bincount(b0, weights=Fm[:, ax], minlength=len(p)) - np.bincount(b1, weights=Fm[:, ax], minlength=len(p))
        step = dt * Ft
        p = p + step
        # free nodes that left the domain are captured on the boundary
        free = ~proj.constrained
        out = free & (F.inside(p) < 0)
        if out.any():
            proj.cD[out] = True
        proj(p, sweeps=2)
        mv = np.linalg.norm(step, axis=1).max()
        if verbose:
            print(f"it {it:3d} nodes {len(p)} tets {len(tets)} max step {mv:.4f}")
        if it > 15 and mv < dptol * hmin:
            break
    tets = triangulate(p)

    # ---- clean-up: trim boundary slivers, largest component, drop unused nodes
    sliver_trim = 0.12
    for _ in range(5):
        bf, owner = _boundary_faces(tets)
        sj = _min_sj(p[tets])
        bt = np.zeros(len(tets), bool)
        bt[owner] = True
        bad = bt & (sj < sliver_trim)
        if not bad.any():
            break
        tets = tets[~bad]
    comp, ncomp = _largest_component(tets)
    tets = tets[comp]
    used = np.unique(tets)
    remap = -np.ones(len(p), np.int64)
    remap[used] = np.arange(len(used))
    p = p[used]
    tets = remap[tets]
    proj.cD, proj.cI, proj.cB = proj.cD[used], proj.cI[used], proj.cB[used]

    # ---- labels, then snap boundary / interface nodes and optimise with the quality guard
    mat = F.material(p[tets].mean(axis=1))
    for rounds in range(3):
        bf, _ = _boundary_faces(tets)
        bn = np.unique(bf)
        newD = bn[~proj.cD[bn] & (np.abs(F._interp(F.phiD, p[bn])) < 0.5 * hmin)]
        proj.cD[newD] = True
        # interface nodes: nodes of tets with different materials sharing a face
        if F.pairs:
            f_all = np.concatenate([tets[:, [1, 2, 3]], tets[:, [0, 3, 2]], tets[:, [0, 1, 3]], tets[:, [0, 2, 1]]])
            fs = np.sort(f_all, axis=1)
            _, inv, cnt = np.unique(fs, axis=0, return_inverse=True, return_counts=True)
            inv = inv.reshape(-1)
            owner = np.tile(np.arange(len(tets)), 4)
            order = np.argsort(inv, kind="stable")
            i2, o2 = inv[order], owner[order]
            same = i2[1:] == i2[:-1]
            ta, tb = o2[:-1][same], o2[1:][same]
            diff = mat[ta] != mat[tb]
            fidx = (np.flatnonzero(same)[diff])
            if len(fidx):
                faces_i = f_all[order[fidx]]
                ia = np.unique(faces_i)
                pair_of = {tuple(sorted(pr)): k for k, pr in enumerate(F.pairs)}
                lab_a, lab_b = mat[ta[diff]], mat[tb[diff]]
                kk = np.array([pair_of.get(tuple(sorted((int(x), int(y)))), -1) for x, y in zip(lab_a, lab_b)])
                node_pair = -np.ones(len(p), np.int64)
                for col in range(3):
                    node_pair[faces_i[:, col]] = np.maximum(node_pair[faces_i[:, col]], kk)
                newI = ia[(proj.cI[ia] < 0) & (node_pair[ia] >= 0)]
                proj.cI[newI] = node_pair[newI]
        movable = np.ones(len(p), bool)
        movable &= ~proj.cB.any(axis=1)  # nodes on the array box planes stay (corner/edge nodes keep their seeds)
        p = _optimise(p, tets, proj, movable, F, q_good=0.3, iters=12)
        mat = F.material(p[tets].mean(axis=1))
    # final snap pass of constrained nodes (guarded), sliver repair, smoothing again
    p = _optimise(p, tets, proj, np.ones(len(p), bool) & ~proj.cB.any(axis=1), F, q_good=0.3, iters=6)
    p = _fix_slivers(p, tets, proj, size)
    p = _optimise(p, tets, proj, np.ones(len(p), bool) & ~proj.cB.any(axis=1), F, q_good=0.3, iters=4)

    # ---- validation
    tets, vol = _orient(p, tets)
    q = check_mesh_quality(p, tets)
    if q.n_inverted or q.n_degenerate:
        raise RuntimeError(f"{q.n_inverted} inverted / {q.n_degenerate} degenerate tets")
    if q.min_scaled_jacobian < min_sj:
        raise RuntimeError(f"minimum scaled Jacobian {q.min_scaled_jacobian:.3f} below the threshold {min_sj}")
    mat = F.material(p[tets].mean(axis=1))
    nodes = origin[None, :] + p @ direction.T
    info = {
        "mesh_type": "smooth boundary-conforming (DistMesh-style, guarded smoothing)",
        "target_edge_mm": float(h0),
        "refine": None if center is None else {"center_mm": [float(x) for x in rc], "radius_mm": float(rr),
                                                 "edge_mm": float(rh), "grading": float(grading)},
        "n_components_found": int(ncomp),
        "quality": q.to_dict(),
        "smoothing_mm": sigma,
        "warnings": [],
    }
    mesh = TetMesh(nodes=nodes, tets=tets, cell_label=mat.astype(lab.dtype if lab.dtype.kind in "iu" else np.int64),
                   info=info)
    mesh.info["volume_error_by_label"] = label_volume_errors(mesh, lab, spacing, label_ids)
    return mesh


def marching_cubes_safe(mc, vol, spacing_zyx):
    try:
        v, _, _, _ = mc(vol, 0.0, spacing=tuple(spacing_zyx))
    except (ValueError, RuntimeError):
        return np.zeros((0, 3))
    return v


def _box_seeds(F: _Fields, lo, hi, size):
    """Seed points on the array-box faces/edges/corners that lie inside the domain, with plane flags."""
    out = []
    bl, bh = F.box_lo, F.box_hi
    h = size.h0
    # restrict to the field crop extent
    for ax in range(3):
        for side in (0, 1):
            plane = bl[ax] if side == 0 else bh[ax]
            # only if the crop actually reaches the plane
            if (side == 0 and lo[ax] > plane + 1e-9) or (side == 1 and hi[ax] < plane - 1e-9):
                continue
            other = [a for a in range(3) if a != ax]
            g = [np.arange(lo[o], hi[o] + 1e-9, h * 0.93) for o in other]
            U, W = np.meshgrid(*g, indexing="ij")
            pts = np.zeros((U.size, 3))
            pts[:, ax] = plane
            pts[:, other[0]] = U.ravel()
            pts[:, other[1]] = W.ravel()
            flags = np.zeros(6, bool)
            flags[ax + 3 * side] = True
            m = F._interp(F.phiD, pts) > 0.25 * h
            if m.any():
                out.append((pts[m], flags))
    # nodes where 2+ planes meet are produced by projection of the face seeds; add explicit edge/corner seeds
    for ax in range(3):
        other = [a for a in range(3) if a != ax]
        for s0 in (0, 1):
            for s1 in (0, 1):
                line = np.arange(lo[ax], hi[ax] + 1e-9, h * 0.93)
                pts = np.zeros((len(line), 3))
                pts[:, ax] = line
                pts[:, other[0]] = bl[other[0]] if s0 == 0 else bh[other[0]]
                pts[:, other[1]] = bl[other[1]] if s1 == 0 else bh[other[1]]
                flags = np.zeros(6, bool)
                flags[other[0] + 3 * s0] = True
                flags[other[1] + 3 * s1] = True
                reach = ((s0 == 0 and lo[other[0]] <= bl[other[0]] + 1e-9) or (s0 == 1 and hi[other[0]] >= bh[other[0]] - 1e-9)) and \
                        ((s1 == 0 and lo[other[1]] <= bl[other[1]] + 1e-9) or (s1 == 1 and hi[other[1]] >= bh[other[1]] - 1e-9))
                if not reach:
                    continue
                m = F._interp(F.phiD, pts) > 0.25 * h
                if m.any():
                    out.append((pts[m], flags))
    return out


# --------------------------------------------------------------------------------------------------
# reporting / fidelity
# --------------------------------------------------------------------------------------------------
def label_volume_errors(mesh: TetMesh, labels_zyx, spacing, label_ids) -> dict:
    """Relative volume error per label: (mesh volume - voxel-count volume)/voxel-count volume."""
    vox = float(np.prod(np.asarray(spacing, float)))
    vols = mesh.volume_by_label()
    out = {}
    for l in label_ids:
        ref = float((np.asarray(labels_zyx) == l).sum()) * vox
        v = vols.get(int(l), 0.0)
        out[int(l)] = {"mesh_mm3": v, "label_mm3": ref, "rel_error": (v - ref) / ref if ref > 0 else float("nan")}
    return out


def interior_face_conformity(mesh: TetMesh) -> dict:
    """Every face is shared by one (boundary) or exactly two tets; reports counts of faces shared by >2."""
    _, counts = mesh.face_counts()
    return {"n_faces": int(len(counts)), "n_boundary": int((counts == 1).sum()), "n_interior": int((counts == 2).sum()),
            "n_over_shared": int((counts > 2).sum()), "conforming": bool(np.all(counts <= 2))}


def hausdorff_to_isosurface(mesh: TetMesh, labels_zyx, spacing, origin, direction, label_ids, sigma_mm=None,
                            n_samples: int = 200_000) -> dict:
    """Two-sided Hausdorff-type distance (mm) between the mesh boundary and the smooth isosurface of the label
    field (same smoothing as the mesher): sampled points on mesh boundary triangles -> distance to the isosurface
    (|phi|/|grad phi|), and marching-cubes vertices of the isosurface -> distance to the mesh boundary (KD-tree on
    densely sampled boundary triangles)."""
    from skimage.measure import marching_cubes

    spacing = np.asarray(spacing, float)
    origin = np.asarray(origin, float)
    direction = np.asarray(direction, float)
    sigma = float(sigma_mm) if sigma_mm is not None else 0.7 * float(spacing.mean())
    F = _Fields(np.asarray(labels_zyx), spacing, [int(l) for l in np.atleast_1d(label_ids)], sigma)
    # mesh boundary in grid frame
    bf = mesh.boundary_faces()
    P = np.linalg.solve(direction, (mesh.nodes - origin).T).T
    tri = P[bf]
    rng = np.random.default_rng(0)
    m = min(n_samples, 20 * len(bf))
    ti = rng.integers(0, len(bf), m)
    w = rng.dirichlet(np.ones(3), m)
    pts = np.einsum("ma,mak->mk", w, tri[ti])
    # exclude the flat array-box faces (not part of the smooth isosurface)
    off_box = F.phi_box(pts) > 1e-6 * float(spacing.max())
    v, g = F.val_grad("D", F.phiD, pts)
    d1 = np.abs(v) / np.maximum(np.linalg.norm(g, axis=1), 1e-9)
    d1 = d1[off_box]
    # isosurface -> mesh
    pad = np.pad(F.phiD, 1, mode="constant", constant_values=-1.0)
    verts, _, _, _ = marching_cubes(pad, 0.0, spacing=tuple(spacing[::-1]))
    verts = verts[:, ::-1] + F.off * spacing - spacing
    verts = verts[F.phi_box(verts) > 1e-6 * float(spacing.max())]
    # dense boundary samples
    m2 = min(400_000, 80 * len(bf))
    ti2 = rng.integers(0, len(bf), m2)
    w2 = rng.dirichlet(np.ones(3), m2)
    dense = np.einsum("ma,mak->mk", w2, tri[ti2])
    dist2, _ = cKDTree(dense).query(verts)
    return {
        "mesh_to_surface_max_mm": float(d1.max()) if len(d1) else 0.0,
        "mesh_to_surface_mean_mm": float(d1.mean()) if len(d1) else 0.0,
        "surface_to_mesh_max_mm": float(dist2.max()) if len(dist2) else 0.0,
        "surface_to_mesh_mean_mm": float(dist2.mean()) if len(dist2) else 0.0,
        "hausdorff_mm": float(max(d1.max() if len(d1) else 0.0, dist2.max() if len(dist2) else 0.0)),
    }
