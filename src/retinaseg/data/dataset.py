"""Dataset loader: lazily yields preprocessed samples from a :class:`DatasetIndex`.

Framework-independent (implements ``__len__``/``__getitem__``, so it can be wrapped by a
PyTorch DataLoader later). Files are hash-verified on load by default, so a modified
image or annotation can never be silently used.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from retinaseg.data.loaders import BoundaryAnnotation, load_annotation, load_bscan
from retinaseg.data.preprocessing import PreprocessedSample, PreprocessingConfig, preprocess
from retinaseg.data.schema import AnnotationRecord, DatasetIndex, ImageRecord
from retinaseg.provenance.hashing import IntegrityError, sha256_file


@dataclass(frozen=True)
class Sample:
    record: ImageRecord
    data: PreprocessedSample


class BoundaryDataset:
    """B-scans with their reference-standard boundary gradings."""

    def __init__(
        self,
        index: DatasetIndex,
        data_root: Path,
        image_ids: Sequence[str] | None = None,
        gradings: Sequence[str] | None = None,
        preprocessing: PreprocessingConfig | None = None,
        verify_hashes: bool = True,
    ) -> None:
        self.index = index
        self.data_root = data_root
        self.preprocessing = preprocessing or PreprocessingConfig()
        self.verify_hashes = verify_hashes
        records = {r.image_id: r for r in index.images}
        wanted = list(image_ids) if image_ids is not None else sorted(records)
        unknown = [i for i in wanted if i not in records]
        if unknown:
            raise KeyError(f"unknown image ids: {unknown[:3]}")
        self.records = [records[i] for i in wanted]
        self._annotations: dict[str, list[AnnotationRecord]] = defaultdict(list)
        for ann in index.annotations:
            if ann.usable_reference and ann.boundary_names and (
                gradings is None or ann.grading_slot in gradings
            ):
                self._annotations[ann.image_id].append(ann)

    def __len__(self) -> int:
        return len(self.records)

    def _path(self, relpath: str, expected_sha256: str) -> Path:
        path = self.data_root / relpath
        if self.verify_hashes:
            actual = sha256_file(path)
            if actual != expected_sha256:
                raise IntegrityError(f"{relpath}: hash {actual} != indexed {expected_sha256}")
        return path

    def gradings(self, image_id: str) -> dict[str, BoundaryAnnotation]:
        out: dict[str, BoundaryAnnotation] = {}
        for ann in self._annotations.get(image_id, []):
            loaded = load_annotation(
                ann.format, self._path(ann.relpath, ann.sha256), space_height=ann.space_height
            )
            if not isinstance(loaded, BoundaryAnnotation):
                raise TypeError(f"{ann.annotation_id}: expected boundary annotation")
            out[ann.grading_slot] = loaded
        return out

    def __getitem__(self, i: int) -> Sample:
        record = self.records[i]
        image = load_bscan(self._path(record.relpath, record.sha256))
        if image.shape != (record.height, record.width):
            raise IntegrityError(f"{record.image_id}: shape {image.shape} != indexed")
        data = preprocess(image, self.gradings(record.image_id), record.calibration, self.preprocessing)
        return Sample(record=record, data=data)
