"""YAML loading and hashing of experiment configs."""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, ValidationError

from retinaseg.config.schemas import ExperimentConfig
from retinaseg.provenance.hashing import sha256_json


class ConfigError(ValueError):
    """A config file could not be read, parsed, or validated."""


def load_experiment_config(path: Path) -> ExperimentConfig:
    """Load and validate an experiment config from a YAML file."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"Cannot read config {path.name}: {exc.strerror}") from exc
    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ConfigError(f"Invalid YAML in {path.name}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigError(f"Config {path.name} must be a YAML mapping at the top level")
    try:
        return ExperimentConfig.model_validate(raw)
    except ValidationError as exc:
        raise ConfigError(f"Config {path.name} failed validation:\n{exc}") from exc


def config_hash(config: BaseModel) -> str:
    """SHA-256 of the canonical JSON of the fully resolved config (defaults included).

    Resolving defaults first means two YAML files that differ only in whether a default
    is written out explicitly produce the same hash, while any effective value change
    produces a different one.
    """
    return sha256_json(config.model_dump(mode="json"))
