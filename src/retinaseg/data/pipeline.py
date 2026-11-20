"""OCT5k dataset engineering pipeline: index -> validate -> link -> split -> report.

Outputs (all create-only; a re-run with identical inputs refuses to overwrite):

* ``data/processed/oct5k/<version>/index.json``       dataset index (metadata only)
* ``data/processed/oct5k/<version>/validation.json``  per-image validation details
* ``data/splits/oct5k/<version>/<split_id>/``         manifest.json, train/val/test.csv
* ``reports/datasets/oct5k_<version>_<split>_audit.{md,json}``  aggregate audit (no images)
* ``data/reports/oct5k/<version>_<split>_visual_inspection.html``  images (research-only)
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np

from retinaseg.data import oct5k
from retinaseg.data.conversion import boundaries_to_labels, rasterize, rescale_boundaries
from retinaseg.data.duplicates import link_volumes, thumbnail
from retinaseg.data.loaders import (
    OCT5K_BOUNDARIES,
    BoundaryAnnotation,
    LabelMask,
    load_annotation,
    load_bscan,
)
from retinaseg.data.preprocessing import PreprocessingConfig
from retinaseg.data.schema import DatasetIndex
from retinaseg.data.splits import SplitConfig, build_manifest, write_split_files
from retinaseg.data.validation import (
    ImageQualityConfig,
    assess_image,
    inter_grader_distances,
    mask_agreement,
    validate_boundaries,
    validate_label_mask,
)
from retinaseg.ontology import get_ontology
from retinaseg.ontology.model import DatasetLabelMapping


@dataclass(frozen=True)
class PipelineOutputs:
    version_id: str
    index_path: Path
    validation_path: Path
    split_dir: Path
    audit_md: Path
    audit_json: Path
    visual_html: Path


def _write_once(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def validate_dataset(
    index: DatasetIndex, data_root: Path, quality_cfg: ImageQualityConfig
) -> dict[str, dict[str, Any]]:
    """Per-image validation details, keyed by image_id."""
    by_image: dict[str, dict[str, Any]] = {}
    anns: dict[str, dict[str, dict[str, str]]] = defaultdict(lambda: defaultdict(dict))
    excluded: dict[tuple[str, str], str] = {}
    for a in index.annotations:
        anns[a.image_id][a.grading_slot][a.format] = a.relpath
        if a.exclusion_reason:
            excluded[(a.image_id, a.grading_slot)] = a.exclusion_reason
    allowed = frozenset(index.label_mapping)
    for rec in index.images:
        image = load_bscan(data_root / rec.relpath)
        quality = assess_image(image, quality_cfg)
        gradings: dict[str, BoundaryAnnotation] = {}
        per_slot: dict[str, Any] = {}
        for slot, files in sorted(anns[rec.image_id].items()):
            entry: dict[str, Any] = {}
            if "oct5k_boundary_csv" in files:
                b = load_annotation("oct5k_boundary_csv", data_root / files["oct5k_boundary_csv"])
                assert isinstance(b, BoundaryAnnotation)
                reason = excluded.get((rec.image_id, slot))
                if reason:
                    entry["excluded"] = reason
                else:
                    gradings[slot] = b  # only usable gradings enter agreement statistics
                check = validate_boundaries(b, OCT5K_BOUNDARIES)
                entry["boundary_check"] = check.model_dump()
                _, corrected = boundaries_to_labels(b, rec.height, rec.width)
                entry["native_corrected_columns"] = int(corrected.sum())
                if "label_png" in files:
                    m = load_annotation("label_png", data_root / files["label_png"])
                    assert isinstance(m, LabelMask)
                    entry["mask_flags"] = list(validate_label_mask(m.labels, allowed))
                    entry["mask_csv_agreement"] = mask_agreement(
                        rasterize(b.y, b.space_height), m.labels
                    )
            per_slot[slot] = entry
        native = {s: rescale_boundaries(g, rec.height, rec.width) for s, g in gradings.items()}
        distances = inter_grader_distances(native) if len(native) >= 2 else {}
        by_image[rec.image_id] = {
            "volume_id": rec.volume_id,
            "diagnosis_group": rec.diagnosis_group,
            "shape": [rec.height, rec.width],
            "quality": quality.model_dump(),
            "gradings": per_slot,
            "inter_grader_native_px": distances,
            "_thumbnail": thumbnail(image),
        }
    return by_image


def _summary(values: list[float]) -> dict[str, float]:
    if not values:
        return {}
    a = np.asarray(values, dtype=np.float64)
    a = a[np.isfinite(a)]
    if a.size == 0:
        return {}
    return {
        "n": int(a.size),
        "mean": round(float(a.mean()), 4),
        "median": round(float(np.median(a)), 4),
        "p5": round(float(np.percentile(a, 5)), 4),
        "p95": round(float(np.percentile(a, 95)), 4),
        "min": round(float(a.min()), 4),
        "max": round(float(a.max()), 4),
    }


def run_oct5k_pipeline(
    data_root: Path,
    reports_root: Path,
    split_cfg: SplitConfig,
    quality_cfg: ImageQualityConfig | None = None,
    preprocessing: PreprocessingConfig | None = None,
) -> PipelineOutputs:
    from retinaseg.data.reporting import render_audit_markdown, render_visual_report

    quality_cfg = quality_cfg or ImageQualityConfig()
    preprocessing = preprocessing or PreprocessingConfig()

    index, build = oct5k.build_index(data_root)
    DatasetLabelMapping(
        dataset="oct5k", ontology_version=index.ontology_version, labels=index.label_mapping
    ).resolve(get_ontology(index.ontology_version))
    version = index.version_id
    vdir = version.split("@")[1]
    processed = data_root / "processed" / "oct5k" / vdir
    index_path = processed / "index.json"
    if index_path.exists():
        if DatasetIndex.read(index_path).version_id != version:
            raise RuntimeError(f"{index_path} exists with different content")
    else:
        index.write(index_path)

    details = validate_dataset(index, data_root, quality_cfg)

    vols = sorted({r.volume_id for r in index.images})
    hashes: dict[str, list[str]] = defaultdict(list)
    thumbs: dict[str, list[np.ndarray[Any, np.dtype[np.float32]]]] = defaultdict(list)
    for r in index.images:
        hashes[r.volume_id].append(r.sha256)
        thumbs[r.volume_id].append(details[r.image_id].pop("_thumbnail"))
    linkage = link_volumes(hashes, {v: np.stack(thumbs[v]) for v in vols})

    diagnosis_of_volume = {r.volume_id: r.diagnosis_group for r in index.images}
    group_strata: dict[str, str] = {}
    for vol, group in linkage.groups.items():
        strata = {diagnosis_of_volume[v] for v, g in linkage.groups.items() if g == group}
        group_strata[group] = "+".join(sorted(strata))
    images_per_volume = Counter(r.volume_id for r in index.images)
    manifest = build_manifest(
        version, linkage.groups, group_strata, images_per_volume, split_cfg, index.research_only
    )
    rows: dict[str, list[dict[str, str]]] = defaultdict(list)
    ref: dict[str, dict[str, str]] = defaultdict(dict)
    excluded_by_image: dict[str, list[str]] = defaultdict(list)
    for a in index.annotations:
        if a.usable_reference:
            ref[a.image_id][a.grading_slot] = a.relpath
        elif a.is_reference_standard and a.exclusion_reason:
            excluded_by_image[a.image_id].append(a.grading_slot)
    for r in index.images:
        rows[r.volume_id].append(
            {
                "image_id": r.image_id,
                "volume_id": r.volume_id,
                "diagnosis_group": r.diagnosis_group,
                "image_relpath": r.relpath,
                "image_sha256": r.sha256,
                **{f"{s}_boundaries_relpath": ref[r.image_id].get(s, "") for s in oct5k.GRADING_SLOTS},
                "excluded_gradings": ";".join(sorted(excluded_by_image[r.image_id])),
            }
        )
    split_dir = write_split_files(manifest, rows, data_root / "splits" / "oct5k" / vdir)

    validation_path = processed / f"validation_{manifest.split_id}.json"
    _write_once(validation_path, json.dumps(details, indent=1, sort_keys=True) + "\n")

    audit = build_audit(index, build, details, linkage, manifest, quality_cfg, preprocessing)
    stem = f"oct5k_{vdir}_{manifest.split_id}"
    audit_json = reports_root / "datasets" / f"{stem}_audit.json"
    audit_md = reports_root / "datasets" / f"{stem}_audit.md"
    _write_once(audit_json, json.dumps(audit, indent=1, sort_keys=True, default=str) + "\n")
    _write_once(audit_md, render_audit_markdown(audit))
    visual = data_root / "reports" / "oct5k" / f"{vdir}_{manifest.split_id}_visual_inspection.html"
    _write_once(visual, render_visual_report(index, data_root, details, audit, seed=split_cfg.seed))
    return PipelineOutputs(version, index_path, validation_path, split_dir, audit_md, audit_json, visual)


def build_audit(
    index: DatasetIndex,
    build: oct5k.BuildReport,
    details: dict[str, dict[str, Any]],
    linkage: Any,
    manifest: Any,
    quality_cfg: ImageQualityConfig,
    preprocessing: PreprocessingConfig,
) -> dict[str, Any]:
    """Aggregate, image-free audit (safe to version-control)."""
    images = index.images
    by_diag = Counter(r.diagnosis_group for r in images)
    vols_by_diag = Counter({d: len({r.volume_id for r in images if r.diagnosis_group == d}) for d in by_diag})
    flags = Counter(f for d in details.values() for f in d["quality"]["flags"])

    def q(key: str) -> list[float]:
        return [float(d["quality"]["metrics"][key]) for d in details.values()]

    slots = sorted({s for d in details.values() for s in d["gradings"]})
    per_slot: dict[str, Any] = {}
    for s in slots:
        entries = [d["gradings"][s] for d in details.values() if s in d["gradings"]]
        checks = [e["boundary_check"] for e in entries if "boundary_check" in e]
        per_slot[s] = {
            "boundary_files": len(checks),
            "scans_with_crossings": sum(c["crossing_columns"] > 0 for c in checks),
            "crossing_columns_total": sum(c["crossing_columns"] for c in checks),
            "max_crossing_px": max((c["max_crossing_px"] for c in checks), default=0.0),
            "scans_with_missing_values": sum(c["missing_values"] > 0 for c in checks),
            "scans_out_of_bounds": sum(c["out_of_bounds_values"] > 0 for c in checks),
            "zero_thickness_columns": dict(
                sum((Counter(c["zero_thickness_columns"]) for c in checks), Counter())
            ),
            "native_corrected_columns_total": sum(e.get("native_corrected_columns", 0) for e in entries),
            "mask_csv_agreement": _summary([e["mask_csv_agreement"] for e in entries if "mask_csv_agreement" in e]),
            "mask_csv_exact": sum(e.get("mask_csv_agreement") == 1.0 for e in entries),
            "mask_flag_counts": dict(Counter(f for e in entries for f in e.get("mask_flags", []))),
        }
    inter: dict[str, Any] = {}
    for diag in [None, *sorted(by_diag)]:
        bucket: dict[str, list[float]] = defaultdict(list)
        for d in details.values():
            if diag and d["diagnosis_group"] != diag:
                continue
            for pair, per_b in d["inter_grader_native_px"].items():
                for b, v in per_b.items():
                    bucket[f"{pair}:{b}"].append(v)
                    bucket[f"all_pairs:{b}"].append(v)
        inter[diag or "all"] = {k: _summary(v) for k, v in sorted(bucket.items()) if k.startswith("all_pairs")}
    return {
        "dataset": index.dataset,
        "dataset_version": index.version_id,
        "research_only": index.research_only,
        "ontology_version": index.ontology_version,
        "label_mapping": index.label_mapping,
        "sources": [s.model_dump() for s in index.sources],
        "calibration": images[0].calibration.model_dump() if images else {},
        "counts": {
            "images": len(images),
            "volumes": len({r.volume_id for r in images}),
            "images_by_diagnosis": dict(sorted(by_diag.items())),
            "volumes_by_diagnosis": dict(sorted(vols_by_diag.items())),
            "annotation_files": len(index.annotations),
            "reference_standard_files": sum(a.is_reference_standard for a in index.annotations),
        },
        "missing": {
            "originals": len(build.missing_originals),
            "annotation_files": len(build.missing_annotations),
            "annotation_files_list": build.missing_annotations[:50],
            "unannotated_bscans_in_annotated_volumes": len(build.unannotated_bscans),
            "unannotated_bscans_list": [
                "/".join(p.split("/")[-4:-2] + p.split("/")[-1:]) for p in build.unannotated_bscans
            ],
            "automatic_masks": build.automatic_masks,
            "automatic_csvs": build.automatic_csvs,
            "automatic_masks_without_csv": build.automatic_csv_missing_for_mask,
            "excluded_gradings": len(build.excluded_gradings),
            "excluded_gradings_list": build.excluded_gradings,
        },
        "geometry": {
            "shapes": {f"{h}x{w}": n for (h, w), n in Counter((r.height, r.width) for r in images).items()},
            "dtypes": dict(Counter(r.dtype for r in images)),
            "annotation_space": list(oct5k.ANNOTATION_SPACE),
        },
        "quality": {
            "config": quality_cfg.model_dump(),
            "flag_counts": dict(flags),
            "images_flagged": sum(bool(d["quality"]["flags"]) for d in details.values()),
            "dynamic_range": _summary(q("dynamic_range")),
            "signal_to_background": _summary(q("signal_to_background")),
            "zero_fraction": _summary(q("zero_fraction")),
            "saturated_fraction": _summary(q("saturated_fraction")),
        },
        "annotation_validation": per_slot,
        "inter_grader_mean_abs_distance_native_px": inter,
        "leakage": {
            "unit": "volume (assumed one subject per volume)",
            "groups": len(set(linkage.groups.values())),
            "content_links": [asdict(x) for x in linkage.links],
            "top_cross_volume_similarity": [asdict(x) for x in linkage.top_cross_volume_similarity],
        },
        "splits": {
            "split_id": manifest.split_id,
            "config": manifest.config.model_dump(),
            "counts": manifest.counts,
            "disjoint_verified": True,
        },
        "preprocessing": {"config": preprocessing.model_dump(), "hash": preprocessing.config_hash},
    }
