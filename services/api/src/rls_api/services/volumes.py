"""Volume I/O with exact spatial metadata (SimpleITK) and label transport encoding.

Array convention (matches the engine): ``(n_bscans, rows=axial, cols=lateral)``.
SimpleITK arrays are (z, y, x), so a 2D B-scan file becomes a 1-slice volume.

Transport encoding for label volumes exchanged with clients (ADR-0017):
``stored = band + 1`` and ``0 = unlabelled``. Decoding maps 0 -> IGNORE (255).
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
import SimpleITK as sitk  # noqa: N813

IGNORE = 255
ALLOWED_PIXEL_TYPES = {"uint8", "uint16", "int16", "float32", "float64"}


class VolumeError(ValueError):
    """The uploaded file is not a usable OCT volume."""


def geometry_of(image: sitk.Image) -> dict[str, Any]:
    if image.GetDimension() == 2:
        sp, org, d = image.GetSpacing(), image.GetOrigin(), image.GetDirection()
        spacing, origin = [*sp, 1.0], [*org, 0.0]
        direction = [d[0], d[1], 0.0, d[2], d[3], 0.0, 0.0, 0.0, 1.0]
        size = [*image.GetSize(), 1]
    else:
        spacing, origin = list(image.GetSpacing()), list(image.GetOrigin())
        direction, size = list(image.GetDirection()), list(image.GetSize())
    return {
        "size_xyz": [int(v) for v in size],
        "spacing_xyz": [float(v) for v in spacing],
        "origin_xyz": [float(v) for v in origin],
        "direction": [float(v) for v in direction],
        "calibration_verified": False,
        "note": (
            "Geometry copied from the uploaded file; "
            "spacing is not verified for micrometre measurements."
        ),
    }


MAX_VOXELS = 512 * 1024 * 1024  # decoded-size budget (about 1 GiB at 16 bit)


def read_volume(path: Path) -> tuple[npt.NDArray[Any], dict[str, Any], str]:
    """Read a scalar 2D/3D image -> (array (Z, H, W), geometry, dtype).

    The header is read first and the decoded size checked against a budget, so a small
    compressed file cannot expand into an out-of-memory condition (decompression bomb).
    """
    try:
        reader = sitk.ImageFileReader()
        reader.SetFileName(str(path))
        reader.ReadImageInformation()
        size = reader.GetSize()
        voxels = 1
        for n in size:
            voxels *= int(n)
        voxels *= int(reader.GetNumberOfComponents())
        if voxels > MAX_VOXELS:
            raise VolumeError(f"image too large when decoded ({voxels} voxels > {MAX_VOXELS})")
        image = reader.Execute()
    except RuntimeError as exc:
        raise VolumeError(f"unreadable image ({str(exc).splitlines()[0][:120]})") from exc
    if image.GetNumberOfComponentsPerPixel() != 1:
        raise VolumeError("only single-channel (greyscale) images are supported")
    if image.GetDimension() not in (2, 3):
        raise VolumeError(f"expected 2D or 3D image, got {image.GetDimension()}D")
    array = sitk.GetArrayFromImage(image)
    if array.ndim == 2:
        array = array[None]
    dtype = str(array.dtype)
    if dtype not in ALLOWED_PIXEL_TYPES:
        raise VolumeError(f"pixel type {dtype} not supported")
    if min(array.shape[1:]) < 16:
        raise VolumeError(f"B-scan too small: {array.shape[1:]}")
    return array, geometry_of(image), dtype


def write_volume(array: npt.NDArray[Any], geometry: dict[str, Any], path: Path) -> None:
    """Write (Z, H, W) with exactly the given geometry as compressed NRRD."""
    image = sitk.GetImageFromArray(array)
    image.SetSpacing(geometry["spacing_xyz"])
    image.SetOrigin(geometry["origin_xyz"])
    image.SetDirection(geometry["direction"])
    sitk.WriteImage(image, str(path), useCompression=True)


def same_geometry(a: dict[str, Any], b: dict[str, Any], tol: float = 1e-4) -> list[str]:
    """Differences between two geometries (empty list = identical within tolerance)."""
    problems = []
    if a["size_xyz"] != b["size_xyz"]:
        problems.append(f"size {b['size_xyz']} != {a['size_xyz']}")
    for key in ("spacing_xyz", "origin_xyz", "direction"):
        if any(
            not math.isclose(x, y, rel_tol=tol, abs_tol=tol)
            for x, y in zip(a[key], b[key], strict=True)
        ):
            problems.append(f"{key} differs")
    return problems


def encode_labels(bands: npt.NDArray[np.uint8]) -> npt.NDArray[np.uint8]:
    out = bands.astype(np.int16) + 1
    out[bands == IGNORE] = 0
    return out.astype(np.uint8)


def decode_labels(stored: npt.NDArray[Any], n_bands: int) -> npt.NDArray[np.uint8]:
    values = set(np.unique(stored).tolist())
    bad = values - set(range(n_bands + 1))
    if bad:
        raise VolumeError(
            f"label values {sorted(bad)[:5]} outside 0..{n_bands} (encoding: band+1, 0=unlabelled)"
        )
    out = stored.astype(np.int16) - 1
    out[stored == 0] = IGNORE
    return out.astype(np.uint8)
