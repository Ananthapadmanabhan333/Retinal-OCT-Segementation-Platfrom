"""Training sources for continual learning: dataset subsets and correction sets.

A **correction set** is the immutable, content-addressed form of approved corrections
(ADR-0020 §2). It is built from an export bundle written by the platform:

    bundle/
      bundle.json          snapshot metadata (queue entries, criteria, provenance)
      <entry_id>.npz       image (Z,H,W) and labels (Z,H,W): band + 1, 0 = unlabelled

and stored as ``data/processed/corrections/<short-sha>/`` with ``manifest.json`` plus one
``<entry_id>.npz`` per entry (images raw, labels as band ids with 255 = unlabelled). The
version id is the hash of the manifest, which lists every file's SHA-256. Directories are
create-only, so a version can never change after it is written.
"""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
import torch

from retinaseg.data.preprocessing import PreprocessingConfig, normalize_intensity
from retinaseg.provenance.hashing import IntegrityError, sha256_file, sha256_json
from retinaseg.training.data import IGNORE_INDEX, DataSetupError, SplitTensors, sample_batch

CORRECTIONS_DIR = Path("processed") / "corrections"
CORRECTION_SLOT = "approved"


# --- dataset subsets ----------------------------------------------------------------------------


def volume_of(image_id: str) -> str:
    return image_id.rsplit("/", 1)[0]


def subset(data: SplitTensors, keep: list[int]) -> SplitTensors:
    """Rows ``keep`` of a split (order preserved)."""
    if not keep:
        raise DataSetupError("empty subset")
    idx = torch.as_tensor(keep, dtype=torch.long)
    return SplitTensors(
        tuple(data.image_ids[i] for i in keep),
        tuple(data.diagnosis[i] for i in keep),
        data.slots,
        data.images[idx],
        data.labels[idx],
        data.available[idx],
    )


def by_groups(data: SplitTensors, groups: tuple[str, ...] | list[str]) -> SplitTensors:
    return subset(data, [i for i, d in enumerate(data.diagnosis) if d in set(groups)])


def by_volumes(data: SplitTensors, volumes: set[str]) -> SplitTensors:
    return subset(data, [i for i, v in enumerate(data.image_ids) if volume_of(v) in volumes])


def concat(parts: list[SplitTensors]) -> SplitTensors:
    """Concatenate splits with the same image size and grading slots."""
    if len(parts) == 1:
        return parts[0]
    first = parts[0]
    for p in parts[1:]:
        if p.images.shape[1:] != first.images.shape[1:] or p.slots != first.slots:
            raise DataSetupError("cannot concatenate splits with different sizes or slots")
    return SplitTensors(
        tuple(i for p in parts for i in p.image_ids),
        tuple(d for p in parts for d in p.diagnosis),
        first.slots,
        torch.cat([p.images for p in parts]),
        torch.cat([p.labels for p in parts]),
        torch.cat([p.available for p in parts]),
    )


def arrival_rounds(data: SplitTensors, rounds: int, seed: int) -> list[list[str]]:
    """Assign volumes to ``rounds`` arrival rounds (volume-level, fixed seed, near-equal)."""
    volumes = sorted({volume_of(i) for i in data.image_ids})
    if len(volumes) < rounds:
        raise DataSetupError(f"{len(volumes)} volumes cannot fill {rounds} rounds")
    order = np.random.default_rng(seed).permutation(len(volumes))
    return [sorted(volumes[j] for j in chunk) for chunk in np.array_split(order, rounds)]


# --- mixture sampling ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Source:
    name: str
    data: SplitTensors
    weight: float
    group: str = "all"


def sample_mixture(
    sources: list[Source],
    batch_size: int,
    patch_size: tuple[int, int],
    label_strategy: str,
    generator: torch.Generator,
) -> tuple[torch.Tensor, torch.Tensor]:
    """One batch drawn from ``sources`` in proportion to their weights.

    Sources are organised in **groups**. Rows are split between groups with fixed per-batch
    counts (largest remainder), so a 50 % replay ratio (groups "new" / "replay") puts exactly
    half of every batch on replay. *Within* a group, every row picks its source at random with
    probability proportional to the weights, so a small source is sampled at its true rate
    instead of being rounded away (a 3 % source gets about 3 % of rows over an epoch).
    """
    weights = np.asarray([s.weight for s in sources], dtype=np.float64)
    if (weights <= 0).any() or not np.isfinite(weights).all():
        raise ValueError("source weights must be positive and finite")
    groups: dict[str, list[int]] = {}
    for i, s in enumerate(sources):
        groups.setdefault(s.group, []).append(i)
    names = list(groups)
    totals = np.asarray([weights[groups[g]].sum() for g in names])
    raw = totals / totals.sum() * batch_size
    counts = np.floor(raw).astype(int)
    for k in np.argsort(-(raw - counts), kind="stable")[: batch_size - counts.sum()]:
        counts[k] += 1
    per_source = np.zeros(len(sources), dtype=int)
    for g, n in zip(names, counts, strict=True):
        if n == 0:
            continue
        members = groups[g]
        if len(members) == 1:
            per_source[members[0]] += n
            continue
        w = torch.as_tensor(weights[members], dtype=torch.float64)
        picks = torch.multinomial(w, int(n), replacement=True, generator=generator)
        for j in picks.tolist():
            per_source[members[j]] += 1
    xs, ys = [], []
    for source, n in zip(sources, per_source, strict=True):
        if n:
            x, y = sample_batch(source.data, int(n), patch_size, label_strategy, generator)
            xs.append(x)
            ys.append(y)
    return torch.cat(xs), torch.cat(ys)


# --- correction sets ----------------------------------------------------------------------------


@dataclass(frozen=True)
class CorrectionSet:
    version: str
    directory: Path
    manifest: dict[str, Any]

    @property
    def entries(self) -> list[dict[str, Any]]:
        return list(self.manifest["entries"])


def _decode(stored: npt.NDArray[Any], n_bands: int) -> npt.NDArray[np.uint8]:
    values = set(np.unique(stored).tolist())
    bad = values - set(range(n_bands + 1))
    if bad:
        raise DataSetupError(f"label values {sorted(bad)[:5]} outside 0..{n_bands}")
    out = stored.astype(np.int16) - 1
    out[stored == 0] = IGNORE_INDEX
    return out.astype(np.uint8)


def ingest_bundle(bundle: Path, data_root: Path, n_bands: int) -> CorrectionSet:
    """Convert a platform export bundle into an immutable correction set.

    Structural problems (missing files, wrong shapes, label values) raise; content checks
    such as layer order and leakage are done by :mod:`retinaseg.continual_learning.validation`.
    """
    meta = json.loads((bundle / "bundle.json").read_text(encoding="utf-8"))
    staging = data_root / CORRECTIONS_DIR / f".staging-{datetime.now(UTC):%Y%m%dT%H%M%S%f}"
    staging.mkdir(parents=True)
    try:
        entries = []
        for entry in sorted(meta["entries"], key=lambda e: e["entry_id"]):
            src = bundle / f"{entry['entry_id']}.npz"
            if not src.is_file():
                raise DataSetupError(f"bundle is missing {src.name}")
            with np.load(src, allow_pickle=False) as z:
                image, stored = z["image"], z["labels"]
            if image.ndim != 3 or image.shape != stored.shape:
                raise DataSetupError(
                    f"{entry['entry_id']}: image {image.shape} and labels {stored.shape} differ"
                )
            labels = _decode(stored, n_bands)
            out = staging / src.name
            np.savez_compressed(out, image=image, labels=labels)
            entries.append(
                {
                    **{k: entry.get(k) for k in _ENTRY_KEYS},
                    "file": out.name,
                    "file_sha256": sha256_file(out),
                    "shape": list(image.shape),
                    "image_dtype": str(image.dtype),
                }
            )
        manifest = {
            "kind": "rls-correction-set",
            "format": 1,
            "n_bands": n_bands,
            "label_encoding": "band id, 255 = unlabelled",
            "snapshot": {k: meta.get(k) for k in ("snapshot_id", "created_at", "criteria")},
            "entries": entries,
            "simulated": bool(meta.get("simulated", False)),
        }
        version = sha256_json(manifest)
        manifest["version"] = version
        target = data_root / CORRECTIONS_DIR / version.split(":")[1][:12]
        if target.exists():
            existing = load_correction_set(target)
            if existing.version != version:
                raise IntegrityError(f"{target} exists with a different version")
            return existing
        (staging / "manifest.json").write_text(
            json.dumps(manifest, indent=1) + "\n", encoding="utf-8"
        )
        staging.rename(target)
        return CorrectionSet(version, target, manifest)
    finally:
        if staging.exists():
            shutil.rmtree(staging)


_ENTRY_KEYS = (
    "entry_id",
    "annotation_id",
    "image_id",
    "image_sha256",
    "labels_blob",
    "subject_pseudonym",
    "status",
    "annotation_status",
    "quality",
    "model_version",
    "revision",
    "dataset_version",
    "provenance_note",
    "research_only",
)


def load_correction_set(directory: Path) -> CorrectionSet:
    """Load and verify a correction set (every file hash and the manifest hash)."""
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    claimed = manifest.pop("version")
    if sha256_json(manifest) != claimed:
        raise IntegrityError(f"{directory}: manifest hash does not match its version")
    for e in manifest["entries"]:
        actual = sha256_file(directory / e["file"])
        if actual != e["file_sha256"]:
            raise IntegrityError(f"{e['file']}: sha256 {actual} != {e['file_sha256']}")
    manifest["version"] = claimed
    return CorrectionSet(claimed, directory, manifest)


def correction_arrays(
    cs: CorrectionSet, entry: dict[str, Any]
) -> tuple[npt.NDArray[Any], npt.NDArray[np.uint8]]:
    with np.load(cs.directory / entry["file"], allow_pickle=False) as z:
        return z["image"], z["labels"]


def correction_tensors(
    cs: CorrectionSet,
    entry_ids: list[str],
    preprocessing: PreprocessingConfig,
    excluded: dict[str, set[int]] | None = None,
    diagnosis: str = "correction",
) -> list[SplitTensors]:
    """B-scans of the chosen entries as tensors, grouped by image size.

    ``excluded`` maps entry id to B-scan indices removed by validation (never trained on).
    """
    excluded = excluded or {}
    groups: dict[tuple[int, int], list[tuple[str, npt.NDArray[Any], npt.NDArray[Any]]]] = {}
    for entry in cs.entries:
        if entry["entry_id"] not in entry_ids:
            continue
        image, labels = correction_arrays(cs, entry)
        for k in range(image.shape[0]):
            if k in excluded.get(entry["entry_id"], set()):
                continue
            if (labels[k] != IGNORE_INDEX).sum() == 0:
                continue
            norm = normalize_intensity(image[k], preprocessing)[0]
            groups.setdefault(norm.shape, []).append(
                (f"corr/{entry['entry_id']}/{k}", norm, labels[k])
            )
    out = []
    for _, rows in sorted(groups.items()):
        out.append(
            SplitTensors(
                tuple(r[0] for r in rows),
                tuple(diagnosis for _ in rows),
                (CORRECTION_SLOT,),
                torch.from_numpy(np.stack([r[1] for r in rows]).astype(np.float16)),
                torch.from_numpy(np.stack([r[2] for r in rows]))[:, None].contiguous(),
                torch.ones((len(rows), 1), dtype=torch.bool),
            )
        )
    return out


def split_by_subject(
    entries: list[dict[str, Any]], holdout_fraction: float, seed: int
) -> tuple[list[str], list[str]]:
    """Entry ids for training and holdout; one pseudonym is never on both sides."""
    subjects = sorted({str(e.get("subject_pseudonym")) for e in entries})
    n_hold = round(len(subjects) * holdout_fraction)
    if holdout_fraction > 0 and len(subjects) >= 2:
        n_hold = max(1, min(n_hold, len(subjects) - 1))
    else:
        n_hold = 0
    order = np.random.default_rng(seed).permutation(len(subjects))
    held = {subjects[j] for j in order[:n_hold]}
    train = [e["entry_id"] for e in entries if str(e.get("subject_pseudonym")) not in held]
    hold = [e["entry_id"] for e in entries if str(e.get("subject_pseudonym")) in held]
    return train, hold
