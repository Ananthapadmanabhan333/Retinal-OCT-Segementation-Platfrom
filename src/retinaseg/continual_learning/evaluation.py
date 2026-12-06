"""Per-image evaluation and paired champion-challenger comparison (ADR-0020 §4).

Per image: foreground Dice per class (averaged over that image's usable gradings, as in
training validation), and calibration counts of the softmax output (max-probability
confidence binned against pixel accuracy). Expected calibration error (ECE) is a property of
the *model's probabilities*; it says nothing about clinical certainty.

Comparisons are paired and clustered by volume: per-volume means of (candidate - champion),
with a percentile bootstrap over volumes, because B-scans of one volume are not independent.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import torch

from retinaseg.continual_learning.data import volume_of
from retinaseg.evaluation.metrics import confusion_counts, dice_iou, nanmean
from retinaseg.training.data import IGNORE_INDEX, SplitTensors


@dataclass
class ImageScores:
    image_id: str
    volume_id: str
    diagnosis: str
    dice: list[float]  # per class
    dice_fg: float
    ece: float


@dataclass
class EvalResult:
    rows: list[ImageScores] = field(default_factory=list)
    bins_conf: np.ndarray[Any, Any] | None = None
    bins_acc: np.ndarray[Any, Any] | None = None
    bins_n: np.ndarray[Any, Any] | None = None
    seconds: float = 0.0

    def summary(self, foreground: list[int]) -> dict[str, float]:
        if not self.rows:
            return {"n_images": 0.0}
        dice = np.asarray([r.dice for r in self.rows], dtype=np.float64)
        per = np.asarray(nanmean(dice, axis=0))
        out = {
            "n_images": float(len(self.rows)),
            "n_volumes": float(len({r.volume_id for r in self.rows})),
            "dice_fg": float(nanmean(np.asarray([r.dice_fg for r in self.rows]))),
            "ece": self.ece,
            "seconds_per_image": self.seconds / len(self.rows),
        }
        out |= {f"dice_{c}": float(per[c]) for c in foreground}
        return out

    @property
    def ece(self) -> float:
        if self.bins_n is None or self.bins_n.sum() == 0:
            return float("nan")
        n = self.bins_n
        with np.errstate(invalid="ignore", divide="ignore"):
            gap = np.abs(self.bins_acc / np.maximum(n, 1) - self.bins_conf / np.maximum(n, 1))
        return float((gap * n).sum() / n.sum())

    def by_group(self) -> dict[str, list[ImageScores]]:
        out: dict[str, list[ImageScores]] = {}
        for r in self.rows:
            out.setdefault(r.diagnosis, []).append(r)
        return out


def _pad(x: torch.Tensor, multiple: int) -> tuple[torch.Tensor, int, int]:
    h, w = x.shape[-2:]
    return torch.nn.functional.pad(x, (0, (-w) % multiple, 0, (-h) % multiple)), h, w


@torch.no_grad()
def evaluate(
    model: torch.nn.Module,
    data: SplitTensors,
    n_classes: int,
    foreground: list[int],
    device: torch.device,
    downsample_factor: int,
    bins: int = 15,
    batch_size: int = 1,
) -> EvalResult:
    """Full-resolution evaluation (no patching, no test-time augmentation)."""
    model.eval()
    res = EvalResult(
        bins_conf=np.zeros(bins), bins_acc=np.zeros(bins), bins_n=np.zeros(bins, dtype=np.int64)
    )
    edges = torch.linspace(0, 1, bins + 1, device=device)
    start_t = time.perf_counter()
    for start in range(0, len(data), batch_size):
        stop = min(start + batch_size, len(data))
        x, h, w = _pad(data.images[start:stop].float().unsqueeze(1).to(device), downsample_factor)
        with torch.autocast(device.type, dtype=torch.float16, enabled=device.type == "cuda"):
            logits = model(x)
        probs = logits[..., :h, :w].float().softmax(1)
        conf, pred = probs.max(1)
        for j, i in enumerate(range(start, stop)):
            dices, eces = [], []
            for g in torch.nonzero(data.available[i]).flatten().tolist():
                ref = data.labels[i, g].long().to(device)
                d, _ = dice_iou(confusion_counts(pred[j : j + 1], ref[None], n_classes))
                dices.append(d[0])
                valid = ref != IGNORE_INDEX
                c = conf[j][valid]
                correct = (pred[j][valid] == ref[valid]).double()
                idx = torch.clamp(torch.bucketize(c, edges[1:-1]), 0, bins - 1)
                n = torch.bincount(idx, minlength=bins).cpu().numpy()
                sc = torch.zeros(bins, dtype=torch.float64, device=device).index_add_(
                    0, idx, c.double()
                )
                sa = torch.zeros(bins, dtype=torch.float64, device=device).index_add_(
                    0, idx, correct
                )
                res.bins_n += n
                res.bins_conf += sc.cpu().numpy()
                res.bins_acc += sa.cpu().numpy()
                with np.errstate(invalid="ignore", divide="ignore"):
                    gap = np.abs(sa.cpu().numpy() - sc.cpu().numpy()) / max(int(n.sum()), 1)
                eces.append(float(gap.sum()))
            per = np.asarray(nanmean(np.stack(dices), axis=0))
            image_id = data.image_ids[i]
            res.rows.append(
                ImageScores(
                    image_id=image_id,
                    volume_id=volume_of(image_id),
                    diagnosis=data.diagnosis[i],
                    dice=per.tolist(),
                    dice_fg=float(nanmean(per[foreground])),
                    ece=float(np.mean(eces)),
                )
            )
    if device.type == "cuda":
        torch.cuda.synchronize(device)
    res.seconds = time.perf_counter() - start_t
    return res


def scalar(row: ImageScores, key: str) -> float:
    if key == "dice_fg":
        return row.dice_fg
    if key == "ece":
        return row.ece
    if key.startswith("dice_"):
        return float(row.dice[int(key.split("_")[1])])
    raise KeyError(key)


def paired(
    champion: list[ImageScores],
    challenger: list[ImageScores],
    key: str,
    n_boot: int,
    confidence: float,
    seed: int,
) -> dict[str, float]:
    """Mean of (challenger - champion) over volumes, with a volume-cluster bootstrap CI."""
    a = {r.image_id: scalar(r, key) for r in champion}
    b = {r.image_id: scalar(r, key) for r in challenger}
    vols: dict[str, list[float]] = {}
    for image_id in sorted(set(a) & set(b)):
        d = b[image_id] - a[image_id]
        if np.isfinite(d):
            vols.setdefault(volume_of(image_id), []).append(d)
    diffs = np.asarray([np.mean(v) for _, v in sorted(vols.items())], dtype=np.float64)
    if diffs.size == 0:
        nan = float("nan")
        return {"mean_diff": nan, "ci_low": nan, "ci_high": nan, "n_volumes": 0.0}
    rng = np.random.default_rng(seed)
    boots = diffs[rng.integers(0, diffs.size, size=(n_boot, diffs.size))].mean(axis=1)
    tail = (1 - confidence) / 2 * 100
    return {
        "mean_diff": float(diffs.mean()),
        "ci_low": float(np.percentile(boots, tail)),
        "ci_high": float(np.percentile(boots, 100 - tail)),
        "n_volumes": float(diffs.size),
        "n_images": float(sum(len(v) for v in vols.values())),
    }
