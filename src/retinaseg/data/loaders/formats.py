"""Concrete annotation-format loaders (registered on import)."""

from __future__ import annotations

import csv
import math
from pathlib import Path

import numpy as np
from PIL import Image

from retinaseg.data.loaders.base import (
    BoundaryAnnotation,
    LabelMask,
    LoaderError,
    register_annotation_loader,
)

OCT5K_BOUNDARIES: tuple[str, ...] = ("ILM", "OPL", "IS-OS", "IBRPE", "OBRPE")


@register_annotation_loader("boundary_csv")
def load_boundary_csv(
    path: Path,
    *,
    space_height: int,
    expected_names: tuple[str, ...] | None = None,
) -> BoundaryAnnotation:
    """CSV with an ``x`` column and one column per boundary (OCT5k layout).

    Empty cells and ``nan`` become NaN (missing). Columns must be 0..W-1 in order;
    a gap would silently shift every later value, so it is an error.
    """
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.reader(handle))
    if not rows or rows[0][:1] != ["x"]:
        raise LoaderError(f"{path.name}: first column must be 'x'")
    names = tuple(h.strip() for h in rows[0][1:])
    if expected_names is not None and names != expected_names:
        raise LoaderError(f"{path.name}: boundaries {names} != expected {expected_names}")
    body = rows[1:]
    xs = [int(r[0]) for r in body]
    if xs != list(range(len(xs))):
        raise LoaderError(f"{path.name}: x column is not contiguous 0..{len(xs) - 1}")
    y = np.full((len(names), len(body)), np.nan, dtype=np.float64)
    for col, row in enumerate(body):
        if len(row) != len(names) + 1:
            raise LoaderError(f"{path.name}: row {col} has {len(row)} fields")
        for k, cell in enumerate(row[1:]):
            text = cell.strip()
            if text and text.lower() != "nan":
                value = float(text)
                y[k, col] = value if math.isfinite(value) else np.nan
    return BoundaryAnnotation(names=names, y=y, space_height=space_height, space_width=len(body))


@register_annotation_loader("oct5k_boundary_csv")
def load_oct5k_boundary_csv(path: Path, *, space_height: int = 512) -> BoundaryAnnotation:
    """OCT5k manual/automatic boundary CSV (drawn in 512x512 resized space)."""
    return load_boundary_csv(path, space_height=space_height, expected_names=OCT5K_BOUNDARIES)


@register_annotation_loader("label_png")
def load_label_png(path: Path, *, allowed_values: frozenset[int] | None = None) -> LabelMask:
    """Single-channel integer label image (e.g. OCT5k grey masks, values 0..5)."""
    with Image.open(path) as im:
        if im.mode not in {"L", "P", "I;16", "I"}:
            raise LoaderError(f"{path.name}: label image mode {im.mode} is not single-channel")
        labels = np.asarray(im)
    if labels.max(initial=0) > 255:
        raise LoaderError(f"{path.name}: label values exceed 255")
    labels = labels.astype(np.uint8)
    if allowed_values is not None:
        unexpected = set(np.unique(labels).tolist()) - allowed_values
        if unexpected:
            raise LoaderError(f"{path.name}: unexpected label values {sorted(unexpected)}")
    return LabelMask(labels=labels)
