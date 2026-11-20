"""Repository structure check (ADR-0015 layout)."""

from __future__ import annotations

from pathlib import Path

from retinaseg.diagnostics.results import CheckResult

REQUIRED_DIRS: tuple[str, ...] = (
    "configs",
    "data/raw",
    "data/processed",
    "data/splits",
    "src/retinaseg/data",
    "src/retinaseg/models",
    "src/retinaseg/training",
    "src/retinaseg/evaluation",
    "src/retinaseg/uncertainty",
    "src/retinaseg/active_learning",
    "src/retinaseg/continual_learning",
    "src/retinaseg/inference",
    "interfaces/slicer_extension",
    "interfaces/web_app",
    "experiments",
    "checkpoints",
    "reports",
    "tests",
    "docs/adr",
    "scripts",
)

REQUIRED_FILES: tuple[str, ...] = (
    "README.md",
    ".gitignore",
    ".gitattributes",
    ".python-version",
    ".env.example",
    "pyproject.toml",
    "uv.lock",
    "requirements.txt",
    "requirements-dev.txt",
    "requirements-torch.txt",
    "docs/dependencies.md",
    "scripts/verify_gpu.py",
    "scripts/environment_audit.py",
    "scripts/export_requirements.py",
    # Directories that are otherwise empty need a tracked marker so a clean clone has them.
    "data/raw/.gitkeep",
    "data/processed/.gitkeep",
    "data/splits/.gitkeep",
    "checkpoints/.gitkeep",
)


def check_structure(root: Path) -> CheckResult:
    missing_dirs = [d for d in REQUIRED_DIRS if not (root / d).is_dir()]
    missing_files = [f for f in REQUIRED_FILES if not (root / f).is_file()]
    missing_inits = [
        d
        for d in REQUIRED_DIRS
        if d.startswith("src/") and not (root / d / "__init__.py").is_file()
    ]
    ok = not (missing_dirs or missing_files or missing_inits)
    detail = (
        f"{len(REQUIRED_DIRS)} directories and {len(REQUIRED_FILES)} files present"
        if ok
        else "missing: "
        + ", ".join(missing_dirs + missing_files + [f"{d}/__init__.py" for d in missing_inits])
    )
    return CheckResult(
        "repository_structure",
        ok,
        detail,
        {
            "missing_dirs": missing_dirs,
            "missing_files": missing_files,
            "missing_inits": missing_inits,
        },
    )
