"""Serialisable spatial transform.

CONVENTION (ITK resampling convention): a ``Transform`` maps points of the FIXED frame to the MOVING frame,
``x_moving = T(x_fixed)``, both in canonical LPS mm. To resample a moving image onto the fixed grid one evaluates
the moving image at ``T(x_fixed)`` for every fixed voxel. To bring moving-frame points (a mesh, landmarks of the
moving scan) into the fixed frame use ``direction="moving_to_fixed"`` (that is ``T^-1``).

Kinds: ``rigid | similarity | affine`` (4x4 matrix), ``bspline`` (ITK BSplineTransform parameters),
``displacement`` (dense vector field, ``x_moving = x_fixed + u(x_fixed)``) and ``composite`` (children listed in
APPLICATION order: ``children[0]`` is applied first).
"""
from __future__ import annotations

import base64
import copy
import hashlib
import json
import zlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Sequence

import numpy as np
import SimpleITK as sitk
from scipy.ndimage import map_coordinates
from scipy.spatial.transform import Rotation

from fdt_schema import ENGINE_VERSION

from .errors import NonLinearTransformError, RegistrationError
from .geometry import GridSpec

LINEAR_KINDS = ("rigid", "similarity", "affine")
_KIND_RANK = {"rigid": 0, "similarity": 1, "affine": 2}
FORMAT_VERSION = 1
FIXED_TO_MOVING = "fixed_to_moving"
MOVING_TO_FIXED = "moving_to_fixed"


def sha256_of(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def make_provenance(method: str, params: Optional[dict] = None, inputs_sha256: Optional[Sequence[str]] = None,
                    **extra) -> dict:
    p = {"method": method, "params": _jsonable(params or {}), "engine": "fdt_registration",
         "engine_version": ENGINE_VERSION, "inputs_sha256": list(inputs_sha256 or []),
         "timestamp": datetime.now(timezone.utc).isoformat()}
    p.update(_jsonable(extra))
    return p


def _jsonable(o):
    if isinstance(o, dict):
        return {str(k): _jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_jsonable(v) for v in o]
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, np.generic):
        return o.item()
    if isinstance(o, (str, int, float, bool)) or o is None:
        return o
    return str(o)


# ------------------------------------------------------------------------------------------------ linear algebra
def classify_linear(A: np.ndarray, tol: float = 1e-6) -> str:
    """Smallest of rigid / similarity / affine that represents the 3x3 matrix A."""
    s = np.linalg.svd(A, compute_uv=False)
    if np.linalg.det(A) > 0 and np.ptp(s) < tol * max(1.0, s.max()):
        return "rigid" if abs(s.mean() - 1.0) < tol else "similarity"
    return "affine"


def nearest_rotation(A: np.ndarray) -> np.ndarray:
    U, _, Vt = np.linalg.svd(A)
    R = U @ Vt
    if np.linalg.det(R) < 0:
        U[:, -1] *= -1
        R = U @ Vt
    return R


def rotation_angle_deg(R: np.ndarray) -> float:
    return float(np.degrees(np.linalg.norm(Rotation.from_matrix(nearest_rotation(R)).as_rotvec())))


def _homog(A: np.ndarray, t: np.ndarray) -> np.ndarray:
    M = np.eye(4)
    M[:3, :3] = A
    M[:3, 3] = t
    return M


def _enc(a: np.ndarray) -> str:
    return base64.b64encode(zlib.compress(np.ascontiguousarray(a).tobytes(), 3)).decode("ascii")


def _dec(s: str, dtype, shape) -> np.ndarray:
    return np.frombuffer(zlib.decompress(base64.b64decode(s)), dtype=dtype).reshape(shape).copy()


class DisplacementField:
    """Dense displacement ``u`` (mm, LPS components) on a grid: array (nz, ny, nx, 3); ``x_moving = x_fixed + u(x_fixed)``."""

    def __init__(self, array: np.ndarray, grid: GridSpec):
        a = np.asarray(array)
        if a.shape != tuple(grid.shape) + (3,):
            raise ValueError(f"field shape {a.shape} does not match grid {grid.shape}+(3,)")
        self.array = a
        self.grid = grid

    def sample(self, pts: np.ndarray) -> np.ndarray:
        """Trilinear displacement at physical points (n, 3); zero outside the grid."""
        pts = np.asarray(pts, dtype=float).reshape(-1, 3)
        idx = self.grid.physical_to_index(pts)
        nx, ny, nz = self.grid.size_xyz
        eps = 1e-6
        inside = ((idx[:, 0] >= -eps) & (idx[:, 0] <= nx - 1 + eps) & (idx[:, 1] >= -eps) & (idx[:, 1] <= ny - 1 + eps)
                  & (idx[:, 2] >= -eps) & (idx[:, 2] <= nz - 1 + eps))
        coords = np.stack([idx[:, 2], idx[:, 1], idx[:, 0]])
        out = np.empty((len(pts), 3))
        for c in range(3):
            out[:, c] = map_coordinates(self.array[..., c], coords, order=1, mode="nearest")
        out[~inside] = 0.0
        return out

    def to_sitk(self) -> sitk.Image:
        img = sitk.GetImageFromArray(np.ascontiguousarray(self.array.astype(np.float64)), isVector=True)
        img.SetSpacing(self.grid.spacing)
        img.SetOrigin(self.grid.origin)
        img.SetDirection(tuple(self.grid.dir_matrix.ravel()))
        return img


# ------------------------------------------------------------------------------------------------ Transform
class Transform:
    """See module docstring. Build with the class methods (``rigid``, ``from_matrix``, ``from_field`` ...)."""

    def __init__(self, kind: str, *, matrix: Optional[np.ndarray] = None, bspline: Optional[dict] = None,
                 field: Optional[DisplacementField] = None, children: Optional[list] = None,
                 provenance: Optional[dict] = None):
        if kind not in LINEAR_KINDS + ("bspline", "displacement", "composite"):
            raise ValueError(f"unknown transform kind {kind!r}")
        self.kind = kind
        self.matrix = None if matrix is None else np.asarray(matrix, dtype=float).reshape(4, 4)
        self.bspline = bspline
        self.field = field
        self.children = list(children) if children else []
        self.provenance = provenance if provenance is not None else make_provenance("unspecified")
        self._sitk_bspline = None
        if kind in LINEAR_KINDS and self.matrix is None:
            raise ValueError("linear transform needs a matrix")
        if kind == "bspline" and bspline is None:
            raise ValueError("bspline transform needs bspline parameters")
        if kind == "displacement" and field is None:
            raise ValueError("displacement transform needs a field")
        if kind == "composite" and not self.children:
            raise ValueError("composite transform needs children")

    # ---------------------------------------------------------------- constructors
    @classmethod
    def identity(cls, **prov) -> "Transform":
        return cls("rigid", matrix=np.eye(4), provenance=make_provenance("identity", **prov))

    @classmethod
    def from_matrix(cls, M, kind: Optional[str] = None, provenance: Optional[dict] = None, tol: float = 1e-6) -> "Transform":
        M = np.asarray(M, dtype=float).reshape(4, 4)
        if not np.allclose(M[3], [0, 0, 0, 1]):
            raise ValueError("last row of a homogeneous matrix must be [0, 0, 0, 1]")
        inferred = classify_linear(M[:3, :3], tol)
        if kind is None:
            kind = inferred
        elif _KIND_RANK[kind] < _KIND_RANK[inferred]:
            raise ValueError(f"matrix is {inferred}, cannot be declared {kind}")
        return cls(kind, matrix=M, provenance=provenance)

    @classmethod
    def rigid(cls, R=None, t=None, rotvec_deg=None, provenance: Optional[dict] = None) -> "Transform":
        """``x_moving = R x_fixed + t`` (R proper rotation) or from a rotation vector in degrees."""
        if R is None:
            R = Rotation.from_rotvec(np.radians(np.asarray(rotvec_deg if rotvec_deg is not None else [0, 0, 0], float))).as_matrix()
        R = np.asarray(R, dtype=float).reshape(3, 3)
        if abs(np.linalg.det(R) - 1) > 1e-6 or np.abs(R.T @ R - np.eye(3)).max() > 1e-6:
            raise ValueError("R is not a proper rotation")
        return cls("rigid", matrix=_homog(R, np.zeros(3) if t is None else np.asarray(t, float)), provenance=provenance)

    @classmethod
    def similarity(cls, scale: float, R, t, provenance: Optional[dict] = None) -> "Transform":
        return cls("similarity", matrix=_homog(scale * np.asarray(R, float), np.asarray(t, float)), provenance=provenance)

    @classmethod
    def affine(cls, A, t, provenance: Optional[dict] = None) -> "Transform":
        return cls("affine", matrix=_homog(np.asarray(A, float), np.asarray(t, float)), provenance=provenance)

    @classmethod
    def from_field(cls, array_or_field, grid: Optional[GridSpec] = None, provenance: Optional[dict] = None) -> "Transform":
        f = array_or_field if isinstance(array_or_field, DisplacementField) else DisplacementField(array_or_field, grid)
        return cls("displacement", field=f, provenance=provenance)

    @classmethod
    def from_bspline_sitk(cls, tx: sitk.BSplineTransform, provenance: Optional[dict] = None) -> "Transform":
        try:
            order = int(tx.GetOrder())
        except Exception:
            order = 3
        d = {"order": order, "fixed_parameters": list(tx.GetFixedParameters()), "parameters": list(tx.GetParameters())}
        return cls("bspline", bspline=d, provenance=provenance)

    @classmethod
    def chain(cls, *transforms: "Transform", provenance: Optional[dict] = None) -> "Transform":
        """Apply ``transforms`` in the given order (first argument first). Adjacent linear parts are merged."""
        flat: list[Transform] = []
        for t in transforms:
            flat.extend(t.children if t.kind == "composite" else [t])
        merged: list[Transform] = []
        for t in flat:
            if merged and t.is_linear and merged[-1].is_linear:
                prev = merged.pop()
                kind = max(prev.kind, t.kind, key=lambda k: _KIND_RANK[k])
                merged.append(cls(kind, matrix=t.matrix @ prev.matrix, provenance=prev.provenance))
            else:
                merged.append(t)
        prov = provenance or make_provenance(
            "compose", {"n_children": len(flat)}, parents=[c.provenance for c in flat])
        if len(merged) == 1:
            out = copy.copy(merged[0])
            out.provenance = prov
            return out
        return cls("composite", children=merged, provenance=prov)

    # ---------------------------------------------------------------- properties
    @property
    def is_linear(self) -> bool:
        return self.kind in LINEAR_KINDS

    @property
    def is_deformable(self) -> bool:
        return not self.is_linear and not (self.kind == "composite" and all(c.is_linear for c in self.children))

    def to_matrix(self) -> np.ndarray:
        """4x4 homogeneous matrix (fixed -> moving). Raises ``NonLinearTransformError`` for deformable transforms."""
        if self.is_linear:
            return self.matrix.copy()
        if self.kind == "composite":
            M = np.eye(4)
            for c in self.children:
                M = c.to_matrix() @ M
            return M
        raise NonLinearTransformError(f"{self.kind} transform has no 4x4 matrix representation")

    def linear_part(self) -> np.ndarray:
        return self.to_matrix()[:3, :3]

    def translation(self) -> np.ndarray:
        return self.to_matrix()[:3, 3]

    def singular_values(self) -> np.ndarray:
        return np.linalg.svd(self.linear_part(), compute_uv=False)

    def rotation_deg(self) -> float:
        return rotation_angle_deg(self.linear_part())

    # ---------------------------------------------------------------- evaluation
    def _bspline_sitk(self) -> sitk.BSplineTransform:
        if self._sitk_bspline is None:
            tx = sitk.BSplineTransform(3, int(self.bspline.get("order", 3)))
            tx.SetFixedParameters([float(v) for v in self.bspline["fixed_parameters"]])
            tx.SetParameters([float(v) for v in self.bspline["parameters"]])
            self._sitk_bspline = tx
        return self._sitk_bspline

    def _forward(self, pts: np.ndarray) -> np.ndarray:
        if self.is_linear:
            return pts @ self.matrix[:3, :3].T + self.matrix[:3, 3]
        if self.kind == "displacement":
            return pts + self.field.sample(pts)
        if self.kind == "bspline":
            tx = self._bspline_sitk()
            return np.array([tx.TransformPoint(tuple(p)) for p in pts]).reshape(-1, 3)
        out = pts
        for c in self.children:
            out = c._forward(out)
        return out

    def apply_to_points(self, points, direction: str = FIXED_TO_MOVING) -> np.ndarray:
        """Map points (n, 3) LPS mm.

        ``direction="fixed_to_moving"`` (default): input are FIXED-frame points, output the corresponding MOVING-frame points.
        ``direction="moving_to_fixed"``: input are MOVING-frame points (e.g. a mesh or landmarks of the moving scan),
        output FIXED-frame points; exact for linear transforms, numerical (fixed point iteration) for deformable ones."""
        pts = np.asarray(points, dtype=float)
        shp = pts.shape
        p = pts.reshape(-1, 3)
        if direction == FIXED_TO_MOVING:
            return self._forward(p).reshape(shp)
        if direction == MOVING_TO_FIXED:
            return self._backward(p).reshape(shp)
        raise ValueError(f"direction must be {FIXED_TO_MOVING!r} or {MOVING_TO_FIXED!r}")

    def _backward(self, y: np.ndarray, max_iter: int = 200, tol_mm: float = 1e-5) -> np.ndarray:
        if self.is_linear:
            Minv = np.linalg.inv(self.matrix)
            return y @ Minv[:3, :3].T + Minv[:3, 3]
        if self.kind == "composite":
            out = y
            for c in reversed(self.children):
                out = c._backward(out, max_iter, tol_mm)
            return out
        # deformable: solve T(x) = y by damped fixed-point iteration x <- x - (T(x) - y)
        x = y.copy()
        for _ in range(max_iter):
            r = self._forward(x) - y
            if np.abs(r).max(initial=0.0) < tol_mm:
                break
            x = x - r
        return x

    def inverse_residual_mm(self, points) -> float:
        """max |T(T^-1(y)) - y| over ``points`` (moving frame) - the numerical error of the inverse mapping."""
        y = np.asarray(points, float).reshape(-1, 3)
        return float(np.linalg.norm(self._forward(self._backward(y)) - y, axis=1).max())

    # ---------------------------------------------------------------- inverse / dense field
    def inverse(self, grid: Optional[GridSpec] = None, n_check: int = 500, seed: int = 0) -> "Transform":
        """Inverse transform (moving -> fixed, i.e. again a ``Transform`` in this class's convention with roles swapped).

        Linear: exact (matrix inverse, ``provenance['inverse_error_mm'] == 0``-ish). Deformable: a dense displacement field on
        ``grid`` (default: the transform's own grid) found by fixed-point iteration; the residual
        ``max |T(T^-1(y)) - y|`` over random interior points is stored in ``provenance['inverse_error_mm']``.
        Points outside ``grid`` are mapped with zero displacement."""
        prov = make_provenance("inverse", {}, parents=[self.provenance])
        if self.is_linear:
            Minv = np.linalg.inv(self.matrix)
            out = Transform(self.kind, matrix=Minv, provenance=prov)
            err = float(np.abs(out.matrix @ self.matrix - np.eye(4)).max())
            out.provenance["inverse_error_mm"] = {"max": err, "basis": "exact (matrix inverse); value is |M^-1 M - I|"}
            return out
        if self.kind == "composite":
            kids = [c.inverse(grid=grid, n_check=n_check, seed=seed) for c in reversed(self.children)]
            out = Transform("composite", children=kids, provenance=prov)
            errs = [k.provenance.get("inverse_error_mm", {}).get("max", 0.0) for k in kids]
            out.provenance["inverse_error_mm"] = {"max": float(sum(errs)), "basis": "sum of child inverse errors (upper bound)"}
            return out
        g = grid or self._own_grid()
        fld = self.to_displacement_field(g)
        inv_arr = np.empty_like(fld.array, dtype=np.float64)
        for sl, coords in g.iter_coordinate_chunks(1_000_000):
            y = coords.reshape(-1, 3)
            x = y.copy()
            for _ in range(100):
                x_new = y - fld.sample(x)
                done = np.abs(x_new - x).max() < 1e-5
                x = x_new
                if done:
                    break
            inv_arr[sl] = (x - y).reshape(coords.shape)
        out = Transform("displacement", field=DisplacementField(inv_arr.astype(np.float32), g), provenance=prov)
        # error estimate at random interior points of the grid (moving-frame points y)
        rng = np.random.default_rng(seed)
        lo, hi = g.corners().min(0), g.corners().max(0)
        m = 0.1 * (hi - lo)
        y = rng.uniform(lo + m, hi - m, size=(n_check, 3))
        res = np.linalg.norm(self._forward(out._forward(y)) - y, axis=1)
        out.provenance["inverse_error_mm"] = {"max": float(res.max()), "mean": float(res.mean()), "n_points": int(n_check),
                                             "basis": "|T(T^-1(y)) - y| at random interior points; discretised on the grid"}
        return out

    def _own_grid(self) -> GridSpec:
        if self.kind == "displacement":
            return self.field.grid
        if self.kind == "bspline":
            tx = self._bspline_sitk()
            mesh = np.asarray(tx.GetTransformDomainMeshSize(), int)
            phys = np.asarray(tx.GetTransformDomainPhysicalDimensions(), float)
            k = 4  # grid samples per control-point cell
            n = mesh * k + 1
            return GridSpec((int(n[2]), int(n[1]), int(n[0])), tuple(phys / (mesh * k)),
                            tuple(tx.GetTransformDomainOrigin()), np.asarray(tx.GetTransformDomainDirection()).reshape(3, 3))
        raise RegistrationError("no own grid for this transform; pass grid=")

    def to_sitk(self) -> sitk.Transform:
        if self.is_linear:
            A, t = self.matrix[:3, :3], self.matrix[:3, 3]
            tx = sitk.AffineTransform(3)
            tx.SetMatrix(tuple(A.ravel()))
            tx.SetTranslation(tuple(t))
            return tx
        if self.kind == "bspline":
            return self._bspline_sitk()
        if self.kind == "displacement":
            return sitk.DisplacementFieldTransform(self.field.to_sitk())
        # ITK applies the LAST added transform first: add in reverse application order
        ct = sitk.CompositeTransform(3)
        for c in reversed(self.children):
            ct.AddTransform(c.to_sitk())
        return ct

    def to_displacement_field(self, grid: GridSpec, dtype=np.float32) -> DisplacementField:
        """Dense ``u(x) = T(x) - x`` on ``grid`` (fixed grid). Works for every kind (evaluated by ITK)."""
        grid = GridSpec.from_any(grid)
        if self.kind == "displacement" and self.field.grid.same_as(grid):
            return DisplacementField(self.field.array.astype(dtype), grid)
        tx = self.to_sitk()
        img = sitk.TransformToDisplacementField(tx, sitk.sitkVectorFloat64, list(grid.size_xyz), grid.origin,
                                                grid.spacing, tuple(grid.dir_matrix.ravel()))
        return DisplacementField(sitk.GetArrayFromImage(img).astype(dtype), grid)

    # ---------------------------------------------------------------- composition
    def compose(self, other: "Transform") -> "Transform":
        """``self o other``: ``result(x) = self(other(x))`` (``other`` is applied first). Both fixed->moving style."""
        return Transform.chain(other, self)

    # ---------------------------------------------------------------- serialisation
    def to_dict(self) -> dict:
        d = {"fdt_transform": FORMAT_VERSION, "kind": self.kind, "convention": FIXED_TO_MOVING,
             "frame": "LPS mm", "provenance": _jsonable(self.provenance)}
        if self.is_linear:
            d["matrix"] = self.matrix.tolist()
        elif self.kind == "bspline":
            d["bspline"] = {"order": int(self.bspline.get("order", 3)),
                            "fixed_parameters": [float(v) for v in self.bspline["fixed_parameters"]],
                            "parameters": [float(v) for v in self.bspline["parameters"]]}
        elif self.kind == "displacement":
            a = self.field.array.astype(np.float32)
            d["field"] = {"grid": self.field.grid.to_dict(), "dtype": "float32", "shape": list(a.shape), "data_b64_zlib": _enc(a)}
        else:
            d["children"] = [c.to_dict() for c in self.children]
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Transform":
        if d.get("fdt_transform") != FORMAT_VERSION:
            raise ValueError("not an fdt_transform v1 document")
        if d.get("convention") != FIXED_TO_MOVING:
            raise ValueError(f"unsupported convention {d.get('convention')!r}")
        kind, prov = d["kind"], d.get("provenance") or {}
        if kind in LINEAR_KINDS:
            return cls(kind, matrix=np.asarray(d["matrix"], float), provenance=prov)
        if kind == "bspline":
            return cls("bspline", bspline=d["bspline"], provenance=prov)
        if kind == "displacement":
            f = d["field"]
            return cls("displacement", field=DisplacementField(_dec(f["data_b64_zlib"], np.float32, f["shape"]),
                                                               GridSpec.from_dict(f["grid"])), provenance=prov)
        return cls("composite", children=[cls.from_dict(c) for c in d["children"]], provenance=prov)

    def to_json(self, indent: Optional[int] = None) -> str:
        return json.dumps(self.to_dict(), indent=indent)

    @classmethod
    def from_json(cls, s: str) -> "Transform":
        return cls.from_dict(json.loads(s))

    def save(self, path) -> Path:
        """``.json`` -> own format (lossless, with provenance); ``.tfm``/``.txt``/``.h5``/``.hdf5``/``.mat`` -> ITK file
        (provenance is NOT stored in ITK files)."""
        path = Path(path)
        if path.suffix.lower() == ".json":
            path.write_text(self.to_json(indent=1))
        elif path.suffix.lower() in (".tfm", ".txt", ".h5", ".hdf5", ".mat"):
            sitk.WriteTransform(self.to_sitk(), str(path))
        else:
            raise ValueError("use .json, .tfm, .h5")
        return path

    @classmethod
    def load(cls, path) -> "Transform":
        path = Path(path)
        if path.suffix.lower() == ".json":
            return cls.from_json(path.read_text())
        t = cls.from_sitk(sitk.ReadTransform(str(path)))
        t.provenance = make_provenance("itk_file", {"path": path.name}, inputs_sha256=[sha256_of(path)])
        return t

    @classmethod
    def from_sitk(cls, tx: sitk.Transform) -> "Transform":
        name = tx.GetName()
        if tx.GetDimension() != 3:
            raise ValueError("only 3-D transforms are supported")
        if name == "CompositeTransform":
            n = tx.GetNumberOfTransforms()
            kids = [cls.from_sitk(tx.GetNthTransform(i)) for i in reversed(range(n))]  # ITK applies last-added first
            return kids[0] if len(kids) == 1 else cls("composite", children=kids)
        if name == "BSplineTransform":
            return cls.from_bspline_sitk(sitk.BSplineTransform(tx))
        if name == "DisplacementFieldTransform":
            img = sitk.DisplacementFieldTransform(tx).GetDisplacementField()
            return cls("displacement", field=DisplacementField(sitk.GetArrayFromImage(img), GridSpec.from_sitk(img)))
        # any other (linear) ITK transform: read its matrix by probing
        t0 = np.array(tx.TransformPoint((0.0, 0.0, 0.0)))
        A = np.stack([np.array(tx.TransformPoint(e)) - t0 for e in ((1.0, 0, 0), (0, 1.0, 0), (0, 0, 1.0))], axis=1)
        return cls(classify_linear(A, 1e-6), matrix=_homog(A, t0))

    def digest(self) -> str:
        """sha256 of the geometric content (matrix / parameters / field bytes), independent of provenance. Used to bind a QC
        report to the transform it assessed."""
        h = hashlib.sha256(self.kind.encode())
        if self.is_linear:
            h.update(np.ascontiguousarray(self.matrix, dtype=np.float64).tobytes())
        elif self.kind == "bspline":
            h.update(np.asarray(self.bspline["fixed_parameters"], np.float64).tobytes())
            h.update(np.asarray(self.bspline["parameters"], np.float64).tobytes())
        elif self.kind == "displacement":
            h.update(np.ascontiguousarray(self.field.array, dtype=np.float32).tobytes())
            h.update(json.dumps(self.field.grid.to_dict()).encode())
        else:
            for c in self.children:
                h.update(c.digest().encode())
        return h.hexdigest()

    def to_moving_to_fixed_matrix(self) -> np.ndarray:
        """4x4 ``M`` with ``p_fixed = M[:3,:3] @ p_moving + M[:3,3]`` - the convention of ``fdt_registration.rigid`` / the API
        (``RegistrationResult.matrix``). It is the exact inverse of this transform's fixed->moving matrix."""
        return np.linalg.inv(self.to_matrix())

    @classmethod
    def from_moving_to_fixed_matrix(cls, matrix, kind: Optional[str] = None, provenance: Optional[dict] = None) -> "Transform":
        """Build a fixed->moving ``Transform`` from a moving->fixed 4x4 (e.g. ``RegistrationResult.matrix`` of the API workflow)."""
        return cls.from_matrix(np.linalg.inv(np.asarray(matrix, dtype=float).reshape(4, 4)), kind=kind, provenance=provenance)

    def summary(self) -> dict:
        s = {"kind": self.kind}
        if self.is_linear or (self.kind == "composite" and not self.is_deformable):
            sv = self.singular_values()
            s.update(translation_mm=self.translation().tolist(), rotation_deg=self.rotation_deg(), singular_values=sv.tolist())
        return s

    def __repr__(self) -> str:
        return f"Transform(kind={self.kind!r}, method={self.provenance.get('method')!r})"
