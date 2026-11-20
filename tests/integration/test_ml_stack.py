"""SOUP compatibility checks for the ML stack (WP1.2 acceptance; ADR-0004, ADR-0005).

These tests verify assumptions the architecture relies on, using MONAI directly. They
are not tests of the engine's own model factory (that is WP1.8). Inputs are random
tensors; no claims about segmentation quality are made or implied.
"""

from __future__ import annotations

import pytest
import torch
from monai.networks.nets.attentionunet import AttentionUnet


def _small_attention_unet(dropout: float) -> AttentionUnet:
    return AttentionUnet(
        spatial_dims=2,
        in_channels=1,
        out_channels=12,
        channels=(8, 16, 32),
        strides=(2, 2),
        dropout=dropout,
    )


def test_installed_torch_is_a_cuda_build() -> None:
    # Guards against silently falling back to a CPU-only wheel (the global interpreter
    # on the reference machine has one). This holds even on machines without a GPU.
    assert torch.version.cuda is not None
    assert torch.version.cuda.startswith("13.0")


def test_attention_unet_forward_shape_cpu() -> None:
    torch.manual_seed(0)
    model = _small_attention_unet(dropout=0.1).eval()
    with torch.no_grad():
        out = model(torch.randn(2, 1, 64, 96))
    assert out.shape == (2, 12, 64, 96)
    assert torch.isfinite(out).all()


def test_attention_unet_dropout_is_active_in_train_mode() -> None:
    """MC dropout (ADR-0005) requires dropout layers that are live in train mode."""
    torch.manual_seed(0)
    model = _small_attention_unet(dropout=0.3)
    x = torch.randn(1, 1, 64, 64)

    model.eval()
    with torch.no_grad():
        eval_a, eval_b = model(x), model(x)
    assert torch.equal(eval_a, eval_b), "eval mode must be deterministic"

    model.train()
    with torch.no_grad():
        mc_a, mc_b = model(x), model(x)
    assert not torch.equal(mc_a, mc_b), "dropout must make train-mode passes stochastic"


def test_attention_unet_without_dropout_is_deterministic_in_train_mode() -> None:
    torch.manual_seed(0)
    model = _small_attention_unet(dropout=0.0).train()
    x = torch.randn(1, 1, 64, 64)
    # BatchNorm in train mode uses batch statistics but is deterministic for equal input.
    with torch.no_grad():
        assert torch.allclose(model(x), model(x))


def test_dropout_module_count_is_nonzero() -> None:
    model = _small_attention_unet(dropout=0.1)
    dropouts = [m for m in model.modules() if isinstance(m, torch.nn.Dropout)]
    assert dropouts, "AttentionUnet built with dropout > 0 must contain Dropout modules"


@pytest.mark.parametrize("size", [(64, 64), (128, 192)])
def test_attention_unet_backward_cpu(size: tuple[int, int]) -> None:
    torch.manual_seed(0)
    model = _small_attention_unet(dropout=0.1).train()
    out = model(torch.randn(2, 1, *size))
    out.mean().backward()
    grads = [p.grad for p in model.parameters() if p.requires_grad]
    assert all(g is not None and torch.isfinite(g).all() for g in grads)
