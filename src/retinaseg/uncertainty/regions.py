"""Region-level uncertainty scores derived from pixel-level maps.

Regions are defined by the model's *own* prediction (no reference needed at inference):
each predicted class (band), the retinal region (predicted foreground classes), a
boundary zone (pixels within ``margin`` rows of a predicted band transition), and the
per-A-scan (column) profile inside the retina.
"""

from __future__ import annotations

from typing import Any

import torch
import torch.nn.functional as F  # noqa: N812


def boundary_zone(prediction: torch.Tensor, margin: int = 2) -> torch.Tensor:
    """(H, W) bool mask of pixels within ``margin`` rows of a label change along A-scans."""
    change = torch.zeros_like(prediction, dtype=torch.bool)
    change[1:] |= prediction[1:] != prediction[:-1]
    if margin > 0:
        kernel = torch.ones(1, 1, 2 * margin + 1, 1, device=prediction.device)
        change = F.conv2d(change[None, None].float(), kernel, padding=(margin, 0))[0, 0] > 0
    return change


def region_scores(
    score: torch.Tensor,
    prediction: torch.Tensor,
    n_classes: int,
    foreground: list[int],
    margin: int = 2,
) -> dict[str, Any]:
    """Mean of a pixel score (H, W) over prediction-defined regions of one image."""
    out: dict[str, Any] = {"image_mean": float(score.mean())}
    for c in range(n_classes):
        mask = prediction == c
        out[f"class_{c}_mean"] = float(score[mask].mean()) if bool(mask.any()) else float("nan")
        out[f"class_{c}_pixels"] = int(mask.sum())
    retina = torch.zeros_like(prediction, dtype=torch.bool)
    for c in foreground:
        retina |= prediction == c
    out["retina_mean"] = float(score[retina].mean()) if bool(retina.any()) else float("nan")
    zone = boundary_zone(prediction, margin)
    out["boundary_zone_mean"] = float(score[zone].mean()) if bool(zone.any()) else float("nan")
    cols = retina.sum(dim=0)
    profile = torch.where(cols > 0, (score * retina).sum(dim=0) / cols.clamp_min(1), torch.nan)
    out["column_profile"] = [None if torch.isnan(v) else round(float(v), 6) for v in profile]
    finite = profile[~torch.isnan(profile)]
    out["column_max"] = float(finite.max()) if finite.numel() else float("nan")
    return out
