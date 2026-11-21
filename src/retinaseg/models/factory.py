"""Build segmentation networks from :class:`ModelConfig` via the architecture registry."""

from __future__ import annotations

import torch

from retinaseg.config.schemas import ModelConfig
from retinaseg.models import registry


def build_model(cfg: ModelConfig) -> torch.nn.Module:
    """Instantiate the configured network (weights randomly initialised; outputs logits)."""
    return registry.build(cfg)


def count_parameters(model: torch.nn.Module) -> int:
    return sum(p.numel() for p in model.parameters() if p.requires_grad)
