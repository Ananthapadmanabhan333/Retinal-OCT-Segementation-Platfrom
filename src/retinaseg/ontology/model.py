"""Canonical retinal layer ontology and dataset label mappings (WP1.4, ADR-0004, FR-SEG-002).

Concepts
--------
* **Classes** are the finest-grained canonical labels, listed in anatomical order from
  the vitreous (inner) to below the choroid (outer). The model's output channel ``i``
  corresponds to ``classes[i]``.
* **Groups** merge a *contiguous* run of classes (e.g. ``gcipl`` = ``gcl`` + ``ipl``) so
  datasets that label at coarser granularity can be mapped without re-labelling.
* A **dataset label mapping** assigns each dataset label value to a class or group. It
  must be *total* (every canonical class covered) and *non-overlapping* (no class
  covered twice). Because classes are ordered and groups are contiguous, a valid
  mapping preserves anatomical order by construction.

Dataset conventions that cannot be expressed this way, e.g. a single background label
used both above the ILM and below the RPE, must be converted in the dataset reader
(WP1.5), which can tell the two regions apart by position along each A-scan.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

_ID_PATTERN = r"^[a-z][a-z0-9_]*$"


class OntologyError(ValueError):
    """An ontology or dataset mapping is invalid or incompatible."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class LayerClass(_Strict):
    id: str = Field(pattern=_ID_PATTERN)
    name: str = Field(min_length=1)
    kind: Literal["retinal_layer", "tissue", "background"]


class LayerGroup(_Strict):
    id: str = Field(pattern=_ID_PATTERN)
    name: str = Field(min_length=1)
    members: tuple[str, ...] = Field(min_length=2)


class Ontology(_Strict):
    version: str = Field(min_length=1)
    classes: tuple[LayerClass, ...] = Field(min_length=2)
    groups: tuple[LayerGroup, ...] = ()

    @model_validator(mode="after")
    def _validate_structure(self) -> Ontology:
        class_ids = [c.id for c in self.classes]
        if len(set(class_ids)) != len(class_ids):
            raise ValueError("class ids must be unique")
        group_ids = [g.id for g in self.groups]
        if len(set(group_ids)) != len(group_ids):
            raise ValueError("group ids must be unique")
        clash = set(class_ids) & set(group_ids)
        if clash:
            raise ValueError(f"group ids clash with class ids: {sorted(clash)}")

        position = {cid: i for i, cid in enumerate(class_ids)}
        for group in self.groups:
            unknown = [m for m in group.members if m not in position]
            if unknown:
                raise ValueError(f"group {group.id!r} has unknown members {unknown}")
            indices = [position[m] for m in group.members]
            if indices != list(range(indices[0], indices[0] + len(indices))):
                raise ValueError(
                    f"group {group.id!r} members must be contiguous and in anatomical order"
                )
        return self

    @property
    def class_ids(self) -> tuple[str, ...]:
        return tuple(c.id for c in self.classes)

    @property
    def num_classes(self) -> int:
        return len(self.classes)

    def index_of(self, class_id: str) -> int:
        """Model output channel index of a canonical class."""
        try:
            return self.class_ids.index(class_id)
        except ValueError as exc:
            raise OntologyError(f"unknown class {class_id!r}") from exc

    def span(self, target_id: str) -> tuple[int, int]:
        """Inclusive (first, last) class-index span of a class or group."""
        if target_id in self.class_ids:
            index = self.index_of(target_id)
            return index, index
        for group in self.groups:
            if group.id == target_id:
                return self.index_of(group.members[0]), self.index_of(group.members[-1])
        raise OntologyError(f"unknown class or group {target_id!r}")


class ResolvedMapping(_Strict):
    """A dataset mapping validated against a specific ontology."""

    dataset: str
    ontology_version: str
    label_to_target: dict[int, str]
    targets: tuple[str, ...] = Field(description="Distinct targets in anatomical order.")
    class_to_target: dict[str, str]

    def coarsen(self, class_id: str) -> str:
        """Map a canonical class to this dataset's granularity (for evaluation)."""
        try:
            return self.class_to_target[class_id]
        except KeyError as exc:
            raise OntologyError(f"unknown class {class_id!r}") from exc


class DatasetLabelMapping(_Strict):
    """Declares how a dataset's integer label values map onto the canonical ontology."""

    dataset: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*$")
    ontology_version: str = Field(min_length=1)
    labels: dict[int, str] = Field(min_length=1)

    def resolve(self, ontology: Ontology) -> ResolvedMapping:
        """Validate against ``ontology``; raise :class:`OntologyError` if invalid."""
        if self.ontology_version != ontology.version:
            raise OntologyError(
                f"mapping for {self.dataset!r} targets ontology {self.ontology_version!r}, "
                f"but ontology is {ontology.version!r}"
            )
        if any(value < 0 for value in self.labels):
            raise OntologyError("dataset label values must be non-negative")

        spans: dict[str, tuple[int, int]] = {}
        for target in set(self.labels.values()):
            spans[target] = ontology.span(target)  # raises on unknown target

        ordered = sorted(spans, key=lambda t: spans[t][0])
        covered: list[int] = []
        for target in ordered:
            first, last = spans[target]
            covered.extend(range(first, last + 1))
        if len(covered) != len(set(covered)):
            raise OntologyError(f"mapping for {self.dataset!r} has overlapping targets")
        missing = sorted(set(range(ontology.num_classes)) - set(covered))
        if missing:
            names = [ontology.class_ids[i] for i in missing]
            raise OntologyError(
                f"mapping for {self.dataset!r} is not total; uncovered classes: {names}"
            )

        class_to_target: dict[str, str] = {}
        for target in ordered:
            first, last = spans[target]
            for index in range(first, last + 1):
                class_to_target[ontology.class_ids[index]] = target

        return ResolvedMapping(
            dataset=self.dataset,
            ontology_version=ontology.version,
            label_to_target=dict(self.labels),
            targets=tuple(ordered),
            class_to_target=class_to_target,
        )
