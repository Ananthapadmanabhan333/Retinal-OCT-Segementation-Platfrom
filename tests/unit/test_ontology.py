"""Tests for retinaseg.ontology (WP1.4, FR-SEG-002, Risk H-09).

The dataset mappings here are illustrative label schemes written for the tests. They
do not describe any real dataset's actual labels.
"""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from retinaseg.ontology import (
    CANONICAL_ONTOLOGY_VERSION,
    DatasetLabelMapping,
    Ontology,
    OntologyError,
    canonical_ontology,
)


def _ontology(classes: list[str], groups: dict[str, list[str]] | None = None) -> Ontology:
    data: dict[str, Any] = {
        "version": "t1",
        "classes": [{"id": c, "name": c, "kind": "retinal_layer"} for c in classes],
        "groups": [{"id": g, "name": g, "members": m} for g, m in (groups or {}).items()],
    }
    return Ontology.model_validate(data)


# --- canonical ontology -------------------------------------------------------------


def test_canonical_ontology_order_and_size() -> None:
    onto = canonical_ontology()
    assert onto.version == CANONICAL_ONTOLOGY_VERSION
    assert onto.class_ids == (
        "vitreous", "rnfl", "gcl", "ipl", "inl", "opl",
        "onl", "is", "os", "rpe", "choroid", "below",
    )  # fmt: skip
    assert onto.num_classes == 12
    assert onto.classes[0].kind == "background"
    assert onto.classes[-1].kind == "background"


def test_canonical_ontology_matches_example_config_out_channels(
    example_config_dict: dict[str, Any],
) -> None:
    assert example_config_dict["model"]["out_channels"] == canonical_ontology().num_classes
    assert example_config_dict["data"]["ontology_version"] == CANONICAL_ONTOLOGY_VERSION


def test_spans() -> None:
    onto = canonical_ontology()
    assert onto.span("rnfl") == (1, 1)
    assert onto.span("gcipl") == (2, 3)
    assert onto.span("isos") == (7, 8)
    assert onto.span("sub_rpe") == (10, 11)
    with pytest.raises(OntologyError):
        onto.span("nonexistent")
    with pytest.raises(OntologyError):
        onto.index_of("gcipl")  # groups have no single output channel


# --- ontology structural validation --------------------------------------------------


def test_duplicate_class_ids_rejected() -> None:
    with pytest.raises(ValidationError, match="unique"):
        _ontology(["a", "b", "a"])


def test_group_must_be_contiguous() -> None:
    with pytest.raises(ValidationError, match="contiguous"):
        _ontology(["a", "b", "c"], {"ac": ["a", "c"]})


def test_group_members_must_be_in_order() -> None:
    with pytest.raises(ValidationError, match="contiguous"):
        _ontology(["a", "b", "c"], {"ba": ["b", "a"]})


def test_group_unknown_member_rejected() -> None:
    with pytest.raises(ValidationError, match="unknown members"):
        _ontology(["a", "b"], {"ax": ["a", "x"]})


def test_group_id_clash_rejected() -> None:
    with pytest.raises(ValidationError, match="clash"):
        _ontology(["a", "b"], {"a": ["a", "b"]})


def test_ontology_is_immutable() -> None:
    with pytest.raises(ValidationError):
        canonical_ontology().version = "changed"  # type: ignore[misc]


# --- dataset mappings ------------------------------------------------------------------

COARSE_LABELS = {
    0: "vitreous",
    1: "rnfl",
    2: "gcipl",
    3: "inl",
    4: "opl",
    5: "onl",
    6: "isos",
    7: "rpe",
    8: "sub_rpe",
}


def _mapping(labels: dict[int, str], version: str = CANONICAL_ONTOLOGY_VERSION) -> Any:
    return DatasetLabelMapping(dataset="example-coarse", ontology_version=version, labels=labels)


def test_valid_coarse_mapping_resolves() -> None:
    resolved = _mapping(COARSE_LABELS).resolve(canonical_ontology())
    assert resolved.targets == tuple(COARSE_LABELS[i] for i in range(9))
    assert resolved.coarsen("gcl") == "gcipl"
    assert resolved.coarsen("ipl") == "gcipl"
    assert resolved.coarsen("rnfl") == "rnfl"
    assert resolved.coarsen("os") == "isos"
    assert resolved.coarsen("below") == "sub_rpe"
    assert set(resolved.class_to_target) == set(canonical_ontology().class_ids)


def test_identity_mapping_resolves() -> None:
    onto = canonical_ontology()
    labels = dict(enumerate(onto.class_ids))
    resolved = _mapping(labels).resolve(onto)
    assert resolved.targets == onto.class_ids
    assert all(resolved.coarsen(c) == c for c in onto.class_ids)


def test_label_values_need_not_follow_anatomical_order() -> None:
    shuffled = {10 + i: target for i, target in enumerate(reversed(COARSE_LABELS.values()))}
    resolved = _mapping(shuffled).resolve(canonical_ontology())
    assert resolved.targets == tuple(COARSE_LABELS[i] for i in range(9))


def test_overlapping_targets_rejected() -> None:
    labels = {**COARSE_LABELS, 9: "gcl"}  # gcl is already covered by gcipl
    with pytest.raises(OntologyError, match="overlapping"):
        _mapping(labels).resolve(canonical_ontology())


def test_incomplete_mapping_rejected() -> None:
    labels = {k: v for k, v in COARSE_LABELS.items() if v != "sub_rpe"}
    with pytest.raises(OntologyError, match="not total"):
        _mapping(labels).resolve(canonical_ontology())


def test_unknown_target_rejected() -> None:
    with pytest.raises(OntologyError, match="unknown"):
        _mapping({**COARSE_LABELS, 9: "fluid"}).resolve(canonical_ontology())


def test_version_mismatch_rejected() -> None:
    with pytest.raises(OntologyError, match="targets ontology"):
        _mapping(COARSE_LABELS, version="9.9.9").resolve(canonical_ontology())


def test_negative_label_rejected() -> None:
    labels = {(-1 if k == 0 else k): v for k, v in COARSE_LABELS.items()}
    with pytest.raises(OntologyError, match="non-negative"):
        _mapping(labels).resolve(canonical_ontology())


def test_two_labels_may_share_a_target() -> None:
    labels = {**COARSE_LABELS, 20: "rnfl"}
    resolved = _mapping(labels).resolve(canonical_ontology())
    assert resolved.label_to_target[20] == "rnfl"
    assert resolved.targets.count("rnfl") == 1
