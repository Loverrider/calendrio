"""SYNTHETIC anatomically shaped face phantom with a realistic imaging model and exact ground truth.

EVERYTHING in this module is SYNTHETIC: a parametric adult head (textbook-range dimensions, approximate, NOT a
statistical atlas, NOT patient data) built from smooth implicit functions (see the anatomy section below for the
dimensions and the anthropometric source type). DICOM files written from it carry FAKE PHI on purpose.

Imaging model (``make_face_phantom`` / ``FacePhantom.acquire``):
  1. the implicit anatomy is evaluated on a ``supersample``^3 grid inside every voxel that lies within ~1 voxel of any
     interface (elsewhere the voxel-centre material is exact), giving per-label sub-voxel counts (true partial volume);
  2. material -> intensity table (CT in HU, or MR_T1 arbitrary units), box-averaged to the voxel (partial volume);
  3. a Gaussian point-spread function (FWHM default 1.2 x voxel per axis, configurable) is applied on the voxel grid;
  4. optional mild beam-hardening-like cupping bias, optional metal-streak artefact (CT) / bias field (MR);
  5. additive Gaussian noise (CT, default sigma 20 HU) or Rician noise (MR).
Step order differs from the physical chain only in that the PSF is applied after box integration (both are linear
shift-invariant, so the result is the same up to the discretisation of the Gaussian on the voxel grid).

Conventions: arrays [z, y, x]; geometry LPS mm (+x patient left, +y posterior, +z superior; anterior = -y);
direction = ITK 3x3 (columns = axis directions); voxel (i, j, k) centre = origin + direction @ (i*sx, j*sy, k*sz).

Ground truth returned with every phantom: integer ``labels`` on the output grid (argmax of the sub-voxel counts),
``occupancy(label)`` fractional volumes (sum over labels = 1 in every voxel), the exact implicit functions via
``sample_surface`` (points + normals on the zero set, Newton-projected, residual < 1e-5 mm) and ``landmarks``
(soft- and hard-tissue points derived geometrically from the implicit shapes).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field, fields, replace
from typing import Callable
from pathlib import Path
from typing import Optional

import numpy as np
from scipy import ndimage as ndi

from .synthetic import Geometry, write_dicom_series, write_nifti

# ============================================================================================ ANATOMY
# Implicit-function anatomy of the SYNTHETIC face phantom (geometry only; no imaging model).
#
# EVERYTHING here is SYNTHETIC. The shapes are smooth signed-distance-like blends of ellipsoids, super-ellipsoids and
# swept tubes whose dimensions are textbook-range adult values (approximate, from general head-and-neck anthropometry
# and cephalometry tables for adult Europeans: head length ~190 mm, bizygomatic breadth ~135-140 mm, bigonial ~100-110 mm,
# nasion-subnasale ~50-55 mm, subnasale-menton ~65-70 mm, mandibular body height ~30 mm, vault thickness ~6 mm,
# inter-pupillary distance ~63 mm, globe diameter ~24 mm). They are NOT a statistical atlas and NOT patient data.
#
# Frame: LPS millimetres. +x = patient left, +y = posterior (anterior is -y), +z = superior. The origin is on the
# midsagittal plane at the level of the Frankfurt horizontal plane (porion/orbitale are near z = 0) and roughly at the
# antero-posterior centre of the cranium.
#
# Every function maps world coordinates (x, y, z arrays) to a value that is NEGATIVE inside and POSITIVE outside; it
# is an approximate signed distance in mm near the surface (exact zero set, first-order accurate gradient length),
# which is all that is needed for (a) the exact surface (zero set), (b) thickness-like offsets within ~20 %.


FAR = 60.0  # value returned outside the culling box of a primitive (mm); must exceed every blend radius


# ---------------------------------------------------------------------------------------------- numeric helpers
def sstep(t):
    t = np.clip(t, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def smin(a, b, k):
    if k <= 0:
        return np.minimum(a, b)
    h = np.maximum(k - np.abs(a - b), 0.0) / k
    return np.minimum(a, b) - h * h * k * 0.25


def smax(a, b, k):
    return -smin(-a, -b, k)


def _rotx(deg):
    c, s = np.cos(np.radians(deg)), np.sin(np.radians(deg))
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]], float)


def _rotz(deg):
    c, s = np.cos(np.radians(deg)), np.sin(np.radians(deg))
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]], float)


def ell(c, r, rot=None, box_margin=FAR / 3):
    """Ellipsoid (first-order SDF). ``rot`` is the 3x3 rotation of the ellipsoid frame (columns = its axes)."""
    c = np.asarray(c, float)
    r = np.asarray(r, float)
    R = None if rot is None else np.asarray(rot, float)
    ext = np.abs(R) @ r if R is not None else r
    lo, hi = c - ext - box_margin, c + ext + box_margin

    def f(x, y, z):
        m = (x >= lo[0]) & (x <= hi[0]) & (y >= lo[1]) & (y <= hi[1]) & (z >= lo[2]) & (z <= hi[2])
        out = np.full(x.shape, FAR, dtype=x.dtype)
        idx = np.flatnonzero(m)
        if idx.size == 0:
            return out
        X, Y, Z = x[idx] - c[0], y[idx] - c[1], z[idx] - c[2]
        if R is not None:
            X, Y, Z = (R[0, 0] * X + R[1, 0] * Y + R[2, 0] * Z, R[0, 1] * X + R[1, 1] * Y + R[2, 1] * Z,
                       R[0, 2] * X + R[1, 2] * Y + R[2, 2] * Z)
        a, b, g = X / r[0], Y / r[1], Z / r[2]
        k0 = np.sqrt(a * a + b * b + g * g)
        k1 = np.sqrt((a / r[0]) ** 2 + (b / r[1]) ** 2 + (g / r[2]) ** 2)
        out[idx] = np.minimum(k0 * (k0 - 1.0) / np.maximum(k1, 1e-6), FAR)
        return out
    return f


def sell(c, r, n=3.0, taper: Optional[Callable] = None, box_margin=FAR / 3):
    """Super-ellipsoid (|x/a|^n + |y/b|^n + |z/c|^n)^(1/n) = 1, optional x-taper function taper(z)->factor."""
    c = np.asarray(c, float)
    r = np.asarray(r, float)
    lo, hi = c - r - box_margin, c + r + box_margin

    def f(x, y, z):
        m = (x >= lo[0]) & (x <= hi[0]) & (y >= lo[1]) & (y <= hi[1]) & (z >= lo[2]) & (z <= hi[2])
        out = np.full(x.shape, FAR, dtype=x.dtype)
        idx = np.flatnonzero(m)
        if idx.size == 0:
            return out
        X, Y, Z = x[idx] - c[0], y[idx] - c[1], z[idx] - c[2]
        if taper is not None:
            X = X / taper(z[idx])
        q = (np.abs(X / r[0]) ** n + np.abs(Y / r[1]) ** n + np.abs(Z / r[2]) ** n) ** (1.0 / n)
        out[idx] = np.minimum((q - 1.0) * r.min(), FAR)
        return out
    return f


def tube(pts, radii, sx=1.0, sy=1.0, sz=1.0, box_margin=FAR / 3):
    """Swept tube along a polyline with linearly interpolated radius. Coordinates are scaled by (sx, sy, sz) before
    the distance is taken, so the cross-section becomes an ellipse with half-axes r/s."""
    P = np.asarray(pts, float)
    rad = np.broadcast_to(np.asarray(radii, float), (len(P),)).copy()
    S = np.array([sx, sy, sz], float)
    Ps = P * S
    ext = (rad / S.min()).max()
    lo, hi = P.min(0) - ext - box_margin, P.max(0) + ext + box_margin

    def f(x, y, z):
        m = (x >= lo[0]) & (x <= hi[0]) & (y >= lo[1]) & (y <= hi[1]) & (z >= lo[2]) & (z <= hi[2])
        out = np.full(x.shape, FAR, dtype=x.dtype)
        idx = np.flatnonzero(m)
        if idx.size == 0:
            return out
        dt = x.dtype
        q = np.stack([x[idx] * dt.type(S[0]), y[idx] * dt.type(S[1]), z[idx] * dt.type(S[2])], 1)
        best = np.full(idx.size, 1e9, dtype=dt)
        Psd = Ps.astype(dt)
        for i in range(len(P) - 1):
            a, b = Psd[i], Psd[i + 1]
            ab = b - a
            L2 = float(ab @ ab)
            t = np.clip(((q - a) @ ab) / max(L2, 1e-12), 0.0, 1.0)
            d = np.linalg.norm(q - (a + t[:, None] * ab), axis=1) - (rad[i] + t * (rad[i + 1] - rad[i])).astype(dt)
            best = np.minimum(best, d)
        out[idx] = np.minimum(best, FAR)
        return out
    return f


def ecyl(c, rx, ry, zlo, zhi, k=3.0):
    """Elliptic cylinder along z from zlo to zhi, with rounded-ish ends (smooth max)."""
    c = np.asarray(c, float)

    def f(x, y, z):
        d = (np.sqrt(((x - c[0]) / rx) ** 2 + ((y - c[1]) / ry) ** 2) - 1.0) * min(rx, ry)
        d = smax(d, -zhi + z, k)  # inside when z < zhi
        d = smax(d, zlo - z, k)  # inside when z > zlo
        return np.minimum(d, FAR)
    return f


def arch_points(y_front, curv, x_half, n=13, z=0.0):
    xs = np.linspace(-x_half, x_half, n)
    return np.stack([xs, y_front + curv * xs ** 2, np.full(n, z)], 1)


# ---------------------------------------------------------------------------------------------- parameters
@dataclass
class FaceParams:
    """Parametric adult head. All lengths in mm. Defaults: adult, mouth closed, teeth not in contact."""
    # --- variant knobs ---------------------------------------------------------------------------------
    chin_projection_mm: float = 0.0      # +: chin bone more anterior
    lower_face_height_mm: float = 0.0    # +: ANS-menton longer
    nose_size: float = 1.0               # isotropic scale of the nose about subnasale
    asymmetry: float = 1.0               # multiplier of the default left-right asymmetries below
    pog_soft_tissue_mm: float = 11.0     # soft tissue thickness at pogonion (soft pog' to hard pogonion)
    mouth_open_deg: float = 0.0          # mandibular rotation about the bicondylar axis
    tooth_contact: bool = False          # teeth interpenetrate by 0.5 mm (fused in the ground truth)
    occlusal_gap_mm: float = 1.5         # inter-occlusal gap when not in contact
    headrest: bool = False               # plastic cradle touching the occiput
    metal_streaks: bool = False          # two metal dental restorations + CT streak artefact
    # --- fixed anatomy-related (documented) ------------------------------------------------------------
    chin_deviation_mm: float = 1.5       # x shift of the lower face toward patient left, times ``asymmetry``
    nose_deviation_mm: float = 1.0       # x shift of the nose tip toward patient right, times ``asymmetry``
    left_eye_drop_mm: float = 0.8        # left globe lower than the right, times ``asymmetry``
    left_masseter_extra: float = 0.04    # relative extra radius of the left masseter, times ``asymmetry``
    vault_thickness_mm: float = 6.0
    cortical_mm: float = 1.2             # cortical shell thickness (HU rendering only)
    tmj_gap_mm: float = 3.0              # minimum skull-mandible distance (joint space)
    orbit_floor_mm: float = 1.2          # thin plate between orbit and maxillary sinus
    sinus_wall_mm: float = 1.5
    skin_mm: float = 2.0
    fat_mm: float = 6.0

    def with_variant(self, variant: Optional[dict]) -> "FaceParams":
        if not variant:
            return self
        names = {f.name for f in fields(self)}
        bad = [k for k in variant if k not in names]
        if bad:
            raise KeyError(f"unknown variant keys {bad}; valid: {sorted(names)}")
        return replace(self, **variant)


# ---------------------------------------------------------------------------------------------- the anatomy
class _Ctx:
    """Lazy per-evaluation context: coordinates + memoised solids."""

    def __init__(self, anat: "Anatomy", x, y, z):
        self.anat = anat
        self.wx, self.wy, self.wz = x, y, z
        a = anat.p
        # global warp: lower-face lengthening + chin deviation shear (both smooth in z)
        wl = sstep((-z - 48.0) / 32.0)
        wd = sstep((-z - 48.0) / 40.0)
        self.x = x - anat.chin_dev * wd
        self.y = y
        self.z = z + a.lower_face_height_mm * wl
        # lower group (mandible rotation about the bicondylar axis)
        th = np.radians(a.mouth_open_deg)
        if th == 0.0:
            self.lx, self.ly, self.lz = self.x, self.y, self.z
        else:
            H = anat.hinge
            dy, dz = self.y - H[1], self.z - H[2]
            c, s = np.cos(th), np.sin(th)
            # inverse of the opening rotation: model point that lands at (dy, dz)
            self.lx = self.x
            # opening R(th): dy' = dy c - dz s ; dz' = dz c + dy s  -> model point at (dy, dz) uses R(-th)
            self.ly = H[1] + dy * c + dz * s
            self.lz = H[2] + dz * c - dy * s
        # blended coordinates for soft tissue that follows the jaw progressively
        w = sstep((-self.z - 20.0) / 45.0)
        self.bx = self.x
        self.by = self.y + w * (self.ly - self.y)
        self.bz = self.z + w * (self.lz - self.z)
        self._m = {}

    def __getitem__(self, name):
        v = self._m.get(name)
        if v is not None:
            return v
        if name == "lz":
            return self.lz
        if name[:2] == "p:":  # primitive in model coordinates
            v = self.anat.prim[name[2:]](self.x, self.y, self.z)
        elif name[:3] == "pl:":  # primitive in lower-jaw (rotated) coordinates
            v = self.anat.prim[name[3:]](self.lx, self.ly, self.lz)
        elif name[:3] == "pb:":  # primitive in jaw-blended coordinates (soft tissue following the mandible)
            v = self.anat.prim[name[3:]](self.bx, self.by, self.bz)
        else:
            v = self.anat.defs[name](self)
        self._m[name] = v
        return v


class Anatomy:
    """Implicit solids of the head. ``solid(name, x, y, z)`` evaluates one named solid (negative inside)."""

    def __init__(self, params: Optional[FaceParams] = None):
        self.p = params or FaceParams()
        p = self.p
        a = p.asymmetry
        self.chin_dev = p.chin_deviation_mm * a
        self.hinge = np.array([0.0, -2.0, -20.0])
        self.z_occ = -46.0
        self.defs: dict[str, Callable] = {}
        self.prim: dict[str, Callable] = {}
        self._build()

    # ------------------------------------------------------------------ build
    def _build(self):
        p, P, D = self.p, self.prim, self.defs
        a = p.asymmetry
        sides = (+1, -1)  # +1 = patient left (+x)
        zocc = self.z_occ
        gap = -0.5 if p.tooth_contact else float(p.occlusal_gap_mm)

        # ---------------- skin envelope primitives (model coordinates after the global warp)
        taper = lambda z: 1.0 - 0.18 * sstep((-z - 40.0) / 60.0)
        P["scalp"] = ell((0, 0, 26), (79, 101, 97))
        P["face"] = sell((0, -52, -56), (70, 44, 48), 3.0, taper)
        P["jaw"] = ell((0, 6, -64), (68, 50, 54))
        P["neck"] = ecyl((0, 10), 58, 54, -185.0, -30.0)
        # chin soft tissue thickness: soft pogonion' = hard pogonion - pog_soft_tissue_mm
        self._chin_soft_front = -89.0 - p.chin_projection_mm - p.pog_soft_tissue_mm
        cy = self._chin_soft_front + 13.0
        P["chin_skin"] = ell((0, cy, -92), (18, 13, 15))
        P["lip_up"] = ell((0, -95, -53), (22, 6.0, 6.5))
        P["lip_lo"] = ell((0, -94, -66), (20, 6.0, 6.5))
        P["brow"] = tube([(-42, -90, 29), (-22, -97, 30), (0, -99, 29.5), (22, -97, 30), (42, -90, 29)], 6.5)
        # nose (scaled about subnasale)
        s = p.nose_size
        sn = np.array([0.0, -100.0, -32.0])
        nd = p.nose_deviation_mm * a

        def NS(pt, t):  # scaled + deviated point; t = 0 at root, 1 at tip
            q = sn + s * (np.asarray(pt, float) - sn)
            q[0] -= nd * t
            return q
        root, tip = NS((0, -96, 18), 0.0), NS((0, -109, -24), 1.0)
        P["dorsum"] = tube([root, NS((0, -102, 0), 0.4), tip], [5.5 * s, 6.5 * s, 8 * s])
        P["nose_tip"] = ell(NS((0, -109, -22), 1.0), (9 * s, 8 * s, 8 * s))
        P["columella"] = tube([NS((0, -106, -27), 1.0), NS((0, -101, -33), 0.9)], 4.5 * s)
        for sd in sides:
            P[f"ala_{sd}"] = ell(NS((sd * 14, -103, -29), 0.8), (7 * s, 7.5 * s, 7 * s))
            P[f"nostril_{sd}"] = tube([NS((sd * 7, -103, -38), 0.9), NS((sd * 6.5, -96, -20), 0.7),
                                      NS((sd * 6.5, -91, -12), 0.5)], 3.6 * s)
        P["nasal_root_notch"] = ell((0, -108, 20), (7, 10, 9))
        P["bone_root_notch"] = ell((0, -100.5, 20), (8, 8.5, 9))
        # eye depressions, ears, ear canals
        eye_drop = {+1: p.left_eye_drop_mm * a, -1: 0.0}
        for sd in sides:
            P[f"eye_dep_{sd}"] = ell((sd * 31.5, -106, 16 - eye_drop[sd]), (19, 14, 15))
            P[f"auricle_{sd}"] = ell((sd * 82, 14, 6), (6, 15, 28), rot=_rotx(-12))
            P[f"tragus_{sd}"] = ell((sd * 79.5, -2, -3), (4.5, 5, 6.5))
            P[f"canal_{sd}"] = tube([(sd * 96, 6, -3), (sd * 52, 6, -3)], 3.5)
        # mouth slit
        slit_h = 0.35 + 0.5 * 55.0 * np.sin(np.radians(p.mouth_open_deg)) * 0.5  # half-height grows with opening
        self._slit_z = -60.0
        self._slit_rx = 31.5
        P["slit"] = ell((0, -106, self._slit_z), (self._slit_rx, 16, slit_h))

        def env(c: _Ctx):
            e = smin(c["p:scalp"], c["p:jaw"], 14.0)
            e = smin(e, c["p:face"], 12.0)
            e = smin(e, c["p:neck"], 10.0)
            e = smin(e, c["p:brow"], 5.0)
            low = smin(c["pb:chin_skin"], c["pb:lip_lo"], 4.0)
            e = smin(e, low, 6.0)
            e = smin(e, c["p:lip_up"], 4.0)
            nose = smin(c["p:dorsum"], c["p:nose_tip"], 5.0)
            nose = smin(nose, c["p:columella"], 3.0)
            for sd in sides:
                nose = smin(nose, c[f"p:ala_{sd}"], 3.0)
            e = smin(e, nose, 5.0)
            for sd in sides:
                e = smin(e, c[f"p:auricle_{sd}"], 4.0)
                e = smin(e, c[f"p:tragus_{sd}"], 2.0)
            # smooth carves (resolvable shape features)
            e = smax(e, -c["p:nasal_root_notch"], 5.0)
            for sd in sides:
                e = smax(e, -c[f"p:eye_dep_{sd}"], 6.0)
            return e
        D["env_closed"] = env  # outer envelope WITHOUT slit, ear canals and nostrils (what a CT skin surface can follow)

        def env_nf(c: _Ctx):
            e = c["env_closed"]
            for sd in sides:
                e = smax(e, -c[f"p:canal_{sd}"], 0.5)
            return smax(e, -c["pb:slit"], 0.3)
        D["env_nf"] = env_nf  # envelope without the nostril channels (used to label the nasal airway)

        def env_final(c: _Ctx):
            e = c["env_nf"]
            for sd in sides:
                e = smax(e, -c[f"p:nostril_{sd}"], 0.5)
            return e
        D["env"] = env_final

        # ---------------- bone
        vt = p.vault_thickness_mm
        P["vault_out"] = ell((0, 0, 26), (70, 94, 90))
        P["vault_in"] = ell((0, 0, 26), (70 - vt, 94 - vt, 90 - vt))
        zf = lambda y: -30.0 + 64.0 * sstep((-y - 10.0) / 70.0)
        for sd in sides:
            P[f"orbit_{sd}"] = ell((sd * 33, -74, 16), (20, 26, 18))
        P["nasal_cav"] = tube([(0, -90, -18), (0, -75, -14), (0, -55, -12), (0, -40, -18)], 7.5, sz=0.45)
        # maxillary envelope used for the sinus walls
        P["midface"] = ell((0, -60, -22), (44, 28, 40))
        P["ethmoid"] = ell((0, -75, 8), (14, 16, 22))
        for sd in sides:
            zy_extra = 1.0 if sd == +1 else 0.0
            P[f"zyg_{sd}"] = ell((sd * 52, -68, -12), (14 + zy_extra * a, 11, 11))
            P[f"arch_{sd}"] = tube([(sd * 60, -62, -10), (sd * 68, -35, -8), (sd * 64, -5, -5), (sd * 60, 4, -10)],
                                   [4.5, 4.0, 3.8, 4.0], sz=1.2)
            P[f"latorb_{sd}"] = tube([(sd * 54, -78, 4), (sd * 52, -80, 28)], 5.5)
            P[f"tmass_{sd}"] = ell((sd * 56, 6, -14), (15, 26, 22))
            P[f"sinus_raw_{sd}"] = ell((sd * 29, -66, -16), (15, 21, 15))
            P[f"cond_{sd}"] = ell((sd * 56, -2, -22), (9, 5, 6))
        P["nasal_bone"] = tube([(0, -90, 22), (0, -98, 0)], [5.5, 4.5], sx=1.0)
        P["brow_bone"] = tube([(-44, -84, 28), (-22, -91, 29), (0, -92, 28), (22, -91, 29), (44, -84, 28)], 5.0)
        P["palate"] = ell((0, -58, -31), (26, 27, 4))
        P["labial_concavity_up"] = ell((0, -95.5, -35), (10, 10, 6.5))   # subspinale depression (A-point)
        P["labial_concavity_lo"] = ell((0, -96.0, -74), (12, 10, 6.5))   # supramentale depression (B-point)
        P["oral_cav"] = ell((0, -58, -46), (24, 27, 13))
        up_arch = arch_points(-81.5, 0.0555, 28.0, 15)
        lo_arch = arch_points(-79.0, 0.0555, 28.0, 15)
        r_t = np.linspace(4.5, 5.6, 8)
        r_t = np.concatenate([r_t[::-1], r_t[1:]])
        for nm, arch, zc in (("up", up_arch, -36.0), ("lo", lo_arch, -56.0)):
            q = arch.copy()
            q[:, 2] = zc
            P[f"teeth_{nm}_tube"] = tube(q, r_t, sz=0.5)
        qa = up_arch.copy()
        qa[:, 2] = -26.0
        P["alv_up"] = tube(qa, 7.0, sz=0.5)
        qa = lo_arch.copy()
        qa[:, 2] = -68.0
        P["alv_lo"] = tube(qa, 6.5, sz=0.5)
        # mandible
        xs = np.linspace(-46, 46, 17)
        body = np.stack([xs, -81.0 + 0.0345 * xs ** 2, np.full(17, -83.0)], 1)
        P["mand_body"] = tube(body, 6.0, sz=0.4)
        P["chin_bone"] = ell((0, -79.0 - p.chin_projection_mm, -91), (12, 10, 8))
        for sd in sides:
            P[f"ramus_{sd}"] = tube([(sd * 46, -6, -82), (sd * 51, -5, -58), (sd * 54, -4, -36)],
                                   [14.0, 14.0, 12.0], sx=3.5)
            P[f"neck_cond_{sd}"] = tube([(sd * 54, -4, -36), (sd * 56, -2, -24)], 5.0, sx=1.5)
            P[f"coronoid_{sd}"] = tube([(sd * 52, -16, -50), (sd * 53, -24, -31)], [6.0, 4.0], sx=2.5)

        def mandible_raw(c: _Ctx):
            m = smin(c["pl:mand_body"], c["pl:chin_bone"], 6.0)
            alv = smax(c["pl:alv_lo"], c["lz"] - (-56.0), 0.5)  # keep z < -56
            m = smin(m, alv, 4.0)
            for sd in sides:
                r = smin(c[f"pl:ramus_{sd}"], c[f"pl:neck_cond_{sd}"], 4.0)
                r = smin(r, c[f"pl:cond_{sd}"], 3.0)
                r = smin(r, c[f"pl:coronoid_{sd}"], 4.0)
                m = smin(m, r, 8.0)
            return smax(m, -c["pl:labial_concavity_lo"], 3.0)
        D["mand_raw"] = mandible_raw

        def teeth_up(c: _Ctx):
            t = c["p:teeth_up_tube"]
            return smax(t, (zocc + gap / 2.0) - c.z, 0.2)  # keep z >= zocc + gap/2

        def teeth_lo(c: _Ctx):
            t = c["pl:teeth_lo_tube"]
            return smax(t, c["lz"] - (zocc - gap / 2.0), 0.2)  # keep z <= zocc - gap/2
        D["teeth_u"] = teeth_up
        D["teeth_l"] = teeth_lo

        def sinus(c: _Ctx, sd):
            env_max = smin(c["p:midface"], c[f"p:zyg_{sd}"], 6.0)
            s_ = smax(c[f"p:sinus_raw_{sd}"], env_max + p.sinus_wall_mm, 0.3)
            s_ = smax(s_, p.orbit_floor_mm - c[f"p:orbit_{sd}"], 0.3)  # keep >= orbit_floor from the orbit
            s_ = smax(s_, 1.0 - c["p:nasal_cav"], 0.3)  # keep >= 1 mm from the nasal cavity (medial wall)
            return s_
        D["sinus_l"] = lambda c: sinus(c, +1)
        D["sinus_r"] = lambda c: sinus(c, -1)

        def oral_air(c: _Ctx):
            up = c["p:oral_cav"]
            lo_cav = ell((0, -58, -52), (24, 27, 13))(c.lx, c.ly, c.lz)
            cav = smin(up, lo_cav, 3.0)
            phar = tube([(0, -30, -14), (0, -12, -36), (0, 6, -60), (0, 13, -100), (0, 15, -190)], [7, 8, 8, 8, 8],
                        sx=1.0 / 0.75)(c.x, c.y, c.z)
            return smin(cav, phar, 2.0)
        D["oral_air"] = oral_air

        def nasal_air(c: _Ctx):
            n = c["p:nasal_cav"]
            for sd in sides:
                n = smin(n, c[f"p:nostril_{sd}"], 0.5)
            return n
        D["nasal_air"] = nasal_air

        def cranium_solid(c: _Ctx):
            v = smax(c["p:vault_out"], -38.0 - c.z, 4.0)
            return v

        def brain_cavity(c: _Ctx):
            yv = c.y
            floor = -30.0 + 64.0 * sstep((-yv - 10.0) / 70.0)
            return smax(c["p:vault_in"], floor - c.z, 1.0)

        def cavities_union(c: _Ctx):
            v = np.minimum(c["p:orbit_1"], c["p:orbit_-1"])
            v = np.minimum(v, c["nasal_air"])
            v = np.minimum(v, np.minimum(c["sinus_l"], c["sinus_r"]))
            v = np.minimum(v, c["p:oral_cav"])
            return v

        def brain(c: _Ctx):
            return smax(c["brain_cavity"], 3.0 - c["cavities_union"], 0.3)  # keep >= 3 mm of bone
        D["brain_cavity"] = brain_cavity
        D["cavities_union"] = cavities_union
        D["brain"] = brain

        def under_void(c: _Ctx):
            floor = -30.0 + 64.0 * sstep((-c.y - 10.0) / 70.0)
            return smax(c["p:vault_in"], c.z - (floor - 8.0), 1.0)

        def skull_raw(c: _Ctx):
            sk = smax(cranium_solid(c), -c["brain"], 0.5)
            sk = smax(sk, -under_void(c), 0.5)
            face = smax(c["p:midface"], -40.0 - c.z, 3.0)
            face = smin(face, c["p:ethmoid"], 6.0)
            face = smax(face, -c["p:oral_cav"], 1.0)
            face = smin(face, c["p:palate"], 3.0)
            alv = smax(c["p:alv_up"], (-36.0) - c.z, 0.5)  # keep z > -36
            face = smin(face, alv, 4.0)
            face = smin(face, c["p:nasal_bone"], 3.0)
            face = smin(face, c["p:brow_bone"], 4.0)
            face = smax(face, -c["p:bone_root_notch"], 3.0)
            face = smax(face, -c["p:labial_concavity_up"], 3.0)
            for sd in sides:
                face = smin(face, c[f"p:zyg_{sd}"], 5.0)
                face = smin(face, c[f"p:arch_{sd}"], 4.0)
                face = smin(face, c[f"p:latorb_{sd}"], 4.0)
                face = smin(face, c[f"p:tmass_{sd}"], 5.0)
            sk = smin(sk, face, 4.0)
            sk = smax(sk, -c["p:bone_root_notch"], 2.0)
            for sd in sides:
                sk = smax(sk, -c[f"p:orbit_{sd}"], 0.4)
                sk = smax(sk, -c[f"p:canal_{sd}"], 0.4)
            sk = smax(sk, -c["nasal_air"], 0.4)
            sk = smax(sk, -c["sinus_l"], 0.4)
            sk = smax(sk, -c["sinus_r"], 0.4)
            sk = smax(sk, -c["brain"], 0.4)
            return sk
        D["skull_raw"] = skull_raw

        def skull(c: _Ctx):
            cranial = c["skull_raw"]
            jaw = c["mand_raw"]
            # The scaled ramus and coronoid tubes overstate distance along their narrow axes.
            # Convert the field to first-order world distance near the fossa before carving the gap.
            near = (cranial < 0.3) & (jaw > 0.0) & (jaw < 3.5 * p.tmj_gap_mm + 0.3)
            if near.any():
                x, y, z = c.wx[near], c.wy[near], c.wz[near]
                step = 0.125
                dx = self.ctx(x + step, y, z)["mand_raw"] - self.ctx(x - step, y, z)["mand_raw"]
                dy = self.ctx(x, y + step, z)["mand_raw"] - self.ctx(x, y - step, z)["mand_raw"]
                dz = self.ctx(x, y, z + step)["mand_raw"] - self.ctx(x, y, z - step)["mand_raw"]
                scale = np.sqrt(dx * dx + dy * dy + dz * dz) / (2.0 * step)
                jaw = jaw.copy()
                jaw[near] /= np.maximum(1.0, scale)
            return smax(cranial, p.tmj_gap_mm - jaw, 0.3)
        D["skull"] = skull
        D["mandible"] = lambda c: c["mand_raw"]

        # ---------------- cartilage, muscles, globes, tongue, headrest
        P["septum"] = ell((0, -76, -8), (1.1, 16, 15))
        P["cart_dorsal"] = tube([NS((0, -99, -2), 0.3), NS((0, -108, -21), 1.0)], 3.2 * s, sx=1.0)
        P["cart_tip"] = ell(NS((0, -108.5, -22), 1.0), (5 * s, 4 * s, 5 * s))
        for sd in sides:
            P[f"cart_ala_{sd}"] = ell(NS((sd * 12, -103, -29), 0.8), (5 * s, 5 * s, 3.5 * s))

        def cartilage(c: _Ctx):
            v = smin(c["p:septum"], c["p:cart_dorsal"], 1.0)
            v = smin(v, c["p:cart_tip"], 1.0)
            for sd in sides:
                v = smin(v, c[f"p:cart_ala_{sd}"], 1.0)
            return v
        D["cartilage"] = cartilage

        for sd in sides:
            ex = 1.0 + (p.left_masseter_extra * a if sd == +1 else 0.0)
            P[f"mass_{sd}"] = tube([(sd * 55, -30, -12), (sd * 50, -6, -80)], 8.0 * ex, sx=1.4)
            P[f"temp_reg_{sd}"] = ell((sd * 70, -14, 14), (22, 34, 38))
            P[f"temp_low_{sd}"] = tube([(sd * 62, -14, -6), (sd * 54, -28, -30)], 6.5)
            P[f"globe_{sd}"] = ell((sd * 31.5, -77, 16 - eye_drop[sd]), (12, 12, 12))
        P["vault_exp"] = ell((0, 0, 26), (70 + 6.5, 94 + 6.5, 90 + 6.5))
        P["tongue"] = ell((0, -52, -55), (17, 29, 16))

        for sd in sides:
            D[f"masseter_{'l' if sd == 1 else 'r'}"] = (lambda sd: lambda c: c[f"pb:mass_{sd}"])(sd)

            def temporalis(c: _Ctx, sd=sd):
                shell = smax(c["p:vault_exp"], -c["p:vault_out"], 0.3)
                shell = smax(shell, c[f"p:temp_reg_{sd}"], 0.5)
                return smin(shell, c[f"p:temp_low_{sd}"], 3.0)
            D[f"temporalis_{'l' if sd == 1 else 'r'}"] = temporalis
            D[f"globe_{'l' if sd == 1 else 'r'}"] = (lambda sd: lambda c: c[f"p:globe_{sd}"])(sd)
        D["tongue"] = lambda c: c["pl:tongue"]

        P["hr_slab"] = sell((0, 133.0, 20), (62, 32, 70), 3.0)

        def headrest(c: _Ctx):
            return smax(c["hr_raw"], -c["p:scalp"], 0.0)
        D["hr_raw"] = lambda c: c["p:hr_slab"]
        D["headrest"] = headrest

        # metal restorations (two upper molars)
        P["metal_l"] = ell((28, -44, -36), (3.2, 3.2, 3.2))
        P["metal_r"] = ell((-28, -44, -36), (3.2, 3.2, 3.2))
        D["metal"] = lambda c: np.minimum(c["p:metal_l"], c["p:metal_r"])


    # ------------------------------------------------------------------ evaluation
    def solid(self, name: str, x, y, z):
        """Evaluate one named solid at the given world coordinates (any shape; negative inside)."""
        x = np.asarray(x)
        shp = x.shape
        fl = lambda a: np.ascontiguousarray(np.asarray(a, dtype=x.dtype).reshape(-1))
        c = _Ctx(self, fl(x), fl(y), fl(z))
        return np.asarray(c[name]).reshape(shp)

    def ctx(self, x, y, z) -> _Ctx:
        return _Ctx(self, x, y, z)

    # ------------------------------------------------------------------ classification
    # label ids (stable; documented in synthetic_face.LABELS)
    L_AIR, L_SKIN, L_FAT, L_MASS_L, L_MASS_R, L_TEMP_L, L_TEMP_R, L_TONGUE, L_BRAIN, L_SKULL, L_MAND = range(11)
    L_TEETH_U, L_TEETH_L, L_CART, L_NASAL, L_SINUS_L, L_SINUS_R, L_ORAL, L_GLOBE_L, L_GLOBE_R = range(11, 20)
    L_HEADREST, L_OTHER = 20, 21
    # material codes beyond label ids
    M_SKULL_COR, M_MAND_COR, M_METAL = 30, 31, 32

    _BOUNDARY_SOLIDS = ("skull", "mand_raw", "teeth_u", "teeth_l", "brain", "cartilage", "nasal_air", "sinus_l",
                        "sinus_r", "oral_air", "tongue", "masseter_l", "masseter_r", "temporalis_l", "temporalis_r",
                        "globe_l", "globe_r")

    def classify(self, x, y, z):
        """Label id (uint8), material code (uint8) and distance to the nearest interface (float32, mm, approximate)
        for flat float arrays of world coordinates."""
        p = self.p
        c = _Ctx(self, x, y, z)
        env, env_nf = c["env"], c["env_nf"]
        n = x.shape[0]
        lab = np.zeros(n, np.uint8)
        inside = env < 0
        lab[inside] = self.L_OTHER
        ear = np.minimum(c["p:auricle_1"], c["p:auricle_-1"]) < 0.0
        fat_t = np.where(ear, 0.0, p.skin_mm + p.fat_mm)
        lab[inside & (env > -fat_t)] = self.L_FAT
        lab[inside & (env > -p.skin_mm)] = self.L_SKIN
        orb = np.minimum(c["p:orbit_1"], c["p:orbit_-1"]) < 0.0
        lab[inside & orb] = self.L_FAT  # retro-bulbar fat
        ins = env_nf < 0

        def put(lbl, name, restrict=None):
            m = c[name] < 0.0
            m &= ins if restrict is None else restrict
            lab[m] = lbl
        put(self.L_BRAIN, "brain")
        put(self.L_ORAL, "oral_air", inside)
        put(self.L_SINUS_L, "sinus_l")
        put(self.L_SINUS_R, "sinus_r")
        put(self.L_NASAL, "nasal_air")
        put(self.L_MASS_L, "masseter_l", inside)
        put(self.L_MASS_R, "masseter_r", inside)
        put(self.L_TEMP_L, "temporalis_l", inside)
        put(self.L_TEMP_R, "temporalis_r", inside)
        put(self.L_TONGUE, "tongue", inside)
        put(self.L_CART, "cartilage")
        put(self.L_SKULL, "skull")
        put(self.L_MAND, "mandible")
        put(self.L_TEETH_U, "teeth_u")
        put(self.L_TEETH_L, "teeth_l")
        put(self.L_GLOBE_L, "globe_l")
        put(self.L_GLOBE_R, "globe_r")
        canal = np.minimum(c["p:canal_1"], c["p:canal_-1"]) < 0.0
        lab[canal & (c["skull"] > -1e9) & (lab != self.L_TEETH_U)] = self.L_AIR
        if p.headrest:
            lab[c["headrest"] < 0.0] = self.L_HEADREST
        mat = lab.copy()
        cm = p.cortical_mm
        mat[(lab == self.L_SKULL) & (c["skull"] > -cm)] = self.M_SKULL_COR
        mat[(lab == self.L_MAND) & (c["mandible"] > -cm)] = self.M_MAND_COR
        if p.metal_streaks:
            mat[(lab == self.L_TEETH_U) & (c["metal"] < 0.0)] = self.M_METAL
        # distance to the nearest interface (all labelled regions' boundaries + shell offsets + cortical offsets)
        b = np.minimum(np.abs(env), np.abs(env + p.skin_mm))
        b = np.minimum(b, np.abs(env + p.skin_mm + p.fat_mm))
        b = np.minimum(b, np.abs(env_nf))
        for nm in self._BOUNDARY_SOLIDS:
            b = np.minimum(b, np.abs(c[nm]))
        b = np.minimum(b, np.abs(c["skull"] + cm))
        b = np.minimum(b, np.abs(c["mandible"] + cm))
        b = np.minimum(b, np.minimum(np.abs(c["p:orbit_1"]), np.abs(c["p:orbit_-1"])))
        b = np.minimum(b, np.minimum(np.abs(c["p:canal_1"]), np.abs(c["p:canal_-1"])))
        b = np.minimum(b, np.minimum(np.abs(c["p:auricle_1"]), np.abs(c["p:auricle_-1"])))
        if p.headrest:
            b = np.minimum(b, np.abs(c["headrest"]))
        if p.metal_streaks:
            b = np.minimum(b, np.abs(c["metal"]))
        return lab, mat, b.astype(np.float32)

# ---------------------------------------------------------------------------------------------- label table
# id: (name, anatomical_class, CT HU, MR_T1 signal [a.u., 0-1000 scale])
_L = Anatomy
LABELS: dict[int, dict] = {
    0: dict(name="air_external", anatomical_class="OTHER", hu=-1000.0, mr=0.0),
    1: dict(name="skin", anatomical_class="SOFT_TISSUE", hu=70.0, mr=520.0),
    2: dict(name="fat", anatomical_class="SOFT_TISSUE", hu=-90.0, mr=900.0),
    3: dict(name="muscle_masseter_l", anatomical_class="MUSCULAR", hu=50.0, mr=400.0),
    4: dict(name="muscle_masseter_r", anatomical_class="MUSCULAR", hu=50.0, mr=400.0),
    5: dict(name="muscle_temporalis_l", anatomical_class="MUSCULAR", hu=50.0, mr=400.0),
    6: dict(name="muscle_temporalis_r", anatomical_class="MUSCULAR", hu=50.0, mr=400.0),
    7: dict(name="tongue", anatomical_class="MUSCULAR", hu=50.0, mr=420.0),
    8: dict(name="brain", anatomical_class="OTHER", hu=35.0, mr=480.0),
    9: dict(name="skull", anatomical_class="SKELETAL", hu=400.0, mr=600.0),  # cancellous; cortical via material
    10: dict(name="mandible", anatomical_class="SKELETAL", hu=400.0, mr=600.0),
    11: dict(name="teeth_upper", anatomical_class="SKELETAL", hu=2000.0, mr=40.0),
    12: dict(name="teeth_lower", anatomical_class="SKELETAL", hu=2000.0, mr=40.0),
    13: dict(name="cartilage_nasal", anatomical_class="CARTILAGINOUS", hu=100.0, mr=450.0),
    14: dict(name="air_nasal_cavity", anatomical_class="OTHER", hu=-1000.0, mr=0.0),
    15: dict(name="air_sinus_maxillary_l", anatomical_class="OTHER", hu=-1000.0, mr=0.0),
    16: dict(name="air_sinus_maxillary_r", anatomical_class="OTHER", hu=-1000.0, mr=0.0),
    17: dict(name="air_oropharynx", anatomical_class="OTHER", hu=-1000.0, mr=0.0),
    18: dict(name="globe_l", anatomical_class="OTHER", hu=25.0, mr=150.0),
    19: dict(name="globe_r", anatomical_class="OTHER", hu=25.0, mr=150.0),
    20: dict(name="headrest", anatomical_class="OTHER", hu=110.0, mr=60.0),
    21: dict(name="soft_tissue_other", anatomical_class="SOFT_TISSUE", hu=45.0, mr=450.0),
}
LABEL_IDS = {v["name"]: k for k, v in LABELS.items()}
N_LABELS = len(LABELS)
# material codes (labels + cortical bone + metal): HU / MR look-up tables
_MAT_HU = np.zeros(40, np.float32)
_MAT_MR = np.zeros(40, np.float32)
for _k, _v in LABELS.items():
    _MAT_HU[_k], _MAT_MR[_k] = _v["hu"], _v["mr"]
CORTICAL_HU, CORTICAL_MR, METAL_HU = 1500.0, 30.0, 3000.0
_MAT_HU[_L.M_SKULL_COR] = _MAT_HU[_L.M_MAND_COR] = CORTICAL_HU
_MAT_MR[_L.M_SKULL_COR] = _MAT_MR[_L.M_MAND_COR] = CORTICAL_MR
_MAT_HU[_L.M_METAL], _MAT_MR[_L.M_METAL] = METAL_HU, 0.0

BONE_LABELS = (9, 10, 11, 12)

# structure name -> solid used by sample_surface (boundary of the structure's own implicit solid)
_STRUCT_SOLID = {
    "skin": "env", "skin_outer": "env_closed", "skull": "skull", "mandible": "mand_raw", "teeth_upper": "teeth_u", "teeth_lower": "teeth_l",
    "brain": "brain", "cartilage_nasal": "cartilage", "tongue": "tongue", "muscle_masseter_l": "masseter_l",
    "muscle_masseter_r": "masseter_r", "muscle_temporalis_l": "temporalis_l", "muscle_temporalis_r": "temporalis_r",
    "air_nasal_cavity": "nasal_air", "air_sinus_maxillary_l": "sinus_l", "air_sinus_maxillary_r": "sinus_r",
    "air_oropharynx": "oral_air", "globe_l": "globe_l", "globe_r": "globe_r", "headrest": "headrest",
}


def _bone_union(c):
    return np.minimum(np.minimum(c["skull"], c["mand_raw"]), np.minimum(c["teeth_u"], c["teeth_l"]))


# ---------------------------------------------------------------------------------------------- rendering options
@dataclass
class RenderOptions:
    psf_fwhm_vox: float = 1.2           # PSF FWHM in units of the voxel size, per axis (ignored if psf_fwhm_mm)
    psf_fwhm_mm: Optional[float] = None  # isotropic PSF FWHM in mm (overrides psf_fwhm_vox)
    noise_hu: float = 20.0              # CT additive Gaussian noise sigma (HU)
    beam_hardening_hu: float = 0.0      # CT cupping depth (HU) in the middle of the head; 0 = off
    mr_noise: float = 12.0              # MR Rician noise sigma (a.u., 0-1000 scale)
    mr_bias_amp: float = 0.25           # MR multiplicative bias field amplitude (+-)
    streak_hu: float = 600.0            # amplitude of the metal-streak artefact (when params.metal_streaks)
    supersample: int = 3
    seed: int = 0


@dataclass
class FacePhantom:
    """Result of ``make_face_phantom``/``acquire``. ``volume`` is int16 (CT HU or MR a.u.), arrays are [z, y, x]."""
    volume: np.ndarray
    labels: np.ndarray                      # uint8 label ids (argmax of the sub-voxel counts)
    geometry: Geometry
    modality: str
    anatomy: Anatomy
    options: RenderOptions
    band_index: np.ndarray                  # flat indices of voxels that were supersampled
    band_counts: np.ndarray                 # (n_band, N_LABELS) uint8 sub-voxel counts
    clean: np.ndarray                       # noise-free, PSF-blurred intensity (float32)
    label_table: dict = field(default_factory=lambda: LABELS)
    _lm: Optional[dict] = None
    _surf_cache: dict = field(default_factory=dict)

    # ------------------------------------------------------------------ ground truth
    @property
    def shape(self):
        return self.labels.shape

    @property
    def params(self) -> FaceParams:
        return self.anatomy.p

    def label_id(self, label) -> int:
        return LABEL_IDS[label] if isinstance(label, str) else int(label)

    def occupancy(self, label) -> np.ndarray:
        """Fractional occupancy (float32, 0..1) of one label in every voxel; sums to 1 over all labels."""
        lid = self.label_id(label)
        ss3 = self.options.supersample ** 3
        out = (self._coarse_labels == lid).astype(np.float32)
        if self.band_index.size:
            out.reshape(-1)[self.band_index] = self.band_counts[:, lid].astype(np.float32) / ss3
        return out

    @property
    def label_names(self) -> dict[int, str]:
        return {k: v["name"] for k, v in LABELS.items()}

    def label_info(self) -> dict:
        """Sidecar-style label dictionary {id: {structure, anatomical_class}} (fdt_sidecar format)."""
        return {str(k): {"structure": v["name"], "anatomical_class": v["anatomical_class"]}
                for k, v in LABELS.items() if k != 0}

    def mask(self, *labels) -> np.ndarray:
        return np.isin(self.labels, [self.label_id(l) for l in labels])

    # ------------------------------------------------------------------ analytic surfaces
    def _fn(self, structure: str):
        anat = self.anatomy

        def F(P):
            P = np.asarray(P, float)
            x, y, z = (np.ascontiguousarray(P[:, i]) for i in range(3))
            c = anat.ctx(x, y, z)
            if structure == "bone":
                return _bone_union(c)
            return np.asarray(c[_STRUCT_SOLID[structure]])
        return F

    def field_value(self, structure: str, points) -> np.ndarray:
        """Implicit function (negative inside, ~signed distance in mm near the surface) at world points (N, 3)."""
        return self._fn(structure)(np.atleast_2d(points))

    def _surface_mesh(self, structure: str, roi, h: float):
        key = (structure, None if roi is None else tuple(np.round(np.asarray(roi, float).ravel(), 3)), h)
        if key in self._surf_cache:
            return self._surf_cache[key]
        from skimage import measure
        F = self._fn(structure)
        lo, hi = (np.asarray(a, float) for a in (roi if roi is not None else self.anatomy.extents()))
        n = np.ceil((hi - lo) / h).astype(int) + 1
        # banded evaluation: coarse pass then fine blocks only where the coarse |F| is small
        hc = 4 * h
        nc = np.ceil((hi - lo) / hc).astype(int) + 1
        gc = [lo[i] + hc * np.arange(nc[i]) for i in range(3)]
        XC, YC, ZC = np.meshgrid(*gc, indexing="ij")
        Fc = F(np.stack([XC.ravel(), YC.ravel(), ZC.ravel()], 1)).reshape(XC.shape)
        near = ndi.maximum_filter((np.abs(Fc) < 2.5 * hc + 1.0).astype(np.uint8), size=3) > 0
        V = np.full(tuple(n), 8.0, np.float32)
        sgn = np.where(Fc < 0, -8.0, 8.0).astype(np.float32)
        up = tuple(np.minimum(np.arange(n[i]) // 4, nc[i] - 1) for i in range(3))
        V = sgn[np.ix_(*up)].copy()
        coarse_near = near[np.ix_(*up)]
        idx = np.flatnonzero(coarse_near.ravel())
        if idx.size:
            ii = np.unravel_index(idx, V.shape)
            pts = np.stack([lo[0] + h * ii[0], lo[1] + h * ii[1], lo[2] + h * ii[2]], 1)
            for s in range(0, len(pts), 400000):
                sl = slice(s, s + 400000)
                V[ii[0][sl], ii[1][sl], ii[2][sl]] = np.clip(F(pts[sl]), -8, 8).astype(np.float32)
        if V.min() >= 0 or V.max() <= 0:
            res = (np.zeros((0, 3)), np.zeros((0, 3), np.int64))
        else:
            v, f, _nrm, _ = measure.marching_cubes(V, level=0.0, spacing=(h, h, h))
            res = (v + lo, f.astype(np.int64))
        self._surf_cache[key] = res
        return res

    def sample_surface(self, structure: str, n: int = 20000, seed: int = 0, roi=None, h: float = 0.6,
                       newton_iter: int = 6, tol: float = 1e-5):
        """Points and outward unit normals ON the exact zero set of the structure's implicit function.

        structure: 'skin' (outer envelope incl. lip slit, ear canals, nostrils), 'skin_outer' (envelope without those
        sub-resolution carves: what a CT skin surface can follow), 'bone' (union of skull, mandible, teeth), or a label name
        ('skull', 'mandible', 'teeth_upper', 'teeth_lower', 'brain', 'cartilage_nasal', 'tongue', ...). For labels
        it is the boundary of the structure's OWN solid (before priority resolution against other structures).
        roi: optional (lo, hi) world box (mm) restricting the surface patch (also much faster).
        Method: marching cubes on the implicit function (band-evaluated at ``h`` mm), area-weighted random triangle
        sampling, Newton projection p <- p - F grad F/|grad F|^2 (central differences, 0.01 mm) in float64. Points
        whose |F|/|grad F| after projection exceeds ``tol`` are dropped (so the returned number can be < n)."""
        F = self._fn(structure)
        verts, faces = self._surface_mesh(structure, roi, h)
        if len(faces) == 0:
            return np.zeros((0, 3)), np.zeros((0, 3))
        rng = np.random.default_rng(seed)
        a, b, c = verts[faces[:, 0]], verts[faces[:, 1]], verts[faces[:, 2]]
        area = 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1)
        pick = rng.choice(len(faces), size=n, p=area / area.sum())
        r1, r2 = rng.random(n), rng.random(n)
        s1 = np.sqrt(r1)
        p = a[pick] * (1 - s1)[:, None] + b[pick] * (s1 * (1 - r2))[:, None] + c[pick] * (s1 * r2)[:, None]
        e = 0.01
        eye = np.eye(3) * e

        def fg(q):
            """F and central-difference gradient in ONE batched evaluation (7 points per query)."""
            nq = len(q)
            allp = np.concatenate([q] + [q + eye[i] for i in range(3)] + [q - eye[i] for i in range(3)])
            v = F(allp)
            f0 = v[:nq]
            g_ = np.stack([(v[(1 + i) * nq:(2 + i) * nq] - v[(4 + i) * nq:(5 + i) * nq]) / (2 * e) for i in range(3)], 1)
            return f0, g_
        for _ in range(newton_iter):
            f0, g = fg(p)
            g2 = np.maximum((g * g).sum(1), 1e-12)
            p = p - (f0 / g2)[:, None] * g
        f0, g = fg(p)
        gn = np.linalg.norm(g, axis=1)
        resid = np.abs(f0) / np.maximum(gn, 1e-12)
        ok = (resid < tol) & (gn > 0.2)
        if roi is not None:
            lo, hi = (np.asarray(x, float) for x in roi)
            ok &= np.all((p >= lo - 1.0) & (p <= hi + 1.0), axis=1)
        return p[ok], g[ok] / gn[ok][:, None]

    def project_to_surface(self, structure: str, points, newton_iter: int = 8):
        """Newton-project points onto the zero set of the structure's implicit function (float64).
        Returns (projected points, distance moved in mm). The distance approximates the point-to-surface distance
        for points within ~1 mm of the surface (error << 1e-3 mm there)."""
        F = self._fn(structure)
        p = np.asarray(points, float).copy()
        e = 0.01
        eye = np.eye(3) * e
        for _ in range(newton_iter):
            nq = len(p)
            allp = np.concatenate([p] + [p + eye[i] for i in range(3)] + [p - eye[i] for i in range(3)])
            v = F(allp)
            g = np.stack([(v[(1 + i) * nq:(2 + i) * nq] - v[(4 + i) * nq:(5 + i) * nq]) / (2 * e) for i in range(3)], 1)
            p = p - (v[:nq] / np.maximum((g * g).sum(1), 1e-12))[:, None] * g
        return p, np.linalg.norm(p - np.asarray(points, float), axis=1)

    def thickness_at(self, points, normals, structure: str = "bone", max_mm: float = 60.0, step: float = 0.05):
        """Analytic soft-tissue thickness: distance along -normal from each point (on the skin) to the first point
        where the structure's implicit function becomes negative (bisection to 1e-4 mm). NaN if none within max_mm."""
        F = self._fn(structure)
        p0 = np.asarray(points, float)
        d = -np.asarray(normals, float)
        ts = np.arange(0.0, max_mm + step, step)[::2]
        out = np.full(len(p0), np.nan)
        for s in range(0, len(p0), 2000):
            P0, D = p0[s:s + 2000], d[s:s + 2000]
            vals = np.stack([F(P0 + t * D) for t in ts], 1)  # coarse march
            neg = vals < 0
            has = neg.any(1)
            first = np.argmax(neg, 1)
            hit = np.flatnonzero(has)
            if not hit.size:
                continue
            start, direction = P0[hit], D[hit]
            t1 = ts[first[hit]]
            t0 = ts[np.maximum(first[hit] - 1, 0)]
            for _ in range(40):
                tm = 0.5 * (t0 + t1)
                inside = F(start + tm[:, None] * direction) < 0
                t1 = np.where(inside, tm, t1)
                t0 = np.where(inside, t0, tm)
            out[s + hit] = 0.5 * (t0 + t1)
        return out

    # ------------------------------------------------------------------ landmarks
    @property
    def landmarks(self) -> dict[str, np.ndarray]:
        """Standard soft- and hard-tissue landmarks, LPS mm, derived from the implicit shapes (see _derive_landmarks)."""
        if self._lm is None:
            self._lm = _derive_landmarks(self)
        return {k: v.copy() for k, v in self._lm.items()}

    # ------------------------------------------------------------------ re-acquisition / writers
    def acquire(self, spacing=(1.0, 1.0, 1.0), direction=None, origin=None, shape_zyx=None, fov_mm=None,
                fov_center_mm=None, modality: Optional[str] = None, options: Optional[RenderOptions] = None,
                **opt_overrides) -> "FacePhantom":
        """Image the SAME anatomy again with another voxel size / orientation / modality ('CT' or 'MR_T1')."""
        opts = options or self.options
        if opt_overrides:
            from dataclasses import replace
            opts = replace(opts, **opt_overrides)
        return _acquire(self.anatomy, spacing, direction, origin, shape_zyx, fov_mm, fov_center_mm,
                        modality or self.modality, opts)

    def write(self, out_dir, stem="face_phantom", dicom_zip: bool = True) -> dict[str, Path]:
        """Write NIfTI (image + labels), label sidecar JSON, landmarks JSON and (optionally) a DICOM series zip."""
        import tempfile
        import zipfile
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        paths = {"nifti": write_nifti(self.volume, self.geometry, out / f"{stem}_{_tag(self.modality)}.nii.gz"),
                 "labels": write_nifti(self.labels, self.geometry, out / f"{stem}_labels.nii.gz")}
        side = {"fdt_sidecar": 1, "synthetic": True,
                "labels": {f"{stem}_labels.nii.gz": self.label_info()},
                "note": "SYNTHETIC face phantom; not patient data"}
        paths["sidecar"] = out / f"{stem}_labels.json"
        paths["sidecar"].write_text(json.dumps(side, indent=1))
        lm = {"synthetic": True, "frame": "LPS", "unit": "mm",
              "landmarks": {k: [float(a) for a in v] for k, v in self.landmarks.items()}}
        paths["landmarks"] = out / f"{stem}_landmarks.json"
        paths["landmarks"].write_text(json.dumps(lm, indent=1))
        if dicom_zip:
            with tempfile.TemporaryDirectory() as td:
                files = write_dicom_series(self.volume, self.geometry, Path(td) / "dicom",
                                           modality="MR" if self.modality.startswith("MR") else "CT",
                                           series_description="SYNTHETIC FACE PHANTOM")
                zpath = out / f"{stem}_{_tag(self.modality)}_dicom.zip"
                with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
                    for f in sorted(files):
                        z.write(f, f"dicom/{Path(f).name}")
            paths["zip"] = zpath
        return paths


def _tag(modality: str) -> str:
    return "ct" if modality.upper() == "CT" else modality.lower()


# ---------------------------------------------------------------------------------------------- extents
def _extents(self: Anatomy):
    if getattr(self, "_ext", None) is None:
        g = [np.arange(-150, 150.1, 4.0, dtype=np.float32), np.arange(-140, 190.1, 4.0, dtype=np.float32),
             np.arange(-200, 140.1, 4.0, dtype=np.float32)]
        X, Y, Z = np.meshgrid(*g, indexing="ij")
        c = self.ctx(X.ravel(), Y.ravel(), Z.ravel())
        m = c["env"] < 0
        if self.p.headrest:
            m |= c["headrest"] < 0
        pts = np.stack([X.ravel()[m], Y.ravel()[m], Z.ravel()[m]], 1)
        self._ext = (pts.min(0) - 4.0, pts.max(0) + 4.0)
    return self._ext


Anatomy.extents = _extents


# ---------------------------------------------------------------------------------------------- rendering
def _auto_geometry(anat: Anatomy, spacing, direction, origin, shape_zyx, fov_mm, fov_center_mm, margin=12.0):
    sp = np.asarray(spacing, float)
    D = np.eye(3) if direction is None else np.asarray(direction, float).reshape(3, 3)
    lo, hi = anat.extents()
    if fov_mm is not None:
        cen = np.asarray(fov_center_mm if fov_center_mm is not None else 0.5 * (lo + hi), float)
        half = np.asarray(fov_mm, float) / 2.0
        lo, hi = cen - half, cen + half
        margin = 0.0
    corners = np.array([[a, b, c] for a in (lo[0], hi[0]) for b in (lo[1], hi[1]) for c in (lo[2], hi[2])])
    u = corners @ D  # coordinates in the acquisition frame (D orthonormal: u = D^T p)
    ulo, uhi = u.min(0) - margin, u.max(0) + margin
    if shape_zyx is None:
        n_xyz = np.ceil((uhi - ulo) / sp).astype(int) + 1
        shape_zyx = (int(n_xyz[2]), int(n_xyz[1]), int(n_xyz[0]))
    if origin is None:
        centre_u = 0.5 * (ulo + uhi)
        n_xyz = np.array([shape_zyx[2], shape_zyx[1], shape_zyx[0]])
        u0 = centre_u - 0.5 * (n_xyz - 1) * sp
        origin = D @ u0
    return Geometry(tuple(float(s) for s in sp), tuple(float(o) for o in origin), D), tuple(int(n) for n in shape_zyx)


def _acquire(anat, spacing, direction, origin, shape_zyx, fov_mm, fov_center_mm, modality, opts: RenderOptions):
    geom, shape = _auto_geometry(anat, spacing, direction, origin, shape_zyx, fov_mm, fov_center_mm)
    return _render(anat, geom, shape, modality, opts)


def _voxel_world(geom: Geometry, k0, k1, shape, offsets=None, idx_flat=None):
    """World coordinates of voxel centres of slab k0:k1 (all voxels) or of given flat voxel indices."""
    nz, ny, nx = shape
    sp = np.asarray(geom.spacing, float)
    D = np.asarray(geom.direction, float)
    if idx_flat is None:
        kk, jj, ii = np.meshgrid(np.arange(k0, k1), np.arange(ny), np.arange(nx), indexing="ij")
        ijk = np.stack([ii.ravel(), jj.ravel(), kk.ravel()], 1).astype(np.float64)
    else:
        kk, jj, ii = np.unravel_index(idx_flat, shape)
        ijk = np.stack([ii, jj, kk], 1).astype(np.float64)
    if offsets is not None:
        ijk = ijk[None, :, :] + offsets[:, None, :]
        ijk = ijk.reshape(-1, 3)
    w = np.asarray(geom.origin, float) + (ijk * sp) @ D.T
    return w[:, 0].copy(), w[:, 1].copy(), w[:, 2].copy()


def _render(anat: Anatomy, geom: Geometry, shape, modality: str, opts: RenderOptions) -> FacePhantom:
    modality = modality.upper()
    if modality not in ("CT", "MR_T1"):
        raise ValueError("modality must be 'CT' or 'MR_T1'")
    nz, ny, nx = shape
    ss = int(opts.supersample)
    sp = np.asarray(geom.spacing, float)
    band_thr = 0.5 * float(np.linalg.norm(sp)) * 1.5 + 0.4
    lut_ct, lut_mr = _MAT_HU, _MAT_MR
    coarse = np.zeros(shape, np.uint8)
    ct = np.zeros(shape, np.float32)
    mr = np.zeros(shape, np.float32)
    band_idx = []
    per_slab = max(1, 300000 // (ny * nx))
    for k0 in range(0, nz, per_slab):
        k1 = min(nz, k0 + per_slab)
        x, y, z = _voxel_world(geom, k0, k1, shape)
        lab, mat, b = anat.classify(x.astype(np.float32), y.astype(np.float32), z.astype(np.float32))
        sl = (slice(k0, k1), slice(None), slice(None))
        coarse[sl] = lab.reshape(k1 - k0, ny, nx)
        ct[sl] = lut_ct[mat].reshape(k1 - k0, ny, nx)
        mr[sl] = lut_mr[mat].reshape(k1 - k0, ny, nx)
        bi = np.flatnonzero(b < band_thr)
        if bi.size:
            band_idx.append(bi + k0 * ny * nx)
    band_idx = np.concatenate(band_idx) if band_idx else np.zeros(0, np.int64)
    counts = np.zeros((band_idx.size, N_LABELS), np.uint8)
    off1 = (np.arange(ss) + 0.5) / ss - 0.5
    offs = np.array([[a, b_, c] for a in off1 for b_ in off1 for c in off1])
    ss3 = ss ** 3
    chunk = max(1, 500000 // ss3)
    ctf, mrf = ct.reshape(-1), mr.reshape(-1)
    for s in range(0, band_idx.size, chunk):
        idx = band_idx[s:s + chunk]
        x, y, z = _voxel_world(geom, 0, 0, shape, offsets=offs, idx_flat=idx)
        lab, mat, _ = anat.classify(x.astype(np.float32), y.astype(np.float32), z.astype(np.float32))
        lab = lab.reshape(ss3, idx.size)
        mat = mat.reshape(ss3, idx.size)
        ar = np.arange(idx.size)
        for q in range(ss3):
            counts[s + ar, lab[q]] += 1
        ctf[idx] = lut_ct[mat].mean(0)
        mrf[idx] = lut_mr[mat].mean(0)
    labels = coarse.copy()
    if band_idx.size:
        labels.reshape(-1)[band_idx] = counts.argmax(1).astype(np.uint8)
    # --- PSF
    if opts.psf_fwhm_mm is not None:
        fw = np.full(3, float(opts.psf_fwhm_mm))
    else:
        fw = opts.psf_fwhm_vox * sp
    sig_vox = (fw / 2.3548200450309493) / sp  # (x, y, z) in voxels
    sigma_zyx = (sig_vox[2], sig_vox[1], sig_vox[0])
    rng = np.random.default_rng(opts.seed)
    if modality == "CT":
        img = ndi.gaussian_filter(ct, sigma_zyx, mode="nearest") if max(sigma_zyx) > 0 else ct.copy()
        body = (labels != 0) & (labels != 14) & (labels != 17) & (labels != 15) & (labels != 16)
        if opts.beam_hardening_hu:
            bm = ndi.gaussian_filter(body.astype(np.float32), tuple(15.0 / sp[::-1]), mode="constant")
            img = img - opts.beam_hardening_hu * np.clip(bm / max(float(bm.max()), 1e-6), 0, 1) * body
        if anat.p.metal_streaks:
            img = img + _metal_streaks(anat, geom, shape, opts.streak_hu)
        clean = img.copy()
        img = img + rng.standard_normal(img.shape).astype(np.float32) * np.float32(opts.noise_hu)
        vol = np.clip(np.round(img), -1024, 32000).astype(np.int16)
    else:
        img = ndi.gaussian_filter(mr, sigma_zyx, mode="nearest") if max(sigma_zyx) > 0 else mr.copy()
        bias = _bias_field(geom, shape, anat, opts.mr_bias_amp, rng)
        img = img * bias
        clean = img.copy()
        n1 = rng.standard_normal(img.shape).astype(np.float32) * opts.mr_noise
        n2 = rng.standard_normal(img.shape).astype(np.float32) * opts.mr_noise
        img = np.sqrt((img + n1) ** 2 + n2 ** 2)
        vol = np.clip(np.round(img), 0, 32000).astype(np.int16)
    ph = FacePhantom(volume=vol, labels=labels, geometry=geom, modality=modality, anatomy=anat, options=opts,
                     band_index=band_idx, band_counts=counts, clean=clean.astype(np.float32))
    ph._coarse_labels = coarse
    return ph


def _bias_field(geom, shape, anat, amp, rng):
    """Smooth multiplicative MR bias field (random low-order polynomial in normalised world coordinates)."""
    lo, hi = anat.extents()
    cen, half = 0.5 * (lo + hi), 0.5 * (hi - lo)
    coef = rng.uniform(-1, 1, size=9)
    nz, ny, nx = shape
    kk, jj, ii = np.meshgrid(np.arange(nz), np.arange(ny), np.arange(nx), indexing="ij", sparse=True)
    sp = np.asarray(geom.spacing)
    D = np.asarray(geom.direction)
    o = np.asarray(geom.origin)
    px = o[0] + D[0, 0] * ii * sp[0] + D[0, 1] * jj * sp[1] + D[0, 2] * kk * sp[2]
    py = o[1] + D[1, 0] * ii * sp[0] + D[1, 1] * jj * sp[1] + D[1, 2] * kk * sp[2]
    pz = o[2] + D[2, 0] * ii * sp[0] + D[2, 1] * jj * sp[1] + D[2, 2] * kk * sp[2]
    u, v, w = (px - cen[0]) / half[0], (py - cen[1]) / half[1], (pz - cen[2]) / half[2]
    f = coef[0] * u + coef[1] * v + coef[2] * w + coef[3] * u * v + coef[4] * v * w + coef[5] * u * w \
        + coef[6] * u * u + coef[7] * v * v + coef[8] * w * w
    f = f / max(float(np.abs(f).max()), 1e-6)
    return (1.0 + amp * f).astype(np.float32)


def _metal_streaks(anat: Anatomy, geom: Geometry, shape, amp):
    """Metal-artefact-LIKE streaks (NOT a physical simulation): a dark band joining the two metal restorations in
    the axial plane, flanked by bright bands, decaying with z distance from the restorations."""
    A = np.array([28.0, -44.0, -36.0])
    B = np.array([-28.0, -44.0, -36.0])
    nz, ny, nx = shape
    sp = np.asarray(geom.spacing)
    D = np.asarray(geom.direction)
    o = np.asarray(geom.origin)
    kk, jj, ii = np.meshgrid(np.arange(nz), np.arange(ny), np.arange(nx), indexing="ij", sparse=True)
    P = [o[a] + D[a, 0] * ii * sp[0] + D[a, 1] * jj * sp[1] + D[a, 2] * kk * sp[2] for a in range(3)]
    ax = (B - A) / np.linalg.norm(B - A)
    t = (P[0] - A[0]) * ax[0] + (P[1] - A[1]) * ax[1]
    perp = (P[0] - A[0]) * (-ax[1]) + (P[1] - A[1]) * ax[0]
    dz = P[2] - A[2]
    zfall = np.exp(-0.5 * (dz / 10.0) ** 2)
    along = np.exp(-0.5 * (np.maximum(np.abs(t - 28.0) - 28.0, 0.0) / 25.0) ** 2)
    dark = -np.exp(-0.5 * (perp / 2.0) ** 2)
    bright = 0.5 * (np.exp(-0.5 * ((perp - 6.0) / 2.5) ** 2) + np.exp(-0.5 * ((perp + 6.0) / 2.5) ** 2))
    return (amp * zfall * along * (dark + bright)).astype(np.float32)


# ---------------------------------------------------------------------------------------------- landmarks
def _ray_enter(F, org, dirn, tmax, step=0.5, refine=30):
    """First point along each ray (org + t dirn) where F goes from >= 0 to < 0; returns t (NaN if none).
    All (ray, step) samples are evaluated in a few batched calls, then the crossing is bisected."""
    org = np.atleast_2d(org).astype(float)
    dirn = np.broadcast_to(np.asarray(dirn, float), org.shape)
    ts = np.arange(0.0, tmax + step, step)
    n, m = len(org), len(ts)
    vals = np.empty((n, m))
    per = max(1, 300000 // m)
    for s in range(0, n, per):
        o, d = org[s:s + per], dirn[s:s + per]
        pts = o[:, None, :] + ts[None, :, None] * d[:, None, :]
        vals[s:s + per] = F(pts.reshape(-1, 3)).reshape(len(o), m)
    cross = (vals[:, :-1] >= 0) & (vals[:, 1:] < 0)
    has = cross.any(1)
    first = np.argmax(cross, 1)
    out = np.full(n, np.nan)
    idx = np.flatnonzero(has)
    if idx.size:
        lo, hi = ts[first[idx]], ts[first[idx] + 1]
        o, d = org[idx], dirn[idx]
        for _ in range(refine):
            mid = 0.5 * (lo + hi)
            neg = F(o + mid[:, None] * d) < 0
            hi = np.where(neg, mid, hi)
            lo = np.where(neg, lo, mid)
        out[idx] = 0.5 * (lo + hi)
    return out


def _derive_landmarks(ph: FacePhantom) -> dict:
    """Landmarks derived geometrically from the implicit functions (no hand-typed coordinates).

    Soft tissue (midsagittal ones from the exact skin profile y_s(z), found by ray root-finding on the envelope):
      pronasale = most anterior profile point of the nose; glabella' = most anterior forehead point above the nasal
      root; nasion' = most posterior point (depth of the root depression) between glabella' and pronasale; subnasale =
      most posterior profile point between pronasale and upper lip; stomion = centre of the lip slit (slit function
      minimum) at the mean lip-edge depth; labrale superius/inferius = most anterior upper/lower lip points;
      pogonion' = most anterior chin point below the labiomental fold (the most posterior point between lower lip
      and chin); menton' = lowest chin-contour point from vertical rays; exocanthion = skin point reached from the
      globe centre along a ray 28 deg anterior of the lateral axis in the horizontal plane (proxy for the lateral commissure);
      cheilion = lateral end of the lip slit (kink of the first-hit depth along z = stomion); tragion = superior margin of the meatus on the
      skin-surface plane lateral to the ear canal.
    Hard tissue (skull / mandible surfaces):
      nasion = most posterior point of the bony midsagittal profile in the nasal-root depression; ANS = most anterior
      bony profile point at the level of the nasal-cavity floor; A-point = most posterior profile point between ANS and
      the alveolar crest; B-point = most posterior profile point between the lower alveolar crest and pogonion;
      pogonion = most anterior mandibular midsagittal point; menton = lowest mandibular midsagittal point;
      gonion = surface point maximising (posterior + inferior) on each ramus/body angle; condylion = highest point of the
      condyle; orbitale = lowest skull point on the anterior rim of the orbit; porion = highest point of the bony
      meatus (skull surface within 1 mm of the ear canal)."""
    anat = ph.anatomy
    lm: dict[str, np.ndarray] = {}
    F = lambda name: ph._fn(name)

    def profile_y(fn, zs, x=0.0, y0=-170.0, tmax=190.0):
        org = np.stack([np.full_like(zs, x), np.full_like(zs, y0), zs], 1)
        t = _ray_enter(fn, org, [0, 1.0, 0], tmax)
        return y0 + t

    def window(zs, ys, lo, hi):
        m = (zs >= lo) & (zs <= hi) & np.isfinite(ys)
        return np.flatnonzero(m)

    zs = np.arange(-125.0, 70.0, 0.1)
    Fs = F("skin")
    ys = profile_y(Fs, zs, y0=-130.0, tmax=90.0)
    pt = lambda y, z, x=0.0: np.array([x, y, z], float)
    # --- soft tissue
    i = window(zs, ys, -70, 0)
    j = i[np.nanargmin(ys[i])]
    z_pron, y_pron = zs[j], ys[j]
    lm["pronasale"] = pt(y_pron, z_pron)
    i = window(zs, ys, 22, 62)
    j = i[np.nanargmin(ys[i])]
    z_gl = zs[j]
    lm["glabella_soft"] = pt(ys[j], z_gl)
    i = window(zs, ys, z_gl - 28, z_gl - 2)
    j = i[np.nanargmax(ys[i])]
    lm["nasion_soft"] = pt(ys[j], zs[j])
    # stomion from the slit primitive
    zz = np.arange(-90.0, -40.0, 0.05)
    slit = anat.prim["slit"]
    pw = lambda z: np.stack([np.zeros_like(z), np.full_like(z, -106.0), z], 1)
    c = anat.ctx(*(np.ascontiguousarray(pw(zz)[:, k]) for k in range(3)))
    z_st = float(zz[np.argmin(np.asarray(c["pb:slit"]))])
    iu, il = np.argmin(np.abs(zs - (z_st + 1.2))), np.argmin(np.abs(zs - (z_st - 1.2)))
    lm["stomion"] = pt(0.5 * (ys[iu] + ys[il]), z_st)
    i = window(zs, ys, z_st + 8, z_pron - 4)
    j = i[np.nanargmax(ys[i])]
    z_sn = zs[j]
    lm["subnasale"] = pt(ys[j], z_sn)
    i = window(zs, ys, z_st + 1.5, z_sn - 2)
    j = i[np.nanargmin(ys[i])]
    lm["labrale_superius"] = pt(ys[j], zs[j])
    i = window(zs, ys, z_st - 14, z_st - 1.5)
    j = i[np.nanargmin(ys[i])]
    z_li = zs[j]
    lm["labrale_inferius"] = pt(ys[j], z_li)
    i = window(zs, ys, z_li - 18, z_li - 3)
    j = i[np.nanargmax(ys[i])]
    z_fold = zs[j]
    i = window(zs, ys, z_fold - 30, z_fold - 3)
    j = i[np.nanargmin(ys[i])]
    y_pgs, z_pgs = ys[j], zs[j]
    lm["pogonion_soft"] = pt(y_pgs, z_pgs)
    yv = np.arange(y_pgs - 2, y_pgs + 18, 0.1)
    org = np.stack([np.zeros_like(yv), yv, np.full_like(yv, -200.0)], 1)
    t = _ray_enter(Fs, org, [0, 0, 1.0], 150.0)
    zb = -200.0 + t
    k = np.nanargmin(zb)
    lm["menton_soft"] = pt(yv[k], zb[k])
    # globe centres, exocanthion, cheilion, tragion
    for sd, nm in ((+1, "L"), (-1, "R")):
        gname = "globe_l" if sd > 0 else "globe_r"
        g = np.stack(np.meshgrid(np.arange(sd * 31.5 - 3, sd * 31.5 + 3.01, 0.25), np.arange(-80, -74, 0.25),
                                 np.arange(12, 20, 0.25), indexing="ij"), -1).reshape(-1, 3)
        gv = ph.field_value(gname, g)
        G = g[np.argmin(gv)]
        d = np.array([sd * np.cos(np.radians(28)), -np.sin(np.radians(28)), 0.0])
        # leave the globe outwards: start outside the skin and march inward along -d instead
        org = (G + 60.0 * d)[None]
        t = _ray_enter(Fs, org, -d, 70.0, step=0.1)
        lm[f"exocanthion_{nm}"] = (org[0] - t[0] * d)
        # tragion: skin-surface plane lateral to the canal
        cn = f"canal_{sd}"
        P = np.stack(np.meshgrid(np.array([sd * 80.0]), np.arange(0, 12, 0.1), np.arange(-8, 3, 0.1), indexing="ij"),
                     -1).reshape(-1, 3)
        c2 = anat.ctx(*(np.ascontiguousarray(P[:, k]) for k in range(3)))
        cv = np.asarray(c2[f"p:{cn}"])
        Cc = P[np.argmin(cv)]  # canal axis point (y, z)
        xs_ = sd * np.arange(70.0, 90.0, 0.01)
        c3 = anat.ctx(xs_.astype(float), np.full_like(xs_, Cc[1]), np.full_like(xs_, Cc[2] + 0.0))
        sc = np.asarray(c3["p:scalp"])
        x_sc = xs_[np.argmin(np.abs(sc))]  # scalp surface x at the canal height
        zt = Cc[2] + np.arange(0.0, 8.0, 0.005)
        c4 = anat.ctx(np.full_like(zt, x_sc), np.full_like(zt, Cc[1]), zt)
        cv2 = np.asarray(c4[f"p:{cn}"])
        zroof = zt[np.argmax(cv2 > 0)]
        lm[f"tragion_{nm}"] = np.array([x_sc, Cc[1], zroof])
        # cheilion: lateral end of the slit at the surface
        xs2 = np.arange(0.0, 40.0, 0.05) * sd
        org = np.stack([xs2, np.full_like(xs2, -130.0), np.full_like(xs2, z_st)], 1)
        t = _ray_enter(Fs, org, [0, 1.0, 0], 90.0, step=0.25)
        yfirst = -130.0 + t
        # along z = stomion the first-hit depth follows the slit bottom (deep) and meets the lip surface at the slit end,
        # which is the most anterior point of this curve (kink) -> cheilion
        kk = int(np.nanargmin(np.where(np.abs(xs2) > 3.0, yfirst, np.inf)))
        lm[f"cheilion_{nm}"] = np.array([xs2[kk], yfirst[kk], z_st])
    # --- hard tissue
    zsb = np.arange(-110.0, 60.0, 0.1)
    Fk = F("skull")
    ysk = profile_y(Fk, zsb, y0=-130.0, tmax=90.0)
    Fm = F("mandible")
    zsm = np.arange(-115.0, -40.0, 0.05)
    ysm = profile_y(Fm, zsm, y0=-130.0, tmax=90.0)
    i = window(zsb, ysk, 20, 60)
    j = i[np.nanargmin(ysk[i])]
    z_glb = zsb[j]
    i = window(zsb, ysk, z_glb - 25, z_glb - 3)
    j = i[np.nanargmax(ysk[i])]
    lm["nasion"] = pt(ysk[j], zsb[j])
    # nasal cavity floor level at x=0
    zc = np.arange(-40.0, 0.0, 0.02)
    pcz = np.stack([np.zeros_like(zc), np.full_like(zc, -75.0), zc], 1)
    na = ph.field_value("air_nasal_cavity", pcz)
    z_nf = zc[np.argmax(na < 0)]
    zk = np.array([z_nf - 0.3])
    y_ans = profile_y(Fk, zk)[0]
    lm["ANS"] = pt(y_ans, z_nf - 0.3)
    fin = np.isfinite(ysk)
    z_crest = zsb[fin].min()  # bottom of the upper alveolar process on the midline
    lm["prosthion"] = pt(ysk[np.flatnonzero(fin)[0]], z_crest)
    i = window(zsb, ysk, z_crest + 0.3, z_nf - 3.0)
    j = i[np.nanargmax(ysk[i])]
    lm["A_point"] = pt(ysk[j], zsb[j])
    finm = np.isfinite(ysm)
    # pogonion: most anterior mandibular profile point
    jm = np.nanargmin(ysm)
    z_pg, y_pg = zsm[jm], ysm[jm]
    lm["pogonion"] = pt(y_pg, z_pg)
    z_inf = zsm[finm].max()  # top of the lower alveolar crest on the midline
    lm["infradentale"] = pt(ysm[np.flatnonzero(finm)[-1]], z_inf)
    i = window(zsm, ysm, z_pg + 1.0, z_inf - 0.3)
    j = i[np.nanargmax(ysm[i])]
    lm["B_point"] = pt(ysm[j], zsm[j])
    yv = np.arange(y_pg - 1, y_pg + 22, 0.05)
    org = np.stack([np.zeros_like(yv), yv, np.full_like(yv, -200.0)], 1)
    t = _ray_enter(Fm, org, [0, 0, 1.0], 150.0, step=0.1)
    zb = -200.0 + t
    k = np.nanargmin(zb)
    lm["menton"] = pt(yv[k], zb[k])
    # surface-sample based extrema
    for sd, nm in ((+1, "L"), (-1, "R")):
        roi = (np.array([min(sd * 25, sd * 75), -45, -110]), np.array([max(sd * 25, sd * 75), 30, -20]))
        P, _ = ph.sample_surface("mandible", 20000, seed=1, roi=_sort_roi(roi), h=0.5)
        P = P[np.sign(P[:, 0]) == sd] if len(P) else P
        sel = P[(P[:, 1] > -30) & (P[:, 2] < -60)]
        lm[f"gonion_{nm}"] = _refine_extremum(ph, "mandible", sel, (sel[:, 1] - sel[:, 2]) / np.sqrt(2))
        roi2 = _sort_roi((np.array([sd * 40, -20, -45]), np.array([sd * 75, 15, -5])))
        P2, _ = ph.sample_surface("mandible", 15000, seed=2, roi=roi2, h=0.5)
        P2 = P2[np.sign(P2[:, 0]) == sd]
        lm[f"condylion_{nm}"] = _refine_extremum(ph, "mandible", P2, P2[:, 2])
        og = "orbit"
        # orbitale: lowest skull point on the anterior rim, i.e. skull surface within 3 mm of the orbit cavity, anterior half
        roi3 = _sort_roi((np.array([sd * 10, -105, -12]), np.array([sd * 58, -78, 14])))
        P3, N3 = ph.sample_surface("skull", 20000, seed=3, roi=roi3, h=0.5)
        ox = np.asarray(anat.ctx(*(np.ascontiguousarray(P3[:, k]) for k in range(3)))[f"p:orbit_{sd}"])
        sel = P3[(ox < 3.0) & (N3[:, 1] < -0.4)]
        lm[f"orbitale_{nm}"] = _refine_extremum(ph, "skull", sel, -sel[:, 2])
        # porion: highest point of the bony meatus roof at the lateral end of the bony canal. The canal axis is found
        # from the canal primitive; the lateral bone surface is the first skull entry above the roof, scanning inward.
        cn = f"canal_{sd}"
        P = np.stack(np.meshgrid(np.array([sd * 80.0]), np.arange(0, 12, 0.1), np.arange(-8, 3, 0.1), indexing="ij"),
                     -1).reshape(-1, 3)
        c2 = anat.ctx(*(np.ascontiguousarray(P[:, k]) for k in range(3)))
        Cc = P[np.argmin(np.asarray(c2[f"p:{cn}"]))]
        xx = sd * np.arange(100.0, 40.0, -0.05)
        r_c = 3.5
        fa = F("skull")(np.stack([xx, np.full_like(xx, Cc[1]), np.full_like(xx, Cc[2] + r_c + 0.5)], 1))
        xb = xx[np.argmax(fa < 0)] - sd * 0.3
        zz2 = np.arange(Cc[2], Cc[2] + 8, 0.005)
        fz = F("skull")(np.stack([np.full_like(zz2, xb), np.full_like(zz2, Cc[1]), zz2], 1))
        lm[f"porion_{nm}"] = np.array([xb, Cc[1], zz2[np.argmax(fz < 0)]])
    return lm


def _sort_roi(r):
    a, b = np.asarray(r[0], float), np.asarray(r[1], float)
    return np.minimum(a, b), np.maximum(a, b)


def _refine_extremum(ph, structure, pts, score, k=15):
    """Mean of the k best-scoring surface samples (robust against sampling noise), re-projected to the surface."""
    top = pts[np.argsort(-score)[:k]]
    p = top.mean(0)
    F = ph._fn(structure)
    e = 0.01
    for _ in range(6):
        g = np.array([(F((p + np.eye(3)[i] * e)[None])[0] - F((p - np.eye(3)[i] * e)[None])[0]) / (2 * e)
                      for i in range(3)])
        p = p - F(p[None])[0] * g / max(float(g @ g), 1e-12)
    return p


# ---------------------------------------------------------------------------------------------- public API
def make_face_phantom(spacing=(1.0, 1.0, 1.0), fov_mm=None, seed: int = 0, variant: Optional[dict] = None,
                      supersample: int = 3, render_modality: str = "CT", direction=None, origin=None,
                      shape_zyx=None, fov_center_mm=None, psf_fwhm_vox: float = 1.2,
                      psf_fwhm_mm: Optional[float] = None, noise_hu: float = 20.0, beam_hardening_hu: float = 0.0,
                      mr_noise: float = 12.0, mr_bias_amp: float = 0.25) -> FacePhantom:
    """Deterministic parametric SYNTHETIC adult head -> ``FacePhantom`` (see module docstring).

    spacing: (sx, sy, sz) mm; fov_mm: (x, y, z) extent of the field of view (default: whole head + 12 mm margin);
    fov_center_mm: centre of that FOV (default: centre of the head); seed: noise seed (the anatomy is deterministic);
    variant: dict of ``FaceParams`` overrides, e.g. {'chin_projection_mm': 4, 'mouth_open_deg': 10,
    'tooth_contact': True, 'headrest': True, 'metal_streaks': True, 'nose_size': 1.2, 'asymmetry': 0,
    'lower_face_height_mm': 6, 'pog_soft_tissue_mm': 14}; supersample: sub-voxel samples per axis in the
    interface band; render_modality: 'CT' (HU) or 'MR_T1'; direction/origin/shape_zyx: acquisition grid (default
    axis-aligned, auto origin). For several acquisitions of the same anatomy use ``FacePhantom.acquire``."""
    anat = Anatomy(FaceParams().with_variant(variant))
    opts = RenderOptions(psf_fwhm_vox=psf_fwhm_vox, psf_fwhm_mm=psf_fwhm_mm, noise_hu=noise_hu,
                         beam_hardening_hu=beam_hardening_hu, mr_noise=mr_noise, mr_bias_amp=mr_bias_amp,
                         supersample=supersample, seed=seed)
    return _acquire(anat, spacing, direction, origin, shape_zyx, fov_mm, fov_center_mm, render_modality, opts)
