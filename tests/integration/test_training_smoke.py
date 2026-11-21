"""End-to-end training on the SYNTHETIC OCT5k-like tree (no real data, no performance claim).

Exercises: dataset pipeline -> tensor cache -> augmentation -> Dice+CE -> backprop ->
scheduler -> validation -> early-stopping bookkeeping -> checkpoints -> MLflow -> report.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fixtures.synthetic_oct5k import DEFAULT_VOLUMES, build_tree

from retinaseg.config.schemas import ExperimentConfig
from retinaseg.data.pipeline import run_oct5k_pipeline
from retinaseg.data.splits import SplitConfig
from retinaseg.models import load_checkpoint
from retinaseg.training.data import DataSetupError
from retinaseg.training.loop import train


def _config(version: str, split_id: str, **training: Any) -> ExperimentConfig:
    return ExperimentConfig.model_validate(
        {
            "name": "synthetic-smoke",
            "data": {
                "dataset_version": version,
                "split_id": split_id,
                "data_root": "data",
                "ontology_version": "0.2.0-draft",
                "patch_size": [64, 64],
            },
            "model": {"out_channels": 6, "channels": [8, 16], "strides": [2], "num_res_units": 1},
            "training": {
                "seed": 1,
                "max_epochs": 3,
                "batch_size": 2,
                "iterations_per_epoch": 2,
                "learning_rate": 1e-3,
                "warmup_epochs": 1,
                **training,
            },
            "tracking": {"num_visualizations": 2, "gpu_sample_seconds": 0.2},
            "evaluation": {"foreground_classes": [1, 2, 3, 4]},
        }
    )


@pytest.fixture
def prepared(tmp_path: Path) -> tuple[Path, str, str]:
    build_tree(tmp_path / "data", DEFAULT_VOLUMES)
    out = run_oct5k_pipeline(
        tmp_path / "data",
        tmp_path / "reports",
        SplitConfig(seed=5, train=0.34, val=0.33, test=0.33),
    )
    return tmp_path, out.version_id, out.split_dir.name


def test_training_end_to_end_on_synthetic_data(prepared: tuple[Path, str, str]) -> None:
    import mlflow

    root, version, split_id = prepared
    result = train(_config(version, split_id), root)

    assert result.epochs_run == 3 and 1 <= result.best_epoch <= 3
    for key in (
        "train_loss",
        "val_loss",
        "val_dice_fg",
        "val_iou_fg",
        "learning_rate",
        "epoch_seconds",
    ):
        assert all(key in row for row in result.history), key
    lrs = [row["learning_rate"] for row in result.history]
    assert lrs[0] < lrs[1]  # warm-up then cosine decay
    _model, manifest = load_checkpoint(result.run_dir / "best.json")
    assert manifest.epoch == result.best_epoch and manifest.research_only
    assert manifest.dataset_version == version and manifest.split_id == split_id
    assert (result.run_dir / "last.json").is_file()
    assert len(list((result.run_dir / "visualizations").glob("*.png"))) == 2
    assert result.report_path is not None and result.report_path.is_file()
    report = result.report_path.read_text(encoding="utf-8")
    assert "the test split was not used" in report and result.run_id in report
    assert (result.report_path.parent / "training_curves.png").is_file()
    assert (result.report_path.parent / "validation_curves.png").is_file()
    history = json.loads((result.run_dir / "history.json").read_text(encoding="utf-8"))
    assert len(history) == 3

    mlflow.set_tracking_uri("sqlite:///" + (root / "mlruns/mlflow.db").as_posix())
    run = mlflow.get_run(result.run_id)
    assert run.data.tags["dataset_version"] == version
    assert "val_dice_fg" in run.data.metrics and "ref_intergrader_dice_fg" in run.data.metrics


def test_early_stopping_and_smoke_mode(prepared: tuple[Path, str, str]) -> None:
    root, version, split_id = prepared
    # learning_rate tiny + patience 1: the first epoch is best unless val improves by chance;
    # either way training must stop before max_epochs once no improvement occurs.
    result = train(
        _config(version, split_id, max_epochs=8, early_stopping_patience=1, learning_rate=1e-9),
        root,
    )
    assert result.stopped_early and result.epochs_run < 8
    smoke = train(_config(version, split_id), root, smoke=True)
    assert smoke.epochs_run == 1 and "smoke" in smoke.run_dir.parts
    assert smoke.report_path is not None and smoke.run_dir in smoke.report_path.parents


def test_mismatched_dataset_version_is_rejected(prepared: tuple[Path, str, str]) -> None:
    root, _, split_id = prepared
    with pytest.raises(DataSetupError):
        train(_config("oct5k@000000000000", split_id), root)
