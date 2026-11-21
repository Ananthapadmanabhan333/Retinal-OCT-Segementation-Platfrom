"""Monte Carlo dropout inference (ADR-0005).

``T`` stochastic forward passes with **only dropout layers** active (normalisation layers
stay in eval mode, so batch statistics never change the prediction). Per pixel, with
``p_t`` the softmax of pass ``t`` and ``p̄ = mean_t p_t``:

* mean probability map ``p̄`` and prediction ``argmax p̄``;
* predictive entropy ``H[p̄] = -Σ_c p̄_c log p̄_c`` (total uncertainty);
* expected entropy ``E_t H[p_t]`` (aleatoric proxy);
* mutual information ``MI = H[p̄] - E_t H[p_t]`` (epistemic proxy, model disagreement);
* predictive variance ``Var_t p_t,c`` per class; summarised as the variance of the
  predicted class and the mean over classes.

Statistics are accumulated as running sums (no samples kept in memory).

IMPORTANT: these quantities describe the *model's* variability. They are not the
probability that a segmentation (or any clinical conclusion) is correct. Low model
uncertainty does not imply clinical certainty, and out-of-distribution inputs can be
confidently wrong.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import torch
import torch.nn.functional as F  # noqa: N812

DROPOUT_TYPES = (torch.nn.Dropout, torch.nn.Dropout2d, torch.nn.Dropout3d, torch.nn.AlphaDropout)
_EPS = 1e-12


class MCDropoutError(RuntimeError):
    """The model cannot be sampled with MC dropout."""


def enable_mc_dropout(model: torch.nn.Module) -> int:
    """Put ``model`` in eval mode, then re-activate its dropout layers.

    Returns the number of dropout layers activated; raises if there are none or if all
    have p == 0 (sampling would be deterministic, i.e. meaningless).
    """
    model.eval()
    active = 0
    for module in model.modules():
        if isinstance(module, DROPOUT_TYPES) and module.p > 0:
            module.train()
            active += 1
    if active == 0:
        raise MCDropoutError("model has no dropout layer with p > 0; MC dropout is impossible")
    return active


@dataclass(frozen=True)
class MCResult:
    """Per-pixel MC-dropout outputs for a batch (all float32 on the input device)."""

    mean_probs: torch.Tensor  # (B, C, H, W)
    prediction: torch.Tensor  # (B, H, W) int64
    entropy: torch.Tensor  # (B, H, W) predictive entropy, nats
    expected_entropy: torch.Tensor  # (B, H, W)
    mutual_information: torch.Tensor  # (B, H, W)
    variance_predicted: torch.Tensor  # (B, H, W) var of the predicted class probability
    variance_mean: torch.Tensor  # (B, H, W) mean over classes of per-class variance
    n_samples: int

    @property
    def n_classes(self) -> int:
        return int(self.mean_probs.shape[1])

    @property
    def confidence(self) -> torch.Tensor:
        """Max mean probability (the model's 'confidence' in its own prediction)."""
        return self.mean_probs.max(dim=1).values

    def normalised(self) -> dict[str, torch.Tensor]:
        """Scores scaled to [0, 1] for comparison and histogramming."""
        log_c = math.log(self.n_classes)
        return {
            "entropy": (self.entropy / log_c).clamp(0, 1),
            "mutual_information": (self.mutual_information / log_c).clamp(0, 1),
            "variance": (self.variance_predicted * 4).clamp(0, 1),  # Bernoulli max var = 0.25
            "one_minus_confidence": ((1 - self.confidence) / (1 - 1 / self.n_classes)).clamp(0, 1),
        }


def _entropy(p: torch.Tensor) -> torch.Tensor:
    return -(p * torch.log(p.clamp_min(_EPS))).sum(dim=1)


@torch.no_grad()
def mc_predict(
    model: torch.nn.Module,
    x: torch.Tensor,
    n_samples: int,
    seed: int = 0,
    amp: bool = True,
    downsample_factor: int = 1,
) -> MCResult:
    """Run ``n_samples`` stochastic passes on ``x`` (B, C_in, H, W).

    Sampling is seeded (``torch.random.fork_rng`` keeps the caller's RNG state intact).
    The model is restored to its previous training mode afterwards.
    """
    if n_samples < 2:
        raise MCDropoutError("n_samples must be >= 2 for MC dropout statistics")
    was_training = model.training
    enable_mc_dropout(model)
    h, w = x.shape[-2:]
    if downsample_factor > 1:
        x = F.pad(x, (0, (-w) % downsample_factor, 0, (-h) % downsample_factor))
    devices = [x.device] if x.device.type == "cuda" else []
    use_amp = amp and x.device.type == "cuda"

    def sample() -> torch.Tensor:
        with torch.autocast(x.device.type, dtype=torch.float16, enabled=use_amp):
            logits = model(x)
        return torch.softmax(logits[..., :h, :w].float(), dim=1)

    try:
        with torch.random.fork_rng(devices=devices):
            torch.manual_seed(seed)
            p = sample()
            s1, s2, s_ent = p.clone(), p * p, _entropy(p)
            for _ in range(n_samples - 1):
                p = sample()
                s1 += p
                s2 += p * p
                s_ent += _entropy(p)
    finally:
        model.train(was_training)
    mean = s1 / n_samples
    var = (s2 / n_samples - mean * mean).clamp_min(0.0)
    entropy = _entropy(mean)
    expected = s_ent / n_samples
    prediction = mean.argmax(dim=1)
    return MCResult(
        mean_probs=mean,
        prediction=prediction,
        entropy=entropy,
        expected_entropy=expected,
        mutual_information=(entropy - expected).clamp_min(0.0),
        variance_predicted=var.gather(1, prediction.unsqueeze(1)).squeeze(1),
        variance_mean=var.mean(dim=1),
        n_samples=n_samples,
    )
