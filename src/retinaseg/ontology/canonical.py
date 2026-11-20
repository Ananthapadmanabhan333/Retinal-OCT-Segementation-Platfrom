"""Canonical layer ontologies (versioned, DRAFT).

DRAFT: the layer set is an engineering proposal (docs/02-system-architecture.md §4.2).
It has **not** been confirmed by the Clinical Lead (PRD open question Q-3) and is not
clinically approved. A change is always a new version; earlier versions stay loadable.

Versions:
* 0.1.0-draft - 12 classes; groups gcipl, isos, sub_rpe.
* 0.2.0-draft - same 12 classes; adds groups ilm_opl and opl_isos needed to map the
  OCT5k band labels (docs/datasets/oct5k.md §5.2). Model output channels unchanged.
"""

from __future__ import annotations

from functools import cache

from retinaseg.ontology.model import LayerClass, LayerGroup, Ontology, OntologyError

CANONICAL_ONTOLOGY_VERSION = "0.2.0-draft"

_CLASSES: tuple[LayerClass, ...] = (
    LayerClass(id="vitreous", name="Vitreous (above ILM)", kind="background"),
    LayerClass(id="rnfl", name="Retinal nerve fibre layer", kind="retinal_layer"),
    LayerClass(id="gcl", name="Ganglion cell layer", kind="retinal_layer"),
    LayerClass(id="ipl", name="Inner plexiform layer", kind="retinal_layer"),
    LayerClass(id="inl", name="Inner nuclear layer", kind="retinal_layer"),
    LayerClass(id="opl", name="Outer plexiform layer", kind="retinal_layer"),
    LayerClass(
        id="onl", name="Outer nuclear layer (incl. Henle fibre layer)", kind="retinal_layer"
    ),
    LayerClass(id="is", name="Photoreceptor inner segments", kind="retinal_layer"),
    LayerClass(id="os", name="Photoreceptor outer segments", kind="retinal_layer"),
    LayerClass(
        id="rpe", name="Retinal pigment epithelium (to Bruch's membrane)", kind="retinal_layer"
    ),
    LayerClass(id="choroid", name="Choroid", kind="tissue"),
    LayerClass(id="below", name="Below choroid", kind="background"),
)

_GROUPS_V01: tuple[LayerGroup, ...] = (
    LayerGroup(id="gcipl", name="Ganglion cell + inner plexiform layer", members=("gcl", "ipl")),
    LayerGroup(id="isos", name="Photoreceptor inner + outer segments", members=("is", "os")),
    LayerGroup(id="sub_rpe", name="Everything below the RPE", members=("choroid", "below")),
)

_GROUPS_V02: tuple[LayerGroup, ...] = (
    *_GROUPS_V01,
    LayerGroup(
        id="ilm_opl",
        name="ILM to top of OPL (RNFL..INL)",
        members=("rnfl", "gcl", "ipl", "inl"),
    ),
    LayerGroup(
        id="opl_isos",
        name="Top of OPL to IS/OS junction (OPL, ONL, IS)",
        members=("opl", "onl", "is"),
    ),
)

_VERSIONS: dict[str, tuple[LayerGroup, ...]] = {
    "0.1.0-draft": _GROUPS_V01,
    "0.2.0-draft": _GROUPS_V02,
}


@cache
def get_ontology(version: str) -> Ontology:
    """Return a specific ontology version (immutable, cached)."""
    if version not in _VERSIONS:
        raise OntologyError(f"unknown ontology version {version!r}; known: {sorted(_VERSIONS)}")
    return Ontology(version=version, classes=_CLASSES, groups=_VERSIONS[version])


def canonical_ontology() -> Ontology:
    """Return the current canonical ontology."""
    return get_ontology(CANONICAL_ONTOLOGY_VERSION)
