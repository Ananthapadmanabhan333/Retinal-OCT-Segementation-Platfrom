"""Streaming uncertainty-quality metrics over very many pixels.

* :class:`CalibrationAccumulator` - reliability bins of top-label confidence vs accuracy
  (ECE, MCE), plus Brier score and NLL of the reference label.
* :class:`ScoreHistogram` - histograms of a [0, 1] uncertainty score for erroneous vs
  correct pixels -> ROC AUC, average precision, risk-coverage curve, AURC, E-AURC.
  With 1,000 bins the ranking is exact up to bin width 0.001 (ties within a bin are
  treated as tied); this is stated in reports.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import torch

FloatArray = np.ndarray[Any, np.dtype[np.float64]]


class CalibrationAccumulator:
    def __init__(self, n_bins: int = 15) -> None:
        self.n_bins = n_bins
        self.count = np.zeros(n_bins, dtype=np.float64)
        self.conf_sum = np.zeros(n_bins, dtype=np.float64)
        self.correct_sum = np.zeros(n_bins, dtype=np.float64)
        self.brier_sum = 0.0
        self.nll_sum = 0.0
        self.n = 0.0

    def update(self, probs: torch.Tensor, target: torch.Tensor, mask: torch.Tensor) -> None:
        """probs (C, H, W), target (H, W) long, mask (H, W) bool of pixels to include."""
        if not bool(mask.any()):
            return
        p = probs[:, mask]  # (C, N)
        t = target[mask]
        conf, pred = p.max(dim=0)
        correct = (pred == t).double()
        bins = torch.clamp((conf * self.n_bins).long(), max=self.n_bins - 1)
        self.count += torch.bincount(bins, minlength=self.n_bins).double().cpu().numpy()
        self.conf_sum += (
            torch.bincount(bins, weights=conf.double(), minlength=self.n_bins).cpu().numpy()
        )
        self.correct_sum += (
            torch.bincount(bins, weights=correct, minlength=self.n_bins).cpu().numpy()
        )
        onehot = torch.zeros_like(p).scatter_(0, t[None], 1.0)
        self.brier_sum += float(((p - onehot) ** 2).sum(dim=0).double().sum())
        self.nll_sum += float(-torch.log(p.gather(0, t[None]).clamp_min(1e-12)).double().sum())
        self.n += float(t.numel())

    def result(self) -> dict[str, Any]:
        if self.n == 0:
            return {"n_pixels": 0}
        with np.errstate(invalid="ignore", divide="ignore"):
            acc = self.correct_sum / self.count
            conf = self.conf_sum / self.count
        gaps = np.where(self.count > 0, np.abs(acc - conf), 0.0)
        return {
            "n_pixels": self.n,
            "ece": float(np.sum(self.count / self.n * gaps)),
            "mce": float(np.max(gaps[self.count > 0])),
            "brier": self.brier_sum / self.n,
            "nll": self.nll_sum / self.n,
            "accuracy": float(self.correct_sum.sum() / self.n),
            "mean_confidence": float(self.conf_sum.sum() / self.n),
            "bins": {
                "count": self.count.tolist(),
                "accuracy": [None if not math.isfinite(v) else v for v in acc.tolist()],
                "confidence": [None if not math.isfinite(v) else v for v in conf.tolist()],
            },
        }


class ScoreHistogram:
    """Score histograms for positives (errors) and negatives (correct pixels)."""

    def __init__(self, n_bins: int = 1000) -> None:
        self.n_bins = n_bins
        self.pos = np.zeros(n_bins, dtype=np.float64)
        self.neg = np.zeros(n_bins, dtype=np.float64)

    def update(self, score: torch.Tensor, positive: torch.Tensor, mask: torch.Tensor) -> None:
        """score in [0, 1]; positive/mask bool, all (H, W)."""
        if not bool(mask.any()):
            return
        s = score[mask]
        y = positive[mask]
        bins = torch.clamp((s * self.n_bins).long(), 0, self.n_bins - 1)
        self.pos += torch.bincount(bins[y], minlength=self.n_bins).double().cpu().numpy()
        self.neg += torch.bincount(bins[~y], minlength=self.n_bins).double().cpu().numpy()

    def merge(self, other: ScoreHistogram) -> None:
        self.pos += other.pos
        self.neg += other.neg

    def result(self, curve_points: int = 101) -> dict[str, Any]:
        p_total, n_total = self.pos.sum(), self.neg.sum()
        total = p_total + n_total
        if total == 0 or p_total == 0 or n_total == 0:
            return {
                "n": float(total),
                "error_rate": float(p_total / total) if total else float("nan"),
                "auroc": float("nan"),
                "average_precision": float("nan"),
            }
        # ROC: threshold descending over score (high uncertainty = predicted error).
        tp = np.concatenate([[0.0], np.cumsum(self.pos[::-1])])
        fp = np.concatenate([[0.0], np.cumsum(self.neg[::-1])])
        tpr, fpr = tp / p_total, fp / n_total
        auroc = float(np.trapezoid(tpr, fpr))
        predicted = tp + fp
        precision = np.where(predicted > 0, tp / np.maximum(predicted, 1), 1.0)
        ap = float(np.sum(np.diff(tpr) * precision[1:]))
        # Risk-coverage: keep the least uncertain pixels first.
        kept_err = np.concatenate([[0.0], np.cumsum(self.pos)])
        kept = np.concatenate([[0.0], np.cumsum(self.pos + self.neg)])
        coverage = kept / total
        risk = np.where(kept > 0, kept_err / np.maximum(kept, 1), 0.0)
        valid = kept > 0
        aurc = _discrete_aurc(self.pos, self.pos + self.neg)
        e = p_total / total
        oracle = _discrete_oracle_aurc(n_correct=n_total, total=total)
        grid = np.linspace(0, 1, curve_points)
        return {
            "n": float(total),
            "error_rate": float(e),
            "auroc": auroc,
            "average_precision": ap,
            "aurc": aurc,
            "aurc_oracle": float(oracle),
            "e_aurc": float(aurc - oracle),
            "risk_coverage": {
                "coverage": grid.tolist(),
                "risk": np.interp(grid, coverage[valid], risk[valid]).tolist(),
            },
            "roc": {
                "fpr": grid.tolist(),
                "tpr": np.interp(grid, fpr, tpr).tolist(),
            },
        }

    def threshold_for_coverage(self, coverage: float) -> float:
        """Smallest bin edge whose cumulative (low-uncertainty) coverage >= ``coverage``."""
        cum = np.cumsum(self.pos + self.neg) / max(self.pos.sum() + self.neg.sum(), 1)
        idx = int(np.searchsorted(cum, coverage))
        return min((idx + 1) / self.n_bins, 1.0)

    def at_threshold(self, threshold: float) -> dict[str, float]:
        """Coverage and risk when keeping pixels with score < threshold."""
        k = round(threshold * self.n_bins)
        kept_err, kept = self.pos[:k].sum(), (self.pos + self.neg)[:k].sum()
        total = self.pos.sum() + self.neg.sum()
        return {
            "coverage": float(kept / total) if total else float("nan"),
            "risk": float(kept_err / kept) if kept else float("nan"),
            "flagged_error_rate": float((self.pos.sum() - kept_err) / (total - kept))
            if total > kept
            else float("nan"),
        }


def _harmonic_diff(upper: FloatArray | float, lower: FloatArray | float) -> FloatArray:
    """H_upper - H_lower for (possibly non-integer) counts, via digamma."""
    from scipy.special import digamma

    diff = digamma(np.asarray(upper) + 1) - digamma(np.asarray(lower) + 1)
    return np.asarray(diff, dtype=np.float64)


def _discrete_aurc(pos: FloatArray, tot: FloatArray) -> float:
    """AURC = mean over k = 1..N of risk(k), the error rate of the k least-uncertain pixels.

    Bins are retained in order; inside a bin, errors are treated as randomly interleaved,
    so risk(K_prev + j) ~ (E_prev + j r) / (K_prev + j) with r = pos_b / tot_b, summed in
    closed form: m r + (E_prev - r K_prev)(H_{K_prev+m} - H_{K_prev}).
    """
    total = float(tot.sum())
    k_prev, e_prev, acc = 0.0, 0.0, 0.0
    for p_b, m in zip(pos, tot, strict=True):
        if m <= 0:
            continue
        r = p_b / m
        acc += m * r + (e_prev - r * k_prev) * float(_harmonic_diff(k_prev + m, k_prev))
        k_prev += m
        e_prev += p_b
    return acc / total if total else float("nan")


def _discrete_oracle_aurc(n_correct: float, total: float) -> float:
    """AURC of a perfect ranking (all correct pixels kept first)."""
    if total <= 0:
        return float("nan")
    tail = (total - n_correct) - n_correct * float(_harmonic_diff(total, n_correct))
    return tail / total
