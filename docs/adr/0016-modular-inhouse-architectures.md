# ADR-0016: Modular in-house U-Net / Attention U-Net built from shared blocks

- **Status:** Accepted
- **Approved:** 2026-11-21 — requested by the project owner ("implement encoder blocks, decoder blocks, attention gates… modular architecture definitions so other models can be added later")
- **Date:** 2026-11-21
- **Deciders:** Project owner
- **Refines:** ADR-0004 (which named MONAI `AttentionUnet` as the baseline implementation)
- **Related:** FR-SEG-001, NFR-MNT-001; configs `configs/compare/*.yaml`

## Context

The research question is whether **attention gates** improve retinal layer segmentation. MONAI's `UNet` and `AttentionUnet` differ in more than attention: residual units, activation, normalisation placement and upsampling all differ. A comparison between them would confound the attention effect with those differences. The owner also asked for explicit, reusable building blocks and an extensible architecture definition.

## Decision

1. Implement in-house, framework-standard PyTorch blocks in `retinaseg.models.blocks`: `ConvBlock` (2×[conv3×3 → norm → ReLU] + dropout), `EncoderStage`, `Bottleneck`, `AttentionGate` (additive attention, Oktay et al. 2018), `DecoderStage`.
2. One network class `UNet2D` assembles them. **`rls_unet` and `rls_attention_unet` differ only in whether attention gates are applied to the skip connections.** Every other layer is identical, so the comparison isolates the attention effect.
3. A **registry** (`retinaseg.models.registry`) maps `ModelConfig.architecture` names to builders. New architectures register a builder without changing the training pipeline.
4. MONAI implementations stay available as `unet` / `attention_unet` (backward compatible with existing checkpoints) and serve as an external reference.
5. Networks output **logits**. Softmax is applied by the loss (numerically stable cross-entropy) and by `predict_proba` at inference.

## Alternatives considered

| Option | Why not chosen |
|---|---|
| Compare MONAI `UNet` vs MONAI `AttentionUnet` | Confounds attention with other architectural differences |
| Monkey-patch MONAI classes | Fragile across MONAI versions; harder to test |

## Consequences

- Positive: a controlled comparison; explicit blocks that are unit-tested; attention maps can be inspected.
- Negative: in-house code replaces SOUP for these networks, so it needs our own verification (unit tests for shapes, gate behaviour, ablation equivalence).

## Regulatory / safety impact

In-house network code becomes part of software item SI-1 and needs unit verification (IEC 62304 §5.5). It is covered by `tests/unit/test_architectures.py`.
