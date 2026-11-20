"""OCT5k index builder (docs/datasets/oct5k.md).

Pairs OCT5k *manual* gradings with the original Rasti_old TIFFs via OCT5k's own
``manual_paths.csv``, hashes every file, and records provenance and licence flags.
Automatic (model-generated) labels are never indexed as ground truth; they are only
counted in the audit.
"""

from __future__ import annotations

import csv
import json
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

import tifffile

from retinaseg.data.loaders import OCT5K_BOUNDARIES, BoundaryAnnotation, load_annotation
from retinaseg.data.schema import (
    AnnotationRecord,
    DatasetIndex,
    ImageRecord,
    SourceRecord,
    SpatialCalibration,
)
from retinaseg.data.validation import validate_boundaries
from retinaseg.ontology import get_ontology
from retinaseg.provenance.hashing import sha256_file

DATASET = "oct5k"
ONTOLOGY_VERSION = "0.2.0-draft"
ANNOTATION_SPACE = (512, 512)  # OCT5k script: cv2.resize(original, (512, 512))
GRADING_SLOTS = ("grading_1", "grading_2", "grading_3")

# OCT5k band value -> canonical ontology target (docs/datasets/oct5k.md §5.2)
LABEL_MAPPING: dict[int, str] = {
    0: "vitreous",
    1: "ilm_opl",
    2: "opl_isos",
    3: "os",
    4: "rpe",
    5: "sub_rpe",
}

ANN_ROOT = PurePosixPath("raw/oct5k_annotations/extracted/OCT5k")
IMG_ROOT = PurePosixPath("raw/rasti2018_images_old/parts")
SOURCE_DIRS = {
    "oct5k_annotations": "raw/oct5k_annotations",
    "rasti2018_images_old": "raw/rasti2018_images_old",
}

CALIBRATION = SpatialCalibration(
    axial_um_per_px=None,
    lateral_um_per_px=None,
    source="dataset_documentation_nominal",
    verified=False,
    note=(
        "Provider states 'axial resolution 3.5 um' and scan dimension '8.9 x 7.4 mm2'; "
        "neither is confirmed as pixel spacing and lateral sampling varies by patient. "
        "No spacing in file metadata. Micrometre measurements disabled."
    ),
)

_IMAGE_NUMBER = re.compile(r"Image (\d+)$")


@dataclass
class BuildReport:
    """Facts discovered while building the index (feeds the audit)."""

    missing_originals: list[str] = field(default_factory=list)
    missing_annotations: list[str] = field(default_factory=list)
    unannotated_bscans: list[str] = field(default_factory=list)
    excluded_gradings: list[str] = field(default_factory=list)
    automatic_masks: int = 0
    automatic_csvs: int = 0
    automatic_csv_missing_for_mask: int = 0


def _exclusion_reason(csv_path: Path) -> str | None:
    """Reason to exclude a grading from the reference standard, or None.

    Applied to the boundary CSV; the provider's mask rendering of the same grading
    inherits the decision.
    """
    if not csv_path.is_file():
        return None
    annotation = load_annotation("oct5k_boundary_csv", csv_path)
    assert isinstance(annotation, BoundaryAnnotation)
    check = validate_boundaries(annotation, OCT5K_BOUNDARIES)
    if "degenerate_boundary" in check.flags:
        return (
            "degenerate placeholder: a boundary lies on the image border in "
            f"{check.max_border_fraction:.0%} of columns"
        )
    if "unexpected_boundary_names" in check.flags:
        return "unexpected boundary names"
    return None


def _diagnosis(folder: str) -> str:
    return folder.split(" ")[0]


def _rel(data_root: Path, path: Path) -> str:
    return path.relative_to(data_root).as_posix()


def _locate_originals(data_root: Path) -> dict[str, Path]:
    """Map '<Group>/<Vol>.E2E/<ts>/Image N.TIFF' -> file, across the extracted zip parts."""
    index: dict[str, Path] = {}
    root = data_root / IMG_ROOT
    for part in sorted(p for p in root.iterdir() if p.is_dir()):
        for path in part.rglob("*"):
            if path.is_file():
                key = path.relative_to(part).as_posix()
                if key in index:
                    raise ValueError(f"original image present in two zip parts: {key}")
                index[key] = path
    return index


def _sources(data_root: Path) -> tuple[SourceRecord, ...]:
    records = []
    for source_id, rel in SOURCE_DIRS.items():
        meta = json.loads((data_root / rel / "ACQUISITION.json").read_text(encoding="utf-8"))
        records.append(
            SourceRecord(
                source_id=source_id,
                sha256=meta["sha256"],
                licence=meta["licence"],
                commercial_use=meta["commercial_use"],
            )
        )
    return tuple(records)


def build_index(data_root: Path) -> tuple[DatasetIndex, BuildReport]:
    """Build the OCT5k manual-grading index from the extracted raw data."""
    ann_root = data_root / ANN_ROOT
    originals = _locate_originals(data_root)
    sources = _sources(data_root)
    images_commercial = next(s.commercial_use for s in sources if s.source_id == "rasti2018_images_old")
    labels_commercial = next(s.commercial_use for s in sources if s.source_id == "oct5k_annotations")
    report = BuildReport()

    with (ann_root / "Scripts/paths/manual_paths.csv").open(newline="", encoding="utf-8") as handle:
        pairs = [row for row in csv.reader(handle) if row]

    images: list[ImageRecord] = []
    annotations: list[AnnotationRecord] = []
    annotated_by_volume: dict[str, set[str]] = {}
    for _, original in pairs:
        key = original.replace("./Macular-Dataset-R.Rasti_old/", "").lstrip("/")
        stem = key.rsplit(".", 1)[0]  # '<Group>/<Vol>.E2E/<ts>/Image N'
        folder, vol_dir, _ts, name = stem.split("/")
        volume = f"{folder}/{vol_dir.removesuffix('.E2E')}"
        match = _IMAGE_NUMBER.match(name)
        if match is None:
            raise ValueError(f"unexpected image name {name!r}")
        image_path = originals.get(key)
        if image_path is None:
            report.missing_originals.append(key)
            continue
        annotated_by_volume.setdefault(str(image_path.parent), set()).add(image_path.name)
        with tifffile.TiffFile(image_path) as tif:
            page = tif.pages[0]
            height, width = int(page.shape[0]), int(page.shape[1])
            dtype = str(page.dtype)
        image_id = f"{DATASET}/{volume}/{int(match.group(1))}"
        images.append(
            ImageRecord(
                image_id=image_id,
                dataset=DATASET,
                subject_id=volume,
                volume_id=volume,
                diagnosis_group=_diagnosis(folder),
                bscan_index=int(match.group(1)),
                relpath=_rel(data_root, image_path),
                sha256=sha256_file(image_path),
                height=height,
                width=width,
                dtype=dtype,
                device="Heidelberg Spectralis (per publication)",
                calibration=CALIBRATION,
                commercial_use=images_commercial,
                research_only=images_commercial != "granted",
            )
        )
        for g, slot in enumerate(GRADING_SLOTS, start=1):
            exclusion = _exclusion_reason(
                ann_root / "Boundaries/Boundaries_Manual" / f"Grading_{g}" / f"{stem}.csv"
            )
            if exclusion:
                report.excluded_gradings.append(f"{image_id}/{slot}: {exclusion}")
            for kind, sub, ext, fmt, reference, origin in (
                ("boundaries", "Boundaries/Boundaries_Manual", ".csv", "oct5k_boundary_csv", True,
                 "manual_corrected_from_model_presegmentation"),
                ("mask", "Masks/Masks_Manual", ".png", "label_png", False, "derived"),
            ):
                path = ann_root / sub / f"Grading_{g}" / f"{stem}{ext}"
                if not path.is_file():
                    report.missing_annotations.append(f"{slot}:{kind}:{stem}")
                    continue
                annotations.append(
                    AnnotationRecord(
                        annotation_id=f"{image_id}/{slot}/{kind}",
                        image_id=image_id,
                        grading_slot=slot,
                        origin=origin,
                        is_reference_standard=reference,
                        format=fmt,
                        relpath=_rel(data_root, path),
                        sha256=sha256_file(path),
                        space_height=ANNOTATION_SPACE[0],
                        space_width=ANNOTATION_SPACE[1],
                        boundary_names=OCT5K_BOUNDARIES if kind == "boundaries" else (),
                        commercial_use=labels_commercial,
                        exclusion_reason=exclusion,
                    )
                )

    for directory, names in annotated_by_volume.items():
        for path in sorted(Path(directory).iterdir()):
            if path.is_file() and path.suffix.lower() in {".tif", ".tiff"} and path.name not in names:
                report.unannotated_bscans.append(_rel(data_root, path))

    auto = ann_root / "Masks/Masks_Automatic/Grading"
    auto_csv = ann_root / "Boundaries/Boundaries_Automatic/Grading"
    masks = {p.relative_to(auto).with_suffix("").as_posix() for p in auto.rglob("*.png")}
    csvs = {p.relative_to(auto_csv).with_suffix("").as_posix() for p in auto_csv.rglob("*.csv")}
    report.automatic_masks, report.automatic_csvs = len(masks), len(csvs)
    report.automatic_csv_missing_for_mask = len(masks - csvs)

    get_ontology(ONTOLOGY_VERSION)  # fail fast if the ontology version is unknown
    index = DatasetIndex(
        dataset=DATASET,
        ontology_version=ONTOLOGY_VERSION,
        label_mapping=LABEL_MAPPING,
        sources=sources,
        images=tuple(sorted(images, key=lambda r: r.image_id)),
        annotations=tuple(sorted(annotations, key=lambda r: r.annotation_id)),
        notes=(
            "Manual gradings only; automatic labels excluded from the reference standard.",
            "Gradings failing structural validation carry exclusion_reason and are not used.",
            "Boundary CSVs are the reference; grey masks are the provider's 512x512 rendering.",
            "Grading slots are not consistent persons (images shuffled across graders).",
            "subject_id = volume (no patient identifiers in the source).",
            "Images: no licence stated by provider -> research-only.",
        ),
    )
    return index, report
