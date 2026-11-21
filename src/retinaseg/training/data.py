"""Training/validation data: hash-verified samples cached as tensors, patch sampling.

Images are cached at native resolution after per-image normalisation; labels are the
native-resolution band maps of every *usable* grading (excluded gradings are absent).
Missing gradings and unlabelled pixels carry ``IGNORE_INDEX``.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import torch

from retinaseg.data.dataset import BoundaryDataset
from retinaseg.data.preprocessing import PreprocessingConfig
from retinaseg.data.schema import DatasetIndex

IGNORE_INDEX = 255


class DataSetupError(RuntimeError):
    """Index, split or tensors do not match the experiment configuration."""


def load_index(data_root: Path, dataset_version: str) -> DatasetIndex:
    dataset, short = dataset_version.split("@")
    path = data_root / "processed" / dataset / short / "index.json"
    if not path.is_file():
        raise DataSetupError(f"dataset index not found: {path} (run the dataset pipeline)")
    index = DatasetIndex.read(path)
    if index.version_id != dataset_version:
        raise DataSetupError(f"{path} has version {index.version_id}, expected {dataset_version}")
    return index


def load_split_ids(data_root: Path, dataset_version: str, split_id: str) -> dict[str, list[str]]:
    dataset, short = dataset_version.split("@")
    split_dir = data_root / "splits" / dataset / short / split_id
    if not (split_dir / "manifest.json").is_file():
        raise DataSetupError(f"split manifest not found in {split_dir}")
    out: dict[str, list[str]] = {}
    for split in ("train", "val", "test"):
        with (split_dir / f"{split}.csv").open(newline="", encoding="utf-8") as handle:
            out[split] = [row["image_id"] for row in csv.DictReader(handle)]
    overlap = set(out["train"]) & (set(out["val"]) | set(out["test"]))
    if overlap or set(out["val"]) & set(out["test"]):
        raise DataSetupError("split files overlap: leakage")
    return out


@dataclass(frozen=True)
class SplitTensors:
    image_ids: tuple[str, ...]
    diagnosis: tuple[str, ...]
    slots: tuple[str, ...]
    images: torch.Tensor  # (N, H, W) float16, normalised
    labels: torch.Tensor  # (N, G, H, W) uint8, IGNORE_INDEX where unavailable
    available: torch.Tensor  # (N, G) bool

    def __len__(self) -> int:
        return len(self.image_ids)


def build_split_tensors(
    index: DatasetIndex,
    data_root: Path,
    image_ids: list[str],
    preprocessing: PreprocessingConfig,
    limit: int | None = None,
) -> SplitTensors:
    """Load, verify and normalise images and labels for one split."""
    ids = image_ids[:limit] if limit else image_ids
    dataset = BoundaryDataset(index, data_root, image_ids=ids, preprocessing=preprocessing)
    slots = tuple(sorted({a.grading_slot for a in index.annotations if a.is_reference_standard}))
    first = dataset[0]
    h, w = first.data.image.shape
    images = torch.empty((len(ids), h, w), dtype=torch.float16)
    labels = torch.full((len(ids), len(slots), h, w), IGNORE_INDEX, dtype=torch.uint8)
    available = torch.zeros((len(ids), len(slots)), dtype=torch.bool)
    diagnosis = []
    for i in range(len(ids)):
        sample = first if i == 0 else dataset[i]
        if sample.data.image.shape != (h, w):
            raise DataSetupError(
                f"{sample.record.image_id}: shape {sample.data.image.shape} != {(h, w)}; "
                "mixed image sizes are not supported by the tensor cache"
            )
        images[i] = torch.from_numpy(sample.data.image.astype(np.float16))
        for g, slot in enumerate(slots):
            if slot in sample.data.labels:
                labels[i, g] = torch.from_numpy(sample.data.labels[slot])
                available[i, g] = True
        if not available[i].any():
            raise DataSetupError(f"{sample.record.image_id}: no usable grading")
        diagnosis.append(sample.record.diagnosis_group)
    return SplitTensors(tuple(ids), tuple(diagnosis), slots, images, labels, available)


def sample_batch(
    data: SplitTensors,
    batch_size: int,
    patch_size: tuple[int, int],
    label_strategy: str,
    generator: torch.Generator,
) -> tuple[torch.Tensor, torch.Tensor]:
    """Random native-resolution patches: images (B,1,ph,pw) float32, labels (B,ph,pw) int64.

    Patches larger than the image are zero-padded (labels padded with IGNORE_INDEX).
    """
    n, h, w = data.images.shape
    ph, pw = patch_size
    idx = torch.randint(0, n, (batch_size,), generator=generator)
    images = torch.zeros((batch_size, 1, ph, pw), dtype=torch.float32)
    labels = torch.full((batch_size, ph, pw), IGNORE_INDEX, dtype=torch.int64)
    for b, i in enumerate(idx.tolist()):
        avail = torch.nonzero(data.available[i]).flatten()
        if label_strategy == "grading_1" and bool(data.available[i, 0]):
            g = 0
        else:
            g = int(avail[torch.randint(0, len(avail), (1,), generator=generator)])
        top = int(torch.randint(0, max(h - ph, 0) + 1, (1,), generator=generator))
        left = int(torch.randint(0, max(w - pw, 0) + 1, (1,), generator=generator))
        ch, cw = min(ph, h), min(pw, w)
        images[b, 0, :ch, :cw] = data.images[i, top : top + ch, left : left + cw].float()
        labels[b, :ch, :cw] = data.labels[i, g, top : top + ch, left : left + cw].long()
    return images, labels
