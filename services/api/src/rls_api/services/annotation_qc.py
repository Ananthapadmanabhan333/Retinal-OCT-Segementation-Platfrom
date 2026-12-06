"""Annotation analysis (ADR-0019): boundaries, quality checks, comparison, review regions.

All functions work on **transport-encoded** label volumes ``(Z, H, W)``: value = band + 1 and
0 = unlabelled. Rows run from the vitreous (top) to the choroid (bottom), so in an
anatomically ordered A-scan column the band index never decreases with depth.

Nothing here uses an uncertainty threshold. Uncertainty is only used to *rank* segments.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import numpy.typing as npt

QC_VERSION = "qc-v1"
Array = npt.NDArray[Any]


def _none_if_nan(values: Array) -> list[Any]:
    return [None if not np.isfinite(v) else round(float(v), 2) for v in values]


def boundaries(encoded: Array, n_bands: int) -> Array:
    """Boundary rows ``(Z, n_bands - 1, W)``: boundary j is the first row whose band is > j.

    NaN where the column has no pixel of band > j. Unlabelled pixels are ignored.
    """
    z, _, w = encoded.shape
    out = np.full((z, n_bands - 1, w), np.nan, np.float32)
    for j in range(n_bands - 1):
        below = encoded >= j + 2  # band >= j + 1
        has = below.any(axis=1)
        first = below.argmax(axis=1).astype(np.float32)
        first[~has] = np.nan
        out[:, j, :] = first
    return out


def boundaries_json(encoded: Array, n_bands: int, mapping: dict[str, str]) -> dict[str, Any]:
    """Per-B-scan boundary positions, for storage next to the label volume."""
    b = boundaries(encoded, n_bands)
    names = [
        f"{mapping.get(str(j), j)}|{mapping.get(str(j + 1), j + 1)}" for j in range(n_bands - 1)
    ]
    return {
        "format": "rls-boundaries-v1",
        "definition": (
            "boundary j = first row (0 = top) whose band index is greater than j; null = absent"
        ),
        "boundaries": names,
        "bscans": [[_none_if_nan(b[k, j]) for j in range(n_bands - 1)] for k in range(b.shape[0])],
    }


def order_violations(encoded: Array) -> Array:
    """``(Z, W)`` bool: columns where a labelled pixel has a lower band than one above it."""
    m = encoded.astype(np.int16)
    running = np.maximum.accumulate(np.where(m == 0, -1, m), axis=1)
    out: Array = np.asarray(((m > 0) & (m < running)).any(axis=1))
    return out


def fragmented_columns(encoded: Array, n_bands: int) -> Array:
    """``(Z, W)`` bool: columns where a band reappears after a *different labelled* band.

    Unlabelled gaps do not split a band here (they are reported as holes instead), so one
    defect is never counted twice.
    """
    m = encoded.astype(np.int16)
    rows = np.arange(m.shape[1])[None, :, None]
    last = np.maximum.accumulate(np.where(m > 0, rows, -1), axis=1)  # last labelled row at or above
    prev_idx = np.concatenate([np.full_like(last[:, :1, :], -1), last[:, :-1, :]], axis=1)
    above = np.take_along_axis(m, np.clip(prev_idx, 0, None), axis=1)
    prev_lab = np.where(prev_idx >= 0, above, -1)
    out = np.zeros((m.shape[0], m.shape[2]), bool)
    for v in range(1, n_bands + 1):
        starts = ((m == v) & (prev_lab != v)).sum(axis=1)
        out |= starts > 1
    return out


def retina_mask(encoded: Array, foreground: list[int]) -> Array:
    out: Array = np.isin(encoded, [b + 1 for b in foreground])
    return out


def unlabelled_inside_retina(encoded: Array, foreground: list[int]) -> Array:
    """``(Z, H, W)`` bool: unlabelled pixels between the first and last retina pixel of a column."""
    retina = retina_mask(encoded, foreground)
    has = retina.any(axis=1)
    rows = np.arange(encoded.shape[1])[None, :, None]
    top = np.where(has, retina.argmax(axis=1), 0)[:, None, :]
    bottom = np.where(has, encoded.shape[1] - 1 - retina[:, ::-1, :].argmax(axis=1), -1)[:, None, :]
    out: Array = (encoded == 0) & (rows >= top) & (rows <= bottom)
    return out


def _bscans(mask_zw: Array) -> list[int]:
    return [int(k) for k in np.nonzero(mask_zw.any(axis=1))[0]]


def quality_report(encoded: Array, n_bands: int, foreground: list[int]) -> dict[str, Any]:
    """Structural quality checks. Blocking issues are raised by the caller before storage."""
    warnings: list[dict[str, Any]] = []
    holes = unlabelled_inside_retina(encoded, foreground)
    if holes.any():
        warnings.append(
            {
                "code": "unlabelled_inside_retina",
                "count": int(holes.sum()),
                "bscans": _bscans(np.asarray(holes.any(axis=1))),
                "message": f"{int(holes.sum())} unlabelled pixels lie inside the retina",
            }
        )
    order = order_violations(encoded)
    if order.any():
        warnings.append(
            {
                "code": "layer_order",
                "count": int(order.sum()),
                "bscans": _bscans(order),
                "message": f"{int(order.sum())} A-scan columns have layers out of anatomical order",
            }
        )
    frag = fragmented_columns(encoded, n_bands)
    if frag.any():
        warnings.append(
            {
                "code": "fragmented_band",
                "count": int(frag.sum()),
                "bscans": _bscans(frag),
                "message": f"{int(frag.sum())} A-scan columns have a layer split into pieces",
            }
        )
    retina_any = retina_mask(encoded, foreground).any(axis=(1, 2))
    empty = [int(k) for k in np.nonzero(~retina_any)[0]]
    if empty:
        warnings.append(
            {
                "code": "no_retina",
                "count": len(empty),
                "bscans": empty,
                "message": f"{len(empty)} B-scans contain no retinal layer",
            }
        )
    return {
        "version": QC_VERSION,
        "blocking": [],
        "warnings": warnings,
        "stats": {
            "labelled_fraction": float(np.mean(encoded > 0)),
            "retina_pixels": int(retina_mask(encoded, foreground).sum()),
        },
    }


def blocking_issues(encoded: Array, n_bands: int) -> list[str]:
    issues = []
    values = set(np.unique(encoded).tolist())
    bad = values - set(range(n_bands + 1))
    if bad:
        issues.append(
            f"label values {sorted(bad)[:5]} outside 0..{n_bands} (band + 1, 0 = unlabelled)"
        )
    if not np.any(encoded > 0):
        issues.append("the annotation is empty (no labelled pixels)")
    return issues


def compare(parent: Array, child: Array, n_bands: int) -> dict[str, Any]:
    """Differences between a parent (e.g. the original prediction) and a corrected version."""
    if parent.shape != child.shape:
        raise ValueError(f"shape {child.shape} != {parent.shape}")
    changed = parent != child
    per_bscan = changed.reshape(changed.shape[0], -1).sum(axis=1)
    dice: dict[str, float | None] = {}
    for b in range(n_bands):
        a, c = parent == b + 1, child == b + 1
        denom = int(a.sum() + c.sum())
        dice[str(b)] = None if denom == 0 else round(2.0 * float((a & c).sum()) / denom, 6)
    bp, bc = boundaries(parent, n_bands), boundaries(child, n_bands)
    shift = np.abs(bp - bc)
    boundary_shift = []
    for j in range(n_bands - 1):
        s = shift[:, j, :]
        valid = np.isfinite(s)
        moved = valid & (s > 0)
        boundary_shift.append(
            {
                "boundary": j,
                "mean_px": round(float(s[valid].mean()), 4) if valid.any() else None,
                "max_px": round(float(s[valid].max()), 2) if valid.any() else None,
                "columns_moved": int(moved.sum()),
            }
        )
    return {
        "changed_pixels": int(changed.sum()),
        "changed_fraction": float(changed.mean()),
        "per_bscan_changed": {str(k): int(v) for k, v in enumerate(per_bscan) if v},
        "dice_per_band": dice,
        "boundary_shift": boundary_shift,
    }


def review_regions(
    encoded: Array,
    uncertainty: Array,
    n_bands: int,
    foreground: list[int],
    segment: int = 16,
    top: int = 10,
) -> dict[str, Any]:
    """Regions to review: deterministic anatomical findings plus an uncertainty *ranking*."""
    findings: list[dict[str, Any]] = []
    for kind, mask in (
        ("layer_order", order_violations(encoded)),
        ("fragmented_band", fragmented_columns(encoded, n_bands)),
    ):
        for k in np.nonzero(mask.any(axis=1))[0]:
            cols = np.nonzero(mask[k])[0]
            runs = np.split(cols, np.nonzero(np.diff(cols) > 1)[0] + 1)
            for run in runs:
                findings.append(
                    {
                        "kind": kind,
                        "bscan": int(k),
                        "x0": int(run[0]),
                        "x1": int(run[-1]) + 1,
                        "columns": len(run),
                    }
                )
    retina = retina_mask(encoded, foreground)
    z, h, w = encoded.shape
    ranked: list[dict[str, Any]] = []
    rows = np.arange(h)
    for zk in range(z):
        for x0 in range(0, w, segment):
            x1 = min(w, x0 + segment)
            r = retina[zk, :, x0:x1]
            if not r.any():
                continue
            score = float(uncertainty[zk, :, x0:x1][r].mean())
            ys = rows[r.any(axis=1)]
            ranked.append(
                {
                    "bscan": zk,
                    "x0": x0,
                    "x1": x1,
                    "y0": int(ys.min()),
                    "y1": int(ys.max()) + 1,
                    "score": round(score, 5),
                }
            )
    ranked.sort(key=lambda r: r["score"], reverse=True)
    return {
        "anatomical_findings": findings[:500],
        "anatomical_findings_total": len(findings),
        "uncertainty_ranking": ranked[:top],
        "segments_ranked": len(ranked),
        "segment_width_px": segment,
        "note": (
            "Anatomical findings are rule-based. The uncertainty list is a ranking of model "
            "uncertainty within this volume, not a validated threshold or clinical flag."
        ),
    }
