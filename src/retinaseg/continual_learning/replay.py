"""Experience-replay buffer selection (ADR-0007 §2.4, ADR-0020 §3).

The buffer is a fixed-size, stratified sample of earlier training data. Groups (diagnosis or
source) get a share proportional to their size, with at least one B-scan each; inside a
group, B-scans are drawn round-robin across volumes so one large volume cannot dominate.
Selection depends only on the seed and the candidate pool, and the chosen ids are recorded.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from retinaseg.continual_learning.data import subset, volume_of
from retinaseg.provenance.hashing import sha256_json
from retinaseg.training.data import SplitTensors


@dataclass(frozen=True)
class ReplayBuffer:
    data: SplitTensors
    image_ids: tuple[str, ...]
    allocation: dict[str, int]

    @property
    def buffer_hash(self) -> str:
        return sha256_json(sorted(self.image_ids))


def allocate(sizes: dict[str, int], total: int) -> dict[str, int]:
    """Proportional allocation (largest remainder), at least 1 per non-empty group."""
    groups = sorted(g for g, n in sizes.items() if n > 0)
    total = min(total, sum(sizes[g] for g in groups))
    if total < len(groups):
        raise ValueError(f"buffer of {total} cannot cover {len(groups)} groups")
    alloc = dict.fromkeys(groups, 1)
    rest = total - len(groups)
    weights = np.asarray([sizes[g] - 1 for g in groups], dtype=np.float64)
    if rest and weights.sum() > 0:
        raw = weights / weights.sum() * rest
        base = np.minimum(np.floor(raw).astype(int), weights.astype(int))
        for g, b in zip(groups, base, strict=True):
            alloc[g] += int(b)
        left = total - sum(alloc.values())
        for j in np.argsort(-(raw - base)):
            if left == 0:
                break
            g = groups[int(j)]
            if alloc[g] < sizes[g]:
                alloc[g] += 1
                left -= 1
    return alloc


def select_replay(
    pool: SplitTensors, size: int, seed: int, groups: tuple[str, ...] | None = None
) -> ReplayBuffer:
    """Draw ``size`` B-scans from ``pool``, stratified by diagnosis group."""
    rng = np.random.default_rng(seed)
    by_group: dict[str, list[int]] = {}
    for i, d in enumerate(pool.diagnosis):
        if groups is None or d in groups:
            by_group.setdefault(d, []).append(i)
    alloc = allocate({g: len(v) for g, v in by_group.items()}, size)
    chosen: list[int] = []
    for g, n in alloc.items():
        vols: dict[str, list[int]] = {}
        for i in by_group[g]:
            vols.setdefault(volume_of(pool.image_ids[i]), []).append(i)
        queues = [list(rng.permutation(v)) for _, v in sorted(vols.items())]
        order = [queues[j] for j in rng.permutation(len(queues))]
        picked: list[int] = []
        while len(picked) < n:
            for q in order:
                if q and len(picked) < n:
                    picked.append(int(q.pop()))
        chosen.extend(picked)
    chosen.sort()
    data = subset(pool, chosen)
    return ReplayBuffer(data, data.image_ids, alloc)
