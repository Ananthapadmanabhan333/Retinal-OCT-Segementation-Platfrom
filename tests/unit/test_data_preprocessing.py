"""Preprocessing tests: normalisation, native-size default, recorded resampling."""

from __future__ import annotations

import numpy as np
import pytest
from fixtures.synthetic_oct5k import (
    NATIVE_H,
    NATIVE_W,
    native_boundaries,
    phantom,
    resized_boundaries,
)
from pydantic import ValidationError

from retinaseg.data.loaders import BoundaryAnnotation
from retinaseg.data.preprocessing import PreprocessingConfig, normalize_intensity, preprocess
from retinaseg.data.schema import SpatialCalibration

CAL = SpatialCalibration(
    axial_um_per_px=4.0, lateral_um_per_px=12.0, source="unknown", verified=True
)


def _sample() -> tuple[np.ndarray, dict[str, BoundaryAnnotation]]:
    truth = native_boundaries(2, 0)
    ann = BoundaryAnnotation(tuple("ABCDE"), resized_boundaries(truth), 512, 512)
    return phantom(truth, 2), {"grading_1": ann}


@pytest.mark.parametrize("mode", ["none", "zscore", "minmax", "percentile"])
def test_normalization_modes(mode: str) -> None:
    img, _ = _sample()
    out, stats = normalize_intensity(img, PreprocessingConfig(normalization=mode))
    assert out.dtype == np.float32 and out.shape == img.shape
    if mode == "zscore":
        assert abs(float(out.mean())) < 1e-4 and abs(float(out.std()) - 1) < 1e-3
    if mode in {"minmax", "percentile"}:
        assert out.min() >= 0 and out.max() <= 1
    assert stats["input_max"] == float(img.max())


def test_constant_image_does_not_divide_by_zero() -> None:
    out, _ = normalize_intensity(
        np.full((4, 4), 9, np.uint8), PreprocessingConfig(normalization="zscore")
    )
    assert np.isfinite(out).all()


def test_default_preserves_native_geometry_and_calibration() -> None:
    img, gradings = _sample()
    s = preprocess(img, gradings, CAL, PreprocessingConfig())
    assert s.image.shape == (NATIVE_H, NATIVE_W)
    assert s.labels["grading_1"].shape == (NATIVE_H, NATIVE_W)
    assert s.calibration == CAL
    assert s.geometry.axial_factor == 1.0


def test_resize_updates_calibration_and_rasterises_at_target() -> None:
    img, gradings = _sample()
    s = preprocess(img, gradings, CAL, PreprocessingConfig(target_size=(256, 248)))
    assert s.image.shape == (256, 248)
    assert s.labels["grading_1"].shape == (256, 248)
    assert s.calibration.axial_um_per_px == pytest.approx(8.0)
    assert s.calibration.lateral_um_per_px == pytest.approx(24.0)
    assert "resampled" in s.calibration.note


def test_config_validation_and_hash() -> None:
    with pytest.raises(ValidationError):
        PreprocessingConfig(percentile_low=99, percentile_high=1)
    with pytest.raises(ValidationError):
        PreprocessingConfig(target_size=(8, 8))
    assert PreprocessingConfig().config_hash == PreprocessingConfig().config_hash
    assert (
        PreprocessingConfig().config_hash != PreprocessingConfig(normalization="zscore").config_hash
    )
