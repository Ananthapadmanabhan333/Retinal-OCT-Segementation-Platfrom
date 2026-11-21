"""Batch augmentation on the training device.

Geometric transforms are applied identically to images and labels. Only lateral flips
are allowed: vertical flips/rotations would break anatomical layer order (ADR-0004).
"""

from __future__ import annotations

import torch

from retinaseg.config.schemas import AugmentationConfig


def _uniform(
    lo: float, hi: float, n: int, g: torch.Generator, device: torch.device
) -> torch.Tensor:
    return lo + (hi - lo) * torch.rand(n, generator=g, device=device)


def augment_batch(
    images: torch.Tensor,
    labels: torch.Tensor,
    cfg: AugmentationConfig,
    generator: torch.Generator,
) -> tuple[torch.Tensor, torch.Tensor]:
    """images (B,1,H,W) float, labels (B,H,W) long -> augmented copies."""
    b, dev = images.shape[0], images.device
    images = images.clone()
    labels = labels.clone()

    flip = torch.rand(b, generator=generator, device=dev) < cfg.lateral_flip_prob
    if flip.any():
        images[flip] = torch.flip(images[flip], dims=(-1,))
        labels[flip] = torch.flip(labels[flip], dims=(-1,))

    shape = (b, 1, 1, 1)
    gamma = _uniform(*cfg.gamma_range, b, generator, dev).view(shape)
    if not torch.all(gamma == 1):
        images = images.clamp(min=0.0) ** gamma
    scale = _uniform(*cfg.intensity_scale_range, b, generator, dev).view(shape)
    shift = _uniform(*cfg.intensity_shift_range, b, generator, dev).view(shape)
    images = images * scale + shift
    if cfg.gaussian_noise_std > 0:
        noise = torch.randn(images.shape, generator=generator, device=dev)
        images = images + cfg.gaussian_noise_std * noise
    return images, labels
