"""The canonical layer ontology, version 0.1.0-draft.

DRAFT: this layer set is an engineering proposal (docs/02-system-architecture.md §4.2).
It has **not** been confirmed by the Clinical Lead (PRD open question Q-3) and is not
clinically approved. Any change to it is a new ontology version, never an in-place edit.
"""

from __future__ import annotations

from functools import cache

from retinaseg.ontology.model import LayerClass, LayerGroup, Ontology

CANONICAL_ONTOLOGY_VERSION = "0.1.0-draft"


@cache
def canonical_ontology() -> Ontology:
    """Return the current canonical ontology (immutable, cached)."""
    return Ontology(
        version=CANONICAL_ONTOLOGY_VERSION,
        classes=(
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
                id="rpe",
                name="Retinal pigment epithelium (to Bruch's membrane)",
                kind="retinal_layer",
            ),
            LayerClass(id="choroid", name="Choroid", kind="tissue"),
            LayerClass(id="below", name="Below choroid", kind="background"),
        ),
        groups=(
            LayerGroup(
                id="gcipl", name="Ganglion cell + inner plexiform layer", members=("gcl", "ipl")
            ),
            LayerGroup(
                id="isos", name="Photoreceptor inner + outer segments", members=("is", "os")
            ),
            LayerGroup(id="sub_rpe", name="Everything below the RPE", members=("choroid", "below")),
        ),
    )
