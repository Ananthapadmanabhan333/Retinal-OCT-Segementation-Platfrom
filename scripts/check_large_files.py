"""Pre-commit guard: block large files and medical-image / model-weight files.

Patient images, datasets and model weights must never enter git
(docs/04-repository-structure.md, Risk S-01). This hook fails if any given file is
larger than the size limit or has a blocked extension.

Usage: python scripts/check_large_files.py [--max-kb N] FILE [FILE ...]
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

DEFAULT_MAX_KB = 1024

BLOCKED_SUFFIXES: frozenset[str] = frozenset(
    {
        # medical imaging
        ".dcm",
        ".nii",
        ".nrrd",
        ".mha",
        ".mhd",
        ".e2e",
        ".fds",
        ".vol",
        # model weights / arrays
        ".pt",
        ".pth",
        ".ckpt",
        ".safetensors",
        ".onnx",
        ".npy",
        ".npz",
        ".h5",
        ".hdf5",
    }
)
BLOCKED_COMPOUND_SUFFIXES: tuple[str, ...] = (".nii.gz",)

# Lockfiles can legitimately be large.
SIZE_EXEMPT_NAMES: frozenset[str] = frozenset({"uv.lock", "pnpm-lock.yaml"})


def find_violations(paths: Sequence[Path], max_kb: int = DEFAULT_MAX_KB) -> list[str]:
    """Return a human-readable violation message for each offending path."""
    violations: list[str] = []
    for path in paths:
        name = path.name.lower()
        if path.suffix.lower() in BLOCKED_SUFFIXES or name.endswith(BLOCKED_COMPOUND_SUFFIXES):
            violations.append(f"{path}: blocked file type (medical image / model / array data)")
            continue
        if path.name in SIZE_EXEMPT_NAMES or not path.is_file():
            continue
        size_kb = path.stat().st_size / 1024
        if size_kb > max_kb:
            violations.append(f"{path}: {size_kb:.0f} KB exceeds limit of {max_kb} KB")
    return violations


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-kb", type=int, default=DEFAULT_MAX_KB)
    parser.add_argument("files", nargs="*", type=Path)
    args = parser.parse_args(argv)

    violations = find_violations(args.files, max_kb=args.max_kb)
    for message in violations:
        print(message, file=sys.stderr)
    return 1 if violations else 0


if __name__ == "__main__":
    raise SystemExit(main())
