"""Critical package import checks and licence scan."""

from __future__ import annotations

import importlib
import re
from importlib.metadata import PackageNotFoundError, distributions
from importlib.metadata import version as dist_version

from retinaseg.diagnostics.results import CheckResult

# (import name, distribution name, role)
CRITICAL_MODULES: tuple[tuple[str, str, str], ...] = (
    ("torch", "torch", "deep learning (CUDA)"),
    ("torchvision", "torchvision", "vision ops / transforms"),
    ("monai", "monai", "medical imaging DL (Attention U-Net)"),
    ("numpy", "numpy", "numerics"),
    ("scipy", "scipy", "numerics"),
    ("skimage", "scikit-image", "image processing"),
    ("PIL", "pillow", "image I/O"),
    ("tifffile", "tifffile", "TIFF B-scan I/O"),
    ("cv2", "opencv-python-headless", "image processing"),
    ("SimpleITK", "simpleitk", "medical image I/O / resampling"),
    ("nibabel", "nibabel", "NIfTI I/O (canonical volumes)"),
    ("pydicom", "pydicom", "DICOM OCT I/O"),
    ("mlflow", "mlflow", "experiment tracking"),
    ("pydantic", "pydantic", "config schemas"),
    ("yaml", "pyyaml", "config files"),
    ("typer", "typer", "CLI"),
)

ENGINE_SUBPACKAGES: tuple[str, ...] = (
    "retinaseg",
    "retinaseg.config",
    "retinaseg.provenance",
    "retinaseg.ontology",
    "retinaseg.diagnostics",
    "retinaseg.data",
    "retinaseg.models",
    "retinaseg.training",
    "retinaseg.evaluation",
    "retinaseg.uncertainty",
    "retinaseg.active_learning",
    "retinaseg.continual_learning",
    "retinaseg.inference",
)

# Licence strings that need legal review before commercial use (docs/03 §1 licence policy).
_REVIEW_LICENCE_RE = re.compile(r"\b(A?GPL|LGPL|SSPL|CC-BY-NC|non-?commercial)\b", re.IGNORECASE)


def check_import(module: str, distribution: str | None = None) -> CheckResult:
    try:
        importlib.import_module(module)
    except Exception as exc:  # report any import-time failure, not just ImportError
        return CheckResult(f"import:{module}", False, f"{type(exc).__name__}: {exc}")
    ver: str | None = None
    if distribution is not None:
        try:
            ver = dist_version(distribution)
        except PackageNotFoundError:
            return CheckResult(
                f"import:{module}", False, f"imported, but distribution {distribution} missing"
            )
    return CheckResult(f"import:{module}", True, f"ok ({ver})" if ver else "ok", {"version": ver})


def run_import_checks() -> list[CheckResult]:
    results = [check_import(mod, dist) for mod, dist, _ in CRITICAL_MODULES]
    results += [check_import(pkg) for pkg in ENGINE_SUBPACKAGES]
    return results


def _first(values: list[object] | None) -> str | None:
    return str(values[0]) if values else None


def licence_scan() -> CheckResult:
    """Flag installed distributions whose licence metadata needs legal review.

    This is a *screen*, not a legal determination: metadata can be missing or wrong.
    Flags produce a warning for human review; they do not fail the environment.
    """
    flagged: dict[str, str] = {}
    total = 0
    for dist in distributions():
        total += 1
        meta = dist.metadata
        expression = _first(meta.get_all("License-Expression"))
        licence = _first(meta.get_all("License"))
        classifiers = [
            str(c) for c in (meta.get_all("Classifier") or []) if str(c).startswith("License")
        ]
        parts = [expression, licence.splitlines()[0] if licence else None, *classifiers]
        text = " ".join(p for p in parts if p)
        if _REVIEW_LICENCE_RE.search(text):
            flagged[_first(meta.get_all("Name")) or "?"] = text[:120]
    return CheckResult(
        name="licence_scan",
        passed=True,
        warning=bool(flagged),
        detail=f"{total} distributions scanned; {len(flagged)} flagged for legal review",
        data={"scanned": total, "flagged": dict(sorted(flagged.items()))},
    )
