"""Configuration for learning runs, gate policies and the pre-registered study (ADR-0020).

All models are frozen and reject unknown keys, like the experiment configs. Values are not
recommendations: the gate policy carries an explicit status, and a ``provisional`` policy
is reported as such everywhere it is used.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import Field, model_validator

from retinaseg.config.schemas import DATASET_VERSION_PATTERN, StrictModel
from retinaseg.provenance.hashing import sha256_json

Method = Literal["full", "finetune", "replay"]
METHODS: tuple[Method, ...] = ("full", "finetune", "replay")
METHOD_LABEL: dict[str, str] = {
    "full": "Full retraining",
    "finetune": "Incremental fine-tuning",
    "replay": "Fine-tuning with experience replay",
}


class Recipe(StrictModel):
    """Optimisation schedule of one learning step."""

    learning_rate: float = Field(gt=0.0)
    max_epochs: int = Field(ge=1)
    iterations_per_epoch: int | None = Field(
        default=None, ge=1, description="None = one pass over the training samples."
    )
    warmup_epochs: int = Field(default=0, ge=0)
    min_learning_rate: float = Field(default=1e-6, ge=0.0)
    early_stopping_patience: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _check(self) -> Recipe:
        if self.warmup_epochs >= self.max_epochs:
            raise ValueError("warmup_epochs must be < max_epochs")
        return self


class ReplayConfig(StrictModel):
    buffer_size: int = Field(ge=1)
    ratio: float = Field(gt=0.0, lt=1.0, description="Share of each batch drawn from replay.")


class LearningConfig(StrictModel):
    """How candidates are trained from a champion (platform learning runs)."""

    finetune: Recipe
    full: Recipe
    replay: ReplayConfig
    holdout_fraction: float = Field(
        default=0.2, ge=0.0, lt=1.0, description="Share of correction subjects held out."
    )
    max_layer_order_violation: float = Field(
        default=0.05,
        ge=0.0,
        le=1.0,
        description="Refuse a B-scan whose share of columns with broken layer order exceeds this.",
    )
    leakage_similarity: float = Field(default=0.95, gt=0.0, le=1.0)


class GatePolicy(StrictModel):
    """Margins and minimums of the validation gates (ADR-0007 §3, ADR-0020 §4)."""

    version: str = Field(min_length=1)
    status: Literal["provisional", "agreed"]
    status_note: str = ""
    confidence: float = Field(default=0.95, gt=0.5, lt=1.0)
    bootstrap_samples: int = Field(default=5000, ge=200)
    bootstrap_seed: int = 0
    non_inferiority_margin: float = Field(ge=0.0, description="Foreground Dice, overall.")
    per_layer_margin: float = Field(ge=0.0)
    forgetting_margin: float = Field(ge=0.0)
    subgroup_margin: float = Field(ge=0.0)
    calibration_margin: float = Field(ge=0.0, description="Expected calibration error.")
    max_image_drop: float = Field(gt=0.0, le=1.0, description="Largest per-image Dice loss.")
    min_holdout_images: int = Field(ge=1)
    min_holdout_volumes: int = Field(ge=1)
    max_inference_time_ratio: float = Field(gt=1.0)
    calibration_bins: int = Field(default=15, ge=5)

    @property
    def policy_hash(self) -> str:
        return sha256_json(self.model_dump(mode="json"))


class StudyProtocol(StrictModel):
    """Pre-registered diagnosis-incremental simulation (ADR-0020 §6)."""

    name: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]*$")
    description: str = ""
    base_config: str = Field(description="Experiment config whose recipe the base model uses.")
    dataset_version: str = Field(pattern=DATASET_VERSION_PATTERN)
    split_id: str = Field(pattern=r"^[0-9a-f]{12}$")
    old_groups: tuple[str, ...] = Field(min_length=1)
    new_groups: tuple[str, ...] = Field(min_length=1)
    rounds: int = Field(ge=1)
    round_seed: int
    seeds: tuple[int, ...] = Field(min_length=1)
    methods: tuple[Method, ...] = METHODS
    base: Recipe
    finetune: Recipe
    replay: ReplayConfig
    calibration_bins: int = Field(default=15, ge=5)
    bootstrap_samples: int = Field(default=5000, ge=200)

    @model_validator(mode="after")
    def _check(self) -> StudyProtocol:
        if set(self.old_groups) & set(self.new_groups):
            raise ValueError("old_groups and new_groups overlap")
        return self

    @property
    def protocol_hash(self) -> str:
        return sha256_json(self.model_dump(mode="json"))


def _load_yaml(path: Path) -> object:
    with path.open(encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def load_policy(path: Path) -> GatePolicy:
    return GatePolicy.model_validate(_load_yaml(path))


def load_learning_config(path: Path) -> LearningConfig:
    return LearningConfig.model_validate(_load_yaml(path))


def load_protocol(path: Path) -> StudyProtocol:
    return StudyProtocol.model_validate(_load_yaml(path))
