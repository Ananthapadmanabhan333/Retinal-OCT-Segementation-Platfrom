"""Pure-numpy helpers for layer segments, label transport encoding and region statistics.

No Slicer imports, so this module is unit-tested outside Slicer as well.

Transport encoding (ADR-0017): a label volume exchanged with the server stores
``band + 1``; ``0`` means *unlabelled* (the server maps it to IGNORE). A pixel covered by
no segment is therefore exported as unlabelled, never silently assigned to a band.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

import numpy as np

# Display colours (RGB 0..1) per band id. Engineering choice for legibility, not a
# clinical convention. Unknown ids fall back to a fixed palette.
COLOURS: dict[str, tuple[float, float, float]] = {
    "vitreous": (0.35, 0.35, 0.35),
    "ilm_opl": (0.95, 0.75, 0.10),
    "opl_isos": (0.20, 0.70, 0.30),
    "os": (0.20, 0.55, 0.95),
    "rpe": (0.90, 0.25, 0.20),
    "sub_rpe": (0.55, 0.30, 0.70),
}
FALLBACK = [(0.9, 0.6, 0.0), (0.0, 0.6, 0.9), (0.6, 0.9, 0.0), (0.9, 0.0, 0.6)]
# Background-like bands are hidden by default so the retina is visible.
HIDDEN_BY_DEFAULT = {"vitreous", "sub_rpe"}
NAMES: dict[str, str] = {
    "vitreous": "Vitreous (above ILM)",
    "ilm_opl": "ILM to OPL (RNFL..INL)",
    "opl_isos": "OPL to IS/OS (OPL, ONL, IS)",
    "os": "Photoreceptor outer segments",
    "rpe": "RPE (to Bruch's membrane)",
    "sub_rpe": "Below RPE",
}
SEGMENT_PREFIX = "rls_band_"


class SegmentSpec:
    __slots__ = ("band", "band_id", "colour", "name", "segment_id", "visible")

    def __init__(
        self, band: int, band_id: str, name: str, colour: tuple[float, float, float], visible: bool
    ) -> None:
        self.band, self.band_id, self.name = band, band_id, name
        self.colour, self.visible = colour, visible
        self.segment_id = f"{SEGMENT_PREFIX}{band}_{band_id}"

    def __repr__(self) -> str:
        return f"SegmentSpec({self.band}, {self.band_id!r})"


def segment_specs(label_mapping: Mapping[Any, str]) -> list[SegmentSpec]:
    """Segment definitions from the model's label mapping ``{band: band_id}``."""
    specs = []
    for i, (band, band_id) in enumerate(sorted((int(k), str(v)) for k, v in label_mapping.items())):
        specs.append(
            SegmentSpec(
                band,
                band_id,
                f"{band}: {NAMES.get(band_id, band_id)}",
                COLOURS.get(band_id, FALLBACK[i % len(FALLBACK)]),
                band_id not in HIDDEN_BY_DEFAULT,
            )
        )
    return specs


def band_of_segment(segment_id: str) -> int | None:
    """Band index encoded in a segment id created by :func:`segment_specs` (else None)."""
    if not segment_id.startswith(SEGMENT_PREFIX):
        return None
    head = segment_id[len(SEGMENT_PREFIX) :].split("_", 1)[0]
    return int(head) if head.isdigit() else None


def masks_from_encoded(encoded: np.ndarray, bands: Iterable[int]) -> dict[int, np.ndarray]:
    """Boolean mask per band from a transport-encoded volume."""
    return {b: encoded == (b + 1) for b in bands}


def encode_from_masks(
    masks: Mapping[int, np.ndarray], shape: Sequence[int], n_bands: int
) -> tuple[np.ndarray, int]:
    """Compose per-band masks into one transport-encoded volume.

    Returns ``(encoded uint8, overlap_pixels)``. Overlapping pixels (covered by more than
    one segment) are set to *unlabelled* (0) rather than resolved arbitrarily, and counted
    so the user can be warned.
    """
    encoded = np.zeros(tuple(shape), np.uint8)
    coverage = np.zeros(tuple(shape), np.uint8)
    for band, mask in masks.items():
        if not 0 <= band < n_bands:
            raise ValueError(f"band {band} outside 0..{n_bands - 1}")
        m = np.asarray(mask, bool)
        if m.shape != tuple(shape):
            raise ValueError(f"mask for band {band} has shape {m.shape}, expected {tuple(shape)}")
        encoded[m] = band + 1
        coverage += m
    overlap = coverage > 1
    encoded[overlap] = 0
    return encoded, int(overlap.sum())


def ijk_box_from_ras(
    ras_min: Sequence[float],
    ras_max: Sequence[float],
    ras_to_ijk: np.ndarray,
    shape_kji: Sequence[int],
) -> tuple[slice, slice, slice] | None:
    """Array slices ``(k, j, i)`` covering an axis-aligned RAS box (None if outside)."""
    corners = np.array(
        [
            [x, y, z, 1.0]
            for x in (ras_min[0], ras_max[0])
            for y in (ras_min[1], ras_max[1])
            for z in (ras_min[2], ras_max[2])
        ]
    )
    ijk = (np.asarray(ras_to_ijk, float) @ corners.T).T[:, :3]
    lo = np.floor(ijk.min(axis=0) + 0.5).astype(int)
    hi = np.floor(ijk.max(axis=0) + 0.5).astype(int) + 1
    size_ijk = np.array([shape_kji[2], shape_kji[1], shape_kji[0]])
    lo, hi = np.clip(lo, 0, size_ijk), np.clip(hi, 0, size_ijk)
    if np.any(hi <= lo):
        return None
    return (slice(lo[2], hi[2]), slice(lo[1], hi[1]), slice(lo[0], hi[0]))


def region_stats(
    encoded: np.ndarray,
    box: tuple[slice, slice, slice],
    label_mapping: Mapping[Any, str],
    entropy: np.ndarray | None = None,
) -> dict[str, Any]:
    """Pixel counts per band (and entropy summary) inside an array box."""
    sub = encoded[box]
    out: dict[str, Any] = {
        "box_kji": [[s.start, s.stop] for s in box],
        "pixels": int(sub.size),
        "unlabelled_pixels": int(np.sum(sub == 0)),
        "band_pixels": {
            str(v): int(np.sum(sub == int(k) + 1))
            for k, v in sorted(((int(k), v) for k, v in label_mapping.items()))
        },
    }
    if entropy is not None:
        e = entropy[box].astype(np.float64)
        retina = sub > 0
        out["entropy_mean"] = float(e.mean()) if e.size else float("nan")
        out["entropy_p95"] = float(np.percentile(e, 95)) if e.size else float("nan")
        out["entropy_max"] = float(e.max()) if e.size else float("nan")
        out["entropy_mean_labelled"] = float(e[retina].mean()) if retina.any() else float("nan")
    return out


def change_summary(before: np.ndarray, after: np.ndarray) -> dict[str, Any]:
    """How much an edited label volume differs from its parent (for the annotation note)."""
    if before.shape != after.shape:
        raise ValueError("shapes differ")
    changed = before != after
    per_bscan = changed.reshape(changed.shape[0], -1).sum(axis=1)
    return {
        "changed_pixels": int(changed.sum()),
        "changed_fraction": float(changed.mean()) if changed.size else 0.0,
        "edited_bscans": [int(i) for i in np.nonzero(per_bscan)[0]],
    }
