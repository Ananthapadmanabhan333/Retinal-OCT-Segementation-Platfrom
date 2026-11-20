"""Patient-level splitting and content-linkage tests."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest
from pydantic import ValidationError

from retinaseg.data.duplicates import link_volumes, thumbnail
from retinaseg.data.splits import (
    LeakageError,
    SplitConfig,
    assign_splits,
    build_manifest,
    check_no_leakage,
    write_split_files,
)


def _strata(n_per: int = 10) -> dict[str, str]:
    return {f"{d}-{i}": d for d in ("AMD", "DME", "Normal") for i in range(n_per)}


def test_assignment_is_deterministic_complete_and_order_independent() -> None:
    strata = _strata()
    cfg = SplitConfig(seed=7)
    a = assign_splits(strata, cfg)
    b = assign_splits(dict(reversed(list(strata.items()))), cfg)
    assert a == b
    assert set(a) == set(strata)
    assert assign_splits(strata, SplitConfig(seed=8)) != a


def test_assignment_is_stratified() -> None:
    a = assign_splits(_strata(20), SplitConfig(seed=1, train=0.6, val=0.2, test=0.2))
    for diag in ("AMD", "DME", "Normal"):
        counts = [
            sum(1 for g, s in a.items() if g.startswith(diag) and s == split)
            for split in ("train", "val", "test")
        ]
        assert counts == [12, 4, 4]


def test_small_strata_still_reach_every_split() -> None:
    a = assign_splits({"x1": "X", "x2": "X", "x3": "X"}, SplitConfig(seed=0))
    assert sorted(a.values()) == ["test", "train", "val"]


def test_fractions_must_sum_to_one() -> None:
    with pytest.raises(ValidationError):
        SplitConfig(seed=0, train=0.5, val=0.2, test=0.2)


def test_leakage_check() -> None:
    check_no_leakage({"i1": "g1", "i2": "g1"}, {"i1": "train", "i2": "train"})
    with pytest.raises(LeakageError):
        check_no_leakage({"i1": "g1", "i2": "g1"}, {"i1": "train", "i2": "test"})


def test_linked_volumes_share_a_split_and_files_are_create_only(tmp_path: Path) -> None:
    groups = {"v1": "v1", "v2": "v1", "v3": "v3", "v4": "v4", "v5": "v5"}
    strata = {"v1": "A", "v3": "A", "v4": "A", "v5": "A"}
    m = build_manifest(
        "ds@abc", groups, strata, dict.fromkeys(groups, 2), SplitConfig(seed=3), True
    )
    assert m.split_of_group["v1"] == m.split_of_group[groups["v2"]]
    rows = {v: [{"image_id": f"{v}/0"}] for v in groups}
    out = write_split_files(m, rows, tmp_path)
    assert (out / "manifest.json").is_file()
    total = sum(
        len((out / f"{s}.csv").read_text().strip().splitlines()[1:])
        for s in ("train", "val", "test")
    )
    assert total == 5
    with pytest.raises(FileExistsError):
        write_split_files(m, rows, tmp_path)


def _thumbs(seed: int, n: int = 2, flip: bool = False) -> np.ndarray[Any, Any]:
    # Independent random textures: this test checks linkage *logic*. (Layered phantoms
    # differ only by a sine phase and are not a realistic stand-in for distinct eyes;
    # the threshold itself is calibrated on real data, see duplicates.py.)
    rng = np.random.default_rng(seed)
    imgs = [rng.integers(0, 255, (512, 496), dtype=np.uint8) for _ in range(n)]
    if flip:
        imgs = [im[:, ::-1] for im in imgs]
    return np.stack([thumbnail(im) for im in imgs])


def test_link_volumes_exact_and_mirrored_and_distinct() -> None:
    hashes = {"a": ["h1", "h2"], "b": ["h3", "h1"], "c": ["h5"], "d": ["h6"], "e": ["h7"]}
    thumbs = {
        "a": _thumbs(1),
        "b": _thumbs(2),
        "c": _thumbs(3),
        "d": _thumbs(3, flip=True),
        "e": _thumbs(9),
    }
    result = link_volumes(hashes, thumbs)
    g = result.groups
    assert g["a"] == g["b"]  # exact shared image
    assert g["c"] == g["d"]  # mirrored near-duplicate
    assert len({g["a"], g["c"], g["e"]}) == 3  # distinct volumes stay separate
    kinds = {x.kind for x in result.links}
    assert {"exact", "near_duplicate_mirrored"} <= kinds
    assert result.top_cross_volume_similarity
