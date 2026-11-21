"""Combined soft-Dice + cross-entropy loss with an ignore label."""

from __future__ import annotations

import torch
import torch.nn.functional as F  # noqa: N812 - conventional alias

from retinaseg.training.data import IGNORE_INDEX


class DiceCELoss(torch.nn.Module):
    """``dice_weight * (1 - mean soft Dice over classes) + ce_weight * CE``.

    Soft Dice is computed over the whole batch per class (MONAI-style batch Dice) with
    ``smooth`` in numerator and denominator. Pixels labelled ``ignore_index`` contribute
    to neither term. Computation is done in float32 even under autocast.
    """

    def __init__(
        self,
        num_classes: int,
        dice_weight: float = 1.0,
        ce_weight: float = 1.0,
        ignore_index: int = IGNORE_INDEX,
        smooth: float = 1e-5,
    ) -> None:
        super().__init__()
        self.num_classes = num_classes
        self.dice_weight = dice_weight
        self.ce_weight = ce_weight
        self.ignore_index = ignore_index
        self.smooth = smooth

    def forward(
        self, logits: torch.Tensor, target: torch.Tensor
    ) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        """Return ``(total, dice_loss, ce_loss)``; logits (B,C,H,W), target (B,H,W) long."""
        logits = logits.float()
        valid = target != self.ignore_index
        if not bool(valid.any()):
            zero = logits.sum() * 0.0
            return zero, zero, zero
        ce = F.cross_entropy(logits, target, ignore_index=self.ignore_index)
        safe = torch.where(valid, target, torch.zeros_like(target))
        mask = valid.unsqueeze(1).float()
        probs = torch.softmax(logits, dim=1) * mask
        onehot = F.one_hot(safe, self.num_classes).permute(0, 3, 1, 2).float() * mask
        dims = (0, 2, 3)
        intersection = (probs * onehot).sum(dims)
        denominator = probs.sum(dims) + onehot.sum(dims)
        dice = (2.0 * intersection + self.smooth) / (denominator + self.smooth)
        dice_loss = 1.0 - dice.mean()
        total = self.dice_weight * dice_loss + self.ce_weight * ce
        return total, dice_loss, ce
