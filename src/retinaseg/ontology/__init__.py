"""Canonical layer ontology (draft) and dataset label mappings."""

from __future__ import annotations

from retinaseg.ontology.canonical import (
    CANONICAL_ONTOLOGY_VERSION,
    canonical_ontology,
    get_ontology,
)
from retinaseg.ontology.model import (
    DatasetLabelMapping,
    LayerClass,
    LayerGroup,
    Ontology,
    OntologyError,
    ResolvedMapping,
)

__all__ = [
    "CANONICAL_ONTOLOGY_VERSION",
    "DatasetLabelMapping",
    "LayerClass",
    "LayerGroup",
    "Ontology",
    "OntologyError",
    "ResolvedMapping",
    "canonical_ontology",
    "get_ontology",
]
