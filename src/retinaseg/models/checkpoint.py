"""Hash-verified model checkpoints (FR-MOD-001/004, ADR-0010).

A checkpoint is two files: ``<name>.pt`` (state dict) and ``<name>.json`` (manifest).
The manifest records the SHA-256 of the weights file; loading refuses a mismatch, so a
modified or swapped weights file can never be used silently. Files are create-only.
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import torch
from pydantic import BaseModel, ConfigDict

from retinaseg.config.schemas import ModelConfig
from retinaseg.models.factory import build_model
from retinaseg.provenance.hashing import IntegrityError, sha256_bytes, sha256_file


class CheckpointManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    weights_file: str
    weights_sha256: str
    model: ModelConfig
    epoch: int
    metrics: dict[str, float]
    config_hash: str
    dataset_version: str
    split_id: str | None
    ontology_version: str
    label_mapping: dict[int, str]
    git_commit: str | None
    git_dirty: bool | None
    engine_version: str
    research_only: bool
    created_utc: str
    lineage: dict[str, Any] | None = None  # ADR-0020: parent model, data, method


def save_checkpoint(
    model: torch.nn.Module, directory: Path, name: str, manifest_fields: dict[str, Any]
) -> CheckpointManifest:
    """Write ``<name>.pt`` + ``<name>.json`` into ``directory`` (create-only)."""
    directory.mkdir(parents=True, exist_ok=True)
    buffer = io.BytesIO()
    torch.save(model.state_dict(), buffer)
    data = buffer.getvalue()
    weights = directory / f"{name}.pt"
    with weights.open("xb") as handle:
        handle.write(data)
    manifest = CheckpointManifest(
        weights_file=weights.name, weights_sha256=sha256_bytes(data), **manifest_fields
    )
    with (directory / f"{name}.json").open("x", encoding="utf-8", newline="\n") as handle:
        handle.write(manifest.model_dump_json(indent=1) + "\n")
    return manifest


def load_checkpoint(
    manifest_path: Path, map_location: str | torch.device = "cpu"
) -> tuple[torch.nn.Module, CheckpointManifest]:
    """Rebuild the model from its manifest and load verified weights."""
    manifest = CheckpointManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
    weights = manifest_path.parent / manifest.weights_file
    actual = sha256_file(weights)
    if actual != manifest.weights_sha256:
        raise IntegrityError(
            f"{weights.name}: sha256 {actual} != manifest {manifest.weights_sha256}"
        )
    model = build_model(manifest.model)
    state = torch.load(weights, map_location=map_location, weights_only=True)
    model.load_state_dict(state)
    return model, manifest
