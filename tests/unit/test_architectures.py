"""Architecture tests (ADR-0016): blocks, attention gate, ablation equivalence, registry."""

from __future__ import annotations

import pytest
import torch
from pydantic import ValidationError

from retinaseg.config.schemas import ModelConfig
from retinaseg.models import build_model, count_parameters
from retinaseg.models.blocks import AttentionGate, ConvBlock
from retinaseg.models.registry import architectures, register_architecture
from retinaseg.models.unet2d import UNet2D

KW = {"out_channels": 6, "channels": (8, 16, 32, 64), "strides": (2, 2, 2), "dropout": 0.1}


def _cfg(arch: str, **kw: object) -> ModelConfig:
    return ModelConfig.model_validate({**KW, "architecture": arch, **kw})


@pytest.mark.parametrize("arch", ["rls_unet", "rls_attention_unet"])
@pytest.mark.parametrize("norm", ["batch", "instance", "group"])
@pytest.mark.parametrize("upsample", ["transpose", "bilinear"])
def test_inhouse_shapes(arch: str, norm: str, upsample: str) -> None:
    model = build_model(_cfg(arch, norm=norm, norm_groups=4, upsample=upsample)).eval()
    for h, w in ((64, 48), (50, 38)):  # divisible and non-divisible sizes
        assert model(torch.randn(2, 1, h, w)).shape == (2, 6, h, w)


def test_configurable_input_channels_and_widths() -> None:
    model = build_model(_cfg("rls_attention_unet", in_channels=3, channels=(4, 8), strides=(2,)))
    assert model(torch.randn(1, 3, 32, 32)).shape == (1, 6, 32, 32)


def test_attention_gate_range_shape_and_gradients() -> None:
    gate = AttentionGate(skip_ch=8, gate_ch=16, inter_ch=4, norm="batch", groups=1)
    x = torch.randn(2, 8, 20, 24, requires_grad=True)
    g = torch.randn(2, 16, 10, 12, requires_grad=True)
    out, alpha = gate(x, g)
    assert out.shape == x.shape and alpha.shape == (2, 1, 20, 24)
    assert float(alpha.min()) >= 0.0 and float(alpha.max()) <= 1.0
    assert torch.allclose(out, x * alpha)
    out.sum().backward()
    assert x.grad is not None and g.grad is not None and torch.isfinite(g.grad).all()


def test_models_differ_only_by_attention_gates() -> None:
    plain = build_model(_cfg("rls_unet"))
    attn = build_model(_cfg("rls_attention_unet"))
    p_shapes = {n: p.shape for n, p in plain.named_parameters()}
    a_shapes = {n: p.shape for n, p in attn.named_parameters()}
    assert all(a_shapes[n] == s for n, s in p_shapes.items())  # every shared layer identical
    extra = set(a_shapes) - set(p_shapes)
    assert extra and all(".gate." in n for n in extra)  # the only additions are gate params
    assert count_parameters(attn) > count_parameters(plain)


def test_attention_maps_and_softmax_output() -> None:
    model = build_model(_cfg("rls_attention_unet")).eval()
    assert isinstance(model, UNet2D)
    x = torch.randn(1, 1, 64, 64)
    model(x, keep_attention=True)
    assert len(model.last_attention) == 3  # one gate per decoder level
    assert [m.shape[-1] for m in model.last_attention] == [16, 32, 64]  # coarse -> fine
    probs = model.predict_proba(x)
    assert torch.allclose(probs.sum(1), torch.ones(1, 64, 64), atol=1e-5)
    plain = build_model(_cfg("rls_unet")).eval()
    assert isinstance(plain, UNet2D)
    plain(x, keep_attention=True)
    assert plain.last_attention == []


def test_dropout_active_in_train_mode_for_mc_dropout() -> None:
    torch.manual_seed(0)
    model = build_model(_cfg("rls_attention_unet", dropout=0.3))
    x = torch.randn(2, 1, 32, 32)
    model.eval()
    assert torch.equal(model(x), model(x))
    model.train()
    assert not torch.equal(model(x), model(x))


def test_conv_block_dropout_identity_when_zero() -> None:
    assert isinstance(ConvBlock(1, 4, "batch", dropout=0.0).dropout, torch.nn.Identity)


def test_registry() -> None:
    assert {"unet", "attention_unet", "rls_unet", "rls_attention_unet"} <= set(architectures())
    with pytest.raises(ValueError, match="already registered"):
        register_architecture("rls_unet")(lambda cfg: torch.nn.Identity())


def test_group_norm_must_divide_gate_width() -> None:
    with pytest.raises(ValidationError, match="norm_groups"):
        ModelConfig(
            architecture="rls_attention_unet",
            out_channels=6,
            channels=(8, 16),
            strides=(2,),
            norm="group",
            norm_groups=8,
            attention_inter_ratio=0.5,
        )
    ModelConfig(
        architecture="rls_unet",
        out_channels=6,
        channels=(8, 16),
        strides=(2,),
        norm="group",
        norm_groups=8,
    )
