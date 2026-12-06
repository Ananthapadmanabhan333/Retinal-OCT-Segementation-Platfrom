"""`retinaseg` command-line interface (Phase 1 entry point).

The Research-Use-Only notice is written to stderr on every invocation so that stdout
stays machine-readable (e.g. `retinaseg config hash` output can be piped).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

import typer

from retinaseg import RUO_NOTICE, __version__
from retinaseg.config import ConfigError, config_hash, load_experiment_config
from retinaseg.ontology import canonical_ontology
from retinaseg.provenance import capture_environment

app = typer.Typer(
    name="retinaseg",
    help="RLS AI engine — retinal layer segmentation in OCT (Research Use Only).",
    no_args_is_help=True,
    add_completion=False,
)
config_app = typer.Typer(help="Validate and hash experiment configs.", no_args_is_help=True)
ontology_app = typer.Typer(help="Inspect the canonical layer ontology.", no_args_is_help=True)
dataset_app = typer.Typer(help="Acquire, validate, split and audit datasets.", no_args_is_help=True)
app.add_typer(config_app, name="config")
app.add_typer(ontology_app, name="ontology")
app.add_typer(dataset_app, name="dataset")
learn_app = typer.Typer(
    help="Governed continual learning: candidates, gates, study (ADR-0020).",
    no_args_is_help=True,
)
app.add_typer(learn_app, name="learn")

ConfigPath = Annotated[
    Path,
    typer.Argument(exists=True, file_okay=True, dir_okay=False, readable=True),
]


@app.callback()
def _main() -> None:
    typer.echo(RUO_NOTICE, err=True)


@app.command()
def version() -> None:
    """Print the engine version."""
    typer.echo(__version__)


@app.command()
def env(
    require_cuda: Annotated[
        bool, typer.Option("--require-cuda", help="Exit with code 1 if CUDA is unavailable.")
    ] = False,
) -> None:
    """Print the captured runtime environment as JSON."""
    captured = capture_environment()
    typer.echo(json.dumps(captured, indent=2, sort_keys=True))
    if require_cuda and not captured["accelerator"].get("cuda_available", False):
        typer.echo("ERROR: CUDA is not available in this environment.", err=True)
        raise typer.Exit(code=1)


@config_app.command("validate")
def config_validate(path: ConfigPath) -> None:
    """Validate an experiment config; print its name and config hash."""
    try:
        cfg = load_experiment_config(path)
    except ConfigError as exc:
        typer.echo(f"INVALID: {exc}", err=True)
        raise typer.Exit(code=2) from exc
    typer.echo(f"OK {cfg.name} {config_hash(cfg)}")
    if cfg.data.is_placeholder_dataset:
        typer.echo(
            "WARNING: data.dataset_version is a placeholder; this config cannot be used for "
            "training until a real dataset version exists.",
            err=True,
        )


@config_app.command("hash")
def config_hash_cmd(path: ConfigPath) -> None:
    """Print only the config hash (sha256 of the canonical resolved config)."""
    try:
        cfg = load_experiment_config(path)
    except ConfigError as exc:
        typer.echo(f"INVALID: {exc}", err=True)
        raise typer.Exit(code=2) from exc
    typer.echo(config_hash(cfg))


@ontology_app.command("show")
def ontology_show() -> None:
    """Print the canonical (draft) layer ontology as JSON."""
    typer.echo(json.dumps(canonical_ontology().model_dump(mode="json"), indent=2))


@app.command("train")
def train_cmd(
    config: ConfigPath,
    smoke: Annotated[
        bool, typer.Option("--smoke", help="1 short epoch into a separate '-smoke' experiment.")
    ] = False,
    limit_train: Annotated[
        int | None, typer.Option(help="Use only the first N train images.")
    ] = None,
    limit_val: Annotated[int | None, typer.Option(help="Use only the first N val images.")] = None,
) -> None:
    """Train a segmentation model from an experiment config (MLflow-tracked)."""
    from retinaseg.training.loop import train

    try:
        cfg = load_experiment_config(config)
    except ConfigError as exc:
        typer.echo(f"INVALID: {exc}", err=True)
        raise typer.Exit(code=2) from exc
    result = train(cfg, Path.cwd(), smoke=smoke, limit_train=limit_train, limit_val=limit_val)
    typer.echo(
        f"run {result.run_id}: best epoch {result.best_epoch}/{result.epochs_run}, "
        f"val_dice_fg {result.best_metrics.get('val_dice_fg', float('nan')):.4f}"
    )
    typer.echo(f"run dir: {result.run_dir}")
    typer.echo(f"report: {result.report_path}")


@app.command("compare")
def compare_cmd(
    configs: Annotated[list[Path], typer.Argument(help="Configs differing only in architecture.")],
    seeds: Annotated[list[int], typer.Option("--seed", help="Repeat for several seeds.")],
    reference: Annotated[
        list[Path] | None,
        typer.Option(help="Extra best.json checkpoints to evaluate as reference."),
    ] = None,
    smoke: Annotated[bool, typer.Option("--smoke", help="1 short epoch per run.")] = False,
) -> None:
    """Train + evaluate architectures under identical conditions; write a comparative report."""
    from retinaseg.training.compare import run_comparison

    report = run_comparison(configs, seeds, Path.cwd(), reference or [], smoke=smoke)
    typer.echo(f"comparison report: {report}")


@app.command("uncertainty")
def uncertainty_cmd(
    checkpoint: Annotated[Path, typer.Argument(help="best.json manifest of a trained run.")],
    samples: Annotated[int, typer.Option(help="MC-dropout forward passes (T).")] = 20,
    seed: Annotated[int, typer.Option(help="Sampling + half-split seed.")] = 0,
    save_maps: Annotated[bool, typer.Option(help="Save per-image pixel maps (NPZ).")] = True,
    max_images: Annotated[
        int | None, typer.Option(help="Evaluate only the first N images.")
    ] = None,
) -> None:
    """MC-dropout uncertainty maps + evaluation report on the validation split."""
    from retinaseg.uncertainty.evaluate import evaluate_uncertainty

    run = evaluate_uncertainty(
        checkpoint,
        Path.cwd(),
        n_samples=samples,
        seed=seed,
        save_maps=save_maps,
        max_images=max_images,
    )
    typer.echo(f"outputs: {run.out_dir}")
    typer.echo(f"report: {run.report_path}")


@learn_app.command("run")
def learn_run_cmd(
    bundle: Annotated[Path, typer.Argument(exists=True, file_okay=False, help="Export bundle.")],
    champion: Annotated[Path, typer.Option(exists=True, help="Champion best.json manifest.")],
    method: Annotated[str, typer.Option(help="full | finetune | replay")] = "replay",
    config: Annotated[Path, typer.Option(exists=True)] = Path(
        "configs/continual/platform-learning.yaml"
    ),
    seed: Annotated[int, typer.Option()] = 0,
    out_dir: Annotated[Path, typer.Option()] = Path("checkpoints/candidates"),
    device: Annotated[str, typer.Option()] = "auto",
) -> None:
    """Ingest + validate approved corrections and train ONE candidate (never activates it)."""
    from retinaseg.continual_learning.protocol import METHODS, load_learning_config
    from retinaseg.continual_learning.runs import run_learning

    if method not in METHODS:
        typer.echo(f"INVALID: method must be one of {', '.join(METHODS)}", err=True)
        raise typer.Exit(code=2)
    summary = run_learning(
        repo_root=Path.cwd(),
        bundle=bundle,
        champion_path=champion,
        method=method,
        config=load_learning_config(config),
        seed=seed,
        out_dir=out_dir,
        device_choice=device,
    )
    typer.echo(f"correction set: {summary['correction_set']}")
    typer.echo("validation: " + json.dumps(summary["validation"]))
    if summary["status"] != "candidate_written":
        typer.echo(f"no candidate: {summary['status']}", err=True)
        raise typer.Exit(code=3)
    typer.echo(f"candidate manifest: {summary['candidate_manifest']}")


@learn_app.command("gates")
def learn_gates_cmd(
    candidate: Annotated[Path, typer.Argument(exists=True, help="Candidate best.json.")],
    champion: Annotated[Path, typer.Option(exists=True, help="Champion best.json.")],
    policy: Annotated[Path, typer.Option(exists=True)] = Path(
        "configs/governance/gate_policy.yaml"
    ),
    gate_runs: Annotated[int, typer.Option(help="Gate-set uses so far, incl. this one.")] = 1,
    device: Annotated[str, typer.Option()] = "auto",
) -> None:
    """Evaluate a candidate against the champion with the validation gates."""
    from retinaseg.continual_learning.protocol import load_policy
    from retinaseg.continual_learning.runs import run_gate_job

    path, report = run_gate_job(
        repo_root=Path.cwd(),
        champion_path=champion,
        candidate_path=candidate,
        policy=load_policy(policy),
        policy_path=policy,
        gate_runs=gate_runs,
        device_choice=device,
    )
    typer.echo(f"gates passed: {str(report['passed']).lower()}")
    typer.echo(f"gate report: {path}")


@learn_app.command("study")
def learn_study_cmd(
    protocol: Annotated[Path, typer.Argument(exists=True)] = Path(
        "configs/continual/oct5k-dme-incremental.yaml"
    ),
    policy: Annotated[Path, typer.Option(exists=True)] = Path(
        "configs/governance/gate_policy.yaml"
    ),
    phase: Annotated[
        list[str] | None, typer.Option(help="train / evaluate / report (default: all).")
    ] = None,
    smoke: Annotated[bool, typer.Option("--smoke", help="Tiny pipeline check, val split.")] = False,
    allow_test_reuse: Annotated[
        bool, typer.Option(help="Re-evaluate on the test split (reported as a deviation).")
    ] = False,
    device: Annotated[str, typer.Option()] = "auto",
) -> None:
    """Run the pre-registered continual-learning study (ADR-0020 section 6)."""
    from retinaseg.continual_learning.protocol import load_policy
    from retinaseg.continual_learning.study import run_study

    bad = [p for p in phase or [] if p not in ("train", "evaluate", "report")]
    if bad:
        typer.echo(f"INVALID: unknown phase(s) {bad}; use train, evaluate, report", err=True)
        raise typer.Exit(code=2)
    report = run_study(
        repo_root=Path.cwd(),
        protocol_path=protocol.resolve(),
        policy=load_policy(policy),
        device_choice=device,
        smoke=smoke,
        phases=tuple(phase or ("train", "evaluate", "report")),
        allow_test_reuse=allow_test_reuse,
    )
    if report is not None:
        typer.echo(f"report: {report}")


@dataset_app.command("sources")
def dataset_sources() -> None:
    """List registered data sources with licence and commercial-use status."""
    from retinaseg.data.acquisition import SOURCES

    for s in SOURCES.values():
        typer.echo(
            f"{s.source_id}: {s.title}\n  licence: {s.licence}; commercial use: "
            f"{s.commercial_use}\n  landing page: {s.landing_page}"
        )


@dataset_app.command("acquire")
def dataset_acquire(
    source_id: str,
    data_dir: Annotated[Path, typer.Option(help="Data root.")] = Path("data"),
) -> None:
    """Download (if absent) and verify a registered source into data/raw/<source_id>/."""
    from retinaseg.data.acquisition import SOURCES, AcquisitionError, acquire

    if source_id not in SOURCES:
        typer.echo(f"unknown source {source_id!r}; known: {sorted(SOURCES)}", err=True)
        raise typer.Exit(code=2)
    try:
        record = acquire(SOURCES[source_id], data_dir / "raw" / source_id)
    except AcquisitionError as exc:
        typer.echo(f"ERROR: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(record.model_dump_json(indent=2))
    if record.commercial_use != "granted":
        typer.echo(f"WARNING: commercial use {record.commercial_use} — research-only.", err=True)


@dataset_app.command("oct5k-build")
def dataset_oct5k_build(
    seed: Annotated[int, typer.Option(help="Split seed (recorded in the manifest).")] = 20261121,
    data_dir: Annotated[Path, typer.Option(help="Data root.")] = Path("data"),
    reports_dir: Annotated[Path, typer.Option(help="Aggregate report root.")] = Path("reports"),
    train: float = 0.70,
    val: float = 0.15,
    test: float = 0.15,
) -> None:
    """Index, validate, link, split and audit OCT5k (manual gradings)."""
    from retinaseg.data.pipeline import run_oct5k_pipeline
    from retinaseg.data.splits import SplitConfig

    out = run_oct5k_pipeline(
        data_dir, reports_dir, SplitConfig(seed=seed, train=train, val=val, test=test)
    )
    typer.echo(f"dataset version: {out.version_id}")
    for label, path in (
        ("index", out.index_path),
        ("validation", out.validation_path),
        ("splits", out.split_dir),
        ("audit", out.audit_md),
        ("visual report (research-only, git-ignored)", out.visual_html),
    ):
        typer.echo(f"{label}: {path}")


if __name__ == "__main__":  # pragma: no cover
    app()
