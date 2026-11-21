"""Tests for retinaseg.config (WP1.3, NFR-REP-001/002)."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from retinaseg.config import (
    ConfigError,
    ExperimentConfig,
    ModelConfig,
    config_hash,
    load_experiment_config,
)


def _write(tmp_path: Path, data: Any, name: str = "cfg.yaml") -> Path:
    path = tmp_path / name
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return path


def test_example_config_is_valid(example_config_path: Path) -> None:
    cfg = load_experiment_config(example_config_path)
    assert cfg.name == "example-attention-unet"
    assert cfg.model.downsample_factor == 16
    assert cfg.data.is_placeholder_dataset is True


def test_hash_is_stable_and_independent_of_key_order(
    tmp_path: Path, example_config_dict: dict[str, Any]
) -> None:
    reordered = dict(reversed(list(example_config_dict.items())))
    a = load_experiment_config(_write(tmp_path, example_config_dict, "a.yaml"))
    b = load_experiment_config(_write(tmp_path, reordered, "b.yaml"))
    assert config_hash(a) == config_hash(b)
    assert config_hash(a) == config_hash(a.model_copy())


def test_explicit_default_does_not_change_hash(example_config_dict: dict[str, Any]) -> None:
    without = copy.deepcopy(example_config_dict)
    del without["evaluation"]
    with_defaults = copy.deepcopy(without)
    with_defaults["evaluation"] = {"ece_bins": 15, "hausdorff_percentile": 95.0}
    assert config_hash(ExperimentConfig.model_validate(without)) == config_hash(
        ExperimentConfig.model_validate(with_defaults)
    )


def test_any_value_change_changes_hash(example_config_dict: dict[str, Any]) -> None:
    base = config_hash(ExperimentConfig.model_validate(example_config_dict))
    changed = copy.deepcopy(example_config_dict)
    changed["training"]["learning_rate"] = 0.0001
    assert config_hash(ExperimentConfig.model_validate(changed)) != base


def test_unknown_keys_are_rejected(example_config_dict: dict[str, Any]) -> None:
    bad = copy.deepcopy(example_config_dict)
    bad["training"]["learnign_rate"] = 0.1  # typo must not be silently ignored
    with pytest.raises(ValidationError, match="learnign_rate"):
        ExperimentConfig.model_validate(bad)


def test_vertical_flip_is_not_configurable(example_config_dict: dict[str, Any]) -> None:
    bad = copy.deepcopy(example_config_dict)
    bad["augmentation"]["vertical_flip_prob"] = 0.5
    with pytest.raises(ValidationError):
        ExperimentConfig.model_validate(bad)


def test_configs_are_immutable(example_config_path: Path) -> None:
    cfg = load_experiment_config(example_config_path)
    with pytest.raises(ValidationError):
        cfg.training.seed = 1  # type: ignore[misc]


@pytest.mark.parametrize(
    ("channels", "strides"),
    [((32, 64, 128), (2,)), ((32, 64), (2, 2)), ((32, 0), (2,)), ((32, 64), (0,))],
)
def test_model_shape_validation(channels: tuple[int, ...], strides: tuple[int, ...]) -> None:
    with pytest.raises(ValidationError):
        ModelConfig(out_channels=12, channels=channels, strides=strides)


def test_patch_size_must_be_divisible_by_downsample_factor(
    example_config_dict: dict[str, Any],
) -> None:
    bad = copy.deepcopy(example_config_dict)
    bad["data"]["patch_size"] = [250, 256]
    with pytest.raises(ValidationError, match="divisible"):
        ExperimentConfig.model_validate(bad)


def test_mc_dropout_requires_dropout(example_config_dict: dict[str, Any]) -> None:
    bad = copy.deepcopy(example_config_dict)
    bad["model"]["dropout"] = 0.0
    with pytest.raises(ValidationError, match="MC dropout"):
        ExperimentConfig.model_validate(bad)


@pytest.mark.parametrize("version", ["duke", "Duke@3f9a1c2e", "duke@xyz12345", "duke@3f9a"])
def test_dataset_version_format(example_config_dict: dict[str, Any], version: str) -> None:
    bad = copy.deepcopy(example_config_dict)
    bad["data"]["dataset_version"] = version
    with pytest.raises(ValidationError):
        ExperimentConfig.model_validate(bad)


def test_loader_errors_are_config_errors(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="Cannot read"):
        load_experiment_config(tmp_path / "missing.yaml")

    not_mapping = tmp_path / "list.yaml"
    not_mapping.write_text("- 1\n- 2\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="mapping"):
        load_experiment_config(not_mapping)

    broken = tmp_path / "broken.yaml"
    broken.write_text("a: [1, 2\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="Invalid YAML"):
        load_experiment_config(broken)

    invalid = _write(tmp_path, {"name": "x"}, "invalid.yaml")
    with pytest.raises(ConfigError, match="failed validation"):
        load_experiment_config(invalid)


def test_group_norm_must_divide_channels_and_classes() -> None:
    with pytest.raises(ValidationError, match="norm_groups"):
        ModelConfig(out_channels=6, channels=(16, 32), strides=(2,), norm="group", norm_groups=4)
    ok = ModelConfig(out_channels=6, channels=(16, 32), strides=(2,), norm="group", norm_groups=2)
    assert ok.norm_groups == 2


def test_attention_unet_requires_batch_norm() -> None:
    with pytest.raises(ValidationError, match="batch"):
        ModelConfig(
            architecture="attention_unet",
            out_channels=6,
            channels=(8, 16),
            strides=(2,),
            norm="instance",
        )


def test_gamma_augmentation_rejected_with_zscore(example_config_dict: dict[str, Any]) -> None:
    bad = copy.deepcopy(example_config_dict)
    bad["data"]["normalization"] = "zscore"
    bad["augmentation"]["gamma_range"] = [0.8, 1.2]
    with pytest.raises(ValidationError, match="gamma"):
        ExperimentConfig.model_validate(bad)


def test_baseline_config_is_valid() -> None:
    cfg = load_experiment_config(
        Path(__file__).resolve().parents[2] / "configs/oct5k_unet_baseline.yaml"
    )
    assert cfg.model.architecture == "unet" and cfg.model.out_channels == 6
    assert cfg.data.split_id == "1452ba0402a2"
