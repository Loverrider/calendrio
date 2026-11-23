"""2D similarity alignment of a render (or a second photo) onto the reference photo."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np

# Stable MediaPipe face-mesh landmarks: eye corners, nose bridge/tip, mouth corners, chin.
STABLE_LANDMARKS = (33, 133, 362, 263, 168, 1, 61, 291, 152)
IOD_LANDMARKS = (33, 263)  # outer eye corners
MIN_SCALE, MAX_SCALE = 0.2, 5.0


def similarity_matrix(scale: float, theta: float, tx: float, ty: float) -> np.ndarray:
    c, s = scale * math.cos(theta), scale * math.sin(theta)
    return np.array([[c, -s, tx], [s, c, ty]], dtype=np.float64)


def apply_matrix(matrix: np.ndarray, points: np.ndarray) -> np.ndarray:
    return points @ matrix[:, :2].T + matrix[:, 2]


def decompose(matrix: np.ndarray) -> dict[str, float]:
    return {
        "scale": math.hypot(matrix[0, 0], matrix[1, 0]),
        "rotation_deg": math.degrees(math.atan2(matrix[1, 0], matrix[0, 0])),
        "tx": float(matrix[0, 2]),
        "ty": float(matrix[1, 2]),
    }


def umeyama(src: np.ndarray, dst: np.ndarray) -> np.ndarray:
    """Least-squares similarity (scale + rotation + translation, no reflection) src -> dst, as 2x3."""
    n = len(src)
    mu_s, mu_d = src.mean(axis=0), dst.mean(axis=0)
    xs, xd = src - mu_s, dst - mu_d
    cov = xd.T @ xs / n
    u, d, vt = np.linalg.svd(cov)
    sign = np.eye(2)
    if np.linalg.det(u) * np.linalg.det(vt) < 0:
        sign[1, 1] = -1
    rot = u @ sign @ vt
    var_s = (xs**2).sum() / n
    scale = float((d * np.diag(sign)).sum() / var_s)
    return np.hstack([scale * rot, (mu_d - scale * rot @ mu_s)[:, None]])


def _iou(a: np.ndarray, b: np.ndarray) -> float:
    union = np.logical_or(a, b).sum()
    return float(np.logical_and(a, b).sum() / union) if union else 0.0


def align_masks(src_mask: np.ndarray, dst_mask: np.ndarray) -> tuple[np.ndarray, float]:
    """Similarity src -> dst: moments initialisation, then pattern search maximising IoU."""
    ys, xs = np.nonzero(src_mask)
    yd, xd = np.nonzero(dst_mask)
    c_src = np.array([xs.mean(), ys.mean()])
    c_dst = np.array([xd.mean(), yd.mean()])
    scale0 = math.sqrt(dst_mask.sum() / src_mask.sum())

    height, width = dst_mask.shape
    factor = min(1.0, 160.0 / max(height, width))
    src_factor = min(1.0, 160.0 / max(src_mask.shape))
    small_size = (max(8, round(width * factor)), max(8, round(height * factor)))
    src_size = (max(8, round(src_mask.shape[1] * src_factor)), max(8, round(src_mask.shape[0] * src_factor)))
    dst_small = cv2.resize(dst_mask.astype(np.uint8) * 255, small_size, interpolation=cv2.INTER_AREA) >= 128
    src_small = cv2.resize(src_mask.astype(np.uint8) * 255, src_size, interpolation=cv2.INTER_AREA) >= 128
    src_u8 = src_small.astype(np.uint8)

    def small_matrix(full: np.ndarray) -> np.ndarray:
        # conjugate the full-resolution map by the two (independent) down-scalings
        small = full.copy()
        small[:, :2] *= factor / src_factor
        small[:, 2] *= factor
        return small

    def matrix_for(p: np.ndarray) -> np.ndarray:
        rot = similarity_matrix(math.exp(p[0]), p[1], 0.0, 0.0)
        rot[:, 2] = c_dst + p[2:4] - rot[:, :2] @ c_src
        return rot

    def score(p: np.ndarray) -> float:
        warped = cv2.warpAffine(src_u8, small_matrix(matrix_for(p)), small_size, flags=cv2.INTER_NEAREST)
        return _iou(warped.astype(bool), dst_small)

    p = np.array([math.log(scale0), 0.0, 0.0, 0.0])
    best = score(p)
    diag = math.hypot(width, height)
    steps = np.array([0.08, 0.08, 0.04 * diag, 0.04 * diag])
    for _ in range(300):
        improved = False
        for i in range(4):
            for sign in (1.0, -1.0):
                q = p.copy()
                q[i] += sign * steps[i]
                value = score(q)
                if value > best + 1e-9:
                    p, best, improved = q, value, True
        if not improved:
            steps *= 0.5
            if steps[0] < 0.002:
                break
    return matrix_for(p), best


@dataclass
class AlignResult:
    matrix: np.ndarray
    method: str
    used_landmarks: bool
    info: dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> dict[str, Any]:
        return {
            "method": self.method,
            "matrix_2x3": self.matrix,
            "similarity": decompose(self.matrix),
            **self.info,
        }


def align(
    cand_landmarks: np.ndarray | None,
    ref_landmarks: np.ndarray | None,
    cand_head: np.ndarray,
    ref_head: np.ndarray,
    landmarks_allowed: bool = True,
) -> AlignResult:
    """Align the candidate (render) onto the reference photo, landmarks first, head masks otherwise."""
    info: dict[str, Any] = {
        "landmarks_found": {"reference": ref_landmarks is not None, "candidate": cand_landmarks is not None},
        "landmarks_allowed_for_view": landmarks_allowed,
    }
    if landmarks_allowed and cand_landmarks is not None and ref_landmarks is not None:
        idx = list(STABLE_LANDMARKS)
        matrix = umeyama(cand_landmarks[idx], ref_landmarks[idx])
        scale = decompose(matrix)["scale"]
        if MIN_SCALE <= scale <= MAX_SCALE:
            residual = np.linalg.norm(apply_matrix(matrix, cand_landmarks[idx]) - ref_landmarks[idx], axis=1)
            info.update(n_points=len(idx), rms_residual_px=float(np.sqrt((residual**2).mean())))
            return AlignResult(matrix, "landmarks-umeyama", True, info)
        info["landmark_fit_rejected"] = f"implausible scale {scale:.3f}"
    if cand_head.any() and ref_head.any():
        matrix, iou = align_masks(cand_head, ref_head)
        info["head_mask_iou_after"] = iou
        return AlignResult(matrix, "head-mask-moments-iou", False, info)
    info["reason"] = "empty head mask in candidate or reference"
    return AlignResult(similarity_matrix(1.0, 0.0, 0.0, 0.0), "identity", False, info)
