"""B-scan image loading. Native dimensions and dtype are preserved; nothing is resized."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import numpy.typing as npt
import tifffile
from PIL import Image

from retinaseg.data.loaders.base import LoaderError

_TIFF = {".tif", ".tiff"}
_PIL = {".png", ".jpg", ".jpeg", ".bmp"}


def load_bscan(path: Path) -> npt.NDArray[np.generic]:
    """Load one 2-D greyscale B-scan as ``(rows=axial, cols=lateral)``.

    RGB(A) files are accepted only if all colour channels are identical (a greyscale
    image saved as RGB); genuine colour images are rejected rather than silently
    converted, because channel mixing would change intensities.
    """
    suffix = path.suffix.lower()
    if suffix in _TIFF:
        array = np.asarray(tifffile.imread(path))
    elif suffix in _PIL:
        with Image.open(path) as im:
            array = np.asarray(im)
    else:
        raise LoaderError(f"unsupported image type: {path.suffix}")

    if array.ndim == 3:
        channels = array[..., :3]
        if not (np.array_equal(channels[..., 0], channels[..., 1])
                and np.array_equal(channels[..., 0], channels[..., 2])):
            raise LoaderError(f"{path.name}: colour image; expected greyscale B-scan")
        array = channels[..., 0]
    if array.ndim != 2:
        raise LoaderError(f"{path.name}: expected 2-D image, got shape {array.shape}")
    return array
