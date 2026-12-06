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
    """Active registered model (``GET /models/active``)."""
    metrics = info.get("metrics") or {}
    keep = {k: v for k, v in metrics.items() if k in ("val_dice_fg", "val_iou_fg", "val_loss")}
    lines = [
        f"Model version:   {info.get('version', '?')}",
        f"Run:             {info.get('run_name', '?')}",
        f"Architecture:    {info.get('architecture', '?')}  (dropout {info.get('dropout', '?')})",
        f"Weights SHA-256: {info.get('weights_sha256', '?')}",
        f"Checkpoint epoch: {info.get('epoch', '?')}",
        f"Trained on:      {info.get('dataset_version', '?')}  split {info.get('split_id')}",
        f"Ontology:        {info.get('ontology_version', '?')}",
        "Validation (server-reported, validation split, not a clinical result):",
    ]
    lines += [f"  {k} = {_num(v)}" for k, v in sorted(keep.items())] or ["  none recorded"]
    lines.append("")
    if info.get("research_only", True):
        lines.append("! RESEARCH USE ONLY - not for clinical use.")
    lines.append("! Uncertainty maps show MODEL uncertainty (MC dropout), not clinical certainty.")
    if str(info.get("dataset_version", "")).startswith("none@"):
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
    gt = annotation.get("ground_truth")
    lines = [
        f"Annotation:      {annotation.get('annotation_id')}",
        f"Status:          {annotation.get('status')}"
        + ("  (ground truth)" if gt else "  (not ground truth: only the latest approval is)"),
        f"Revision:        {annotation.get('revision') or '-'} of the original prediction "
        f"{annotation.get('root_prediction_id') or '-'}",
        f"Model version:   {annotation.get('model_version') or '-'}",
        f"Author:          {annotation.get('author')}",
        f"Patient pseudonym: {annotation.get('subject_pseudonym') or 'not set'}",
        "Parent:          "
        + str(annotation.get("parent_prediction_id") or annotation.get("parent_annotation_id")),
    ]
    warnings = (annotation.get("quality") or {}).get("warnings", [])
    if warnings:
        lines.append("Quality warnings:")
        lines += [f"  - {w.get('message')}" for w in warnings]
    lines.append("History:")
    for ev in annotation.get("events", []):
        statement = f' - "{ev["statement"]}"' if ev.get("statement") else ""
        when = ev.get("created_at") or ev.get("created_utc") or ""
        lines.append(f"  {when}  {ev['status']:<9} by {ev['actor']}{statement}")
    if annotation.get("governance_note"):
        lines += ["", f"! {annotation['governance_note']}"]
    return "\n".join(lines)
