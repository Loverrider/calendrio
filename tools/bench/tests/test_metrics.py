from __future__ import annotations

import math

import numpy as np
import pytest

from parted_bench import metrics as M
from parted_bench.keys import loss


def _square(offset=0, size=60, shape=(200, 200)):
    mask = np.zeros(shape, bool)
    mask[50 + offset : 50 + offset + size, 50 : 50 + size] = True
    return mask


def test_iou_known_shapes():
    a = _square()
    assert M.iou(a, a) == 1.0
    assert M.iou(a, ~a & _square(size=100)) == 0.0
    half = _square(offset=30)  # shifted by half the side -> intersection 30x60, union 5400
    assert M.iou(a, half) == pytest.approx(1800 / 5400)
    assert M.iou(np.zeros_like(a), np.zeros_like(a)) is None


def test_boundary_fscore_known_shapes():
    a = _square()
    assert M.boundary_fscore(a, a, 2.0) == 1.0
    near = _square(offset=2)
    assert M.boundary_fscore(near, a, 3.0) > 0.95  # within tolerance
    assert M.boundary_fscore(near, a, 0.5) < 0.8  # outside tolerance on the shifted edges
    far = np.zeros_like(a)
    far[150:190, 150:190] = True
    assert M.boundary_fscore(far, a, 3.0) == 0.0
    assert M.boundary_fscore(np.zeros_like(a), a, 3.0) == 0.0
    assert M.boundary_fscore(np.zeros_like(a), np.zeros_like(a), 3.0) is None


def test_delta_e_known_colours():
    mask = np.ones((8, 8), bool)
    white = np.ones((8, 8, 3))
    black = np.zeros((8, 8, 3))
    assert M.delta_e_stats(white, white, mask)["delta_e2000_mean"] == 0.0
    stats = M.delta_e_stats(white, black, mask)
    assert stats["delta_e2000_mean"] == pytest.approx(100.0, abs=0.01)
    assert stats["delta_e2000_p95"] == pytest.approx(100.0, abs=0.01)
    # Sharma et al. test pair 1 (Lab 50,2.6772,-79.7751 vs 50,0,-82.7485 -> 2.0425) via sRGB is not exact;
    # here: a small lightness change must be a small, positive, monotonic ΔE.
    grey_a, grey_b, grey_c = (np.full((8, 8, 3), v) for v in (0.50, 0.52, 0.60))
    d_ab = M.delta_e_stats(grey_a, grey_b, mask)["delta_e2000_mean"]
    d_ac = M.delta_e_stats(grey_a, grey_c, mask)["delta_e2000_mean"]
    assert 0 < d_ab < d_ac < 20


def test_delta_e_only_counts_masked_pixels():
    a = np.zeros((8, 8, 3))
    b = a.copy()
    b[:, 4:] = 1.0
    left = np.zeros((8, 8), bool)
    left[:, :4] = True
    assert M.delta_e_stats(a, b, left)["delta_e2000_mean"] == 0.0


def test_white_balance_neutralises_a_cast():
    cast = np.broadcast_to(np.array([0.60, 0.50, 0.40]), (40, 40, 3)).copy()
    gains = M.white_balance_gains(cast)
    balanced = M.apply_white_balance(cast, gains)
    assert np.ptp(balanced[20, 20]) < 1e-6
    neutral = np.full((40, 40, 3), 0.5)
    np.testing.assert_allclose(M.white_balance_gains(neutral), [1, 1, 1])


def test_ssim_identical_and_different():
    rng = np.random.default_rng(0)
    img = rng.random((64, 64, 3))
    mask = np.ones((64, 64), bool)
    assert M.ssim_masked(img, img, mask) == pytest.approx(1.0)
    assert M.ssim_masked(img, rng.random((64, 64, 3)), mask) < 0.3


def test_lpips_identical_is_zero_and_different_is_positive():
    rng = np.random.default_rng(0)
    img = rng.random((96, 96, 3))
    other = rng.random((96, 96, 3))
    mask = np.zeros((96, 96), bool)
    mask[10:90, 10:90] = True
    assert M.lpips_masked(img, img, mask) == pytest.approx(0.0, abs=1e-6)
    assert M.lpips_masked(img, other, mask) > 0.05


def _stripes(angle_deg: float, size=256, period=8.0) -> np.ndarray:
    ys, xs = np.mgrid[0:size, 0:size].astype(np.float32)
    phi = math.radians(angle_deg)
    # stripes run along direction `angle_deg` (0 = horizontal lines): the wave varies along the normal
    normal = -xs * math.sin(phi) + ys * math.cos(phi)
    return (0.5 + 0.4 * np.sin(2 * math.pi * normal / period)).astype(np.float32)


def test_orientation_error_zero_for_same_stripes():
    mask = np.ones((256, 256), bool)
    out = M.orientation_error(_stripes(0), _stripes(0), mask)
    assert out["orientation_err_deg"] == pytest.approx(0.0, abs=0.5)
    assert out["orientation_coverage_pct"] > 80


@pytest.mark.parametrize("angle", [30.0, 60.0, 90.0])
def test_orientation_error_matches_rotation(angle):
    mask = np.ones((256, 256), bool)
    out = M.orientation_error(_stripes(0), _stripes(angle), mask)
    assert out["orientation_err_deg"] == pytest.approx(angle if angle <= 90 else 180 - angle, abs=3.0)
    assert out["orientation_coverage_pct"] > 80


def test_orientation_error_wraps_mod_180():
    mask = np.ones((256, 256), bool)
    out = M.orientation_error(_stripes(10), _stripes(170), mask)
    assert out["orientation_err_deg"] == pytest.approx(20.0, abs=3.0)


def test_orientation_ignores_flat_and_noise_regions():
    mask = np.ones((256, 256), bool)
    flat = np.full((256, 256), 0.5, np.float32)
    out = M.orientation_error(flat, flat, mask)
    assert out["orientation_coverage_pct"] == 0.0 and out["orientation_err_deg"] is None
    noise = np.random.default_rng(0).random((256, 256)).astype(np.float32)
    assert M.orientation_error(noise, noise, mask)["orientation_coverage_pct"] < 20


def test_landmark_error_normalised_by_inter_ocular_distance():
    ref = np.zeros((478, 2))
    ref[33], ref[263] = (100, 100), (200, 100)  # IOD = 100
    cand = ref + [3.0, 4.0]  # every point displaced by 5 px
    out = M.landmark_error(cand, ref)
    assert out["landmark_err_px"] == pytest.approx(5.0)
    assert out["landmark_err_iod"] == pytest.approx(0.05)
    assert out["inter_ocular_px"] == pytest.approx(100.0)


def test_loss_orientation():
    assert loss("ssim", 0.9) == pytest.approx(0.1)
    assert loss("iou", 1.0) == 0.0
    assert loss("lpips", 0.2) == 0.2
