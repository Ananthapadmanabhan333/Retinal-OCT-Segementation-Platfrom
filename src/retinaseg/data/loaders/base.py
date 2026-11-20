"""Loader types and the annotation-format registry.

Annotation formats are registered by name so new datasets add a loader module instead
of changing the pipeline (task: "multiple annotation formats through modular loaders").
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TypeVar

import numpy as np
import numpy.typing as npt

FloatArray = npt.NDArray[np.float64]
LabelArray = npt.NDArray[np.uint8]


class LoaderError(ValueError):
    """A file could not be read as the requested format."""


@dataclass(frozen=True)
class BoundaryAnnotation:
    """Layer boundaries as one depth value per column.

    ``y[k, x]`` is the row position of boundary ``k`` at column ``x`` in the pixel space
    ``(space_height, space_width)`` the annotation was drawn in. NaN = not annotated.
    Boundaries are listed top (inner) to bottom (outer).
    """

    names: tuple[str, ...]
    y: FloatArray
    space_height: int
    space_width: int

    def __post_init__(self) -> None:
        if self.y.ndim != 2 or self.y.shape != (len(self.names), self.space_width):
            raise LoaderError(
                f"boundary array shape {self.y.shape} != ({len(self.names)}, {self.space_width})"
            )


@dataclass(frozen=True)
class LabelMask:
    """Integer band/class labels per pixel, in the annotation's own pixel space."""

    labels: LabelArray

    @property
    def space_height(self) -> int:
        return int(self.labels.shape[0])

    @property
    def space_width(self) -> int:
        return int(self.labels.shape[1])


Annotation = BoundaryAnnotation | LabelMask
AnnotationLoader = Callable[..., Annotation]
_F = TypeVar("_F", bound=AnnotationLoader)

_ANNOTATION_LOADERS: dict[str, AnnotationLoader] = {}


def register_annotation_loader(name: str) -> Callable[[_F], _F]:
    """Register a loader under ``name``; the decorated function keeps its own signature."""

    def decorator(func: _F) -> _F:
        if name in _ANNOTATION_LOADERS:
            raise ValueError(f"annotation format {name!r} already registered")
        _ANNOTATION_LOADERS[name] = func
        return func

    return decorator


def annotation_formats() -> tuple[str, ...]:
    return tuple(sorted(_ANNOTATION_LOADERS))


def load_annotation(fmt: str, path: Path, **kwargs: object) -> Annotation:
    try:
        loader = _ANNOTATION_LOADERS[fmt]
    except KeyError as exc:
        raise LoaderError(f"unknown annotation format {fmt!r}; known: {annotation_formats()}") from exc
    return loader(path, **kwargs)
