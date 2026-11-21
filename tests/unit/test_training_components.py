"""Unit tests: model factory, checkpoints, loss, metrics, augmentation, patch sampling."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest
import torch

from retinaseg.config.schemas import AugmentationConfig, ModelConfig
from retinaseg.evaluation.metrics import confusion_counts, dice_iou, nanmean
from retinaseg.models import build_model, count_parameters, load_checkpoint, save_checkpoint
from retinaseg.provenance.hashing import IntegrityError
from retinaseg.training.augment import augment_batch
from retinaseg.training.data import IGNORE_INDEX, SplitTensors, sample_batch
from retinaseg.training.losses import DiceCELoss

SMALL = {"out_channels": 6, "channels": (8, 16, 32), "strides": (2, 2), "num_res_units": 1}


@pytest.mark.parametrize("norm", ["batch", "instance", "group"])
def test_unet_shapes_configurable_channels_and_norm(norm: str) -> None:
    cfg = ModelConfig.model_validate(
        {**SMALL, "in_channels": 2, "norm": norm, "norm_groups": 2, "dropout": 0.2}
    )
    model = build_model(cfg).eval()
    out = model(torch.randn(2, 2, 64, 48))
    assert out.shape == (2, 6, 64, 48)
    assert count_parameters(model) > 0
    assert any(isinstance(m, torch.nn.Dropout) for m in model.modules())


def test_attention_unet_variant_builds() -> None:
    model = build_model(
        ModelConfig(
            architecture="attention_unet",
            **{k: v for k, v in SMALL.items() if k != "num_res_units"},
        )
    )
    assert model(torch.randn(1, 1, 32, 32)).shape == (1, 6, 32, 32)


def _manifest_fields() -> dict[str, object]:
    return {
        "model": ModelConfig(**SMALL),
        "epoch": 3,
        "metrics": {"val_dice_fg": 0.5},
        "config_hash": "sha256:" + "0" * 64,
        "dataset_version": "synthetic@00000000",
        "split_id": None,
        "ontology_version": "0.2.0-draft",
        "label_mapping": {0: "vitreous"},
        "git_commit": None,
        "git_dirty": None,
        "engine_version": "test",
        "research_only": True,
        "created_utc": "2026-01-01T00:00:00+00:00",
    }


def test_checkpoint_roundtrip_hash_and_no_overwrite(tmp_path: Path) -> None:
    torch.manual_seed(0)
    model = build_model(ModelConfig(**SMALL)).eval()
    manifest = save_checkpoint(model, tmp_path, "best", _manifest_fields())
    loaded, m2 = load_checkpoint(tmp_path / "best.json")
    x = torch.randn(1, 1, 32, 32)
    assert torch.allclose(model(x), loaded.eval()(x))
    assert m2.weights_sha256 == manifest.weights_sha256
    with pytest.raises(FileExistsError):
        save_checkpoint(model, tmp_path, "best", _manifest_fields())
    (tmp_path / "best.pt").write_bytes((tmp_path / "best.pt").read_bytes() + b"\0")
    with pytest.raises(IntegrityError):
        load_checkpoint(tmp_path / "best.json")


def test_loss_perfect_prediction_is_near_zero_and_ignores_pixels() -> None:
    target = torch.randint(0, 3, (2, 16, 16))
    perfect = torch.nn.functional.one_hot(target, 3).permute(0, 3, 1, 2).float() * 50
    loss = DiceCELoss(3)
    total, dice, ce = loss(perfect, target)
    assert float(total) < 1e-3 and float(dice) < 1e-3 and float(ce) < 1e-3
    wrong = perfect.roll(1, dims=1)
    assert float(loss(wrong, target)[0]) > 1.0
    # Ignored pixels must not change the loss even if the prediction there is wrong.
    masked = target.clone()
    masked[:, :8] = IGNORE_INDEX
    corrupted = perfect.clone()
    corrupted[:, :, :8] = wrong[:, :, :8]
    assert float(loss(corrupted, masked)[0]) < 1e-3
    all_ignored = torch.full_like(target, IGNORE_INDEX)
    assert float(loss(perfect, all_ignored)[0]) == 0.0


def test_loss_weights() -> None:
    target = torch.randint(0, 3, (1, 8, 8))
    logits = torch.randn(1, 3, 8, 8)
    total, dice, ce = DiceCELoss(3, dice_weight=2.0, ce_weight=0.5)(logits, target)
    assert math.isclose(float(total), 2 * float(dice) + 0.5 * float(ce), rel_tol=1e-6)


def test_metrics_known_values_and_undefined_classes() -> None:
    target = torch.tensor([[[0, 0, 1, 1], [0, 0, 1, 1]]])
    pred = torch.tensor([[[0, 1, 1, 1], [0, 0, 1, 1]]])
    counts = confusion_counts(pred, target, num_classes=3)
    assert counts[0].tolist() == [[3, 0, 1], [4, 1, 0], [0, 0, 0]]
    dice, iou = dice_iou(counts)
    assert dice[0, 0] == pytest.approx(6 / 7) and iou[0, 1] == pytest.approx(4 / 5)
    assert math.isnan(dice[0, 2])  # class absent in both: undefined, not perfect
    ignored = target.clone()
    ignored[0, 0, 1] = 255
    d2, _ = dice_iou(confusion_counts(pred, ignored, 3))
    assert d2[0, 0] == pytest.approx(1.0)


def test_nanmean_keeps_shape_for_all_nan_columns() -> None:
    values = np.array([[1.0, np.nan], [3.0, np.nan]])
    out = nanmean(values, axis=0)
    assert isinstance(out, np.ndarray) and out.shape == (2,)
    assert out[0] == 2.0 and math.isnan(out[1])


def test_augmentation_keeps_labels_aligned_and_never_flips_vertically() -> None:
    g = torch.Generator().manual_seed(0)
    images = torch.zeros(16, 1, 8, 8)
    images[:, :, :, :4] = 1.0  # left half bright
    labels = torch.zeros(16, 8, 8, dtype=torch.long)
    labels[:, :, :4] = 1
    labels[:, 0, :] = 2  # top row marker: must stay on top
    cfg = AugmentationConfig(
        lateral_flip_prob=0.5, intensity_scale_range=(1.0, 1.0), intensity_shift_range=(0.0, 0.0)
    )
    out_img, out_lab = augment_batch(images, labels, cfg, g)
    assert torch.equal((out_img[:, 0, 1:] > 0.5), out_lab[:, 1:] == 1)  # image/label aligned
    assert (out_lab[:, 0] == 2).all()  # anatomy order preserved (no vertical flip)
    flipped = (out_lab[:, 1, 0] == 0).sum()
    assert 0 < int(flipped) < 16  # some, not all, samples flipped laterally
    assert torch.equal(images, torch.where(images > 0.5, 1.0, 0.0))  # inputs not mutated


def _tiny_split() -> SplitTensors:
    n, g, h, w = 3, 2, 20, 12
    labels = torch.arange(h, dtype=torch.uint8).view(1, 1, h, 1).expand(n, g, h, w).clone()
    available = torch.tensor([[True, True], [True, False], [False, True]])
    labels[~available] = IGNORE_INDEX
    return SplitTensors(
        image_ids=("a", "b", "c"),
        diagnosis=("X", "X", "Y"),
        slots=("grading_1", "grading_2"),
        images=torch.arange(h, dtype=torch.float16).view(1, h, 1).expand(n, h, w).clone(),
        labels=labels,
        available=available,
    )


def test_patch_sampling_alignment_padding_and_determinism() -> None:
    data = _tiny_split()
    x1, y1 = sample_batch(data, 8, (8, 8), "random_grading", torch.Generator().manual_seed(3))
    x2, y2 = sample_batch(data, 8, (8, 8), "random_grading", torch.Generator().manual_seed(3))
    assert torch.equal(x1, x2) and torch.equal(y1, y2)
    assert x1.shape == (8, 1, 8, 8) and y1.shape == (8, 8, 8)
    assert (y1 != IGNORE_INDEX).all()  # only available gradings are sampled
    assert torch.equal(x1[:, 0].long(), y1)  # row-indexed image and labels stay aligned
    xp, yp = sample_batch(data, 2, (32, 16), "grading_1", torch.Generator().manual_seed(0))
    assert xp.shape == (2, 1, 32, 16)
    assert (yp[:, 20:, :] == IGNORE_INDEX).all() and (xp[:, 0, 20:, :] == 0).all()


def test_warmup_epochs_all_run_below_base_rate_then_cosine() -> None:
    from retinaseg.config.schemas import ExperimentConfig
    from retinaseg.training.loop import lr_lambda_factory

    cfg = ExperimentConfig.model_validate(
        {
            "name": "x",
            "data": {
                "dataset_version": "x@00000000",
                "ontology_version": "v",
                "patch_size": [32, 32],
            },
            "model": {"out_channels": 2, "channels": [4, 8], "strides": [2]},
            "training": {
                "seed": 0,
                "max_epochs": 10,
                "batch_size": 1,
                "learning_rate": 1.0,
                "warmup_epochs": 3,
                "min_learning_rate": 0.0,
            },
        }
    )
    f = lr_lambda_factory(cfg)
    assert [f(e) for e in range(4)] == [0.25, 0.5, 0.75, 1.0]
    assert f(9) < f(5) < f(3)
