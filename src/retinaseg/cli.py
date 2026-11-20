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
app.add_typer(config_app, name="config")
app.add_typer(ontology_app, name="ontology")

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


if __name__ == "__main__":  # pragma: no cover
    app()
