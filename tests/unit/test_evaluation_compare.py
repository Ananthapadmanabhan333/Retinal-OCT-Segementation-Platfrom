"""Boundary error, HD95, summaries, bootstrap statistics, identical-conditions check."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest
import torch

from retinaseg.config.loader import load_experiment_config
from retinaseg.evaluation.segmentation import (
    benchmark_inference,
    boundary_errors,
    hd95_per_class,
    label_boundaries,
    summarise,
    volume_means,
)
from retinaseg.training.compare import (
    ComparisonError,
    check_identical_conditions,
    finding,
    paired_volume_bootstrap,
)

REPO = Path(__file__).resolve().parents[2]


def _bands(tops: list[int], h: int = 40, w: int = 10) -> torch.Tensor:
    rows = torch.arange(h).view(h, 1).expand(h, w)
    return sum((rows >= t).long() for t in tops)  # type: ignore[return-value]


def test_label_boundaries_and_errors() -> None:
    ref = _bands([5, 10, 20])
    assert label_boundaries(ref, 4)[:, 0].tolist() == [5.0, 10.0, 20.0]
    pred = _bands([7, 10, 18])
    mae, bias = boundary_errors(pred, ref, 4)
    assert mae.tolist() == [2.0, 0.0, 2.0]
    assert bias.tolist() == [2.0, 0.0, -2.0]  # positive = predicted deeper
    ignored = ref.clone()
    ignored[0, 3] = 255
    assert math.isnan(float(label_boundaries(ignored, 4)[0, 3]))


def test_hd95_shift_and_missing_class() -> None:
    ref = _bands([5, 10, 20])
    hd, missing = hd95_per_class(_bands([8, 10, 20]), ref, 4)
    assert hd[0] == pytest.approx(3.0) and hd[2] == pytest.approx(0.0)
    assert not missing.any()
    no_class1 = _bands([10, 10, 20])  # band 1 vanishes in the prediction
    _, missing = hd95_per_class(no_class1, ref, 4)
    assert missing.tolist() == [False, True, False, False]


def test_summarise_and_volume_means() -> None:
    rows = [
        {
            "volume_id": "v1",
            "dice": [1.0, 0.5],
            "iou": [1.0, 0.4],
            "mae": [1.0],
            "bias": [0.5],
            "hd95": [2.0, float("nan")],
            "hd95_missing": [0, 1],
            "x": 1.0,
        },
        {
            "volume_id": "v1",
            "dice": [1.0, 0.7],
            "iou": [1.0, 0.6],
            "mae": [3.0],
            "bias": [-0.5],
            "hd95": [4.0, 6.0],
            "hd95_missing": [0, 0],
            "x": 3.0,
        },
    ]
    s = summarise(rows, foreground=[1])
    assert s["dice_fg"] == pytest.approx(0.6) and s["mae_all"] == pytest.approx(2.0)
    assert s["hd95_1"] == pytest.approx(6.0)  # NaN (missing) skipped, but counted:
    assert s["hd95_missing_total"] == 1.0
    assert volume_means(rows, "x") == {"v1": 2.0}


def test_paired_bootstrap_and_findings() -> None:
    a = {f"v{i}": 0.80 for i in range(9)}
    b = {f"v{i}": 0.82 + 0.001 * i for i in range(9)}
    stats = paired_volume_bootstrap(a, b, n_boot=2000)
    assert stats["ci_low"] > 0 and stats["n_volumes"] == 9
    assert "favours B" in finding("Dice", True, stats, "A", "B")
    assert "favours A" in finding("MAE", False, stats, "A", "B")  # higher MAE is worse
    noisy = {f"v{i}": 0.80 + (0.02 if i % 2 else -0.02) for i in range(9)}
    s2 = paired_volume_bootstrap(a, noisy, n_boot=2000)
    assert s2["ci_low"] < 0 < s2["ci_high"]
    assert "no reliable difference" in finding("Dice", True, s2, "A", "B")


def test_comparison_configs_differ_only_in_architecture() -> None:
    configs = [
        load_experiment_config(REPO / "configs/compare/oct5k-rls-unet.yaml"),
        load_experiment_config(REPO / "configs/compare/oct5k-rls-attention-unet.yaml"),
    ]
    diffs = check_identical_conditions(configs)
    assert set(diffs) <= {"name", "description", "model.architecture"}
    changed = configs[1].model_copy(
        update={"training": configs[1].training.model_copy(update={"batch_size": 4})}
    )
    with pytest.raises(ComparisonError, match=r"training\.batch_size"):
        check_identical_conditions([configs[0], changed])


def test_benchmark_inference_cpu() -> None:
    model = torch.nn.Conv2d(1, 2, 3, padding=1)
    out = benchmark_inference(
        model, (16, 16), torch.device("cpu"), amp=False, batch_sizes=(1, 2), warmup=1, iters=3
    )
    assert out["latency_ms_median_b1"] > 0 and out["throughput_img_per_s_b2"] > 0
    assert np.isfinite(out["latency_ms_p90_b2"])
