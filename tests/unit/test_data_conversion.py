"""Geometry conversion tests: native <-> resized mapping, rasterisation, ordering."""

from __future__ import annotations

import cv2
import numpy as np
from fixtures.synthetic_oct5k import NATIVE_H, NATIVE_W, native_boundaries, resized_boundaries

from retinaseg.data.conversion import (
    boundaries_to_labels,
    enforce_order,
    native_to_resized,
    rasterize,
    rescale_boundaries,
    resized_to_native,
)
from retinaseg.data.loaders import BoundaryAnnotation


def test_coordinate_maps_are_inverse() -> None:
    x = np.linspace(-0.5, 511.5, 50)
    assert np.allclose(native_to_resized(resized_to_native(x, 512, 496), 496, 512), x)


def test_mapping_matches_cv2_resize_pixel_centres() -> None:
    """A single bright native column must land where the mapping predicts after cv2.resize."""
    img = np.zeros((8, NATIVE_W), np.float32)
    img[:, 300] = 1.0
    resized = cv2.resize(img, (512, 8), interpolation=cv2.INTER_LINEAR)
    profile = resized[4]
    centroid = float((profile * np.arange(512)).sum() / profile.sum())
    assert abs(centroid - native_to_resized(np.array([300.0]), NATIVE_W, 512)[0]) < 0.05


def test_rescale_recovers_native_boundaries_within_quantisation() -> None:
    truth = native_boundaries(seed=3, bscan=1)
    stored = BoundaryAnnotation(
        names=("A", "B", "C", "D", "E"),
        y=resized_boundaries(truth),
        space_height=512,
        space_width=512,
    )
    native = rescale_boundaries(stored, NATIVE_H, NATIVE_W)
    assert native.y.shape == (5, NATIVE_W)
    # Integer rounding in 512-space (<= 0.5 px) scales by 512/512 axially.
    assert np.nanmax(np.abs(native.y - truth)) < 0.6


def test_rescale_keeps_missing_columns_missing() -> None:
    y = np.tile(np.arange(5, dtype=float)[:, None] * 10 + 100, (1, 512))
    y[2, 200:260] = np.nan
    native = rescale_boundaries(BoundaryAnnotation(tuple("ABCDE"), y, 512, 512), 512, 496)
    assert np.isnan(native.y[2]).sum() > 40
    assert not np.isnan(native.y[0]).any()


def test_rasterize_rule_and_missing_columns() -> None:
    y = np.array([[2.0, 2.0, np.nan], [4.0, 3.0, 1.0]])
    labels = rasterize(y, 6)
    assert labels[:, 0].tolist() == [0, 0, 1, 1, 2, 2]
    assert labels[:, 1].tolist() == [0, 0, 1, 2, 2, 2]
    assert (labels[:, 2] == 255).all()


def test_enforce_order_reports_corrected_columns() -> None:
    y = np.array([[10.0, 10.0], [12.0, 8.0], [15.0, 9.0]])
    result = enforce_order(y)
    assert result.corrected_columns.tolist() == [False, True]
    assert np.all(np.diff(result.y, axis=0) >= 0)


def test_boundaries_to_labels_native_shape_and_monotonic() -> None:
    truth = native_boundaries(seed=5, bscan=0)
    stored = BoundaryAnnotation(tuple("ABCDE"), resized_boundaries(truth), 512, 512)
    labels, corrected = boundaries_to_labels(stored, NATIVE_H, NATIVE_W)
    assert labels.shape == (NATIVE_H, NATIVE_W)
    assert not corrected.any()
    assert set(np.unique(labels).tolist()) <= set(range(6))
    assert np.all(np.diff(labels.astype(int), axis=0) >= 0)
    expected = rasterize(truth, NATIVE_H)
    assert np.mean(labels == expected) > 0.995
