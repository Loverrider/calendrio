from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass
class ReconstructionConfig:
    skin_threshold_hu: float = -300.0
    bone_threshold_hu: float = 300.0
    min_component_mm3: float = 50.0
    smoothing_mm: Optional[float] = None  # None -> 0.5 * min voxel spacing
    max_faces: int = 400_000  # decimation only above this; never silent
    decimation_target_faces: int = 400_000
