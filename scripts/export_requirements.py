"""Generate pip-installable requirements files from uv.lock (the source of truth).

Three files are written, each fully pinned and hash-locked:

* ``requirements-torch.txt`` - only the packages routed to the PyTorch CUDA index in
  ``pyproject.toml`` (torch, torchvision), with that index as the *only* index.
  Install with ``--no-deps``.
* ``requirements.txt``       - every other runtime dependency, PyPI only.
* ``requirements-dev.txt``   - development tools, PyPI only.

Keeping the indexes separate mirrors ``explicit = true`` in the uv config. A
single file with ``--extra-index-url`` lets installers pick packages from the wrong
index (dependency confusion), and fails outright with index-safe installers.

Usage:
    uv run python scripts/export_requirements.py            # write files in repo root
    uv run python scripts/export_requirements.py --out DIR  # write elsewhere (tests)
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PYPI = "https://pypi.org/simple"
_PACKAGE_LINE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==")

INSTALL_ORDER = (
    "pip install --require-hashes --no-deps -r requirements-torch.txt\n"
    "#   pip install --require-hashes -r requirements.txt [-r requirements-dev.txt]\n"
    "#   pip install --no-deps -e ."
)


def _explicit_index_routing(root: Path) -> tuple[str, frozenset[str]]:
    """Return (index URL, package names) routed to the explicit PyTorch index."""
    config = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    uv = config["tool"]["uv"]
    indexes = {i["name"]: i["url"] for i in uv["index"] if i.get("explicit")}
    routed = {pkg for pkg, src in uv["sources"].items() if src.get("index") in indexes}
    urls = {indexes[uv["sources"][pkg]["index"]] for pkg in routed}
    if len(urls) != 1:
        raise RuntimeError(f"expected exactly one explicit index, found {sorted(urls)}")
    return urls.pop(), frozenset(routed)


def _uv_export(selection: list[str]) -> str:
    uv = shutil.which("uv")
    if uv is None:
        raise RuntimeError("uv is not installed or not on PATH")
    proc = subprocess.run(  # noqa: S603 - fixed argument list, executable from shutil.which
        [
            uv,
            "export",
            "--frozen",
            "--no-emit-project",
            "--no-header",
            "--format",
            "requirements-txt",
            *selection,
        ],
        cwd=REPO_ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    return proc.stdout


def _split_blocks(text: str) -> list[tuple[str, str]]:
    """Split exported text into (package name, block text) pairs."""
    blocks: list[tuple[str, list[str]]] = []
    for line in text.splitlines():
        match = _PACKAGE_LINE.match(line)
        if match:
            blocks.append((match.group(1).lower(), [line]))
        elif blocks and (line.startswith((" ", "\t")) or not line.strip()):
            blocks[-1][1].append(line)
    return [(name, "\n".join(lines).rstrip() + "\n") for name, lines in blocks]


def _write(path: Path, index_url: str, purpose: str, blocks: list[str]) -> None:
    header = (
        "# GENERATED FILE - do not edit. Source of truth: uv.lock.\n"
        "# Regenerate: uv run python scripts/export_requirements.py\n"
        f"# Contents:   {purpose}\n"
        "# Install (in this order):\n"
        f"#   {INSTALL_ORDER}\n"
        f"--index-url {index_url}\n\n"
    )
    path.write_text(header + "".join(blocks), encoding="utf-8", newline="\n")


def export(out_dir: Path) -> list[Path]:
    """Write the three requirements files into ``out_dir``; return their paths."""
    torch_index, routed = _explicit_index_routing(REPO_ROOT)
    runtime = _split_blocks(_uv_export(["--no-dev"]))
    dev = _split_blocks(_uv_export(["--only-group", "dev"]))

    torch_blocks = [b for name, b in runtime if name in routed]
    if len(torch_blocks) != len(routed):
        raise RuntimeError(f"expected {sorted(routed)} in export, found {len(torch_blocks)}")
    if any(name in routed for name, _ in dev):
        raise RuntimeError("dev group must not contain CUDA-index packages")

    paths = {
        "torch": out_dir / "requirements-torch.txt",
        "runtime": out_dir / "requirements.txt",
        "dev": out_dir / "requirements-dev.txt",
    }
    _write(
        paths["torch"],
        torch_index,
        f"{', '.join(sorted(routed))} from the PyTorch CUDA index",
        torch_blocks,
    )
    # The runtime file keeps the torch/torchvision pins (with the CUDA wheel hashes) so
    # that --require-hashes sees a complete requirement set. Because its only index is
    # PyPI, those pins are satisfied only by the build already installed from
    # requirements-torch.txt; if that step was skipped, installation fails rather than
    # silently substituting a different (e.g. CPU-only) torch.
    _write(
        paths["runtime"],
        PYPI,
        "all runtime dependencies; torch/torchvision must already be installed "
        "from requirements-torch.txt",
        [b for _, b in runtime],
    )
    _write(paths["dev"], PYPI, "development tools (PyPI)", [b for _, b in dev])
    return list(paths.values())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=REPO_ROOT)
    args = parser.parse_args()
    for path in export(args.out):
        print(f"wrote {path.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
