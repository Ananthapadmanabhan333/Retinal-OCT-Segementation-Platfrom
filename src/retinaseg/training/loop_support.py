"""Small formatting helpers shared by training outputs."""

from __future__ import annotations

import math


def format_float(value: float | None, digits: int = 4) -> str:
    """Format a metric; undefined (None/NaN) values are shown as 'n/a', never as 0."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return "n/a"
    return f"{value:.{digits}f}"
