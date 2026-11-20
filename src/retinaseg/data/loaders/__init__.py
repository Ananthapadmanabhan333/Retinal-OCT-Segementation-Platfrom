"""Modular image and annotation loaders. Importing this package registers all formats."""

from __future__ import annotations

from retinaseg.data.loaders import formats as _formats  # noqa: F401 - registers loaders
from retinaseg.data.loaders.base import (
    Annotation,
    BoundaryAnnotation,
    LabelMask,
    LoaderError,
    annotation_formats,
    load_annotation,
    register_annotation_loader,
)
from retinaseg.data.loaders.formats import OCT5K_BOUNDARIES
from retinaseg.data.loaders.image import load_bscan

__all__ = [
    "OCT5K_BOUNDARIES",
    "Annotation",
    "BoundaryAnnotation",
    "LabelMask",
    "LoaderError",
    "annotation_formats",
    "load_annotation",
    "load_bscan",
    "register_annotation_loader",
]
