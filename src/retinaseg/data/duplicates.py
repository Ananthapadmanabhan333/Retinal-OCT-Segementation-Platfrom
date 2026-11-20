"""Content-based linkage of volumes to reduce patient-level leakage.

When a dataset has no patient identifiers, two volumes could still come from the same
scan session (or be duplicated in packaging). This module links volumes that share
exact pixel content, or near-identical B-scans (including a lateral mirror), so they
are always assigned to the same split. It cannot detect fellow eyes reliably; that
residual risk is documented in the dataset datasheet.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import cv2
import numpy as np
import numpy.typing as npt

THUMB = 128
DEFAULT_THRESHOLD = 0.95

# Feature choice is evidence-based (OCT5k real data, 2026-11-21): with plain 32x32
# thumbnails, B-scans of *different* volumes reached cosine similarity 0.97 (layered
# retina images look alike at low resolution), too close to any duplicate threshold.
# High-pass 128x128 features gave cross-volume best matches of p99 0.71 / max 0.78,
# while a duplicated image scores ~1.0. Threshold 0.95 leaves a wide margin.


def thumbnail(image: npt.NDArray[np.generic]) -> npt.NDArray[np.float32]:
    """Unit-norm, high-pass 128x128 feature vector for near-duplicate detection."""
    small = cv2.resize(image.astype(np.float32), (THUMB, THUMB), interpolation=cv2.INTER_AREA)
    high = small - cv2.GaussianBlur(small, (0, 0), THUMB / 16)
    v = high.astype(np.float64).ravel()
    v -= v.mean()
    norm = np.linalg.norm(v)
    return np.asarray(v / norm if norm > 0 else v, dtype=np.float32)


@dataclass(frozen=True)
class LinkEvidence:
    volume_a: str
    volume_b: str
    kind: str  # "exact" | "near_duplicate" | "near_duplicate_mirrored"
    score: float


@dataclass(frozen=True)
class LinkageResult:
    groups: dict[str, str]  # volume_id -> group_id
    links: tuple[LinkEvidence, ...]
    top_cross_volume_similarity: tuple[LinkEvidence, ...]


class _UnionFind:
    def __init__(self, items: Sequence[str]) -> None:
        self.parent = {i: i for i in items}

    def find(self, x: str) -> str:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[max(ra, rb)] = min(ra, rb)


def link_volumes(
    image_hashes: Mapping[str, Sequence[str]],
    thumbnails: Mapping[str, npt.NDArray[np.float32]],
    near_duplicate_threshold: float = DEFAULT_THRESHOLD,
    report_top: int = 10,
) -> LinkageResult:
    """Group volumes by shared content.

    ``image_hashes``: volume -> content hashes of its images.
    ``thumbnails``: volume -> array (n_images, THUMB*THUMB) from :func:`thumbnail`.
    """
    volumes = sorted(image_hashes)
    uf = _UnionFind(volumes)
    links: list[LinkEvidence] = []

    owner: dict[str, str] = {}
    for vol in volumes:
        for h in image_hashes[vol]:
            if h in owner and owner[h] != vol:
                links.append(LinkEvidence(owner[h], vol, "exact", 1.0))
                uf.union(owner[h], vol)
            owner.setdefault(h, vol)

    labels = np.concatenate([[v] * len(thumbnails[v]) for v in volumes]) if volumes else np.array([])
    mats = [thumbnails[v] for v in volumes if len(thumbnails[v])]
    top: list[LinkEvidence] = []
    if mats:
        m = np.concatenate(mats)
        mirrored = m.reshape(-1, THUMB, THUMB)[:, :, ::-1].reshape(m.shape)
        for kind, other in (("near_duplicate", m), ("near_duplicate_mirrored", mirrored)):
            sim = m @ other.T
            same = labels[:, None] == labels[None, :]
            sim = np.where(same, -np.inf, sim)
            best: dict[tuple[str, str], float] = {}
            # Best match of each image in any *other* volume, reduced to volume pairs.
            for i in range(sim.shape[0]):
                j = int(np.argmax(sim[i]))
                score = float(sim[i, j])
                if not np.isfinite(score):
                    continue
                pair = tuple(sorted((str(labels[i]), str(labels[j]))))
                key = (pair[0], pair[1])
                if score > best.get(key, -np.inf):
                    best[key] = score
            for (a, b), score in best.items():
                evidence = LinkEvidence(a, b, kind, round(score, 4))
                top.append(evidence)
                if score >= near_duplicate_threshold:
                    links.append(evidence)
                    uf.union(a, b)

    top.sort(key=lambda e: -e.score)
    groups = {v: uf.find(v) for v in volumes}
    return LinkageResult(groups=groups, links=tuple(links), top_cross_volume_similarity=tuple(top[:report_top]))
