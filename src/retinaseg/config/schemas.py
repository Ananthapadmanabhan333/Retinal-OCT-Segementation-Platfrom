"""Experiment configuration schemas (WP1.3).

Every config model is immutable and rejects unknown keys, so a misspelt YAML key fails
loudly instead of being silently ignored. Value ranges are validated here; whether a
value is a *good* choice is decided by experiments, not by this module.
"""

from __future__ import annotations

import math
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

# Dataset version IDs follow `<dataset-slug>@<short-sha256>` (docs/04 §3, ADR-0009).
DATASET_VERSION_PATTERN = r"^[a-z0-9][a-z0-9-]*@[0-9a-f]{8,64}$"
PLACEHOLDER_DATASET_VERSION = "unset@00000000"


class StrictModel(BaseModel):
    """Base for all config models: frozen, no unknown keys."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class DataConfig(StrictModel):
    dataset_version: str = Field(
        pattern=DATASET_VERSION_PATTERN,
        description="Dataset version ID `<slug>@<short-sha256>`.",
    )
    ontology_version: str = Field(min_length=1)
    input_size: tuple[int, int] = Field(
        description="(height, width) in pixels after resize/pad; axial x lateral."
    )
    normalization: Literal["zscore", "minmax"] = "zscore"

    @model_validator(mode="after")
    def _check_input_size(self) -> DataConfig:
        if any(dim < 16 for dim in self.input_size):
            raise ValueError("input_size dimensions must each be >= 16 pixels")
        return self

    @property
    def is_placeholder_dataset(self) -> bool:
        """True while no real dataset version has been assigned (Phase 1 decision D-2)."""
        return self.dataset_version == PLACEHOLDER_DATASET_VERSION


class AugmentationConfig(StrictModel):
    """Training-time augmentation.

    Vertical flips and large rotations are intentionally *not configurable*: they would
    invert or scramble the anatomical layer order along each A-scan (ADR-0004).
    """

    lateral_flip_prob: float = Field(default=0.5, ge=0.0, le=1.0)
    intensity_scale_range: tuple[float, float] = (0.9, 1.1)
    gaussian_noise_std: float = Field(default=0.0, ge=0.0)

    @model_validator(mode="after")
    def _check_scale_range(self) -> AugmentationConfig:
        low, high = self.intensity_scale_range
        if not (0.0 < low <= high):
            raise ValueError("intensity_scale_range must satisfy 0 < low <= high")
        return self


class ModelConfig(StrictModel):
    """2D Attention U-Net hyper-parameters (ADR-0004)."""

    architecture: Literal["attention_unet"] = "attention_unet"
    spatial_dims: Literal[2] = 2
    in_channels: int = Field(default=1, ge=1)
    out_channels: int = Field(ge=2, description="Number of canonical ontology classes.")
    channels: tuple[int, ...] = Field(min_length=2)
    strides: tuple[int, ...] = Field(min_length=1)
    dropout: float = Field(
        default=0.1, ge=0.0, lt=1.0, description="Dropout rate; > 0 required for MC dropout."
    )

    @model_validator(mode="after")
    def _check_shapes(self) -> ModelConfig:
        if len(self.strides) != len(self.channels) - 1:
            raise ValueError("strides must have exactly len(channels) - 1 entries")
        if any(c < 1 for c in self.channels):
            raise ValueError("channels must all be >= 1")
        if any(s < 1 for s in self.strides):
            raise ValueError("strides must all be >= 1")
        return self

    @property
    def downsample_factor(self) -> int:
        """Total spatial downsampling at the bottleneck (product of strides)."""
        return math.prod(self.strides)


class TrainingConfig(StrictModel):
    seed: int = Field(ge=0)
    max_epochs: int = Field(ge=1)
    batch_size: int = Field(ge=1)
    learning_rate: float = Field(gt=0.0)
    weight_decay: float = Field(default=0.0, ge=0.0)
    amp: bool = True
    grad_accum_steps: int = Field(default=1, ge=1)
    early_stopping_patience: int | None = Field(default=None, ge=1)


class InferenceConfig(StrictModel):
    """MC-dropout inference settings (ADR-0005)."""

    mc_samples: int = Field(default=10, ge=1)
    mc_seed: int = Field(default=0, ge=0)
    tta_lateral_flip: bool = False
    review_uncertainty_threshold: float = Field(
        default=0.5,
        ge=0.0,
        le=1.0,
        description="Normalised predictive entropy (0-1) above which a region is flagged.",
    )


class EvaluationConfig(StrictModel):
    ece_bins: int = Field(default=15, ge=2)
    hausdorff_percentile: float = Field(default=95.0, gt=0.0, le=100.0)


class ExperimentConfig(StrictModel):
    """Top-level experiment configuration; its hash identifies a run's settings."""

    name: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]*$", max_length=100)
    description: str = ""
    data: DataConfig
    augmentation: AugmentationConfig = AugmentationConfig()
    model: ModelConfig
    training: TrainingConfig
    inference: InferenceConfig = InferenceConfig()
    evaluation: EvaluationConfig = EvaluationConfig()

    @model_validator(mode="after")
    def _check_cross_field(self) -> ExperimentConfig:
        factor = self.model.downsample_factor
        if any(dim % factor for dim in self.data.input_size):
            raise ValueError(
                f"data.input_size {self.data.input_size} must be divisible by the model "
                f"downsample factor {factor} (product of model.strides)"
            )
        if self.inference.mc_samples > 1 and self.model.dropout == 0.0:
            raise ValueError("inference.mc_samples > 1 requires model.dropout > 0 (MC dropout)")
        return self
