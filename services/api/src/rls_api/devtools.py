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


def bootstrap_test_platform(
    database_url: str, data_dir: Path, repo_root: Path, model_root: Path
) -> dict[str, object]:
    """Reset a TEST database and prepare it for client tests (never point this at real data).

    Creates the schema, an active untrained test model, and three users with API tokens:
    ``author`` (annotator), ``reviewer`` (reviewer) and ``engineer`` (ml_engineer).
    """
    from datetime import timedelta

    from sqlalchemy import create_engine, select, text

    from rls_api.db import Database
    from rls_api.db.migrate import upgrade
    from rls_api.db.models import ApiToken, Model, ModelEvent, User, utcnow
    from rls_api.security.crypto import hash_password, new_token, token_hash

    if "test" not in database_url.rsplit("/", 1)[-1]:
        raise RuntimeError("refusing to reset a database whose name does not contain 'test'")
    engine = create_engine(database_url)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    upgrade(engine)
    engine.dispose()
    manifest_path = make_untrained_checkpoint(
        model_root / "checkpoints" / "untrained-test-model", repo_root
    )
    from retinaseg.models.checkpoint import CheckpointManifest

    manifest = CheckpointManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
    db = Database(database_url)
    tokens: dict[str, str] = {}
    with db.session() as s:
        users = {}
        for name, role in (
            ("author.test", "annotator"),
            ("reviewer.test", "reviewer"),
            ("engineer.test", "ml_engineer"),
        ):
            user = User(
                username=name,
                display_name=name,
                roles=[role],
                password_hash=hash_password(new_token("pw")),
                must_change_password=False,
            )
            s.add(user)
            s.flush()
            users[name] = user
            token = new_token("rls")
            s.add(
                ApiToken(
                    user_id=user.id,
                    name="test",
                    prefix=token[:10],
                    token_hash=token_hash(token),
                    expires_at=utcnow() + timedelta(days=1),
                )
            )
            tokens[name] = token
        s.add(
            Model(
                version=f"unet@{manifest.weights_sha256.removeprefix('sha256:')[:12]}",
                weights_sha256=manifest.weights_sha256,
                architecture=manifest.model.architecture,
                manifest_path=manifest_path.relative_to(model_root).as_posix(),
                run_name="untrained-test-model",
                dataset_version=manifest.dataset_version,
                split_id=None,
                ontology_version=manifest.ontology_version,
                label_mapping={str(k): v for k, v in manifest.label_mapping.items()},
                metrics={},
                epoch=0,
                dropout=manifest.model.dropout,
                research_only=True,
                status="active",
                registered_by=users["engineer.test"].id,
            )
        )
        s.flush()
        test_model = s.execute(select(Model)).scalars().one()
        # A lifecycle record, so the deployment rule (approved champion only) applies to the
        # test platform exactly as to a real one (ADR-0020/0021).
        for event, status, actor, note in (
            ("registered", "registered", users["engineer.test"], "untrained test model"),
            ("approved", "approved", users["reviewer.test"], "software testing only; no gates"),
            ("activated", "active", users["engineer.test"], "test platform champion"),
        ):
            s.add(
                ModelEvent(
                    model_id=test_model.id,
                    event=event,
                    status=status,
                    actor_id=actor.id,
                    actor_name=actor.username,
                    statement=note,
                    details={"test_platform": True, "no_champion": event == "approved"},
                )
            )
    db.dispose()
    data_dir.mkdir(parents=True, exist_ok=True)
    return {"tokens": tokens, "repo_root": model_root}
