"""Metric key classification shared by the pipeline and the report."""

from __future__ import annotations

# Metrics where a larger value means a better match (everything else is an error / distance).
HIGHER_IS_BETTER = frozenset({"ssim", "iou", "boundary_f", "orientation_coverage_pct"})

# Informational numbers that are not aggregated as metrics.
INFO_KEYS = frozenset({"area_px", "metric_pixels", "inter_ocular_px", "n_landmarks"})

# Metrics used for the validation / noise-floor ratio (coverage is not an error).
RATIO_EXCLUDED = frozenset({"orientation_coverage_pct"})

REGION_ORDER = ("head", "hair", "face_skin", "hairline", "landmarks")
GROUP_ORDER = ("construction", "validation", "noise_floor")

HAIR_DEPENDENT_REGIONS = frozenset({"head", "hair", "hairline"})
CURRENT_HAIR = "current"
TARGET_CUT = "middle_part_cut"
NOT_COMPARABLE_REASON = "render shows the target haircut, not the current hair"


def loss(metric: str, value: float) -> float:
    """Error-oriented form of a metric (1 - x for similarity metrics)."""
    return 1.0 - value if metric in {"ssim", "iou", "boundary_f"} else value
