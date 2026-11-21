"""Development helpers: an UNTRAINED test checkpoint for software (functional) testing.

The checkpoint has random weights. Its predictions are meaningless and exist only to
exercise the API and client code paths (upload, inference, overlays, annotation flow).
The manifest says so explicitly (``dataset_version = "none@untrained-test-model"``).
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import torch

from retinaseg.config.loader import config_hash, load_experiment_config
from retinaseg.config.schemas import ModelConfig
from retinaseg.models import build_model, save_checkpoint

OCT5K_BANDS = {0: "vitreous", 1: "ilm_opl", 2: "opl_isos", 3: "os", 4: "rpe", 5: "sub_rpe"}
TEST_MODEL = {
    "architecture": "unet",
    "in_channels": 1,
    "out_channels": 6,
    "channels": (8, 16, 32),
    "strides": (2, 2),
    "num_res_units": 1,
    "dropout": 0.2,
}


def make_untrained_checkpoint(directory: Path, repo_root: Path, seed: int = 0) -> Path:
    """Write ``best.pt`` / ``best.json`` / ``config.json`` for a tiny random model."""
    base = load_experiment_config(repo_root / "configs" / "oct5k_unet_baseline.yaml")
    model_cfg = ModelConfig.model_validate(TEST_MODEL)
    cfg = base.model_copy(
        update={
            "name": "untrained-test-model",
            "description": "UNTRAINED random-weight model for software testing only.",
            "model": model_cfg,
        }
    )
    torch.manual_seed(seed)
    model = build_model(model_cfg).eval()
    directory.mkdir(parents=True, exist_ok=True)
    save_checkpoint(
        model,
        directory,
        "best",
        {
            "model": model_cfg,
            "epoch": 0,
            "metrics": {},
            "config_hash": config_hash(cfg),
            "dataset_version": "none@untrained-test-model",
            "split_id": None,
            "ontology_version": base.data.ontology_version,
            "label_mapping": OCT5K_BANDS,
            "git_commit": None,
            "git_dirty": None,
            "engine_version": "untrained-test-model",
            "research_only": True,
            "created_utc": datetime.now(UTC).replace(microsecond=0).isoformat(),
        },
    )
    (directory / "config.json").write_text(cfg.model_dump_json(indent=1), encoding="utf-8")
    return directory / "best.json"
