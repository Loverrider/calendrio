"""Procedure abstraction and registry.

New surgical families plug in by subclassing :class:`Procedure` and calling :func:`register_procedure`;
the FEM solver (``fdt_biomechanics``) is never touched. Families that are not implemented are listed
with ``implemented=False`` and cannot be simulated (``get_procedure`` raises NotImplementedError).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Optional

import numpy as np

DATA_STATUS = "ESTIMATED"
NOT_VALIDATED_WARNING = (
    "Not clinically validated: simulated soft-tissue response is an ESTIMATE from generic literature "
    "material parameters, a voxel-conforming (staircase) mesh and simplified boundary conditions; "
    "it must not be used for clinical decisions."
)


@dataclass
class VolumeGeometry:
    """Geometry of a [z,y,x] volume: spacing (x,y,z) mm, origin (x,y,z) mm, ITK direction 3x3 (LPS)."""

    spacing_mm: tuple
    origin_mm: tuple
    direction: tuple  # 3x3 nested tuple

    def __post_init__(self):
        self.spacing_mm = tuple(float(v) for v in np.asarray(self.spacing_mm, float).reshape(3))
        self.origin_mm = tuple(float(v) for v in np.asarray(self.origin_mm, float).reshape(3))
        self.direction = tuple(tuple(float(v) for v in r) for r in np.asarray(self.direction, float).reshape(3, 3))

    def index_to_world(self, idx_xyz: np.ndarray) -> np.ndarray:
        """Continuous voxel indices (P,3) in (x,y,z) order -> LPS mm."""
        return np.asarray(self.origin_mm) + (np.asarray(idx_xyz, float) * np.asarray(self.spacing_mm)) @ np.asarray(self.direction).T


def as_geometry(g: Any) -> VolumeGeometry:
    """Accept a VolumeGeometry, a dict (keys spacing[_mm], origin[_mm], direction) or an object with those attrs."""
    if isinstance(g, VolumeGeometry):
        return g

    def get(*names):
        for n in names:
            if isinstance(g, dict) and n in g:
                return g[n]
            if not isinstance(g, dict) and hasattr(g, n):
                return getattr(g, n)
        raise KeyError(f"geometry is missing any of {names}")

    return VolumeGeometry(get("spacing_mm", "spacing"), get("origin_mm", "origin"), get("direction"))


class Procedure:
    """Base class of a surgical procedure model."""

    name: str = "abstract"
    implemented: bool = False
    description: str = ""

    def simulate(self, *args, **kwargs):  # pragma: no cover - interface
        raise NotImplementedError(f"procedure {self.name!r} is not implemented")

    def default_plan(self, *args, **kwargs):  # pragma: no cover - interface
        raise NotImplementedError(f"procedure {self.name!r} has no default plan")


_REGISTRY: dict[str, dict] = {}


def register_procedure(name: str, implemented: bool, description: str, factory: Optional[Callable[[], Procedure]] = None):
    _REGISTRY[name] = {"name": name, "implemented": bool(implemented), "description": description, "factory": factory}


def list_procedures() -> list[dict]:
    """[{name, implemented, description}] for every registered family."""
    return [{k: v for k, v in e.items() if k != "factory"} for e in _REGISTRY.values()]


def get_procedure(name: str) -> Procedure:
    if name not in _REGISTRY:
        raise KeyError(f"unknown procedure {name!r}; registered: {sorted(_REGISTRY)}")
    e = _REGISTRY[name]
    if not e["implemented"] or e["factory"] is None:
        raise NotImplementedError(f"procedure {name!r} is registered but NOT implemented")
    return e["factory"]()


for _n, _d in [
    ("orthognathic", "Le Fort / BSSO orthognathic surgery"),
    ("rhinoplasty", "Rhinoplasty (bone and cartilage reshaping)"),
    ("facelift", "Rhytidectomy / SMAS lifting"),
    ("blepharoplasty", "Eyelid surgery"),
    ("mentoplasty_implant", "Chin implant augmentation"),
]:
    register_procedure(_n, False, _d)
