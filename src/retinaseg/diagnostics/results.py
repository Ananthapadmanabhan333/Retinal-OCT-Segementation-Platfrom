"""Common result type for diagnostic checks."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class CheckResult:
    """Outcome of one diagnostic check.

    ``passed`` is the acceptance verdict. ``warning`` marks a passed check that still
    needs human attention (e.g. a licence that needs legal review).
    """

    name: str
    passed: bool
    detail: str
    data: dict[str, Any] = field(default_factory=dict)
    warning: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def all_passed(results: Iterable[CheckResult]) -> bool:
    return all(r.passed for r in results)
