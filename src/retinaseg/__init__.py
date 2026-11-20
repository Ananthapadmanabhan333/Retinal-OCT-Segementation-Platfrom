"""retinaseg — RLS AI engine for retinal layer segmentation in OCT B-scans.

RESEARCH USE ONLY — NOT FOR CLINICAL USE.
"""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version

# ASCII only, so the notice renders correctly on every console encoding (e.g. Windows cp1252).
RUO_NOTICE = "RESEARCH USE ONLY - NOT FOR CLINICAL USE. No regulatory clearance."

try:
    __version__ = version("retinaseg")
except PackageNotFoundError:  # pragma: no cover - only when running from an uninstalled tree
    __version__ = "0.0.0+unknown"

__all__ = ["RUO_NOTICE", "__version__"]
