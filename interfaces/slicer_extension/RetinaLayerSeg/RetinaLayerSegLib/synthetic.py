"""Synthetic OCT-like phantom for functional testing (no patient data, no real labels).

The phantom is a stack of smooth, noisy intensity bands loosely shaped like a retina. It
exists only to exercise software paths (load, upload, overlay, edit, export) before any
real clinical data is used. Its band geometry is *phantom geometry*: it must never be
uploaded or described as a ground-truth annotation, and model output on it is
meaningless (the phantom is far outside the training distribution).

Spacing is nominal and arbitrary (not a device calibration).
"""

from __future__ import annotations

from typing import Any

import numpy as np

SYNTHETIC_SPACING_XYZ_MM = (0.0115, 0.0039, 0.12)  # lateral, axial, between B-scans
SYNTHETIC_ORIGIN_XYZ_MM = (-1.5, -0.5, -0.24)
# Mean intensity per phantom band, top to bottom (6 bands).
BAND_INTENSITY = (12.0, 125.0, 70.0, 105.0, 210.0, 55.0)


def phantom(
    n_bscans: int = 4, rows: int = 256, cols: int = 256, seed: int = 0
) -> tuple[np.ndarray, np.ndarray, dict[str, Any]]:
    """Return ``(image uint8 (Z,H,W), phantom_bands uint8 (Z,H,W), info)``."""
    if rows < 64 or cols < 32 or n_bscans < 1:
        raise ValueError("phantom needs rows >= 64, cols >= 32, n_bscans >= 1")
    rng = np.random.default_rng(seed)
    x = np.linspace(-1.0, 1.0, cols)
    r = np.arange(rows)[:, None]
    image = np.empty((n_bscans, rows, cols), np.uint8)
    bands = np.empty((n_bscans, rows, cols), np.uint8)
    for z in range(n_bscans):
        tilt = 0.03 * (z - n_bscans / 2) / max(n_bscans, 1)
        dip = 0.10 * np.exp(-((x / 0.25) ** 2))  # fovea-like dip in the inner layers
        top = rows * (0.25 + tilt * x + 0.02 * np.sin(3 * x + z))
        thick = rows * np.array([0.14, 0.12, 0.05, 0.04])
        b1 = top
        b2 = b1 + thick[0] * (1 - 3 * dip)
        b3 = b2 + thick[1]
        b4 = b3 + thick[2]
        b5 = b4 + thick[3]
        boundaries = np.stack([b1, b2, b3, b4, b5])  # (5, cols)
        label = (r >= boundaries[:, None, :]).sum(axis=0).astype(np.uint8)  # 0..5
        mean = np.asarray(BAND_INTENSITY)[label]
        speckle = rng.gamma(shape=4.0, scale=0.25, size=mean.shape)  # mean 1
        img = np.clip(mean * speckle + rng.normal(0, 4, mean.shape), 0, 255)
        image[z] = img.astype(np.uint8)
        bands[z] = label
    info = {
        "synthetic": True,
        "kind": "phantom",
        "spacing_xyz_mm": list(SYNTHETIC_SPACING_XYZ_MM),
        "origin_xyz_mm": list(SYNTHETIC_ORIGIN_XYZ_MM),
        "seed": seed,
        "note": "Synthetic phantom. Not patient data; phantom bands are NOT annotations.",
    }
    return image, bands, info
