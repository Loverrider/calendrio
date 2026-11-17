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
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import numpy as np
from scipy import ndimage as ndi

from .synthetic import Geometry, write_dicom_series, write_nifti
from .synthetic_anatomy import Anatomy, FaceParams, sstep  # noqa: F401  (merged inline at release)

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
    "skin": "env", "skull": "skull", "mandible": "mand_raw", "teeth_upper": "teeth_u", "teeth_lower": "teeth_l",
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

        structure: 'skin' (outer envelope), 'bone' (union of skull, mandible, teeth), or a label name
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

    def thickness_at(self, points, normals, structure: str = "bone", max_mm: float = 60.0, step: float = 0.05):
        """Analytic soft-tissue thickness: distance along -normal from each point (on the skin) to the first point
        where the structure's implicit function becomes negative (bisection to 1e-4 mm). NaN if none within max_mm."""
        F = self._fn(structure)
        p0 = np.asarray(points, float)
        d = -np.asarray(normals, float)
        ts = np.arange(0.0, max_mm + step, step)
        out = np.full(len(p0), np.nan)
        for s in range(0, len(p0), 2000):
            P0, D = p0[s:s + 2000], d[s:s + 2000]
            vals = np.stack([F(P0 + t * D) for t in ts[::2]], 1)  # coarse march (0.1 mm)
            neg = vals < 0
            has = neg.any(1)
            first = np.argmax(neg, 1)
            for j in np.flatnonzero(has):
                t1 = ts[::2][first[j]]
                t0 = ts[::2][max(first[j] - 1, 0)]
                for _ in range(40):
                    tm = 0.5 * (t0 + t1)
                    if F((P0[j] + tm * D[j])[None])[0] < 0:
                        t1 = tm
                    else:
                        t0 = tm
                out[s + j] = 0.5 * (t0 + t1)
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
        P, _ = ph.sample_surface("mandible", 60000, seed=1, roi=_sort_roi(roi), h=0.5)
        P = P[np.sign(P[:, 0]) == sd] if len(P) else P
        sel = P[(P[:, 1] > -30) & (P[:, 2] < -60)]
        lm[f"gonion_{nm}"] = _refine_extremum(ph, "mandible", sel, (sel[:, 1] - sel[:, 2]) / np.sqrt(2))
        roi2 = _sort_roi((np.array([sd * 40, -20, -45]), np.array([sd * 75, 15, -5])))
        P2, _ = ph.sample_surface("mandible", 40000, seed=2, roi=roi2, h=0.5)
        P2 = P2[np.sign(P2[:, 0]) == sd]
        lm[f"condylion_{nm}"] = _refine_extremum(ph, "mandible", P2, P2[:, 2])
        og = "orbit"
        # orbitale: lowest skull point on the anterior rim, i.e. skull surface within 3 mm of the orbit cavity, anterior half
        roi3 = _sort_roi((np.array([sd * 10, -105, -12]), np.array([sd * 58, -78, 14])))
        P3, N3 = ph.sample_surface("skull", 60000, seed=3, roi=roi3, h=0.5)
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


def _refine_extremum(ph, structure, pts, score, k=40):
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
