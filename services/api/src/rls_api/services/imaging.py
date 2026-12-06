"""Server-side image processing for the browser: decoded-volume cache and PNG rendering.

Browsers cannot read NRRD/NIfTI, so the API renders single B-scans:
* intensity: per-B-scan percentile window (0.5..99.5 %) to 8-bit grey;
* labels: transport values (band + 1, 0 = unlabelled) as 8-bit grey, coloured client-side;
* uncertainty: normalised 0..1 scores quantised to 0..255 (client applies the colour map).
"""

from __future__ import annotations

import io
import threading
from collections import OrderedDict
from collections.abc import Callable
from typing import Any

import numpy as np
import numpy.typing as npt
from PIL import Image as PILImage

Array = npt.NDArray[Any]


class VolumeCache:
    """Small LRU of decoded volumes keyed by content hash (immutable content -> safe cache)."""

    def __init__(self, max_bytes: int = 1536 * 2**20) -> None:
        self.max_bytes = max_bytes
        self._items: OrderedDict[str, Array] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: str, loader: Callable[[], Array]) -> Array:
        with self._lock:
            if key in self._items:
                self._items.move_to_end(key)
                return self._items[key]
        value = loader()
        with self._lock:
            self._items[key] = value
            self._items.move_to_end(key)
            while (
                sum(v.nbytes for v in self._items.values()) > self.max_bytes
                and len(self._items) > 1
            ):
                self._items.popitem(last=False)
        return value


def png_bytes(array: npt.NDArray[np.uint8]) -> bytes:
    buffer = io.BytesIO()
    PILImage.fromarray(array, mode="L").save(buffer, format="PNG", optimize=False, compress_level=3)
    return buffer.getvalue()


def window_intensity(
    bscan: Array, low_pct: float = 0.5, high_pct: float = 99.5
) -> npt.NDArray[np.uint8]:
    data = bscan.astype(np.float32)
    lo, hi = np.percentile(data, [low_pct, high_pct])
    if not np.isfinite(lo) or not np.isfinite(hi) or hi <= lo:
        return np.zeros(data.shape, np.uint8)
    out: npt.NDArray[np.uint8] = np.clip((data - lo) * (255.0 / (hi - lo)), 0, 255).astype(np.uint8)
    return out


def quantise_unit(values: Array) -> npt.NDArray[np.uint8]:
    scaled = np.clip(np.rint(np.nan_to_num(values.astype(np.float32)) * 255.0), 0, 255)
    out: npt.NDArray[np.uint8] = scaled.astype(np.uint8)
    return out


def histogram(values: Array, bins: int = 20) -> dict[str, list[float]]:
    counts, edges = np.histogram(np.clip(values, 0, 1), bins=bins, range=(0.0, 1.0))
    return {"counts": [int(c) for c in counts], "edges": [round(float(e), 4) for e in edges]}
