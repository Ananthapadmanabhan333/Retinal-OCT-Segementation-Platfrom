"""Every critical package and engine subpackage imports in the project environment."""

from __future__ import annotations

import pytest

from retinaseg.diagnostics.imports import (
    CRITICAL_MODULES,
    ENGINE_SUBPACKAGES,
    check_import,
    licence_scan,
)


@pytest.mark.parametrize(("module", "distribution", "role"), CRITICAL_MODULES)
def test_critical_package_imports(module: str, distribution: str, role: str) -> None:
    result = check_import(module, distribution)
    assert result.passed, f"{module} ({role}): {result.detail}"
    assert result.data["version"]


@pytest.mark.parametrize("package", ENGINE_SUBPACKAGES)
def test_engine_subpackage_imports(package: str) -> None:
    result = check_import(package)
    assert result.passed, result.detail


def test_missing_module_is_reported_not_raised() -> None:
    result = check_import("definitely_not_a_real_module_xyz")
    assert result.passed is False
    assert "ModuleNotFoundError" in result.detail


def test_installed_versions_match_exact_pins() -> None:
    """Safety-relevant SOUP must be exactly the pinned versions (docs/dependencies.md)."""
    pinned = {"torch": "2.14.1+cu130", "torchvision": "0.29.1+cu130", "monai": "1.6.1"}
    for module, dist, _ in CRITICAL_MODULES:
        if dist in pinned:
            assert check_import(module, dist).data["version"] == pinned[dist]


def test_licence_scan_runs() -> None:
    result = licence_scan()
    assert result.passed
    assert result.data["scanned"] > 50
