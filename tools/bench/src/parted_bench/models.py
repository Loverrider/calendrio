"""Model access: MediaPipe segmenter + face landmarker (files shipped with the web app) and LPIPS."""

from __future__ import annotations

import os
import warnings
from functools import lru_cache
from pathlib import Path
from typing import Any

os.environ.setdefault("GLOG_minloglevel", "2")
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")

import numpy as np

from .common import models_dir, sha256_file

SEGMENTER_FILE = "segmenter.tflite"
LANDMARKER_FILE = "face_landmarker.task"
ALEXNET_WEIGHTS_FILE = "alexnet-owt-7be5be79.pth"

# MediaPipe selfie multiclass categories
CAT_BACKGROUND, CAT_HAIR, CAT_BODY_SKIN, CAT_FACE_SKIN, CAT_CLOTHES, CAT_OTHERS = range(6)
EXPECTED_LABELS = ["background", "hair", "body-skin", "face-skin", "clothes", "others"]


def seed_everything() -> None:
    import cv2
    import torch

    np.random.seed(0)
    cv2.setNumThreads(1)
    cv2.setRNGSeed(0)
    torch.manual_seed(0)
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)


@lru_cache(maxsize=1)
def _segmenter() -> Any:
    from mediapipe.tasks.python import BaseOptions, vision

    options = vision.ImageSegmenterOptions(
        base_options=BaseOptions(
            model_asset_path=str(models_dir() / SEGMENTER_FILE), delegate=BaseOptions.Delegate.CPU
        ),
        running_mode=vision.RunningMode.IMAGE,
        output_category_mask=True,
        output_confidence_masks=False,
    )
    segmenter = vision.ImageSegmenter.create_from_options(options)
    if list(segmenter.labels) != EXPECTED_LABELS:
        raise RuntimeError(f"segmenter is not the expected multiclass model: labels={segmenter.labels}")
    return segmenter


@lru_cache(maxsize=1)
def _landmarker() -> Any:
    from mediapipe.tasks.python import BaseOptions, vision

    options = vision.FaceLandmarkerOptions(
        base_options=BaseOptions(
            model_asset_path=str(models_dir() / LANDMARKER_FILE), delegate=BaseOptions.Delegate.CPU
        ),
        running_mode=vision.RunningMode.IMAGE,
        num_faces=1,
    )
    return vision.FaceLandmarker.create_from_options(options)


def _mp_image(rgb_u8: np.ndarray) -> Any:
    import mediapipe as mp

    return mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb_u8))


def segment_categories(rgb_u8: np.ndarray) -> np.ndarray:
    """Category map (HxW uint8) at the resolution of the input."""
    result = _segmenter().segment(_mp_image(rgb_u8))
    return np.array(result.category_mask.numpy_view(), dtype=np.uint8).reshape(rgb_u8.shape[:2])


def face_landmarks(rgb_u8: np.ndarray) -> np.ndarray | None:
    """(478, 2) landmarks in pixels, or None when no face is found."""
    result = _landmarker().detect(_mp_image(rgb_u8))
    if not result.face_landmarks:
        return None
    height, width = rgb_u8.shape[:2]
    return np.array([[p.x * width, p.y * height] for p in result.face_landmarks[0]], dtype=np.float64)


@lru_cache(maxsize=1)
def lpips_model() -> Any:
    import lpips
    import torch

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = lpips.LPIPS(net="alex", verbose=False)
    model.eval()
    for parameter in model.parameters():
        parameter.requires_grad_(False)
    torch.set_grad_enabled(False)
    return model


def lpips_weight_files() -> dict[str, Path]:
    import lpips
    import torch

    return {
        "lpips_linear_alex.pth": Path(lpips.__file__).parent / "weights" / "v0.1" / "alex.pth",
        ALEXNET_WEIGHTS_FILE: Path(torch.hub.get_dir()) / "checkpoints" / ALEXNET_WEIGHTS_FILE,
    }


def model_hashes() -> dict[str, str | None]:
    """sha256 of every model file used. Call after lpips_model() so the AlexNet weights are cached."""
    files = {
        SEGMENTER_FILE: models_dir() / SEGMENTER_FILE,
        LANDMARKER_FILE: models_dir() / LANDMARKER_FILE,
        **lpips_weight_files(),
    }
    return {name: (sha256_file(path) if path.is_file() else None) for name, path in sorted(files.items())}
