"""Architecture registry: ``ModelConfig.architecture`` name -> builder (ADR-0016).

To add a model: write a builder ``(ModelConfig) -> nn.Module`` returning logits
(B, out_channels, H, W), decorate it with ``@register_architecture("name")``, and add
the name to ``ModelConfig.architecture``. The training/evaluation pipeline is unchanged.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

import torch

if TYPE_CHECKING:
    from retinaseg.config.schemas import ModelConfig

Builder = Callable[["ModelConfig"], torch.nn.Module]
_REGISTRY: dict[str, Builder] = {}


def register_architecture(name: str) -> Callable[[Builder], Builder]:
    def decorator(builder: Builder) -> Builder:
        if name in _REGISTRY:
            raise ValueError(f"architecture {name!r} already registered")
        _REGISTRY[name] = builder
        return builder

    return decorator


def architectures() -> tuple[str, ...]:
    return tuple(sorted(_REGISTRY))


def build(cfg: ModelConfig) -> torch.nn.Module:
    try:
        builder = _REGISTRY[cfg.architecture]
    except KeyError as exc:
        raise ValueError(f"no builder registered for {cfg.architecture!r}") from exc
    return builder(cfg)


def _monai_norm(cfg: ModelConfig) -> Any:
    return ("group", {"num_groups": cfg.norm_groups}) if cfg.norm == "group" else cfg.norm


@register_architecture("unet")
def _monai_unet(cfg: ModelConfig) -> torch.nn.Module:
    """MONAI UNet (residual units). External reference implementation."""
    from monai.networks.nets.unet import UNet

    return UNet(
        spatial_dims=cfg.spatial_dims,
        in_channels=cfg.in_channels,
        out_channels=cfg.out_channels,
        channels=cfg.channels,
        strides=cfg.strides,
        num_res_units=cfg.num_res_units,
        norm=_monai_norm(cfg),
        dropout=cfg.dropout,
    )


@register_architecture("attention_unet")
def _monai_attention_unet(cfg: ModelConfig) -> torch.nn.Module:
    """MONAI AttentionUnet. External reference implementation."""
    from monai.networks.nets.attentionunet import AttentionUnet

    return AttentionUnet(
        spatial_dims=cfg.spatial_dims,
        in_channels=cfg.in_channels,
        out_channels=cfg.out_channels,
        channels=cfg.channels,
        strides=cfg.strides,
        dropout=cfg.dropout,
    )


def _inhouse(cfg: ModelConfig, attention: bool) -> torch.nn.Module:
    from retinaseg.models.unet2d import UNet2D

    return UNet2D(
        in_channels=cfg.in_channels,
        out_channels=cfg.out_channels,
        channels=cfg.channels,
        strides=cfg.strides,
        norm=cfg.norm,
        norm_groups=cfg.norm_groups,
        dropout=cfg.dropout,
        upsample=cfg.upsample,
        attention=attention,
        attention_inter_ratio=cfg.attention_inter_ratio,
    )


@register_architecture("rls_unet")
def _rls_unet(cfg: ModelConfig) -> torch.nn.Module:
    """In-house U-Net (ADR-0016): identical to rls_attention_unet minus attention gates."""
    return _inhouse(cfg, attention=False)


@register_architecture("rls_attention_unet")
def _rls_attention_unet(cfg: ModelConfig) -> torch.nn.Module:
    """In-house Attention U-Net (ADR-0016): additive attention gates on every skip."""
    return _inhouse(cfg, attention=True)
