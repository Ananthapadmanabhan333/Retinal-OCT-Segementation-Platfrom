"""Reusable 2D segmentation building blocks (ADR-0016).

Conventions: tensors are (B, C, H, W); every block is pure PyTorch; normalisation and
dropout are configurable. Dropout is element-wise (``nn.Dropout``) so it can be kept
active at inference for MC-dropout uncertainty (ADR-0005).
"""

from __future__ import annotations

from typing import Literal

import torch
import torch.nn.functional as F  # noqa: N812 - conventional alias
from torch import nn

Norm = Literal["batch", "instance", "group"]


def make_norm(kind: Norm, channels: int, groups: int = 8) -> nn.Module:
    if kind == "batch":
        return nn.BatchNorm2d(channels)
    if kind == "instance":
        return nn.InstanceNorm2d(channels, affine=True)
    return nn.GroupNorm(groups, channels)


class ConvBlock(nn.Module):
    """[Conv3x3 -> Norm -> ReLU] x 2, then dropout."""

    def __init__(
        self, in_ch: int, out_ch: int, norm: Norm, groups: int = 8, dropout: float = 0.0
    ) -> None:
        super().__init__()
        self.body = nn.Sequential(
            nn.Conv2d(in_ch, out_ch, 3, padding=1, bias=False),
            make_norm(norm, out_ch, groups),
            nn.ReLU(inplace=True),
            nn.Conv2d(out_ch, out_ch, 3, padding=1, bias=False),
            make_norm(norm, out_ch, groups),
            nn.ReLU(inplace=True),
        )
        self.dropout = nn.Dropout(dropout) if dropout > 0 else nn.Identity()

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        out: torch.Tensor = self.dropout(self.body(x))
        return out


class EncoderStage(nn.Module):
    """Optional max-pool downsampling (``stride``), then a ConvBlock."""

    def __init__(
        self, in_ch: int, out_ch: int, stride: int, norm: Norm, groups: int, dropout: float
    ) -> None:
        super().__init__()
        self.pool = nn.MaxPool2d(stride) if stride > 1 else nn.Identity()
        self.conv = ConvBlock(in_ch, out_ch, norm, groups, dropout)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        out: torch.Tensor = self.conv(self.pool(x))
        return out


class Bottleneck(EncoderStage):
    """Deepest encoder stage (lowest resolution, widest features)."""


class AttentionGate(nn.Module):
    """Additive attention gate (Oktay et al., 2018, "Attention U-Net").

    ``alpha = sigmoid(psi(ReLU(W_x * x + W_g * up(g))))``; output = ``x * alpha``.
    ``x`` is the encoder skip feature; ``g`` is the coarser decoder (gating) feature,
    bilinearly resampled to ``x``'s resolution. ``alpha`` has one channel, in [0, 1].
    """

    def __init__(self, skip_ch: int, gate_ch: int, inter_ch: int, norm: Norm, groups: int) -> None:
        super().__init__()
        self.w_x = nn.Sequential(
            nn.Conv2d(skip_ch, inter_ch, 1, bias=False), make_norm(norm, inter_ch, groups)
        )
        self.w_g = nn.Sequential(
            nn.Conv2d(gate_ch, inter_ch, 1, bias=False), make_norm(norm, inter_ch, groups)
        )
        self.psi = nn.Sequential(nn.Conv2d(inter_ch, 1, 1, bias=True), nn.Sigmoid())

    def forward(self, x: torch.Tensor, g: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        g_up = F.interpolate(g, size=x.shape[-2:], mode="bilinear", align_corners=False)
        alpha: torch.Tensor = self.psi(F.relu(self.w_x(x) + self.w_g(g_up)))
        return x * alpha, alpha


class DecoderStage(nn.Module):
    """Upsample the coarse feature, (optionally) gate the skip, concatenate, ConvBlock."""

    def __init__(
        self,
        in_ch: int,
        skip_ch: int,
        out_ch: int,
        stride: int,
        norm: Norm,
        groups: int,
        dropout: float,
        upsample: Literal["transpose", "bilinear"],
        attention: bool,
        attention_inter_ratio: float,
    ) -> None:
        super().__init__()
        if upsample == "transpose":
            self.up: nn.Module = nn.ConvTranspose2d(
                in_ch, out_ch, kernel_size=stride, stride=stride
            )
        else:
            self.up = nn.Sequential(
                nn.Upsample(scale_factor=stride, mode="bilinear", align_corners=False),
                nn.Conv2d(in_ch, out_ch, 1),
            )
        inter = max(1, round(skip_ch * attention_inter_ratio))
        self.gate = AttentionGate(skip_ch, in_ch, inter, norm, groups) if attention else None
        self.conv = ConvBlock(out_ch + skip_ch, out_ch, norm, groups, dropout)

    def forward(
        self, coarse: torch.Tensor, skip: torch.Tensor
    ) -> tuple[torch.Tensor, torch.Tensor | None]:
        alpha = None
        if self.gate is not None:
            skip, alpha = self.gate(skip, coarse)
        up = self.up(coarse)
        if up.shape[-2:] != skip.shape[-2:]:  # odd sizes: align to the skip resolution
            up = F.interpolate(up, size=skip.shape[-2:], mode="bilinear", align_corners=False)
        out: torch.Tensor = self.conv(torch.cat([skip, up], dim=1))
        return out, alpha
