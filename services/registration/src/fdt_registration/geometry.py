"""Image grids and volumes in canonical LPS mm (numpy arrays are indexed [z, y, x]; spacing/origin are (x, y, z))."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterator, Optional

import numpy as np
import SimpleITK as sitk


def _dir(d) -> np.ndarray:
    return np.asarray(d, dtype=float).reshape(3, 3)


@dataclass(frozen=True)
class GridSpec:
    """Voxel grid: ``shape`` = (nz, ny, nx); ``spacing``/``origin`` = (x, y, z) mm; ``direction`` = ITK 3x3 (columns = axes)."""

    shape: tuple
    spacing: tuple
    origin: tuple
    direction: tuple = ((1.0, 0, 0), (0, 1.0, 0), (0, 0, 1.0))

    def __post_init__(self):
        object.__setattr__(self, "shape", tuple(int(n) for n in self.shape))
        object.__setattr__(self, "spacing", tuple(float(s) for s in self.spacing))
        object.__setattr__(self, "origin", tuple(float(s) for s in self.origin))
        object.__setattr__(self, "direction", tuple(tuple(float(v) for v in r) for r in _dir(self.direction)))

    # -------------------------------------------------------------- constructors
    @classmethod
    def from_sitk(cls, img: sitk.Image) -> "GridSpec":
        sx, sy, sz = img.GetSize()
        return cls((sz, sy, sx), img.GetSpacing(), img.GetOrigin(), _dir(img.GetDirection()))

    @classmethod
    def from_any(cls, obj) -> "GridSpec":
        """GridSpec, Volume, sitk.Image or anything with ``array``/``spacing``/``origin``/``direction`` (e.g. LoadedVolume)."""
        if isinstance(obj, GridSpec):
            return obj
        if isinstance(obj, sitk.Image):
            return cls.from_sitk(obj)
        if hasattr(obj, "grid") and isinstance(obj.grid, GridSpec):
            return obj.grid
        return cls(np.asarray(obj.array).shape, obj.spacing, obj.origin, obj.direction)

    # -------------------------------------------------------------- properties
    @property
    def dir_matrix(self) -> np.ndarray:
        return _dir(self.direction)

    @property
    def size_xyz(self) -> tuple:
        return (self.shape[2], self.shape[1], self.shape[0])

    @property
    def n_voxels(self) -> int:
        return int(np.prod(self.shape))

    def to_dict(self) -> dict:
        return {"shape_zyx": list(self.shape), "spacing_mm": list(self.spacing), "origin_mm": list(self.origin),
                "direction": [list(r) for r in self.direction]}

    @classmethod
    def from_dict(cls, d: dict) -> "GridSpec":
        return cls(d["shape_zyx"], d["spacing_mm"], d["origin_mm"], d["direction"])

    def same_as(self, other: "GridSpec", tol: float = 1e-6) -> bool:
        return (self.shape == other.shape and np.allclose(self.spacing, other.spacing, atol=tol)
                and np.allclose(self.origin, other.origin, atol=tol)
                and np.allclose(self.dir_matrix, other.dir_matrix, atol=tol))

    # -------------------------------------------------------------- index <-> physical
    def index_to_physical(self, ijk_xyz) -> np.ndarray:
        """Continuous index (x, y, z), shape (..., 3) -> LPS mm."""
        ijk = np.asarray(ijk_xyz, dtype=float) * np.asarray(self.spacing)
        return np.asarray(self.origin) + ijk @ self.dir_matrix.T

    def physical_to_index(self, pts) -> np.ndarray:
        p = np.asarray(pts, dtype=float) - np.asarray(self.origin)
        return (p @ self.dir_matrix) / np.asarray(self.spacing)

    def centre(self) -> np.ndarray:
        return self.index_to_physical((np.asarray(self.size_xyz) - 1) / 2.0)

    def corners(self) -> np.ndarray:
        n = np.asarray(self.size_xyz) - 1
        c = np.array([[i, j, k] for k in (0, n[2]) for j in (0, n[1]) for i in (0, n[0])], dtype=float)
        return self.index_to_physical(c)

    def extent_mm(self) -> np.ndarray:
        return np.asarray(self.spacing) * (np.asarray(self.size_xyz) - 1)

    def coordinates(self, z_slices: Optional[slice] = None) -> np.ndarray:
        """Physical coordinates of every voxel, array (nz', ny, nx, 3) (float64; memory heavy for large grids)."""
        nz, ny, nx = self.shape
        zs = np.arange(nz)[z_slices] if z_slices is not None else np.arange(nz)
        k, j, i = np.meshgrid(zs, np.arange(ny), np.arange(nx), indexing="ij")
        return self.index_to_physical(np.stack([i, j, k], axis=-1).astype(float))

    def iter_coordinate_chunks(self, max_points: int = 2_000_000) -> Iterator[tuple]:
        """Yield (z_slice, coords (nz', ny, nx, 3)) in chunks of whole z-slices."""
        nz, ny, nx = self.shape
        step = max(1, max_points // max(1, ny * nx))
        for z0 in range(0, nz, step):
            sl = slice(z0, min(nz, z0 + step))
            yield sl, self.coordinates(sl)

    def to_sitk(self, pixel_id=sitk.sitkFloat32, fill: float = 0.0) -> sitk.Image:
        img = sitk.Image(list(self.size_xyz), pixel_id)
        img.SetSpacing(self.spacing)
        img.SetOrigin(self.origin)
        img.SetDirection(tuple(self.dir_matrix.ravel()))
        if fill:
            img = img + fill
        return img


@dataclass
class Volume:
    """Numpy volume with geometry. ``array`` is [z, y, x]."""

    array: np.ndarray
    spacing: tuple
    origin: tuple
    direction: np.ndarray = field(default_factory=lambda: np.eye(3))
    is_label: bool = False
    name: str = ""

    def __post_init__(self):
        self.array = np.asarray(self.array)
        if self.array.ndim != 3:
            raise ValueError("Volume.array must be 3-D [z, y, x]")
        self.spacing = tuple(float(s) for s in self.spacing)
        self.origin = tuple(float(s) for s in self.origin)
        self.direction = _dir(self.direction)

    @property
    def grid(self) -> GridSpec:
        return GridSpec(self.array.shape, self.spacing, self.origin, self.direction)

    @classmethod
    def from_loaded(cls, lv, name: str = "") -> "Volume":
        """From ``fdt_ingestion.LoadedVolume`` (duck-typed)."""
        return cls(lv.array, lv.spacing, lv.origin, lv.direction, bool(getattr(lv, "is_label", False)), name)

    @classmethod
    def from_sitk(cls, img: sitk.Image, name: str = "", is_label: bool = False) -> "Volume":
        return cls(sitk.GetArrayFromImage(img), img.GetSpacing(), img.GetOrigin(), _dir(img.GetDirection()),
                   is_label, name)

    @classmethod
    def like(cls, grid: GridSpec, array: np.ndarray, name: str = "", is_label: bool = False) -> "Volume":
        return cls(array, grid.spacing, grid.origin, grid.dir_matrix, is_label, name)

    def to_sitk(self, dtype=None) -> sitk.Image:
        a = self.array if dtype is None else self.array.astype(dtype)
        img = sitk.GetImageFromArray(np.ascontiguousarray(a))
        img.SetSpacing(self.spacing)
        img.SetOrigin(self.origin)
        img.SetDirection(tuple(self.direction.ravel()))
        return img


def as_volume(obj, name: str = "", grid: Optional[GridSpec] = None) -> Volume:
    """Volume / sitk.Image / LoadedVolume-like; a bare ndarray is accepted when ``grid`` (the grid it lives on) is given."""
    if isinstance(obj, np.ndarray):
        if grid is None:
            raise ValueError("a bare ndarray needs the grid it lives on")
        return Volume.like(grid, obj, name)
    if isinstance(obj, Volume):
        return obj
    if isinstance(obj, sitk.Image):
        return Volume.from_sitk(obj, name)
    return Volume.from_loaded(obj, name)
