"""Environment diagnostics: GPU verification, import checks, structure checks, audit.

These checks back the Phase 1 environment acceptance criteria. They measure the actual
machine; nothing is assumed about CUDA versions or hardware.
"""

from __future__ import annotations

from retinaseg.diagnostics.results import CheckResult, all_passed

__all__ = ["CheckResult", "all_passed"]
