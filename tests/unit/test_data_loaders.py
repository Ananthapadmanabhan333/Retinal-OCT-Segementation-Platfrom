"""Loader tests (synthetic files only)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
import tifffile
from PIL import Image

from retinaseg.data.loaders import (
    OCT5K_BOUNDARIES,
    BoundaryAnnotation,
    LabelMask,
    LoaderError,
    annotation_formats,
    load_annotation,
    load_bscan,
    register_annotation_loader,
)

HEADER = "x,ILM,OPL,IS-OS,IBRPE,OBRPE\n"


def _csv(tmp_path: Path, body: str, header: str = HEADER) -> Path:
    path = tmp_path / "b.csv"
    path.write_text(header + body, encoding="utf-8")
    return path


def test_registry_lists_formats() -> None:
    assert {"boundary_csv", "oct5k_boundary_csv", "label_png"} <= set(annotation_formats())


def test_unknown_format_rejected(tmp_path: Path) -> None:
    with pytest.raises(LoaderError, match="unknown annotation format"):
        load_annotation("nope", tmp_path / "x")


def test_duplicate_registration_rejected() -> None:
    with pytest.raises(ValueError, match="already registered"):
        register_annotation_loader("label_png")(lambda p: LabelMask(np.zeros((1, 1), np.uint8)))


def test_oct5k_csv_loads_with_nan_for_empty(tmp_path: Path) -> None:
    path = _csv(tmp_path, "0,10,20,30,35,40\n1,11,,31,36,nan\n")
    ann = load_annotation("oct5k_boundary_csv", path)
    assert isinstance(ann, BoundaryAnnotation)
    assert ann.names == OCT5K_BOUNDARIES
    assert ann.y.shape == (5, 2)
    assert (ann.space_height, ann.space_width) == (512, 2)
    assert np.isnan(ann.y[1, 1]) and np.isnan(ann.y[4, 1])
    assert ann.y[0, 1] == 11


def test_csv_with_wrong_header_rejected(tmp_path: Path) -> None:
    path = _csv(tmp_path, "0,1,2,3,4,5\n", header="x,A,B,C,D,E\n")
    with pytest.raises(LoaderError, match="expected"):
        load_annotation("oct5k_boundary_csv", path)


def test_csv_with_gap_in_x_rejected(tmp_path: Path) -> None:
    path = _csv(tmp_path, "0,1,2,3,4,5\n2,1,2,3,4,5\n")
    with pytest.raises(LoaderError, match="contiguous"):
        load_annotation("oct5k_boundary_csv", path)


def test_label_png_value_check(tmp_path: Path) -> None:
    path = tmp_path / "m.png"
    Image.fromarray(np.array([[0, 1], [5, 7]], np.uint8)).save(path)
    with pytest.raises(LoaderError, match="unexpected label values"):
        load_annotation("label_png", path, allowed_values=frozenset(range(6)))
    mask = load_annotation("label_png", path)
    assert isinstance(mask, LabelMask)
    assert mask.labels.dtype == np.uint8


def test_label_png_rejects_rgb(tmp_path: Path) -> None:
    path = tmp_path / "rgb.png"
    Image.fromarray(np.zeros((2, 2, 3), np.uint8)).save(path)
    with pytest.raises(LoaderError, match="single-channel"):
        load_annotation("label_png", path)


def test_load_bscan_preserves_shape_and_dtype(tmp_path: Path) -> None:
    arr = (np.arange(512 * 496) % 251).astype(np.uint8).reshape(512, 496)
    tifffile.imwrite(tmp_path / "a.TIFF", arr)
    out = load_bscan(tmp_path / "a.TIFF")
    assert out.shape == (512, 496)
    assert out.dtype == np.uint8
    assert np.array_equal(out, arr)


def test_load_bscan_accepts_grey_saved_as_rgb_and_rejects_colour(tmp_path: Path) -> None:
    grey = np.random.default_rng(0).integers(0, 255, (8, 6), dtype=np.uint8)
    Image.fromarray(np.stack([grey] * 3, -1)).save(tmp_path / "g.png")
    assert np.array_equal(load_bscan(tmp_path / "g.png"), grey)
    colour = np.stack([grey, grey // 2, grey], -1)
    Image.fromarray(colour).save(tmp_path / "c.png")
    with pytest.raises(LoaderError, match="colour"):
        load_bscan(tmp_path / "c.png")


def test_load_bscan_unsupported_suffix(tmp_path: Path) -> None:
    (tmp_path / "x.dat").write_bytes(b"0")
    with pytest.raises(LoaderError, match="unsupported"):
        load_bscan(tmp_path / "x.dat")


def test_boundary_annotation_shape_validated() -> None:
    with pytest.raises(LoaderError, match="shape"):
        BoundaryAnnotation(names=("A",), y=np.zeros((2, 3)), space_height=10, space_width=3)
