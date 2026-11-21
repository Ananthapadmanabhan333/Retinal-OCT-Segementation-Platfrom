"""End-to-end pipeline on a SYNTHETIC OCT5k-like tree, plus real-data checks (optional)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from fixtures.synthetic_oct5k import DEFAULT_VOLUMES, NATIVE_H, NATIVE_W, build_tree

from retinaseg.data import oct5k
from retinaseg.data.conversion import rasterize
from retinaseg.data.dataset import BoundaryDataset
from retinaseg.data.pipeline import run_oct5k_pipeline
from retinaseg.data.schema import DatasetIndex
from retinaseg.data.splits import SplitConfig
from retinaseg.provenance.hashing import IntegrityError

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def synthetic(tmp_path: Path) -> tuple[Path, dict[str, np.ndarray]]:
    data = tmp_path / "data"
    truth = build_tree(data, DEFAULT_VOLUMES)
    return data, truth


def test_index_build_on_synthetic_tree(synthetic: tuple[Path, dict[str, np.ndarray]]) -> None:
    data, _ = synthetic
    index, report = oct5k.build_index(data)
    assert len(index.images) == 9 * 3 - 1  # one deliberately unannotated B-scan
    assert len(report.unannotated_bscans) == 1
    assert report.missing_originals == [] and report.missing_annotations == []
    assert all(r.research_only and r.commercial_use == "not_granted" for r in index.images)
    assert all((r.height, r.width) == (NATIVE_H, NATIVE_W) for r in index.images)
    assert not any(a.origin == "automatic_model_output" for a in index.annotations)
    refs = [a for a in index.annotations if a.is_reference_standard]
    assert {a.format for a in refs} == {"oct5k_boundary_csv"}
    excluded = [a for a in index.annotations if a.exclusion_reason]
    # The planted placeholder (NORMAL (1), B-scan 1, grading 3): CSV + its mask rendering.
    assert {a.annotation_id for a in excluded} == {
        "oct5k/Normal Part1/NORMAL (1)/1/grading_3/boundaries",
        "oct5k/Normal Part1/NORMAL (1)/1/grading_3/mask",
    }
    assert all("degenerate" in (a.exclusion_reason or "") for a in excluded)
    assert len(report.excluded_gradings) == 1


def test_full_pipeline_outputs_and_no_overwrite(
    synthetic: tuple[Path, dict[str, np.ndarray]], tmp_path: Path
) -> None:
    data, _ = synthetic
    reports = tmp_path / "reports"
    out = run_oct5k_pipeline(data, reports, SplitConfig(seed=11, train=0.34, val=0.33, test=0.33))
    for path in (
        out.index_path,
        out.validation_path,
        out.audit_md,
        out.audit_json,
        out.visual_html,
    ):
        assert path.is_file(), path
    audit = json.loads(out.audit_json.read_text(encoding="utf-8"))
    assert audit["counts"]["images"] == 26
    assert audit["missing"]["unannotated_bscans_in_annotated_volumes"] == 1
    for slot in ("grading_1", "grading_2", "grading_3"):
        v = audit["annotation_validation"][slot]
        assert (
            v["mask_csv_exact"] == 26
        )  # rasterisation rule reproduces provided masks (incl. placeholder)
        assert v["scans_with_crossings"] == 0
    # The duplicated volume (DME (3) copies DME (2)) must be linked into one group.
    manifest = json.loads((out.split_dir / "manifest.json").read_text(encoding="utf-8"))
    g = manifest["group_of_volume"]
    assert g["DME/DME (3)"] == g["DME/DME (2)"]
    assert len(set(g.values())) == 8  # only the planted duplicate is linked
    assert all(c["bscans"] > 0 for c in manifest["counts"].values())  # no empty split
    assert any(link["kind"] == "exact" for link in audit["leakage"]["content_links"])
    assert audit["missing"]["excluded_gradings"] == 1
    # Every image appears in exactly one split file.
    ids = []
    for split in ("train", "val", "test"):
        lines = (
            (out.split_dir / f"{split}.csv").read_text(encoding="utf-8").strip().splitlines()[1:]
        )
        ids += [line.split(",")[0] for line in lines]
    assert len(ids) == len(set(ids)) == 26
    rows = [
        line
        for split in ("train", "val", "test")
        for line in (out.split_dir / f"{split}.csv").read_text(encoding="utf-8").splitlines()
        if "NORMAL (1)/1," in line
    ]
    assert len(rows) == 1 and rows[0].endswith("grading_3,val") is False  # sanity on format
    assert ",grading_3," in rows[0]  # excluded_gradings column names the excluded slot
    md = out.audit_md.read_text(encoding="utf-8")
    assert "Research-only dataset" in md and "data:image" not in md  # aggregates only
    html = out.visual_html.read_text(encoding="utf-8")
    assert "data:image/jpeg;base64" in html and "research-only" in html
    with pytest.raises(FileExistsError):
        run_oct5k_pipeline(data, reports, SplitConfig(seed=11, train=0.34, val=0.33, test=0.33))


def test_dataset_loader_native_geometry_and_integrity(
    synthetic: tuple[Path, dict[str, np.ndarray]],
) -> None:
    data, truth = synthetic
    index, _ = oct5k.build_index(data)
    ds = BoundaryDataset(index, data)
    placeholder_ix = next(
        i for i, r in enumerate(ds.records) if r.image_id == "oct5k/Normal Part1/NORMAL (1)/1"
    )
    assert set(ds[placeholder_ix].data.labels) == {
        "grading_1",
        "grading_2",
    }  # excluded slot skipped
    sample = ds[0]
    assert sample.data.image.shape == (NATIVE_H, NATIVE_W)
    assert set(sample.data.labels) == {"grading_1", "grading_2", "grading_3"}
    key = f"{sample.record.volume_id}|{sample.record.bscan_index}"
    expected = rasterize(truth[key], NATIVE_H)
    assert np.mean(sample.data.labels["grading_1"] == expected) > 0.995
    # Tampering with an indexed file is detected on load.
    (data / sample.record.relpath).write_bytes((data / sample.record.relpath).read_bytes() + b"\0")
    with pytest.raises(IntegrityError):
        ds[0]


# --- Real data (skipped unless the licensed, research-only data is present locally) ----

REAL = REPO / "data"
has_real = (
    REAL / "raw/oct5k_annotations/extracted/OCT5k/Scripts/paths/manual_paths.csv"
).is_file() and (REAL / "raw/rasti2018_images_old/parts").is_dir()


@pytest.mark.realdata
@pytest.mark.skipif(not has_real, reason="OCT5k + Rasti_old not present locally")
def test_real_oct5k_index_facts() -> None:
    index, report = oct5k.build_index(REAL)
    assert len(index.images) == 1672
    assert len({r.volume_id for r in index.images}) == 60
    assert report.missing_originals == [] and report.missing_annotations == []
    assert {(r.height, r.width) for r in index.images} == {(512, 496)}
    assert sum(a.is_reference_standard for a in index.annotations) == 3 * 1672
    assert index.research_only
    processed = REAL / "processed/oct5k" / index.version_id.split("@")[1] / "index.json"
    if processed.is_file():
        assert DatasetIndex.read(processed).version_id == index.version_id
