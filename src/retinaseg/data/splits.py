"""Subject-level (group-level) train/validation/test splitting (ADR-0009).

The unit of assignment is a *group*: a subject, or several volumes linked by content
(see :mod:`retinaseg.data.duplicates`). No group is ever split across partitions.
"""

from __future__ import annotations

import csv
from collections import Counter, defaultdict
from collections.abc import Mapping
from pathlib import Path

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from retinaseg.provenance.hashing import sha256_json

SPLITS = ("train", "val", "test")


class LeakageError(RuntimeError):
    """A group appears in more than one split."""


class SplitConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    seed: int = Field(ge=0)
    train: float = Field(default=0.70, gt=0, lt=1)
    val: float = Field(default=0.15, ge=0, lt=1)
    test: float = Field(default=0.15, gt=0, lt=1)

    @model_validator(mode="after")
    def _sum_to_one(self) -> SplitConfig:
        if abs(self.train + self.val + self.test - 1.0) > 1e-9:
            raise ValueError("train + val + test must equal 1")
        return self


def _allocate(n: int, fractions: tuple[float, ...]) -> list[int]:
    """Largest-remainder allocation of n items to fractions (each non-empty share >=1)."""
    raw = [n * f for f in fractions]
    counts = [int(np.floor(r)) for r in raw]
    for i in sorted(range(len(raw)), key=lambda i: raw[i] - counts[i], reverse=True)[: n - sum(counts)]:
        counts[i] += 1
    # Guarantee at least one group in every split with a positive fraction when possible.
    for i, f in enumerate(fractions):
        if f > 0 and counts[i] == 0 and n >= len([x for x in fractions if x > 0]):
            donor = int(np.argmax(counts))
            counts[donor] -= 1
            counts[i] += 1
    return counts


def assign_splits(group_strata: Mapping[str, str], cfg: SplitConfig) -> dict[str, str]:
    """Assign each group to a split, stratified by its stratum (e.g. diagnosis).

    Deterministic for a given seed and input; independent of dict ordering.
    """
    rng = np.random.default_rng(cfg.seed)
    by_stratum: dict[str, list[str]] = defaultdict(list)
    for group, stratum in group_strata.items():
        by_stratum[stratum].append(group)
    assignment: dict[str, str] = {}
    fractions = (cfg.train, cfg.val, cfg.test)
    for stratum in sorted(by_stratum):
        groups = sorted(by_stratum[stratum])
        rng.shuffle(groups)
        counts = _allocate(len(groups), fractions)
        start = 0
        for split, count in zip(SPLITS, counts, strict=True):
            for g in groups[start : start + count]:
                assignment[g] = split
            start += count
    return assignment


def check_no_leakage(item_groups: Mapping[str, str], item_splits: Mapping[str, str]) -> None:
    """Raise :class:`LeakageError` if any group's items are in more than one split."""
    seen: dict[str, set[str]] = defaultdict(set)
    for item, group in item_groups.items():
        seen[group].add(item_splits[item])
    leaking = {g: s for g, s in seen.items() if len(s) > 1}
    if leaking:
        raise LeakageError(f"groups in multiple splits: {dict(list(leaking.items())[:3])}")


class SplitManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset_version: str
    config: SplitConfig
    unit: str = "group (subject or content-linked volumes)"
    group_of_volume: dict[str, str]
    split_of_group: dict[str, str]
    counts: dict[str, dict[str, int]]
    research_only: bool

    @property
    def split_id(self) -> str:
        return sha256_json(self.model_dump(mode="json")).removeprefix("sha256:")[:12]


def build_manifest(
    dataset_version: str,
    volume_groups: Mapping[str, str],
    group_strata: Mapping[str, str],
    images_per_volume: Mapping[str, int],
    cfg: SplitConfig,
    research_only: bool,
) -> SplitManifest:
    split_of_group = assign_splits(group_strata, cfg)
    volume_split = {v: split_of_group[g] for v, g in volume_groups.items()}
    check_no_leakage(dict(volume_groups), volume_split)
    counts: dict[str, dict[str, int]] = {s: {} for s in SPLITS}
    for split in SPLITS:
        groups = [g for g, s in split_of_group.items() if s == split]
        vols = [v for v, s in volume_split.items() if s == split]
        strata = Counter(group_strata[g] for g in groups)
        counts[split] = {
            "groups": len(groups),
            "volumes": len(vols),
            "bscans": sum(images_per_volume[v] for v in vols),
            **{f"groups_{k}": n for k, n in sorted(strata.items())},
        }
    return SplitManifest(
        dataset_version=dataset_version,
        config=cfg,
        group_of_volume=dict(sorted(volume_groups.items())),
        split_of_group=dict(sorted(split_of_group.items())),
        counts=counts,
        research_only=research_only,
    )


def write_split_files(
    manifest: SplitManifest,
    rows_by_volume: Mapping[str, list[dict[str, str]]],
    out_dir: Path,
) -> Path:
    """Write ``manifest.json`` and ``{train,val,test}.csv`` into a new directory."""
    target = out_dir / manifest.split_id
    target.mkdir(parents=True, exist_ok=False)  # create-only: never overwrite a split
    (target / "manifest.json").write_text(
        manifest.model_dump_json(indent=1) + "\n", encoding="utf-8", newline="\n"
    )
    for split in SPLITS:
        rows = [
            {**row, "split": split, "group": manifest.group_of_volume[vol]}
            for vol, vol_rows in sorted(rows_by_volume.items())
            if manifest.split_of_group[manifest.group_of_volume[vol]] == split
            for row in vol_rows
        ]
        with (target / f"{split}.csv").open("w", newline="", encoding="utf-8") as handle:
            if rows:
                writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
    return target
