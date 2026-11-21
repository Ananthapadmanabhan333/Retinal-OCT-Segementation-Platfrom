"""Plain-text formatting of model and prediction metadata for the module panels."""

from __future__ import annotations

import math
from typing import Any

CONFIDENCE_NOTE = (
    "Uncertainty shown here is MODEL uncertainty (Monte Carlo dropout): how much the model's "
    "own sampled predictions disagree. It is not clinical certainty and no threshold on it is "
    "validated for flagging cases."
)


def _num(value: Any, digits: int = 4) -> str:
    if isinstance(value, (int, float)) and not (isinstance(value, float) and math.isnan(value)):
        return f"{value:.{digits}f}" if isinstance(value, float) else str(value)
    return "n/a"


def model_text(info: dict[str, Any]) -> str:
    metrics = info.get("validation_metrics") or {}
    lines = [
        f"Model version:   {info.get('model_version', '?')}",
        f"Run:             {info.get('run', '?')}",
        f"Architecture:    {info.get('architecture', '?')}  (dropout {info.get('dropout', '?')})",
        f"Weights SHA-256: {info.get('weights_sha256', '?')}",
        f"Checkpoint epoch: {info.get('epoch', '?')}",
        f"Trained on:      {info.get('trained_on_dataset', '?')}  split {info.get('split_id')}",
        f"Ontology:        {info.get('ontology_version', '?')}",
        "Validation (server-reported, validation split, not a clinical result):",
    ]
    if metrics:
        lines += [f"  {k} = {_num(v)}" for k, v in sorted(metrics.items())]
    else:
        lines.append("  none recorded")
    lines.append(f"Device:          {info.get('device', '?')}")
    lines.append(f"Git commit:      {info.get('git_commit') or 'not recorded'}")
    lines.append("")
    lines += [f"! {d}" for d in info.get("disclaimers", [])]
    if str(info.get("trained_on_dataset", "")).startswith("none@"):
        lines.append("! UNTRAINED TEST MODEL: predictions are random and meaningless.")
    return "\n".join(lines)


def prediction_text(prediction: dict[str, Any], bscan: int | None = None) -> str:
    meta = prediction.get("metadata", {})
    lines = [
        f"Prediction:      {prediction.get('prediction_id')}",
        f"Image:           {prediction.get('image_id')}",
        f"Model version:   {prediction.get('model_version')}",
        f"Created (UTC):   {prediction.get('created_utc')}",
        f"MC samples:      {prediction.get('n_samples')}   seed {meta.get('seed')}",
        f"Inference time:  {_num(meta.get('inference_seconds'), 2)} s",
        f"Uncertainty:     {meta.get('uncertainty_score', 'n/a')}",
    ]
    per = meta.get("per_bscan") or []
    if bscan is not None and 0 <= bscan < len(per):
        row = per[bscan]
        lines += [
            f"B-scan {bscan}:",
            f"  mean retina entropy (normalised): {_num(row.get('retina_mean_entropy'))}",
            f"  max column-mean entropy:          {_num(row.get('max_column_entropy'))}",
            f"  retina pixels:                    {_num(row.get('retina_pixels'), 0)}",
        ]
    lines += ["", CONFIDENCE_NOTE]
    return "\n".join(lines)


def annotation_text(annotation: dict[str, Any] | None) -> str:
    if not annotation:
        return "No annotation saved to the server yet."
    lines = [
        f"Annotation:      {annotation.get('annotation_id')}",
        f"Status:          {annotation.get('status')}",
        f"Author:          {annotation.get('author')}",
        "Parent:          "
        + str(annotation.get("parent_prediction_id") or annotation.get("parent_annotation_id")),
        "History:",
    ]
    for ev in annotation.get("events", []):
        statement = f' - "{ev["statement"]}"' if ev.get("statement") else ""
        lines.append(f"  {ev['created_utc']}  {ev['status']:<9} by {ev['actor']}{statement}")
    if annotation.get("governance_note"):
        lines += ["", f"! {annotation['governance_note']}"]
    return "\n".join(lines)
