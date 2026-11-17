from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass
class ReconstructionConfig:
    skin_threshold_hu: float = -300.0
    bone_threshold_hu: float = 300.0
    min_component_mm3: float = 50.0
    smoothing_mm: Optional[float] = None  # None -> 0.5 * min voxel spacing (legacy "binary" method only)
    max_faces: int = 400_000  # decimation only above this; never silent
    decimation_target_faces: int = 400_000
    # ---- sub-voxel accurate reconstruction (opt-in; the defaults below keep the legacy behaviour byte-compatible)
    surface_method: str = "binary"  # "binary" (legacy: marching cubes on smoothed masks) | "subvoxel"
    skin_iso: str = "auto"  # subvoxel CT: "auto" = half-maximum of the estimated local plateaus | "fixed" = skin_threshold_hu
    bone_iso: str = "fixed"  # subvoxel CT: "fixed" = bone_threshold_hu | "local_half_max" = locally normalised half-maximum
    label_smoothing_voxels: float = 0.8  # sigma of the constrained label smoothing, in units of the smallest voxel size
    lod_fractions: tuple = ()  # extra levels of detail as face-count fractions of LOD0, e.g. (0.25, 0.06); LOD0 is always kept
    thickness_map: bool = False  # per-vertex soft-tissue thickness on the skin (needs a bone layer)
    thickness_sentinel_mm: float = -1.0
    thickness_max_mm: float = 60.0
    detect_thin_structures: bool = True  # subvoxel CT: report thin bone that a global threshold cannot capture
