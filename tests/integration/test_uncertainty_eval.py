"""End-to-end MC-dropout evaluation on the SYNTHETIC tree (no real data, no performance claim)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from fixtures.synthetic_oct5k import DEFAULT_VOLUMES, build_tree

from retinaseg.config.schemas import ExperimentConfig
from retinaseg.data.pipeline import run_oct5k_pipeline
from retinaseg.data.splits import SplitConfig
from retinaseg.training.loop import train
from retinaseg.uncertainty.evaluate import evaluate_uncertainty


def test_uncertainty_evaluation_end_to_end(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    build_tree(tmp_path / "data", DEFAULT_VOLUMES)
    out = run_oct5k_pipeline(
        tmp_path / "data",
        tmp_path / "reports",
        SplitConfig(seed=5, train=0.34, val=0.33, test=0.33),
    )
    cfg = ExperimentConfig.model_validate(
        {
            "name": "syn-unc",
            "data": {
                "dataset_version": out.version_id,
                "split_id": out.split_dir.name,
                "ontology_version": "0.2.0-draft",
                "patch_size": [64, 64],
            },
            "model": {
                "architecture": "rls_unet",
                "out_channels": 6,
                "channels": [8, 16],
                "strides": [2],
                "dropout": 0.2,
            },
            "training": {
                "seed": 0,
                "max_epochs": 2,
                "batch_size": 2,
                "iterations_per_epoch": 2,
                "learning_rate": 1e-3,
            },
            "tracking": {"num_visualizations": 0, "gpu_sample_seconds": 0.5},
            "evaluation": {"foreground_classes": [1, 2, 3, 4]},
        }
    )
    run = train(cfg, tmp_path)
    result = evaluate_uncertainty(
        run.run_dir / "best.json",
        tmp_path,
        n_samples=3,
        convergence_samples=(2, 3),
        convergence_images=2,
        num_visualizations=2,
    )
    s = result.summary
    assert s["n_samples"] == 3 and s["n_images"] > 0
    for key in ("mc_all", "mc_roi", "deterministic_all", "deterministic_roi"):
        assert 0.0 <= s["calibration"][key]["ece"] <= 1.0
    for score in ("entropy", "mutual_information", "variance", "one_minus_confidence"):
        r = s["error_detection"][f"{score}_roi"]
        # AUROC is undefined (NaN) only when the ROI has no errors or no correct pixels,
        # which a barely-trained test model can produce; otherwise it must be in [0, 1].
        if np.isnan(r["auroc"]):
            assert r["error_rate"] in (0.0, 1.0)
        else:
            assert 0.0 <= r["auroc"] <= 1.0 and r["e_aurc"] >= -1e-9
    assert [c["n_samples"] for c in s["convergence"]] == [2.0, 3.0]
    assert {t["target_coverage"] for t in s["threshold_validation_pixel"]} == {0.95, 0.9, 0.8}
    assert set(s["volume_halves"].values()) <= {"selection", "holdout"}

    maps = sorted((result.out_dir / "maps").glob("*.npz"))
    assert len(maps) == s["n_images"]
    m = np.load(maps[0])
    assert m["mean_probs"].shape[0] == 6 and m["entropy"].shape == m["prediction"].shape
    assert len(list((result.out_dir / "figures").glob("*.png"))) == 2
    rows = json.loads((result.out_dir / "per_image.json").read_text(encoding="utf-8"))
    assert "retina_mean" in rows[0]["entropy"] and rows[0]["entropy_column_profile"]

    assert result.report_path is not None
    text = result.report_path.read_text(encoding="utf-8")
    for section in (
        "Model confidence is not clinical certainty",
        "## 3. Calibration",
        "## 6. Threshold validation",
        "## 7. Sensitivity",
    ):
        assert section in text
    assert (result.report_dir / "reliability.png").is_file()
    assert (result.report_dir / "risk_coverage_roc.png").is_file()
    # Relative paths (as the CLI passes them) must work too.
    monkeypatch.chdir(tmp_path)
    relative = evaluate_uncertainty(
        (run.run_dir / "best.json").relative_to(tmp_path),
        Path(),
        n_samples=2,
        convergence_samples=(),
        save_maps=False,
        num_visualizations=0,
    )
    assert relative.report_path is not None and relative.report_path.is_file()
    with pytest.raises(ValueError, match="locked"):
        evaluate_uncertainty(run.run_dir / "best.json", tmp_path, split="test")
