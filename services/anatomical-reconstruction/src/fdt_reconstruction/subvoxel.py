"""Sub-voxel surface extraction: intensity iso-surfaces restricted to a segmentation, constrained multi-label
surfaces, plateau/iso estimation and thin-structure detection.

Why: marching cubes on a BINARY mask places every vertex on a voxel-face midpoint, i.e. the surface is terraced
and its position error is uniform in +-0.5 voxel. The grey values contain the sub-voxel position: at an edge blurred
by the scanner PSF the true boundary is where the intensity equals the half-way value between the two plateaus
(half-maximum), and trilinear interpolation of the grey values locates that crossing between voxel centres."""
from __future__ import annotations

import math
from typing import Optional

import numpy as np
from scipy import ndimage as ndi
from skimage import measure

from . import segmentation as seg


# ------------------------------------------------------------------------------------------------ helpers
def to_world(verts_zyx, faces, spacing_unused, origin, direction):
    """(z, y, x)-mm vertices (relative to voxel 0 centre) -> LPS world, with OUTWARD-facing winding for a field that
    is higher inside (positive signed volume for a solid region, negative for a cavity: skimage's marching cubes
    emits inward-facing faces in its own (z, y, x) frame). The (z, y, x) -> (x, y, z) permutation is a reflection but
    it also flips the sign of the signed volume, which exactly compensates the inward winding, so the faces are kept
    as they are; only a left-handed direction matrix (det < 0, a second reflection) needs the winding reversed.
    Verified for identity, rotated, det < 0 and axis-permuted directions (see tests/test_geometry_fixes.py)."""
    vx = verts_zyx[:, ::-1]
    D = np.asarray(direction, float).reshape(3, 3)
    world = np.asarray(origin, float) + vx @ D.T
    if np.linalg.det(D) < 0:
        faces = faces[:, ::-1]
    return world, np.ascontiguousarray(faces, dtype=np.int64)


def _bbox(mask, margin):
    idx = np.argwhere(mask.any(axis=(1, 2)))
    if idx.size == 0:
        return None
    sl = []
    for ax in range(3):
        other = tuple(a for a in range(3) if a != ax)
        nz = np.flatnonzero(mask.any(axis=other))
        sl.append((max(int(nz[0]) - margin, 0), min(int(nz[-1]) + 1 + margin, mask.shape[ax])))
    return sl


def _pad_field(g, iso, touches):
    """Pad by one voxel. Sides that coincide with the volume border get the antisymmetric reflection about the iso
    value (the surface closes EXACTLY on the image boundary: a flat cap, flagged by the caller); the other sides get
    an outside value."""
    lo = float(min(g.min(), iso)) - 1.0
    gp = np.full(tuple(s + 2 for s in g.shape), lo, dtype=np.float32)
    gp[1:-1, 1:-1, 1:-1] = g
    for ax in range(3):
        for side in (0, 1):
            if not touches[ax][side]:
                continue
            idx_edge = [slice(1, -1)] * 3
            idx_pad = [slice(1, -1)] * 3
            idx_edge[ax] = slice(1, 2) if side == 0 else slice(-2, -1)
            idx_pad[ax] = slice(0, 1) if side == 0 else slice(-1, None)
            e = gp[tuple(idx_edge)]
            gp[tuple(idx_pad)] = np.where(e > iso, 2 * iso - e, lo)
    return gp


def iso_surface_in_mask(arr, mask, iso, spacing, origin, direction, field: Optional[np.ndarray] = None):
    """Iso-surface of the grey values at ``iso`` (inside = higher) whose TOPOLOGY is that of ``mask``.

    g = where(mask, max(a, iso+eps), min(a, iso-eps)): the mask decides which side of the iso-value a voxel is on
    (interior air cavities of a filled body, unselected components and noise dips cannot create surfaces) and the grey
    values decide where, between voxel centres, the surface crosses (linear interpolation along every grid edge, as in
    marching cubes). ``field`` optionally replaces the raw grey values (e.g. a locally normalised field with iso 0.5).
    Returns (vertices, faces, info). Works on the bounding box of the mask only (memory)."""
    sx, sy, sz = (float(s) for s in spacing)
    bb = _bbox(mask, 2)
    if bb is None:
        return np.zeros((0, 3)), np.zeros((0, 3), np.int64), {"truncated": False}
    sl = tuple(slice(a, b) for a, b in bb)
    a = (field[sl] if field is not None else arr[sl]).astype(np.float32)
    m = mask[sl]
    eps = np.float32(1e-3 * max(1.0, abs(iso)))
    g = np.where(m, np.maximum(a, np.float32(iso) + eps), np.minimum(a, np.float32(iso) - eps))
    touches = [(bb[ax][0] == 0, bb[ax][1] == mask.shape[ax]) for ax in range(3)]
    truncated = bool(any(
        (touches[ax][0] and np.take(m, 0, axis=ax).any()) or (touches[ax][1] and np.take(m, -1, axis=ax).any())
        for ax in range(3)))
    gp = _pad_field(g, float(iso), touches)
    if gp.max() <= iso or gp.min() >= iso:
        return np.zeros((0, 3)), np.zeros((0, 3), np.int64), {"truncated": truncated}
    v, f, _n, _val = measure.marching_cubes(gp, level=float(iso), spacing=(sz, sy, sx))
    v = v + np.array([(bb[0][0] - 1) * sz, (bb[1][0] - 1) * sy, (bb[2][0] - 1) * sx])
    w, f = to_world(v, f, None, origin, direction)
    return w, f, {"truncated": truncated, "crop_voxels": [int(b - a_) for a_, b in bb]}


# ------------------------------------------------------------------------------------------------ plateau estimation
def estimate_skin_iso(arr, spacing, t_fixed: float, t_bone: float = 300.0, target_mm: float = 1.5):
    """Half-maximum iso-value for the air/skin boundary from the data.

    air plateau A = median grey value of the voxels 2-6 mm OUTSIDE the body (restricted to < -500 HU, so a headrest
    or table is not mistaken for air); tissue plateau T = median of the voxels 2-6 mm INSIDE the body and >= 3 mm
    away from bone (the tissue that actually forms the edge: skin/fat). iso = (A + T) / 2. Estimated on a strided
    sub-grid (~1.5 mm) with Euclidean distance transforms. Falls back to ``t_fixed`` (info['fallback'] says why)
    when the data do not allow it (uncalibrated intensities, too few voxels, plateaus not separated)."""
    sp = np.asarray(spacing, float)  # x, y, z
    st = [max(1, int(round(target_mm / s))) for s in sp]  # strides x, y, z
    sub = np.asarray(arr[::st[2], ::st[1], ::st[0]])
    sps = (sp[2] * st[2], sp[1] * st[1], sp[0] * st[0])  # z, y, x
    info = {"method": "half_maximum_of_local_plateaus", "stride_xyz": st}
    body0 = seg.fill_body(seg.largest_component(sub > t_fixed))
    if not body0.any():
        return float(t_fixed), dict(info, fallback="no body above the fixed threshold")
    d_out = ndi.distance_transform_edt(~body0, sampling=sps)
    d_in = ndi.distance_transform_edt(body0, sampling=sps)
    d_bone = ndi.distance_transform_edt(~(sub >= t_bone), sampling=sps)
    air = (d_out >= 2.0) & (d_out <= 6.0) & (sub < -500)
    tis = (d_in >= 2.0) & (d_in <= 6.0) & (d_bone >= 3.0)
    info.update(n_air=int(air.sum()), n_tissue=int(tis.sum()))
    if air.sum() < 200 or tis.sum() < 200:
        return float(t_fixed), dict(info, fallback="too few plateau voxels")
    A, T = float(np.median(sub[air])), float(np.median(sub[tis]))
    info.update(air_plateau=A, tissue_plateau=T, air_mad=float(np.median(np.abs(sub[air] - A))),
                tissue_mad=float(np.median(np.abs(sub[tis] - T))))
    if not (A < -500 and T > A + 300 and T < t_bone):
        return float(t_fixed), dict(info, fallback="plateaus not separated / not calibrated HU")
    iso = 0.5 * (A + T)
    return float(iso), info


def bone_normalised_field(arr, bone_mask, soft_level, t_bone, spacing, peak_radius_mm: float = 2.0):
    """h = (a - soft) / (local_peak - soft) on the bounding box of the bone mask; the local half-maximum is h = 0.5.
    local_peak = max-filter (radius ~2 mm) of the lightly smoothed intensity, clipped to [t_bone + 50, p98 of the bone
    voxels] so that noise cannot inflate it and thin plates (peak below the cortical plateau) get their own, lower,
    half-maximum. Returns (h float32 full-size on the crop, slices, plateau)."""
    bb = _bbox(bone_mask, 3)
    sl = tuple(slice(a, b) for a, b in bb)
    a = arr[sl].astype(np.float32)
    plateau = float(np.percentile(a[bone_mask[sl]], 98))
    sp = np.asarray(spacing, float)
    sm = ndi.gaussian_filter(a, (0.5 / sp[2], 0.5 / sp[1], 0.5 / sp[0]))
    size = tuple(int(2 * math.ceil(peak_radius_mm / s) + 1) for s in (sp[2], sp[1], sp[0]))
    peak = ndi.maximum_filter(sm, size=size)
    peak = np.clip(peak, t_bone + 50.0, max(plateau, t_bone + 60.0))
    h = (a - soft_level) / (peak - soft_level)
    return h.astype(np.float32), sl, plateau


def iso_surface_bone_local_half_max(arr, bone_mask, soft_level, t_bone, spacing, origin, direction):
    h, sl, plateau = bone_normalised_field(arr, bone_mask, soft_level, t_bone, spacing)
    m = bone_mask[sl]
    interior = ndi.binary_erosion(m, structure=np.ones((3, 3, 3)), iterations=2)
    m2 = interior | (m & (h >= 0.5))
    mask_full = np.zeros(arr.shape, bool)
    mask_full[sl] = m2
    # embed h into a full-size view lazily: iso_surface_in_mask only reads inside the mask bbox (+2), which lies in sl
    hf = _EmbeddedField(arr.shape, sl, h)
    v, f, info = iso_surface_in_mask(arr, mask_full, 0.5, spacing, origin, direction, field=hf)
    info.update(bone_plateau_p98=plateau)
    return v, f, info


class _EmbeddedField:
    """Array-like exposing a crop ``h`` (located at ``sl``) as a full-size array for slicing; outside = -1."""

    def __init__(self, shape, sl, h):
        self.shape, self.sl, self.h = shape, sl, h

    def __getitem__(self, s):
        out = np.full(tuple(x.stop - x.start for x in s), -1.0, np.float32)
        lo = [max(a.start, b.start) for a, b in zip(s, self.sl)]
        hi = [min(a.stop, b.stop) for a, b in zip(s, self.sl)]
        if all(l < h_ for l, h_ in zip(lo, hi)):
            dst = tuple(slice(l - a.start, h_ - a.start) for l, h_, a in zip(lo, hi, s))
            src = tuple(slice(l - b.start, h_ - b.start) for l, h_, b in zip(lo, hi, self.sl))
            out[dst] = self.h[src]
        return out


# ------------------------------------------------------------------------------------------------ labels
def _shift_eq(L, ax, k):
    """bool array: L[i] == L[i + k] along ``ax``; positions whose neighbour lies outside the array count as equal
    (a run cut by the array border is treated as long, i.e. never as thin)."""
    out = np.ones(L.shape, bool)
    n = L.shape[ax]
    if abs(k) >= n:
        return out
    a = [slice(None)] * 3
    b = [slice(None)] * 3
    if k > 0:
        a[ax], b[ax] = slice(0, n - k), slice(k, n)
    else:
        a[ax], b[ax] = slice(-k, n), slice(0, n + k)
    out[tuple(a)] = L[tuple(a)] == L[tuple(b)]
    return out


def _thin_run_mask(L, ax, max_run):
    """True where the maximal run of equal labels along ``ax`` containing the voxel has length <= max_run."""
    back = [np.ones(L.shape, bool)]
    fwd = [np.ones(L.shape, bool)]
    for j in range(1, max_run + 1):
        back.append(back[-1] & _shift_eq(L, ax, -j))
        fwd.append(fwd[-1] & _shift_eq(L, ax, j))
    longer = np.zeros(L.shape, bool)  # run length >= max_run + 1: a voxel with a + b = max_run equal neighbours
    for a in range(max_run + 1):
        longer |= back[a] & fwd[max_run - a]
    return ~longer


def _thin_run_floor(Lp, own, others, thin_run_vox):
    """Margin floor for thin runs. ``own``/``others`` are the pinned winner value and the best competitor at every
    voxel centre (margin m = own - others). For every voxel p whose run of equal labels along an axis has at most
    ``thin_run_vox`` voxels and every axis neighbour q with another label, own(p) is raised to
    others(p) + m(q), with m(q) the margin BEFORE any modification (the maximum over the qualifying neighbours is
    taken): the margins on the two sides of the interface p|q are then equal and opposite, so the zero crossing lies
    exactly half-way between the voxel centres. Voxels outside thin runs are returned bit-for-bit unchanged. Returns (own_new, thin_any) with thin_any the bool mask of voxels in a thin run along
    any axis."""
    thin_any = np.zeros(Lp.shape, bool)
    if thin_run_vox <= 0:
        return own, thin_any
    m = own - others
    new_own = own.copy()
    for ax in range(3):
        thin = _thin_run_mask(Lp, ax, int(thin_run_vox))
        thin_any |= thin
        n = Lp.shape[ax]
        for s in (1, -1):
            a = [slice(None)] * 3
            b = [slice(None)] * 3
            if s > 0:
                a[ax], b[ax] = slice(0, n - 1), slice(1, n)
            else:
                a[ax], b[ax] = slice(1, n), slice(0, n - 1)
            a, b = tuple(a), tuple(b)
            cond = thin[a] & (Lp[a] != Lp[b])
            if not cond.any():
                continue
            cand = others[a] + m[b]
            new_own[a] = np.where(cond, np.maximum(new_own[a], cand), new_own[a])
    return new_own, thin_any


def _thin_fractions(Lp, thin_any, label_ids, thin_run_vox):
    out = {}
    for l in label_ids:
        l = int(l)
        ml = Lp == l
        n_l = int(ml.sum())
        out[l] = {"thin_voxel_fraction": float((thin_any & ml).sum() / n_l) if n_l else 0.0,
                  "thin_run_vox": int(thin_run_vox)}
    return out


def thin_voxel_fractions(labels, label_ids, thin_run_vox: int = 3):
    """{label_id: {"thin_voxel_fraction", "thin_run_vox"}}: the fraction of each label's voxels that lie in a run of
    at most ``thin_run_vox`` voxels (along some grid axis), i.e. structure dominated by partial volume. Detection only
    (used to flag thin structures on surface-extraction paths that do not protect them)."""
    Lp = np.pad(np.asarray(labels), 1, mode="constant")
    thin_any = np.zeros(Lp.shape, bool)
    for ax in range(3):
        thin_any |= _thin_run_mask(Lp, ax, int(thin_run_vox))
    return _thin_fractions(Lp, thin_any, label_ids, thin_run_vox)


def label_surfaces(labels, label_ids, spacing, origin, direction, sigma_vox: float = 0.8, delta: float = 1e-3,
                   thin_run_vox: int = 3, info_out: Optional[dict] = None):
    """Smooth, terrace-free surfaces of the given labels with a coincident shared interface; thin structures keep
    their binary thickness.

    Method (constrained smoothed-occupancy partition). O_k = Gaussian(1[L == k]) with sigma = sigma_vox x min spacing
    for every label k (background 0 included, volume zero-padded so surfaces close at the volume boundary). The
    partition 'k wins where O_k is largest' is smooth. To keep every surface within +-0.5 voxel of the original
    binary boundary, the winner at every voxel CENTRE is pinned to the original label (O_L(p) <- max(O_L(p),
    max_{k != L(p)} O_k(p) + delta)): the zero crossing along any grid edge then lies between the two voxel centres.
    The mesh of label l is the zero level set of g_l = O'_l - max_{k != l} O'_k. For two labels A, B that touch,
    g_A = -g_B at the voxels on both sides of the interface, so marching cubes puts the vertices of the two meshes on
    the SAME points of every grid edge (coincident to floating-point precision, no gaps or overlaps). At triple
    junctions, where a third label is the competitor at one end of an edge, the two vertices can differ by less than
    one voxel. A Gaussian of an indicator moves a convex surface inward by ~sigma^2/(2R) (R = local radius): 0.006 mm
    for sigma = 0.5 mm and R = 20 mm, i.e. practically no shrinkage.
    Thin structures (margin floor). The pinning only guarantees the SIGN of g at voxel centres. A plate of one or two
    voxels has a smoothed occupancy at its own centre that is barely above (or below) the background's, so its pinned
    margin is ~delta while the outside neighbour has a margin of ~0.46: linear interpolation then puts both faces on
    the voxel centre and the plate collapses. Hence, for every voxel p whose run of equal labels along an axis has at
    most ``thin_run_vox`` voxels and every axis neighbour q with another label, the winner value is raised so that
    the margin at p is at least m(q), the pinned margin of the neighbour BEFORE the modification (maximum over the
    qualifying neighbours): the margins on both sides of the interface are then equal and opposite and the face sits
    half-way between the voxel centres, exactly where the binary boundary is. (Capping the floor at the margin of a
    straight thick boundary, erf(0.5 / (sigma sqrt 2)) = 0.468 for sigma = 0.8, leaves a 1-voxel plate 0.926 voxel
    thick, so the cap is not used.) Because the winner value itself is modified, the fields of all labels change consistently and touching labels stay coincident; thin GAPS
    (a background run between two labels) are handled by the same rule. Voxels outside thin runs are unchanged
    (thick structures keep their smoothing); ``thin_run_vox=0`` disables the floor. The faces of a thin plate lie
    half a voxel from the plate's centre line, i.e. the binary thickness is recovered.
    Limitations: a structure thinner than one voxel cannot be resolved (its estimate is the binary thickness, which
    over-estimates it by up to one voxel; the grey values, not the labels, hold that information), and a thin OBLIQUE
    plate is terraced (the rule acts along the grid axes). Run lengths are measured along the three grid axes only.
    ``info_out`` (optional dict) is filled with {label_id: {"thin_voxel_fraction", "thin_run_vox"}} for the requested
    labels: the fraction of the label's voxels that lie in a run of at most ``thin_run_vox`` voxels along some axis
    (partial-volume-dominated structure).
    Returns {label_id: (vertices, faces)}."""
    L = np.asarray(labels)
    sx, sy, sz = (float(s) for s in spacing)
    sig_mm = sigma_vox * min(sx, sy, sz)
    sig = (sig_mm / sz, sig_mm / sy, sig_mm / sx)
    r = int(math.ceil(3 * max(sig))) + 1
    pad = r + 1
    Lp = np.pad(L, pad, mode="constant")
    ids_all = [int(i) for i in np.unique(Lp)]
    max1 = np.zeros(Lp.shape, np.float32)
    max2 = np.zeros(Lp.shape, np.float32)
    arg1 = np.zeros(Lp.shape, np.uint16)
    own = np.zeros(Lp.shape, np.float32)
    crops = {}
    for k in ids_all:
        mk = Lp == k
        bb = _bbox(mk, r)
        sl = tuple(slice(a, b) for a, b in bb)
        crops[k] = sl
        mc = mk[sl]
        Ok = ndi.gaussian_filter(mc.astype(np.float32), sig, mode="constant")
        m1, m2, a1 = max1[sl], max2[sl], arg1[sl]
        gt = Ok > m1
        new2 = np.where(gt, m1, np.maximum(m2, Ok))
        a1[gt] = k
        m1[gt] = Ok[gt]
        m2[...] = new2
        ow = own[sl]
        ow[mc] = Ok[mc]
        del mk
    others = np.where(arg1 == Lp, max2, max1)
    own = np.maximum(own, others + np.float32(delta))  # pinned winner value at every voxel centre
    own, thin_any = _thin_run_floor(Lp, own, others, thin_run_vox)
    if info_out is not None:
        info_out.update(_thin_fractions(Lp, thin_any, label_ids, thin_run_vox))
    out = {}
    for l in label_ids:
        l = int(l)
        if l == 0 or l not in crops:
            continue
        sl = crops[l]
        Ll = Lp[sl]
        ml = Ll == l
        Ol = ndi.gaussian_filter(ml.astype(np.float32), sig, mode="constant")
        oth_l = others[sl]
        g = np.where(ml, own[sl] - oth_l, Ol - own[sl]).astype(np.float32)
        if g.max() <= 0 or g.min() >= 0:
            continue
        v, f, _n, _val = measure.marching_cubes(g, level=0.0, spacing=(sz, sy, sx))
        off = np.array([(sl[0].start - pad) * sz, (sl[1].start - pad) * sy, (sl[2].start - pad) * sx])
        w, f = to_world(v + off, f, None, origin, direction)
        out[l] = (w, f)
    return out


# ------------------------------------------------------------------------------------------------ thin structures
def thin_bone_report(arr, bone_mask, body_mask, t_bone: float, soft_level: float, spacing,
                     noise_sigma: Optional[float] = None):
    """Detect (never repair) bone that a global threshold cannot capture faithfully.

    (a) partial-volume-limited bone: bone voxels whose local intensity maximum (3-voxel max-filter) stays below
        60 % of the bone plateau (p90 of the bone voxels): plates thinner than ~the PSF, whose thickness/position the
        threshold over- or mis-estimates;
    (b) missed bone: voxels NOT in the bone mask, inside the body, whose intensity lies between
        soft + 0.35 (t_bone - soft) and t_bone, is a strict ridge maximum along some axis (exceeds both neighbours by
        > 4 sigma of the noise) - sheet-like bone thinner than the PSF that never reaches the threshold.
    Affected areas are estimated as voxel count x (voxel volume)^(2/3). Returns dict."""
    sp = np.asarray(spacing, float)
    vox_area = float(np.prod(sp) ** (2.0 / 3.0))
    if not bone_mask.any():
        return {"pv_limited_area_mm2": 0.0, "missed_area_mm2": 0.0, "n_pv": 0, "n_missed": 0, "plateau": None}
    bb = _bbox(body_mask, 1)
    sl = tuple(slice(a, b) for a, b in bb)
    a = arr[sl].astype(np.float32)
    m = bone_mask[sl]
    body = body_mask[sl]
    plateau = float(np.percentile(a[m], 90))
    if noise_sigma is None:
        # robust noise estimate: MAD of the second difference of the grey values in the body (excludes edges well)
        d2 = (a[2:, 1:-1, 1:-1] + a[:-2, 1:-1, 1:-1] - 2 * a[1:-1, 1:-1, 1:-1])[::2, ::2, ::2]
        mk = body[1:-1, 1:-1, 1:-1][::2, ::2, ::2] & ~m[1:-1, 1:-1, 1:-1][::2, ::2, ::2]
        noise_sigma = float(1.4826 * np.median(np.abs(d2[mk])) / math.sqrt(6.0)) if mk.any() else 20.0
    mx = ndi.maximum_filter(a, size=3)
    pv = m & (mx < 0.6 * plateau)
    lo = soft_level + 0.35 * (t_bone - soft_level)
    cand = body & ~m & (a > lo) & (a < t_bone)
    ridge = np.zeros_like(cand)
    margin = 4.0 * noise_sigma
    for ax in range(3):
        up = np.roll(a, 1, axis=ax)
        dn = np.roll(a, -1, axis=ax)
        ridge |= (a - up > margin) & (a - dn > margin)
    missed = cand & ridge
    return {"pv_limited_area_mm2": float(pv.sum() * vox_area), "missed_area_mm2": float(missed.sum() * vox_area),
            "n_pv": int(pv.sum()), "n_missed": int(missed.sum()), "plateau": plateau,
            "noise_sigma": float(noise_sigma), "candidate_level": float(lo)}
