"""Comparison runner end to end on the SYNTHETIC tree (smoke mode; no performance claim)."""

from __future__ import annotations

import json
from pathlib import Path

import yaml
from fixtures.synthetic_oct5k import DEFAULT_VOLUMES, build_tree

from retinaseg.data.pipeline import run_oct5k_pipeline
from retinaseg.data.splits import SplitConfig
from retinaseg.training.compare import run_comparison


def test_comparison_smoke(tmp_path: Path) -> None:
    build_tree(tmp_path / "data", DEFAULT_VOLUMES)
    out = run_oct5k_pipeline(
        tmp_path / "data",
        tmp_path / "reports",
        SplitConfig(seed=5, train=0.34, val=0.33, test=0.33),
    )
    paths = []
    for arch in ("rls_unet", "rls_attention_unet"):
        cfg = {
            "name": f"syn-{arch.replace('_', '-')}",
            "data": {
                "dataset_version": out.version_id,
                "split_id": out.split_dir.name,
                "ontology_version": "0.2.0-draft",
                "patch_size": [64, 64],
            },
            "model": {"architecture": arch, "out_channels": 6, "channels": [8, 16], "strides": [2]},
            "training": {"seed": 0, "max_epochs": 2, "batch_size": 2, "learning_rate": 1e-3},
            "tracking": {"num_visualizations": 1, "gpu_sample_seconds": 0.2},
            "evaluation": {"foreground_classes": [1, 2, 3, 4]},
        }
        path = tmp_path / f"{arch}.yaml"
        path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
        paths.append(path)

    report = run_comparison(paths, [1, 2], tmp_path, smoke=True)
    text = report.read_text(encoding="utf-8")
    for section in (
        "## 3. Segmentation quality",
        "## 4. Efficiency",
        "## 5. Paired comparison",
        "## 8. Limitations",
    ):
        assert section in text
    assert "## 5. Paired comparison: rls_attention_unet - rls_unet" in text
    data = json.loads((report.parent / "comparison.json").read_text(encoding="utf-8"))
    assert [m["label"] for m in data["models"]] == ["rls_unet", "rls_attention_unet"]
    assert all(len(m["runs"]) == 2 for m in data["models"])
    assert set(data["paired_bootstrap"]) == {"dice_fg", "iou_fg", "mae_all", "hd95_fg"}
    assert (report.parent / "comparison_curves.png").is_file()
    attention = list((tmp_path / "checkpoints/smoke/comparisons").rglob("attention_*.png"))
    assert attention  # gate maps rendered (into the git-ignored work dir)
