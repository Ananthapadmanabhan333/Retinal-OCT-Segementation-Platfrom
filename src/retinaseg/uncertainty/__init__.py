"""MC-dropout uncertainty: sampling, pixel/region maps, evaluation, visualisation (ADR-0005).

Model uncertainty is not clinical certainty; see :mod:`retinaseg.uncertainty.mc_dropout`.
"""

from __future__ import annotations

from retinaseg.uncertainty.mc_dropout import MCDropoutError, MCResult, enable_mc_dropout, mc_predict

__all__ = ["MCDropoutError", "MCResult", "enable_mc_dropout", "mc_predict"]
