"""GPU checks for the ML stack (WP1.2 acceptance). Skipped automatically without CUDA."""

from __future__ import annotations

import pytest
import torch
from monai.networks.nets.attentionunet import AttentionUnet

from retinaseg.diagnostics.gpu import run_gpu_checks
from retinaseg.provenance import capture_environment

pytestmark = pytest.mark.gpu


def test_all_gpu_verification_checks_pass() -> None:
    """Same checks as scripts/verify_gpu.py: build, driver, arch, numerics, AMP, memory."""
    results = run_gpu_checks()
    failures = [f"{r.name}: {r.detail}" for r in results if not r.passed]
    assert not failures, failures
    assert len(results) == 8


def test_gpu_tensor_computation_matches_cpu() -> None:
    torch.manual_seed(0)
    a = torch.randn(256, 256, dtype=torch.float64)
    b = torch.randn(256, 256, dtype=torch.float64)
    gpu = (a.cuda() @ b.cuda()).cpu()
    assert gpu.device.type == "cpu"
    assert torch.allclose(gpu, a @ b, rtol=1e-10, atol=1e-10)


def test_cuda_device_is_visible() -> None:
    assert torch.cuda.is_available()
    assert torch.cuda.device_count() >= 1
    assert torch.backends.cudnn.is_available()  # type: ignore[no-untyped-call]


def test_environment_capture_reports_gpu() -> None:
    accel = capture_environment()["accelerator"]
    assert accel["torch_installed"] is True
    assert accel["cuda_available"] is True
    assert accel["cuda_runtime"].startswith("13.0")
    assert accel["cudnn"] is not None
    assert len(accel["devices"]) >= 1
    device = accel["devices"][0]
    assert device["total_memory_mib"] > 0
    assert device["name"]


def test_attention_unet_amp_train_step_on_gpu() -> None:
    torch.manual_seed(0)
    device = torch.device("cuda")
    model = AttentionUnet(
        spatial_dims=2,
        in_channels=1,
        out_channels=12,
        channels=(16, 32, 64, 128),
        strides=(2, 2, 2),
        dropout=0.1,
    ).to(device)
    optimiser = torch.optim.AdamW(model.parameters(), lr=1e-3)
    scaler = torch.amp.GradScaler("cuda")
    x = torch.randn(2, 1, 256, 256, device=device)
    target = torch.randint(0, 12, (2, 256, 256), device=device)

    with torch.autocast(device_type="cuda", dtype=torch.float16):
        logits = model(x)
        loss = torch.nn.functional.cross_entropy(logits, target)
    scaler.scale(loss).backward()  # type: ignore[no-untyped-call]
    scaler.step(optimiser)
    scaler.update()

    assert logits.shape == (2, 12, 256, 256)
    assert torch.isfinite(loss)
    assert all(torch.isfinite(p).all() for p in model.parameters())
