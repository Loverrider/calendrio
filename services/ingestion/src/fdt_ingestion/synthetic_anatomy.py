"""Implicit-function anatomy of the SYNTHETIC face phantom (geometry only; no imaging model).

EVERYTHING here is SYNTHETIC. The shapes are smooth signed-distance-like blends of ellipsoids, super-ellipsoids and
swept tubes whose dimensions are textbook-range adult values (approximate, from general head-and-neck anthropometry
and cephalometry tables for adult Europeans: head length ~190 mm, bizygomatic breadth ~135-140 mm, bigonial ~100-110 mm,
nasion-subnasale ~50-55 mm, subnasale-menton ~65-70 mm, mandibular body height ~30 mm, vault thickness ~6 mm,
inter-pupillary distance ~63 mm, globe diameter ~24 mm). They are NOT a statistical atlas and NOT patient data.

Frame: LPS millimetres. +x = patient left, +y = posterior (anterior is -y), +z = superior. The origin is on the
midsagittal plane at the level of the Frankfurt horizontal plane (porion/orbitale are near z = 0) and roughly at the
antero-posterior centre of the cranium.

Every function maps world coordinates (x, y, z arrays) to a value that is NEGATIVE inside and POSITIVE outside; it
is an approximate signed distance in mm near the surface (exact zero set, first-order accurate gradient length),
which is all that is needed for (a) the exact surface (zero set), (b) thickness-like offsets within ~20 %.
"""
from __future__ import annotations

from dataclasses import dataclass, field, fields, replace
from typing import Callable, Optional

import numpy as np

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
        self._slit_rx = 29.0
        P["slit"] = ell((0, -106, self._slit_z), (self._slit_rx, 12, slit_h))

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
            # carves
            e = smax(e, -c["p:nasal_root_notch"], 5.0)
            for sd in sides:
                e = smax(e, -c[f"p:eye_dep_{sd}"], 6.0)
                e = smax(e, -c[f"p:canal_{sd}"], 0.5)
            e = smax(e, -c["pb:slit"], 0.3)
            return e
        D["env_nf"] = env  # envelope without the nostril channels (used to label the nasal airway)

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
            # skull stays >= tmj_gap from the mandible (glenoid fossa shape): subtract the dilated mandible
            return smax(c["skull_raw"], p.tmj_gap_mm - c["mand_raw"], 0.3)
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
