from __future__ import annotations

import cv2
import numpy as np

from parted_bench.align import (
    STABLE_LANDMARKS,
    align,
    align_masks,
    apply_matrix,
    decompose,
    similarity_matrix,
    umeyama,
)
from parted_bench.regions import region_masks


def _blob(shape=(240, 200)) -> np.ndarray:
    """Asymmetric mask (ellipse + off-centre bump) so that rotation is observable."""
    mask = np.zeros(shape, np.uint8)
    cv2.ellipse(mask, (100, 120), (55, 80), 0, 0, 360, 1, -1)
    cv2.circle(mask, (150, 70), 22, 1, -1)
    return mask.astype(bool)


def test_umeyama_recovers_known_similarity_exactly():
    rng = np.random.default_rng(1)
    src = rng.uniform(0, 400, (9, 2))
    truth = similarity_matrix(1.37, np.radians(-12.0), 30.5, -14.25)
    dst = apply_matrix(truth, src)
    est = umeyama(src, dst)
    np.testing.assert_allclose(est, truth, atol=1e-9)
    d = decompose(est)
    assert abs(d["scale"] - 1.37) < 1e-9 and abs(d["rotation_deg"] + 12.0) < 1e-9


def test_umeyama_never_returns_a_reflection():
    src = np.array([[0, 0], [10, 0], [10, 5], [0, 8], [4, 4.0]])
    dst = src * [-1, 1]  # mirrored points: best proper similarity must still have det > 0
    est = umeyama(src, dst)
    assert np.linalg.det(est[:, :2]) > 0


def test_align_uses_landmarks_when_available():
    rng = np.random.default_rng(2)
    ref = rng.uniform(100, 500, (478, 2))
    truth = similarity_matrix(0.8, np.radians(7.0), 12.0, 5.0)
    cand_to_ref = truth
    cand = apply_matrix(np.linalg.inv(np.vstack([truth, [0, 0, 1]]))[:2], ref)
    result = align(cand, ref, np.zeros((10, 10), bool), np.zeros((10, 10), bool))
    assert result.method == "landmarks-umeyama" and result.used_landmarks
    np.testing.assert_allclose(result.matrix, cand_to_ref, atol=1e-6)
    assert result.info["rms_residual_px"] < 1e-6
    assert len(STABLE_LANDMARKS) == result.info["n_points"]


def test_align_masks_recovers_known_similarity():
    src = _blob()
    truth = similarity_matrix(1.15, np.radians(10.0), 25.0, -12.0)
    h, w = 300, 260
    dst = cv2.warpAffine(src.astype(np.uint8), truth, (w, h), flags=cv2.INTER_NEAREST).astype(bool)
    est, iou = align_masks(src, dst)
    assert iou > 0.97
    d_est, d_true = decompose(est), decompose(truth)
    assert abs(d_est["scale"] - d_true["scale"]) / d_true["scale"] < 0.03
    assert abs(d_est["rotation_deg"] - d_true["rotation_deg"]) < 2.5
    assert abs(d_est["tx"] - d_true["tx"]) < 5 and abs(d_est["ty"] - d_true["ty"]) < 5


def test_align_masks_identity_stays_identity():
    src = _blob()
    est, iou = align_masks(src, src.copy())
    assert iou == 1.0
    np.testing.assert_allclose(est, similarity_matrix(1, 0, 0, 0), atol=1e-9)


def test_align_falls_back_to_masks_and_reports_method():
    src = _blob()
    result = align(None, None, src, src.copy())
    assert result.method == "head-mask-moments-iou" and not result.used_landmarks
    assert result.to_json()["head_mask_iou_after"] == 1.0
    assert align(None, None, np.zeros((5, 5), bool), src).method == "identity"


def test_align_respects_landmarks_not_allowed():
    pts = np.random.default_rng(3).uniform(0, 100, (478, 2))
    blob = _blob()
    assert align(pts, pts, blob, blob, landmarks_allowed=False).method == "head-mask-moments-iou"


def test_hairline_band_width_is_three_percent_of_face_height():
    cats = np.zeros((600, 300), np.uint8)
    cats[100:300, 50:250] = 1  # hair
    cats[300:500, 50:250] = 3  # face skin, height 200
    masks = region_masks(cats)
    rows = np.flatnonzero(masks["hairline"].any(axis=1))
    assert set(masks) == {"head", "hair", "face_skin", "hairline"}
    assert masks["head"].sum() == masks["hair"].sum() + masks["face_skin"].sum()
    band = rows[-1] - rows[0] + 1
    assert abs(band - 0.03 * 200) <= 2  # 3% of 200 px = 6 px
    assert rows[0] < 300 <= rows[-1] + 1
