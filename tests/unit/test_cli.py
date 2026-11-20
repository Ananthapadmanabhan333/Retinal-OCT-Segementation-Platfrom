"""Tests for the `retinaseg` CLI (WP1.12, partial)."""

from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from retinaseg import RUO_NOTICE, __version__
from retinaseg.cli import app
from retinaseg.config import config_hash, load_experiment_config

runner = CliRunner()


def test_version_prints_version_and_ruo_notice_on_stderr() -> None:
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert result.stdout.strip() == __version__
    assert RUO_NOTICE in result.stderr


def test_config_validate_ok_and_placeholder_warning(example_config_path: Path) -> None:
    result = runner.invoke(app, ["config", "validate", str(example_config_path)])
    assert result.exit_code == 0
    assert result.stdout.startswith("OK example-attention-unet sha256:")
    assert "placeholder" in result.stderr


def test_config_hash_matches_library(example_config_path: Path) -> None:
    result = runner.invoke(app, ["config", "hash", str(example_config_path)])
    assert result.exit_code == 0
    assert result.stdout.strip() == config_hash(load_experiment_config(example_config_path))


def test_config_validate_invalid_exits_2(tmp_path: Path) -> None:
    bad = tmp_path / "bad.yaml"
    bad.write_text("name: x\n", encoding="utf-8")
    result = runner.invoke(app, ["config", "validate", str(bad)])
    assert result.exit_code == 2
    assert "INVALID" in result.stderr


def test_ontology_show_outputs_json() -> None:
    result = runner.invoke(app, ["ontology", "show"])
    assert result.exit_code == 0
    data = json.loads(result.stdout)
    assert data["version"] == "0.1.0-draft"
    assert len(data["classes"]) == 12


def test_env_outputs_json() -> None:
    result = runner.invoke(app, ["env"])
    assert result.exit_code == 0
    assert json.loads(result.stdout)["schema_version"] == 1


def test_env_require_cuda_fails_without_cuda() -> None:
    env = json.loads(runner.invoke(app, ["env"]).stdout)
    result = runner.invoke(app, ["env", "--require-cuda"])
    expected = 0 if env["accelerator"]["cuda_available"] else 1
    assert result.exit_code == expected
