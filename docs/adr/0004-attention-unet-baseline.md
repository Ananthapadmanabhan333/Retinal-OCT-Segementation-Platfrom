# ADR-0004: 2D Attention U-Net (MONAI) baseline with canonical layer ontology

- **Status:** Accepted
- **Approved:** 2026-11-20 — approved by the project owner (recorded from chat approval; formal sign-off by named approvers still required under document control)
- **Date:** 2026-11-20
- **Deciders:** TBD (ML Lead, Clinical Lead)
- **Related:** FR-SEG-001…005; Risks H-02, H-09, P-15

## Context

The product specifies a 2D Attention U-Net for retinal layer segmentation on OCT B-scans. Public datasets use different label sets: some merge GCL+IPL, some include choroid, and boundary definitions differ. Retinal layers have a strict anatomical order along each A-scan, which plain pixel-wise segmentation does not guarantee.

## Decision

1. **Model:** MONAI `monai.networks.nets.AttentionUnet` (2D), wrapped in an engine model factory configured by YAML (channels, strides, dropout, input size). Dropout enabled so MC-dropout inference is possible (ADR-0005). The factory records architecture hyper-parameters into the model version lineage.
2. **Formulation:** multi-class pixel-wise segmentation (layers + background-above + background-below), trained with Dice + cross-entropy as the initial loss.
3. **Canonical layer ontology:** versioned, hierarchical (e.g. `gcipl` ⊃ `gcl`, `ipl`). Each dataset declares a mapping onto it. Evaluation is done at the finest level both prediction and reference support.
4. **Topology post-processing:** enforce layer order per A-scan and flag corrected columns.
5. **Input handling:** single channel; intensity normalisation; resize/pad to a configured size with recorded scale factors so boundary positions map back to native pixels and µm. **No vertical flips** in augmentation (they break anatomical order). Lateral flips allowed.

## Alternatives considered

| Option | Pros | Cons | Why not chosen |
|---|---|---|---|
| Plain U-Net | Simpler | Product specifies attention U-Net | Kept as an ablation baseline in experiments |
| Boundary/surface regression networks (per-column) | Topology by construction | More complex; less standard tooling | Candidate future ADR if topology errors stay high |
| nnU-Net | Strong auto-configured baselines | Separate framework; less control over uncertainty/interactive extensions | May be used as an **internal benchmark**, not the product engine |
| Transformer-based (e.g. Swin-UNETR) | Possibly higher accuracy | More compute; product specifies attention U-Net | Possible later experiment |
| Native 3D networks | Inter-B-scan context | Anisotropic OCT volumes; memory; 2D annotations dominate | Out of scope v1 |

## Consequences

- Positive: aligns with product spec; MONAI is maintained and Apache-2.0; ontology allows multi-dataset training.
- Negative: pixel-wise models can produce topology errors, which post-processing must handle.
- Follow-up: Clinical Lead confirms v1 layer set (PRD Q-3).

## Regulatory / safety impact

Topology enforcement is a risk control for H-09. The ontology mapping must be verified (unit tests) because mapping errors would cause systematic mislabelling. MONAI and PyTorch are SOUP.
