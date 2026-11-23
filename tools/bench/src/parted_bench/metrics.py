"""Metric implementations (pure functions on numpy arrays). Images are float RGB in [0, 1]."""

from __future__ import annotations

import math
from functools import lru_cache
from typing import Any

import cv2
import numpy as np
from scipy import ndimage
from skimage.color import deltaE_ciede2000, rgb2lab
from skimage.metrics import structural_similarity

from .align import IOD_LANDMARKS, STABLE_LANDMARKS

# Fixed (documented) constants, recorded in every output file.
MIN_REGION_PIXELS = 200
BOUNDARY_TOLERANCE_FRACTION = 0.01  # of the image diagonal
N_ORIENTATIONS = 16
GABOR_WAVELENGTHS = (4.0, 8.0)  # px, at the processing resolution
ORIENTATION_CONFIDENCE_MIN = 0.25
ORIENTATION_AMPLITUDE_MIN = 0.01
ORIENTATION_ERODE_PX = 6
LPIPS_MIN_SIDE = 64

METRIC_CONFIG = {
    "min_region_pixels": MIN_REGION_PIXELS,
    "boundary_tolerance_fraction_of_diagonal": BOUNDARY_TOLERANCE_FRACTION,
    "gabor_orientations": N_ORIENTATIONS,
    "gabor_wavelengths_px": list(GABOR_WAVELENGTHS),
    "orientation_confidence_min": ORIENTATION_CONFIDENCE_MIN,
    "orientation_amplitude_min": ORIENTATION_AMPLITUDE_MIN,
    "orientation_mask_erosion_px": ORIENTATION_ERODE_PX,
    "lpips_net": "alex",
    "ssim_win_size": 7,
}


# ---------------------------------------------------------------- colour

def srgb_to_linear(rgb: np.ndarray) -> np.ndarray:
    return np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)


def linear_to_srgb(lin: np.ndarray) -> np.ndarray:
    lin = np.clip(lin, 0.0, 1.0)
    return np.where(lin <= 0.0031308, lin * 12.92, 1.055 * lin ** (1 / 2.4) - 0.055)


def white_balance_gains(gray_card_rgb: np.ndarray, centre_fraction: float = 0.3) -> np.ndarray:
    """Per-channel linear gains from the central crop of a gray-card photo (luminance preserving)."""
    h, w = gray_card_rgb.shape[:2]
    dh, dw = int(h * centre_fraction / 2), int(w * centre_fraction / 2)
    crop = gray_card_rgb[h // 2 - dh : h // 2 + dh + 1, w // 2 - dw : w // 2 + dw + 1]
    means = srgb_to_linear(crop.reshape(-1, 3)).mean(axis=0)
    return means.mean() / means


def apply_white_balance(rgb: np.ndarray, gains: np.ndarray) -> np.ndarray:
    return linear_to_srgb(srgb_to_linear(rgb) * gains)


def delta_e_stats(a: np.ndarray, b: np.ndarray, mask: np.ndarray) -> dict[str, float]:
    de = deltaE_ciede2000(rgb2lab(a[mask][None]), rgb2lab(b[mask][None]))[0]
    return {"delta_e2000_mean": float(de.mean()), "delta_e2000_p95": float(np.percentile(de, 95))}


# ---------------------------------------------------------------- SSIM / LPIPS

def ssim_masked(a: np.ndarray, b: np.ndarray, mask: np.ndarray) -> float:
    _, ssim_map = structural_similarity(a, b, data_range=1.0, channel_axis=2, full=True)
    return float(ssim_map.mean(axis=2)[mask].mean())


def _bbox(mask: np.ndarray) -> tuple[int, int, int, int]:
    ys, xs = np.nonzero(mask)
    return int(ys.min()), int(ys.max()) + 1, int(xs.min()), int(xs.max()) + 1


def lpips_masked(a: np.ndarray, b: np.ndarray, mask: np.ndarray) -> float:
    """LPIPS (alex) on both images masked to the region (outside = mid-gray), cropped to its bbox."""
    import torch

    from .models import lpips_model

    y0, y1, x0, x1 = _bbox(mask)
    m = mask[y0:y1, x0:x1, None].astype(np.float32)

    def prep(img: np.ndarray) -> Any:
        crop = (img[y0:y1, x0:x1].astype(np.float32) * 2.0 - 1.0) * m
        pad_h, pad_w = max(0, LPIPS_MIN_SIDE - crop.shape[0]), max(0, LPIPS_MIN_SIDE - crop.shape[1])
        if pad_h or pad_w:
            crop = np.pad(crop, ((0, pad_h), (0, pad_w), (0, 0)))
        return torch.from_numpy(np.ascontiguousarray(crop.transpose(2, 0, 1)))[None]

    with torch.no_grad():
        return float(lpips_model()(prep(a), prep(b)).item())


# ---------------------------------------------------------------- silhouette

def iou(pred: np.ndarray, gt: np.ndarray) -> float | None:
    union = np.logical_or(pred, gt).sum()
    return float(np.logical_and(pred, gt).sum() / union) if union else None


def boundary(mask: np.ndarray) -> np.ndarray:
    m = mask.astype(np.uint8)
    return mask & ~cv2.erode(m, np.ones((3, 3), np.uint8), borderType=cv2.BORDER_CONSTANT, borderValue=0).astype(bool)


def boundary_fscore(pred: np.ndarray, gt: np.ndarray, tolerance_px: float) -> float | None:
    bp, bg = boundary(pred), boundary(gt)
    if not bp.any() and not bg.any():
        return None
    if not bp.any() or not bg.any():
        return 0.0
    dist_to_gt = ndimage.distance_transform_edt(~bg)
    dist_to_pred = ndimage.distance_transform_edt(~bp)
    precision = float((dist_to_gt[bp] <= tolerance_px).mean())
    recall = float((dist_to_pred[bg] <= tolerance_px).mean())
    return 0.0 if precision + recall == 0 else 2 * precision * recall / (precision + recall)


# ---------------------------------------------------------------- hair orientation

@lru_cache(maxsize=4)
def _gabor_bank(n_orient: int, wavelengths: tuple[float, ...]) -> tuple[list[list[tuple[np.ndarray, np.ndarray]]], int]:
    bank, pad = [], 0
    for k in range(n_orient):
        theta = math.pi * k / n_orient
        per_scale = []
        for lam in wavelengths:
            sigma, gamma = 0.56 * lam, 0.5
            half = math.ceil(3 * sigma / gamma)
            size = 2 * half + 1
            even = cv2.getGaborKernel((size, size), sigma, theta, lam, gamma, 0, ktype=cv2.CV_32F)
            odd = cv2.getGaborKernel((size, size), sigma, theta, lam, gamma, math.pi / 2, ktype=cv2.CV_32F)
            even = even - even.mean()
            per_scale.append((even / np.abs(even).sum(), odd / np.abs(odd).sum()))
            pad = max(pad, half)
        bank.append(per_scale)
    return bank, pad


def orientation_field(gray: np.ndarray, region: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Per-pixel dominant stripe orientation (rad in [0, pi)), confidence in [0, 1] and amplitude.

    Gabor quadrature energy over N orientations x 2 scales, doubled-angle resultant for the dominant
    orientation; confidence = resultant length / total energy (0 = isotropic, 1 = single orientation).
    """
    bank, pad = _gabor_bank(N_ORIENTATIONS, GABOR_WAVELENGTHS)
    h, w = gray.shape
    y0, y1, x0, x1 = _bbox(region)
    y0, x0, y1, x1 = max(0, y0 - pad), max(0, x0 - pad), min(h, y1 + pad), min(w, x1 + pad)
    crop = gray[y0:y1, x0:x1].astype(np.float32)
    energy = np.zeros((N_ORIENTATIONS, *crop.shape), np.float32)
    for k, per_scale in enumerate(bank):
        for even, odd in per_scale:
            re = cv2.filter2D(crop, cv2.CV_32F, even, borderType=cv2.BORDER_REFLECT)
            im = cv2.filter2D(crop, cv2.CV_32F, odd, borderType=cv2.BORDER_REFLECT)
            energy[k] += np.sqrt(re * re + im * im)
    angles = math.pi * np.arange(N_ORIENTATIONS) / N_ORIENTATIONS
    total = energy.sum(axis=0)
    z = (energy * np.exp(2j * angles)[:, None, None]).sum(axis=0)
    conf = np.abs(z) / np.maximum(total, 1e-12)
    normal = (np.angle(z) / 2.0) % math.pi
    stripe = (normal + math.pi / 2) % math.pi
    amp = total / N_ORIENTATIONS
    full = {k: np.zeros((h, w), np.float32) for k in ("stripe", "conf", "amp")}
    full["stripe"][y0:y1, x0:x1], full["conf"][y0:y1, x0:x1], full["amp"][y0:y1, x0:x1] = stripe, conf, amp
    return full["stripe"], full["conf"], full["amp"]


def orientation_error(gray_a: np.ndarray, gray_b: np.ndarray, mask: np.ndarray) -> dict[str, float | None]:
    """Angular error (deg, mod 180) of the hair orientation field between two aligned images.

    Weighted by min(confidence); only pixels where both confidences (and amplitudes) exceed fixed thresholds.
    """
    out: dict[str, float | None] = {
        "orientation_err_deg": None,
        "orientation_err_median_deg": None,
        "orientation_err_p95_deg": None,
        "orientation_coverage_pct": None,
    }
    if mask.sum() < MIN_REGION_PIXELS:
        return out
    eroded = cv2.erode(mask.astype(np.uint8), cv2.getStructuringElement(
        cv2.MORPH_ELLIPSE, (2 * ORIENTATION_ERODE_PX + 1, 2 * ORIENTATION_ERODE_PX + 1))).astype(bool)
    if not eroded.any():
        return out
    ta, ca, aa = orientation_field(gray_a, mask)
    tb, cb, ab = orientation_field(gray_b, mask)
    ok = (
        eroded
        & (ca > ORIENTATION_CONFIDENCE_MIN)
        & (cb > ORIENTATION_CONFIDENCE_MIN)
        & (aa > ORIENTATION_AMPLITUDE_MIN)
        & (ab > ORIENTATION_AMPLITUDE_MIN)
    )
    out["orientation_coverage_pct"] = 100.0 * float(ok.sum()) / float(eroded.sum())
    if not ok.any():
        return out
    diff = np.abs(ta - tb)[ok]
    diff = np.degrees(np.minimum(diff, math.pi - diff))
    weights = np.minimum(ca, cb)[ok].astype(np.float64)
    out["orientation_err_deg"] = float((diff * weights).sum() / weights.sum())
    out["orientation_err_median_deg"] = float(np.median(diff))
    out["orientation_err_p95_deg"] = float(np.percentile(diff, 95))
    return out


# ---------------------------------------------------------------- landmarks

def landmark_error(cand: np.ndarray, ref: np.ndarray) -> dict[str, float]:
    """Mean landmark distance (px) after alignment, over all 468 mesh points and the stable subset."""
    iod = float(np.linalg.norm(ref[IOD_LANDMARKS[0]] - ref[IOD_LANDMARKS[1]]))
    dist = np.linalg.norm(cand[:468] - ref[:468], axis=1)
    stable = dist[list(STABLE_LANDMARKS)]
    return {
        "landmark_err_px": float(dist.mean()),
        "landmark_err_iod": float(dist.mean() / iod),
        "landmark_err_px_stable": float(stable.mean()),
        "landmark_err_iod_stable": float(stable.mean() / iod),
        "inter_ocular_px": iod,
    }


def photometric_metrics(a: np.ndarray, b: np.ndarray, mask: np.ndarray) -> dict[str, float | None]:
    """LPIPS, SSIM and ΔE2000 between aligned images a (reference) and b (candidate) inside mask."""
    if int(mask.sum()) < MIN_REGION_PIXELS:
        return {"lpips": None, "ssim": None, "delta_e2000_mean": None, "delta_e2000_p95": None}
    return {
        "lpips": lpips_masked(a, b, mask),
        "ssim": ssim_masked(a, b, mask),
        **delta_e_stats(a, b, mask),
    }
