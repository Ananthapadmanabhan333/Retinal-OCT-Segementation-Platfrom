"""Experiment configuration schemas.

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
    split_id: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{12}$", description="Split manifest ID (ADR-0009)."
    )
    data_root: str = "data"
    ontology_version: str = Field(min_length=1)
    patch_size: tuple[int, int] = Field(
        description="Training crop (height, width) in native pixels; axial x lateral."
    )
    normalization: Literal["zscore", "minmax", "percentile"] = "percentile"
    label_strategy: Literal["random_grading", "grading_1"] = Field(
        default="random_grading",
        description="Training target per sample: a random usable grading each time, or slot 1.",
    )

    @model_validator(mode="after")
    def _check_patch(self) -> DataConfig:
        if any(dim < 16 for dim in self.patch_size):
            raise ValueError("patch_size dimensions must each be >= 16 pixels")
        return self

    @property
    def is_placeholder_dataset(self) -> bool:
        """True while no real dataset version has been assigned."""
        return self.dataset_version == PLACEHOLDER_DATASET_VERSION


class AugmentationConfig(StrictModel):
    """Training-time augmentation (applied on the GPU, identically to image and labels).

    Vertical flips and large rotations are intentionally *not configurable*: they would
    invert or scramble the anatomical layer order along each A-scan (ADR-0004).
    """

    lateral_flip_prob: float = Field(default=0.5, ge=0.0, le=1.0)
    intensity_scale_range: tuple[float, float] = (0.9, 1.1)
    intensity_shift_range: tuple[float, float] = (-0.05, 0.05)
    gamma_range: tuple[float, float] = (1.0, 1.0)
    gaussian_noise_std: float = Field(default=0.0, ge=0.0)

    @model_validator(mode="after")
    def _check_ranges(self) -> AugmentationConfig:
        for name in ("intensity_scale_range", "gamma_range"):
            low, high = getattr(self, name)
            if not (0.0 < low <= high):
                raise ValueError(f"{name} must satisfy 0 < low <= high")
        low, high = self.intensity_shift_range
        if low > high:
            raise ValueError("intensity_shift_range must satisfy low <= high")
        return self


class ModelConfig(StrictModel):
    """2D U-Net family hyper-parameters (ADR-0004, ADR-0016).

    Architectures: ``rls_unet`` / ``rls_attention_unet`` = in-house networks built from
    shared blocks (identical except attention gates); ``unet`` / ``attention_unet`` =
    MONAI reference implementations. All return logits.
    """

    architecture: Literal["unet", "attention_unet", "rls_unet", "rls_attention_unet"] = "unet"
    spatial_dims: Literal[2] = 2
    in_channels: int = Field(default=1, ge=1)
    out_channels: int = Field(ge=2, description="Number of label classes predicted.")
    channels: tuple[int, ...] = Field(min_length=2)
    strides: tuple[int, ...] = Field(min_length=1)
    num_res_units: int = Field(default=2, ge=0, description="MONAI 'unet' only.")
    upsample: Literal["transpose", "bilinear"] = Field(
        default="transpose", description="In-house decoders only."
    )
    attention_inter_ratio: float = Field(
        default=0.5, gt=0.0, le=2.0, description="Gate width = ratio x skip channels (rls_*)."
    )
    norm: Literal["batch", "instance", "group"] = "batch"
    norm_groups: int = Field(default=8, ge=1, description="Used when norm == 'group'.")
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
        if self.norm == "group":
            # MONAI's UNet also normalises its output layer, so for it the group count
            # must divide the class count as well (found by inspection, MONAI 1.6.1).
            # In-house gates also normalise their intermediate width.
            widths = list(self.channels)
            if self.architecture == "unet":
                widths.append(self.out_channels)
            if self.architecture == "rls_attention_unet":
                widths += [
                    max(1, round(c * self.attention_inter_ratio)) for c in self.channels[:-1]
                ]
            bad = [c for c in widths if c % self.norm_groups]
            if bad:
                raise ValueError(
                    f"norm_groups={self.norm_groups} must divide every normalised width; "
                    f"offending: {bad}"
                )
        if self.architecture == "attention_unet" and self.norm != "batch":
            raise ValueError("MONAI AttentionUnet only supports batch normalisation")
        return self

    @property
    def downsample_factor(self) -> int:
        """Total spatial downsampling at the bottleneck (product of strides)."""
        return math.prod(self.strides)


class TrainingConfig(StrictModel):
    seed: int = Field(ge=0)
    max_epochs: int = Field(ge=1)
    batch_size: int = Field(ge=1)
    iterations_per_epoch: int | None = Field(
        default=None, ge=1, description="None = ceil(n_train / batch_size)."
    )
    optimizer: Literal["adamw", "adam", "sgd"] = "adamw"
    learning_rate: float = Field(gt=0.0)
    weight_decay: float = Field(default=0.0, ge=0.0)
    momentum: float = Field(default=0.9, ge=0.0, lt=1.0, description="SGD only.")
    scheduler: Literal["none", "cosine", "plateau"] = "cosine"
    warmup_epochs: int = Field(default=0, ge=0)
    min_learning_rate: float = Field(default=1e-6, ge=0.0)
    plateau_patience: int = Field(default=5, ge=1)
    plateau_factor: float = Field(default=0.5, gt=0.0, lt=1.0)
    dice_weight: float = Field(default=1.0, ge=0.0)
    ce_weight: float = Field(default=1.0, ge=0.0)
    amp: bool = True
    grad_accum_steps: int = Field(default=1, ge=1)
    grad_clip_norm: float | None = Field(default=None, gt=0.0)
    early_stopping_patience: int | None = Field(default=None, ge=1)
    deterministic: bool = True
    device: Literal["auto", "cuda", "cpu"] = "auto"

    @model_validator(mode="after")
    def _check_loss(self) -> TrainingConfig:
        if self.dice_weight == 0.0 and self.ce_weight == 0.0:
            raise ValueError("at least one of dice_weight / ce_weight must be > 0")
        if self.warmup_epochs >= self.max_epochs:
            raise ValueError("warmup_epochs must be < max_epochs")
        return self


class TrackingConfig(StrictModel):
    tracking_uri: str = "sqlite:///mlruns/mlflow.db"
    artifact_location: str = "mlruns/artifacts"
    experiment_name: str = Field(default="rls-baselines", min_length=1)
    output_dir: str = Field(default="checkpoints", description="Run directories (git-ignored).")
    report_dir: str = Field(
        default="reports/experiments", description="Image-free reports (version-controlled)."
    )
    gpu_sample_seconds: float = Field(default=2.0, gt=0.0)
    num_visualizations: int = Field(default=6, ge=0)


class InferenceConfig(StrictModel):
    """MC-dropout inference settings (ADR-0005)."""

    mc_samples: int = Field(default=10, ge=1)
    mc_seed: int = Field(default=0, ge=0)
    tta_lateral_flip: bool = False
    review_uncertainty_threshold: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description=(
            "Normalised predictive entropy (0-1) above which a region is flagged. No default: "
            "a value must be derived from validation data (retinaseg uncertainty report) and "
            "approved under governance; an arbitrary threshold is not allowed."
        ),
    )


class EvaluationConfig(StrictModel):
    ece_bins: int = Field(default=15, ge=2)
    hausdorff_percentile: float = Field(default=95.0, gt=0.0, le=100.0)
    foreground_classes: tuple[int, ...] | None = Field(
        default=None,
        description="Label values averaged into the headline Dice/IoU (None = all classes).",
    )


class ExperimentConfig(StrictModel):
    """Top-level experiment configuration; its hash identifies a run's settings."""

    name: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]*$", max_length=100)
    description: str = ""
    data: DataConfig
    augmentation: AugmentationConfig = AugmentationConfig()
    model: ModelConfig
    training: TrainingConfig
    tracking: TrackingConfig = TrackingConfig()
    inference: InferenceConfig = InferenceConfig()
    evaluation: EvaluationConfig = EvaluationConfig()

    @model_validator(mode="after")
    def _check_cross_field(self) -> ExperimentConfig:
        factor = self.model.downsample_factor
        if any(dim % factor for dim in self.data.patch_size):
            raise ValueError(
                f"data.patch_size {self.data.patch_size} must be divisible by the model "
                f"downsample factor {factor} (product of model.strides)"
            )
        if self.inference.mc_samples > 1 and self.model.dropout == 0.0:
            raise ValueError("inference.mc_samples > 1 requires model.dropout > 0 (MC dropout)")
        if self.data.normalization == "zscore" and self.augmentation.gamma_range != (1.0, 1.0):
            raise ValueError("gamma augmentation needs [0, 1] intensities; not valid with zscore")
        fg = self.evaluation.foreground_classes
        if fg is not None and any(not 0 <= c < self.model.out_channels for c in fg):
            raise ValueError("evaluation.foreground_classes must be valid class indices")
        return self
