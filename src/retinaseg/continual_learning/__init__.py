"""Governed continual learning (ADR-0007, ADR-0020).

Ingests approved corrections into immutable correction sets, validates them, fine-tunes with
or without experience replay (or retrains from scratch), writes hash-verified **candidate**
checkpoints with full lineage, and evaluates candidates against the champion with validation
gates. Nothing here activates or deploys a model: that is a separate, human decision.
"""
