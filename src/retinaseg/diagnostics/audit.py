"""Environment audit: collect measured facts and render a report.

The report is generated entirely from measurements taken when it runs. It contains no
host name, user name, or absolute paths (NFR-PRV-002).
"""

from __future__ import annotations

import filecmp
import platform
import shutil
import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from retinaseg import RUO_NOTICE, __version__
from retinaseg.diagnostics.gpu import measure_matmul_throughput, run_gpu_checks
from retinaseg.diagnostics.imports import licence_scan, run_import_checks
from retinaseg.diagnostics.results import CheckResult, all_passed
from retinaseg.diagnostics.structure import check_structure
from retinaseg.diagnostics.system import cpu_info, nvidia_driver_info, os_info, total_ram_bytes
from retinaseg.provenance import git_info, sha256_file

AUDIT_SCHEMA_VERSION = 1


def check_python_version(root: Path) -> CheckResult:
    pinned = (root / ".python-version").read_text(encoding="utf-8").strip()
    actual = platform.python_version()
    ok = actual == pinned or actual.startswith(pinned + ".")
    return CheckResult("python_version", ok, f"running {actual}, pinned {pinned}")


def check_lock_up_to_date(root: Path) -> CheckResult:
    uv = shutil.which("uv")
    if uv is None:
        return CheckResult("uv_lock_check", False, "uv not on PATH")
    proc = subprocess.run(  # noqa: S603 - fixed args
        [uv, "lock", "--check"], cwd=root, capture_output=True, text=True, check=False
    )
    return CheckResult(
        "uv_lock_check",
        proc.returncode == 0,
        "uv.lock is consistent with pyproject.toml"
        if proc.returncode == 0
        else "uv.lock is out of date with pyproject.toml",
    )


def check_requirements_in_sync(root: Path) -> CheckResult:
    """Regenerate the requirements files from uv.lock and compare with the committed ones."""
    import importlib.util

    script = root / "scripts" / "export_requirements.py"
    spec = importlib.util.spec_from_file_location("export_requirements", script)
    if spec is None or spec.loader is None:
        return CheckResult("requirements_in_sync", False, "export script not loadable")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with tempfile.TemporaryDirectory() as tmp:
        written: list[Path] = module.export(Path(tmp))
        stale = [p.name for p in written if not filecmp.cmp(p, root / p.name, shallow=False)]
    return CheckResult(
        "requirements_in_sync",
        not stale,
        "requirements*.txt match uv.lock" if not stale else f"stale: {stale}",
    )


def collect_audit(root: Path, include_throughput: bool = True) -> dict[str, Any]:
    gpu_checks = run_gpu_checks()
    import_checks = run_import_checks()
    repro_checks = [
        check_python_version(root),
        check_lock_up_to_date(root),
        check_requirements_in_sync(root),
    ]
    structure = check_structure(root)
    licences = licence_scan()
    git = git_info(root)
    ram = total_ram_bytes()

    sections = {
        "gpu": gpu_checks,
        "imports": import_checks,
        "reproducibility": repro_checks,
        "structure": [structure],
        "licences": [licences],
    }
    every = [r for results in sections.values() for r in results]
    return {
        "schema_version": AUDIT_SCHEMA_VERSION,
        "generated_utc": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "engine_version": __version__,
        "notice": RUO_NOTICE,
        "source": {
            "git_commit": git.commit if git else None,
            "git_dirty": git.dirty if git else None,
            "uv_lock_sha256": sha256_file(root / "uv.lock"),
        },
        "system": {
            "os": os_info(),
            "cpu": cpu_info(),
            "ram_gib": round(ram / 2**30, 1) if ram else None,
            "python": platform.python_version(),
            "nvidia": nvidia_driver_info(),
        },
        "throughput": measure_matmul_throughput() if include_throughput else {},
        "checks": {name: [r.to_dict() for r in results] for name, results in sections.items()},
        "summary": {
            "passed": sum(r.passed for r in every),
            "failed": sum(not r.passed for r in every),
            "warnings": sum(r.warning for r in every),
            "all_passed": all_passed(every),
        },
    }


def _row(check: dict[str, Any]) -> str:
    status = "PASS" if check["passed"] else "**FAIL**"
    if check["passed"] and check.get("warning"):
        status = "PASS (review)"
    detail = str(check["detail"]).replace("|", "\\|")
    return f"| `{check['name']}` | {status} | {detail} |"


def render_markdown(audit: dict[str, Any]) -> str:
    s = audit["system"]
    nv = s["nvidia"]
    gpu = nv["gpus"][0] if nv.get("available") and nv.get("gpus") else {}
    summary = audit["summary"]
    verdict = "ALL CHECKS PASSED" if summary["all_passed"] else "CHECKS FAILED"
    lines = [
        "# Environment Audit Report",
        "",
        f"> {audit['notice']}",
        ">",
        "> Generated by `scripts/environment_audit.py` from measurements taken at run time.",
        "> Do not edit by hand. Regenerate instead.",
        "",
        "| Field | Value |",
        "|---|---|",
        f"| Generated (UTC) | {audit['generated_utc']} |",
        f"| Engine version | {audit['engine_version']} |",
        f"| Git commit | {audit['source']['git_commit'] or 'none (no commits yet)'}"
        + (" (dirty)" if audit["source"]["git_dirty"] else "")
        + " |",
        f"| uv.lock | `{audit['source']['uv_lock_sha256']}` |",
        f"| **Verdict** | **{verdict}**: {summary['passed']} passed, {summary['failed']} failed, "
        f"{summary['warnings']} warning(s) |",
        "",
        "## 1. System",
        "",
        "| Item | Value |",
        "|---|---|",
        (
            f"| OS | {s['os']['windows_edition_hint']} (build {s['os']['version']}; "
            f"Python reports release '{s['os']['release']}'), {s['os']['machine']} |"
            if "windows_edition_hint" in s["os"]
            else f"| OS | {s['os']['system']} {s['os']['release']} "
            f"({s['os']['version']}), {s['os']['machine']} |"
        ),
        f"| CPU | {s['cpu']['processor']} ({s['cpu']['logical_cores']} logical cores) |",
        f"| RAM | {s['ram_gib']} GiB |",
        f"| Python | {s['python']} |",
        f"| GPU | {gpu.get('name', 'not detected')} |",
        f"| GPU memory | {gpu.get('memory_total_mib', '-')} MiB |",
        f"| Compute capability | {gpu.get('compute_capability', '-')} |",
        f"| NVIDIA driver | {gpu.get('driver_version', '-')} |",
        f"| Driver max CUDA | {nv.get('driver_max_cuda', '-')} |",
        "",
    ]
    titles = {
        "gpu": "2. GPU verification (computed on device, compared to float64 CPU reference)",
        "imports": "3. Critical package imports",
        "reproducibility": "4. Reproducibility",
        "structure": "5. Repository structure",
        "licences": "6. Licence screen",
    }
    for key, title in titles.items():
        lines += [f"## {title}", "", "| Check | Status | Detail |", "|---|---|---|"]
        lines += [_row(c) for c in audit["checks"][key]]
        lines.append("")
    flagged = audit["checks"]["licences"][0]["data"].get("flagged", {})
    if flagged:
        lines += ["Flagged for legal review (metadata screen, not a legal determination):", ""]
        lines += [f"- `{name}`: {text}" for name, text in flagged.items()]
        lines.append("")
    tp = audit.get("throughput") or {}
    if tp:
        lines += [
            "## 7. Informational measurements",
            "",
            f"Matmul {tp['size']}x{tp['size']}, {tp['repeats']} repeats: "
            f"FP32 {tp['fp32_tflops']} TFLOP/s, FP16 {tp['fp16_tflops']} TFLOP/s. {tp['note']}",
            "",
        ]
    return "\n".join(lines)
