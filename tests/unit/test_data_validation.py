"""Image-quality and annotation validation tests."""

from __future__ import annotations

import numpy as np
from fixtures.synthetic_oct5k import native_boundaries, phantom

from retinaseg.data.loaders import BoundaryAnnotation
from retinaseg.data.validation import (
    assess_image,
    inter_grader_distances,
    mask_agreement,
    validate_boundaries,
    validate_label_mask,
)

NAMES = ("A", "B", "C")


def test_good_phantom_passes_quality() -> None:
    q = assess_image(phantom(native_boundaries(1, 0), 1))
    assert q.passed, q.flags
    assert q.metrics["height"] == 512


def test_quality_flags() -> None:
    assert "constant_image" in assess_image(np.full((64, 64), 7, np.uint8)).flags
    sat = np.full((64, 64), 255, np.uint8)
    sat[0, 0] = 0
    assert "saturation" in assess_image(sat).flags
    low = np.random.default_rng(0).integers(100, 105, (64, 64), dtype=np.uint8)
    assert "low_dynamic_range" in assess_image(low).flags
    blank = phantom(native_boundaries(1, 0), 1)
    blank[:, :100] = 0
    assert "blank_columns" in assess_image(blank).flags
    assert (
        "unexpected_dtype:float64" in assess_image(np.random.default_rng(1).random((32, 32))).flags
    )
    assert assess_image(np.zeros((2, 2, 2), np.uint8)).flags == ("not_2d",)


def _ann(y: np.ndarray, h: int = 100) -> BoundaryAnnotation:
    return BoundaryAnnotation(
        names=NAMES, y=y.astype(float), space_height=h, space_width=y.shape[1]
    )


def test_validate_boundaries_clean() -> None:
    v = validate_boundaries(_ann(np.array([[10, 10], [20, 20], [30, 30]])), NAMES)
    assert v.passed
    assert v.max_crossing_px == 0.0


def test_validate_boundaries_detects_problems() -> None:
    y = np.array([[10, 10, 10, 10], [20, 5, 10, 20], [30, 30, np.nan, 150]], dtype=float)
    v = validate_boundaries(_ann(y), NAMES)
    assert v.crossing_columns == 1 and v.max_crossing_px == 5.0
    assert v.missing_values == 1 and v.missing_columns == 1
    assert v.out_of_bounds_values == 1
    assert v.zero_thickness_columns["A/B"] == 1
    assert set(v.flags) == {"boundary_crossing", "missing_values", "out_of_bounds"}
    assert "unexpected_boundary_names" in validate_boundaries(_ann(y), ("X", "Y", "Z")).flags


def test_label_mask_checks() -> None:
    good = np.array([[0, 0], [1, 1], [2, 2]], np.uint8)
    assert validate_label_mask(good, frozenset({0, 1, 2})) == ()
    bad = np.array([[0, 2], [1, 1], [9, 0]], np.uint8)
    flags = validate_label_mask(bad, frozenset({0, 1, 2}))
    assert any(f.startswith("unexpected_values") for f in flags)
    assert "non_monotonic_bands" in flags
    assert mask_agreement(good, good) == 1.0


def test_inter_grader_distances() -> None:
    a = _ann(np.array([[10, 10], [20, 20], [30, 30]]))
    b = _ann(np.array([[12, 10], [20, 24], [30, 30]]))
    d = inter_grader_distances({"g1": a, "g2": b})
    assert d == {"g1|g2": {"A": 1.0, "B": 2.0, "C": 0.0}}


def test_degenerate_placeholder_annotation_is_flagged() -> None:
    y = np.zeros((3, 10))
    y[2] = 95.0  # last boundary near the bottom border, others pinned at row 0
    v = validate_boundaries(_ann(y), NAMES)
    assert "degenerate_boundary" in v.flags
    assert v.max_border_fraction == 1.0
    ok = validate_boundaries(
        _ann(np.array([[0, 10, 10, 10], [20, 20, 20, 20], [30, 30, 30, 30]])), NAMES
    )
    assert "degenerate_boundary" not in ok.flags  # a few border columns are tolerated
    assert ok.max_border_fraction == 0.25
