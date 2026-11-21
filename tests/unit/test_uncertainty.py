"""MC-dropout uncertainty: sampling semantics, maps, region scores, metrics, thresholds."""

from __future__ import annotations

import math

import numpy as np
import pytest
import torch
from torch import nn

from retinaseg.config.schemas import InferenceConfig
from retinaseg.uncertainty.evaluate import spearman_with_volume_ci, split_volumes
from retinaseg.uncertainty.mc_dropout import MCDropoutError, enable_mc_dropout, mc_predict
from retinaseg.uncertainty.metrics import CalibrationAccumulator, ScoreHistogram
from retinaseg.uncertainty.regions import boundary_zone, region_scores


def _net(p: float = 0.5) -> nn.Sequential:
    torch.manual_seed(0)
    return nn.Sequential(
        nn.Conv2d(1, 4, 3, padding=1),
        nn.BatchNorm2d(4),
        nn.ReLU(),
        nn.Dropout(p),
        nn.Conv2d(4, 3, 1),
    )


def test_enable_mc_dropout_activates_only_dropout() -> None:
    net = _net()
    net.train()
    assert enable_mc_dropout(net) == 1
    assert not net[1].training and net[3].training  # BatchNorm frozen, Dropout active
    with pytest.raises(MCDropoutError, match="no dropout"):
        enable_mc_dropout(nn.Sequential(nn.Conv2d(1, 1, 1)))
    with pytest.raises(MCDropoutError):
        enable_mc_dropout(_net(p=0.0))


def test_batchnorm_statistics_unchanged_by_sampling() -> None:
    net = _net()
    bn = net[1]
    assert isinstance(bn, nn.BatchNorm2d) and bn.running_mean is not None
    before = bn.running_mean.clone()
    mc_predict(net, torch.randn(2, 1, 8, 8), n_samples=5, amp=False)
    assert torch.equal(bn.running_mean, before)


def test_mc_predict_matches_manual_loop_and_identities() -> None:
    net = _net()
    x = torch.randn(2, 1, 10, 12)
    result = mc_predict(net, x, n_samples=6, seed=7, amp=False)
    # Manual reference with the same seeding.
    enable_mc_dropout(net)
    with torch.random.fork_rng():
        torch.manual_seed(7)
        samples = torch.stack([torch.softmax(net(x), dim=1) for _ in range(6)])
    mean = samples.mean(0)
    assert torch.allclose(result.mean_probs, mean, atol=1e-6)
    ent = -(mean * mean.clamp_min(1e-12).log()).sum(1)
    exp_ent = (-(samples * samples.clamp_min(1e-12).log()).sum(2)).mean(0)
    assert torch.allclose(result.entropy, ent, atol=1e-5)
    assert torch.allclose(result.mutual_information, (ent - exp_ent).clamp_min(0), atol=1e-5)
    var = samples.var(0, unbiased=False)
    assert torch.allclose(result.variance_mean, var.mean(1), atol=1e-6)
    assert torch.equal(result.prediction, mean.argmax(1))
    assert torch.allclose(result.mean_probs.sum(1), torch.ones(2, 10, 12), atol=1e-5)
    assert float(result.entropy.max()) <= math.log(3) + 1e-6
    assert all(float(v.min()) >= 0 and float(v.max()) <= 1 for v in result.normalised().values())


def test_seeding_restores_state_and_mode() -> None:
    net = _net()
    net.train()
    x = torch.randn(1, 1, 8, 8)
    torch.manual_seed(123)
    expected_next = torch.rand(1)
    torch.manual_seed(123)
    a = mc_predict(net, x, n_samples=4, seed=1, amp=False)
    assert torch.equal(torch.rand(1), expected_next)  # caller's RNG stream untouched
    assert net.training  # mode restored
    b = mc_predict(net, x, n_samples=4, seed=1, amp=False)
    c = mc_predict(net, x, n_samples=4, seed=2, amp=False)
    assert torch.equal(a.mean_probs, b.mean_probs)
    assert not torch.equal(a.mean_probs, c.mean_probs)
    with pytest.raises(MCDropoutError, match=">= 2"):
        mc_predict(net, x, n_samples=1)


def test_padding_for_downsampling_networks() -> None:
    net = _net()
    out = mc_predict(net, torch.randn(1, 1, 10, 13), n_samples=2, amp=False, downsample_factor=8)
    assert out.mean_probs.shape == (1, 3, 10, 13)


def test_region_scores_and_boundary_zone() -> None:
    pred = torch.zeros(10, 4, dtype=torch.long)
    pred[4:7] = 1
    pred[7:] = 2
    zone = boundary_zone(pred, margin=1)
    assert zone[:, 0].nonzero().flatten().tolist() == [3, 4, 5, 6, 7, 8]
    score = torch.zeros(10, 4)
    score[4:7] = 0.5
    r = region_scores(score, pred, n_classes=3, foreground=[1])
    assert r["class_1_mean"] == pytest.approx(0.5) and r["class_0_mean"] == 0.0
    assert r["retina_mean"] == pytest.approx(0.5)
    assert r["column_profile"] == [0.5] * 4 and r["class_1_pixels"] == 12


def test_calibration_known_values() -> None:
    acc = CalibrationAccumulator(n_bins=10)
    probs = torch.tensor([[0.9, 0.9], [0.1, 0.1]]).view(2, 1, 2)  # (C=2, H=1, W=2)
    target = torch.tensor([[0, 1]])
    acc.update(probs, target, torch.ones(1, 2, dtype=torch.bool))
    res = acc.result()
    assert res["accuracy"] == 0.5 and res["mean_confidence"] == pytest.approx(0.9)
    assert res["ece"] == pytest.approx(0.4)  # one bin: |0.5 - 0.9|
    assert res["brier"] == pytest.approx((0.02 + 1.62) / 2)
    assert res["nll"] == pytest.approx((-math.log(0.9) - math.log(0.1)) / 2)


def _hist(scores: list[float], errors: list[bool]) -> ScoreHistogram:
    h = ScoreHistogram(n_bins=100)
    s = torch.tensor(scores).view(1, -1)
    h.update(s, torch.tensor(errors).view(1, -1), torch.ones_like(s, dtype=torch.bool))
    return h


def test_error_detection_and_risk_coverage() -> None:
    perfect = _hist([0.9, 0.8, 0.1, 0.2, 0.15], [True, True, False, False, False]).result()
    assert perfect["auroc"] == pytest.approx(1.0) and perfect["average_precision"] == pytest.approx(
        1.0
    )
    assert perfect["e_aurc"] == pytest.approx(0.0, abs=1e-3)  # matches the oracle
    inverted = _hist([0.1, 0.2, 0.9, 0.8, 0.85], [True, True, False, False, False]).result()
    assert inverted["auroc"] == pytest.approx(0.0) and inverted["e_aurc"] > 0
    h = _hist([0.05, 0.15, 0.25, 0.35], [False, False, False, True])
    tau = h.threshold_for_coverage(0.75)
    at = h.at_threshold(tau)
    assert (
        at["coverage"] == pytest.approx(0.75)
        and at["risk"] == 0.0
        and at["flagged_error_rate"] == 1.0
    )


def test_volume_halves_and_spearman() -> None:
    vols = [f"v{i}" for i in range(9)]
    halves = split_volumes(vols, seed=3)
    assert halves == split_volumes(list(reversed(vols)), seed=3)
    assert sorted(halves.values()).count("selection") == 4
    x = list(np.linspace(0, 1, 30))
    res = spearman_with_volume_ci(
        x, [v * 2 for v in x], [f"v{i // 3}" for i in range(30)], n_boot=200
    )
    assert res["rho"] == pytest.approx(1.0) and res["ci_low"] > 0.9


def test_no_default_review_threshold() -> None:
    assert InferenceConfig().review_uncertainty_threshold is None
