"""Dataset metadata schema (ADR-0008, ADR-0009, FR-ING-002/005).

The index records *facts about files*: content hashes, geometry, calibration status,
annotation origin and licence flags. It never contains pixel data, and it identifies
subjects only by the dataset's own pseudonymous volume names.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from retinaseg.provenance.hashing import sha256_json

INDEX_SCHEMA_VERSION = 1

CalibrationSource = Literal[
    "dicom", "vendor_metadata", "dataset_documentation_nominal", "unknown"
]
AnnotationOrigin = Literal[
    "manual",
    "manual_corrected_from_model_presegmentation",
    "automatic_model_output",
    "derived",
]
Eye = Literal["OD", "OS", "unknown"]
CommercialUse = Literal["granted", "not_granted", "unknown"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SpatialCalibration(_Strict):
    """Physical pixel spacing, with an explicit trust level.

    Measurements in micrometres are allowed only when both spacings are known **and**
    verified (FR-SEG-005).
    """

    axial_um_per_px: float | None = Field(default=None, gt=0)
    lateral_um_per_px: float | None = Field(default=None, gt=0)
    source: CalibrationSource
    verified: bool
    note: str = ""

    @property
    def measurements_allowed(self) -> bool:
        return (
            self.verified
            and self.axial_um_per_px is not None
            and self.lateral_um_per_px is not None
        )

    def scaled(self, axial_factor: float, lateral_factor: float) -> SpatialCalibration:
        """Calibration after resampling by the given factors (new_size / old_size)."""
        return self.model_copy(
            update={
                "axial_um_per_px": None
                if self.axial_um_per_px is None
                else self.axial_um_per_px / axial_factor,
                "lateral_um_per_px": None
                if self.lateral_um_per_px is None
                else self.lateral_um_per_px / lateral_factor,
                "note": (self.note + f" | resampled axial x{axial_factor:.6g}, "
                         f"lateral x{lateral_factor:.6g}").strip(" |"),
            }
        )


class ImageRecord(_Strict):
    """One B-scan image as stored on disk (native geometry)."""

    image_id: str = Field(description="Stable ID: dataset + volume + B-scan index.")
    dataset: str
    subject_id: str = Field(description="Pseudonymous; for OCT5k = volume name (assumption).")
    volume_id: str
    eye: Eye = "unknown"
    diagnosis_group: str
    bscan_index: int = Field(ge=0)
    relpath: str = Field(description="POSIX path relative to the data root.")
    sha256: str
    height: int = Field(gt=0)
    width: int = Field(gt=0)
    dtype: str
    device: str
    calibration: SpatialCalibration
    commercial_use: CommercialUse
    research_only: bool


class AnnotationRecord(_Strict):
    """One annotation file of one B-scan (one grading)."""

    annotation_id: str
    image_id: str
    grading_slot: str = Field(description="Dataset's grading slot; not necessarily one person.")
    origin: AnnotationOrigin
    is_reference_standard: bool
    format: str
    relpath: str
    sha256: str
    space_height: int = Field(gt=0, description="Pixel space the annotation was drawn in.")
    space_width: int = Field(gt=0)
    boundary_names: tuple[str, ...] = ()
    commercial_use: CommercialUse
    exclusion_reason: str | None = Field(
        default=None,
        description="Set when the file must not be used as ground truth (kept for provenance).",
    )

    @property
    def usable_reference(self) -> bool:
        return self.is_reference_standard and self.exclusion_reason is None

    @model_validator(mode="after")
    def _model_output_is_never_reference(self) -> AnnotationRecord:
        if self.origin == "automatic_model_output" and self.is_reference_standard:
            raise ValueError("automatic model output can never be a reference standard")
        return self


class SourceRecord(_Strict):
    source_id: str
    sha256: str
    licence: str
    commercial_use: CommercialUse


class DatasetIndex(_Strict):
    schema_version: int = INDEX_SCHEMA_VERSION
    dataset: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*$")
    ontology_version: str
    label_mapping: dict[int, str]
    sources: tuple[SourceRecord, ...]
    images: tuple[ImageRecord, ...]
    annotations: tuple[AnnotationRecord, ...]
    notes: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _referential_integrity(self) -> DatasetIndex:
        ids = [i.image_id for i in self.images]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate image_id in index")
        known = set(ids)
        orphans = [a.annotation_id for a in self.annotations if a.image_id not in known]
        if orphans:
            raise ValueError(f"annotations reference unknown images: {orphans[:3]}")
        ann_ids = [a.annotation_id for a in self.annotations]
        if len(ann_ids) != len(set(ann_ids)):
            raise ValueError("duplicate annotation_id in index")
        return self

    @property
    def version_id(self) -> str:
        """`<dataset>@<12 hex>`: SHA-256 of the canonical index content (ADR-0009)."""
        digest = sha256_json(self.model_dump(mode="json")).removeprefix("sha256:")
        return f"{self.dataset}@{digest[:12]}"

    @property
    def research_only(self) -> bool:
        return any(i.research_only for i in self.images)

    def write(self, path: Path) -> None:
        """Create-only write; refuses to overwrite an existing index."""
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(self.model_dump_json(indent=1))
            handle.write("\n")

    @classmethod
    def read(cls, path: Path) -> DatasetIndex:
        return cls.model_validate_json(path.read_text(encoding="utf-8"))
