"""In-house 2D U-Net with optional attention gates (ADR-0016).

``attention=False`` gives a standard U-Net; ``attention=True`` gates every skip
connection. All other layers are identical between the two variants.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

import torch
from torch import nn

from retinaseg.models.blocks import Bottleneck, DecoderStage, EncoderStage, Norm


class UNet2D(nn.Module):
    """Encoder (stages) -> bottleneck -> decoder (stages, skip connections) -> 1x1 head.

    ``channels[i]`` is the feature width at level ``i`` (``channels[-1]`` = bottleneck);
    ``strides[i]`` is the downsampling between level ``i`` and ``i + 1``.
    The network returns **logits**; use :meth:`predict_proba` for softmax probabilities.
    """

    def __init__(
        self,
        in_channels: int,
        out_channels: int,
        channels: Sequence[int],
        strides: Sequence[int],
        norm: Norm = "batch",
        norm_groups: int = 8,
        dropout: float = 0.0,
        upsample: Literal["transpose", "bilinear"] = "transpose",
        attention: bool = False,
        attention_inter_ratio: float = 0.5,
    ) -> None:
        super().__init__()
        if len(strides) != len(channels) - 1:
            raise ValueError("strides must have len(channels) - 1 entries")
        self.attention = attention
        levels = len(channels)
        self.encoder = nn.ModuleList(
            [EncoderStage(in_channels, channels[0], 1, norm, norm_groups, dropout)]
            + [
                EncoderStage(
                    channels[i - 1], channels[i], strides[i - 1], norm, norm_groups, dropout
                )
                for i in range(1, levels - 1)
            ]
        )
        self.bottleneck = Bottleneck(
            channels[-2], channels[-1], strides[-1], norm, norm_groups, dropout
        )
        self.decoder = nn.ModuleList(
            [
                DecoderStage(
                    in_ch=channels[i + 1],
                    skip_ch=channels[i],
                    out_ch=channels[i],
                    stride=strides[i],
                    norm=norm,
                    groups=norm_groups,
                    dropout=dropout,
                    upsample=upsample,
                    attention=attention,
                    attention_inter_ratio=attention_inter_ratio,
                )
                for i in reversed(range(levels - 1))
            ]
        )
        self.head = nn.Conv2d(channels[0], out_channels, kernel_size=1)
        self.last_attention: list[torch.Tensor] = []

    def forward(self, x: torch.Tensor, keep_attention: bool = False) -> torch.Tensor:
        skips = []
        for stage in self.encoder:
            x = stage(x)
            skips.append(x)
        x = self.bottleneck(x)
        maps: list[torch.Tensor] = []
        for stage, skip in zip(self.decoder, reversed(skips), strict=True):
            x, alpha = stage(x, skip)
            if keep_attention and alpha is not None:
                maps.append(alpha.detach())
        self.last_attention = maps
        logits: torch.Tensor = self.head(x)
        return logits

    @torch.no_grad()
    def predict_proba(self, x: torch.Tensor) -> torch.Tensor:
        """Class probabilities (softmax over the channel dimension)."""
        return torch.softmax(self.forward(x), dim=1)
