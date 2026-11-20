"""Shared pytest fixtures and marker handling for engine tests."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import pytest
import yaml

ENGINE_DIR = Path(__file__).resolve().parents[1]
EXAMPLE_CONFIG = ENGINE_DIR / "configs" / "example_attention_unet.yaml"


def _cuda_available() -> bool:
    if importlib.util.find_spec("torch") is None:
        return False
    import torch

    return bool(torch.cuda.is_available())


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Skip `gpu`-marked tests when no CUDA device is available.

    Skips are reported (``-ra``), so a run without GPU coverage is visible rather than
    silently "green". GPU verification results must be recorded from a machine with CUDA.
    """
    gpu_items = [item for item in items if item.get_closest_marker("gpu")]
    if gpu_items and not _cuda_available():
        skip_gpu = pytest.mark.skip(reason="CUDA GPU not available")
        for item in gpu_items:
            item.add_marker(skip_gpu)


@pytest.fixture
def example_config_path() -> Path:
    return EXAMPLE_CONFIG


@pytest.fixture
def example_config_dict() -> dict[str, Any]:
    raw = yaml.safe_load(EXAMPLE_CONFIG.read_text(encoding="utf-8"))
    assert isinstance(raw, dict)
    return raw
