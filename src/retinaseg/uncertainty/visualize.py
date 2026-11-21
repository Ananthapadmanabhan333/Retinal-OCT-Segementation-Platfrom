"""Uncertainty visualisations (contain research-only images -> git-ignored output dirs).

Per selected B-scan: original | predicted segmentation | uncertainty heatmap | overlay |
side-by-side reference vs prediction (with errors), plus the per-A-scan uncertainty
profile. Every figure carries the model-confidence disclaimer.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import matplotlib as mpl

mpl.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import torch

from retinaseg import RUO_NOTICE
from retinaseg.config.schemas import ExperimentConfig
from retinaseg.data.reporting import BAND_COLOURS
from retinaseg.training.data import SplitTensors
from retinaseg.uncertainty.mc_dropout import mc_predict

DISCLAIMER = (
    "Heatmap = MODEL uncertainty (MC-dropout predictive entropy), not clinical certainty. "
    "Low values do not mean the anatomy or any clinical conclusion is certain."
)


def _colour(labels: np.ndarray[Any, Any]) -> np.ndarray[Any, Any]:
    rgb = np.zeros((*labels.shape, 3), dtype=np.uint8)
    for value, colour in enumerate(BAND_COLOURS):
        rgb[labels == value] = colour
    rgb[labels == 255] = (128, 128, 128)
    return rgb


def _select(rows: list[dict[str, Any]], n: int) -> list[int]:
    """Most uncertain, least uncertain, then round-robin over diagnosis groups."""
    if n <= 0 or not rows:
        return []
    order = np.argsort([r["entropy"]["retina_mean"] for r in rows])
    chosen = [int(order[-1]), int(order[0])]
    groups = sorted({r["diagnosis"] for r in rows})
    k = 0
    while len(chosen) < min(n, len(rows)) and k < len(rows):
        for g in groups:
            candidates = [i for i, r in enumerate(rows) if r["diagnosis"] == g and i not in chosen]
            if candidates and len(chosen) < n:
                chosen.append(candidates[len(candidates) // 2])
        k += 1
    return chosen[:n]


@torch.no_grad()
def save_uncertainty_figures(
    model: torch.nn.Module,
    data: SplitTensors,
    rows: list[dict[str, Any]],
    out_dir: Path,
    n_samples: int,
    seed: int,
    cfg: ExperimentConfig,
    factor: int,
    n_figures: int,
) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    device = next(model.parameters()).device
    paths = []
    for rank, i in enumerate(_select(rows, n_figures)):
        x = data.images[i : i + 1].float().unsqueeze(1).to(device)
        mc = mc_predict(
            model, x, n_samples, seed=seed + i, amp=cfg.training.amp, downsample_factor=factor
        )
        image = data.images[i].float().numpy()
        pred = mc.prediction[0].cpu().numpy().astype(np.uint8)
        ent = mc.normalised()["entropy"][0].cpu().numpy()
        g = int(torch.nonzero(data.available[i]).flatten()[0])
        ref = data.labels[i, g].numpy()
        err = (pred != ref) & (ref != 255)

        fig = plt.figure(figsize=(20, 9))
        grid = fig.add_gridspec(2, 5, height_ratios=[3, 1])
        axes = [fig.add_subplot(grid[0, k]) for k in range(5)]
        axes[0].imshow(image, cmap="gray")
        axes[0].set_title("Original OCT B-scan")
        axes[1].imshow(_colour(pred))
        axes[1].set_title(f"Prediction (mean of {n_samples} MC passes)")
        hm = axes[2].imshow(ent, cmap="inferno", vmin=0, vmax=1)
        axes[2].set_title("Uncertainty: normalised entropy")
        fig.colorbar(hm, ax=axes[2], fraction=0.046)
        axes[3].imshow(image, cmap="gray")
        axes[3].imshow(np.ma.masked_less(ent, 0.05), cmap="inferno", vmin=0, vmax=1, alpha=0.65)
        axes[3].set_title("Overlay (entropy >= 0.05 shown)")
        side = np.concatenate(
            [_colour(ref), np.full((ref.shape[0], 6, 3), 255, np.uint8), _colour(pred)], axis=1
        )
        axes[4].imshow(side)
        ys, xs = np.nonzero(err)
        axes[4].scatter(xs + ref.shape[1] + 6, ys, s=0.3, c="red", alpha=0.6)
        axes[4].set_title(f"Reference ({data.slots[g]}) | prediction; red = disagreement")
        for ax in axes:
            ax.axis("off")
        prof = fig.add_subplot(grid[1, :])
        profile = [np.nan if v is None else v for v in rows[i]["entropy_column_profile"]]
        prof.plot(profile, color="tab:orange")
        prof.set(
            xlim=(0, len(profile)),
            ylim=(0, max(0.05, np.nanmax(profile) * 1.1) if np.isfinite(np.nanmax(profile)) else 1),
            xlabel="A-scan (column)",
            ylabel="mean entropy in retina",
        )
        prof.set_title("Region-level: per-A-scan mean uncertainty inside the predicted retina")
        r = rows[i]
        fig.suptitle(
            f"{r['image_id']} ({r['diagnosis']}) - retina mean entropy "
            f"{r['entropy']['retina_mean']:.4f}, "
            f"Dice fg {r['dice_fg']:.4f}\n{DISCLAIMER}\n{RUO_NOTICE}",
            fontsize=9,
        )
        fig.tight_layout()
        path = out_dir / f"uncertainty_{rank:02d}.png"
        fig.savefig(path, dpi=90)
        plt.close(fig)
        paths.append(path)
    return paths
