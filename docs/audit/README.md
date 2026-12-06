# RLS-AUD-001: research and engineering audit and phase gate

**Date:** 2026-11-21.
**Scope:** the working tree after commit `aa6fcf7` (not committed yet).
**Status:** **the phase gate is NOT passed**; see §3.

> RESEARCH USE ONLY. Nothing here claims clinical performance, regulatory compliance or
> approval.

## 1. Documents

| # | Document | File |
|---|---|---|
| 1 | Final system architecture | [01-system-architecture.md](01-system-architecture.md) |
| 2–4 | Research methodology, dataset, experimental setup | [02-methodology-dataset-setup.md](02-methodology-dataset-setup.md) |
| 5–7 | Actual results, comparative analysis, limitations | [03-results-and-analysis.md](03-results-and-analysis.md) |
| 8 | Risk assessment | [04-risk-assessment.md](04-risk-assessment.md) |
| 9 | Software test report | [05-software-test-report.md](05-software-test-report.md) |
| 10 | Deployment readiness | [06-deployment-readiness.md](06-deployment-readiness.md) |
| 11 | Research paper draft | [07-research-paper-draft.md](07-research-paper-draft.md) |
| 12 | Future development roadmap | [08-roadmap.md](08-roadmap.md) |
| — | Exact reproduction commands | [09-reproduction.md](09-reproduction.md) |
| — | Changes | [CHANGELOG.md](../../CHANGELOG.md) |

## 2. Readiness matrix

The status words mean the following, and no stronger word is used than the evidence allows:
- **Implemented**: the code exists.
- **Tested**: automated tests exercise it and pass.
- **Validated**: measured against its research or acceptance criterion with real data.
- **Not implemented.**
- **Clinical validation needed** / **regulatory review needed**: cannot be closed by
  engineering.

### 2.1 Research

| Capability | Status | Evidence | Still needed |
|---|---|---|---|
| U-Net baseline | **Implemented, tested, validated on the validation split** (Dice 0.9313) | `03` §5.1 | Test split (locked), external data **[Clinical]** |
| Attention U-Net | **Implemented, tested (unit)**; **not validated** | `test_architectures` | The comparison rerun (queued after the study) |
| Uncertainty estimation (MC dropout) | **Implemented, tested, validated on the validation split** (method level) | `03` §5.2 | Operating points need clinical governance and independent data **[Clinical]** |
| Active learning | **Not implemented** (only an uncertainty ranking of regions for review) | — | Acquisition loop and a simulation study |
| Human annotation (correction and review) | **Implemented, tested** (API, Slicer, container end to end) | `05` §9.2 | Browser walk-through; usability **[Clinical]** |
| Incremental learning (fine-tuning, replay) | **Implemented, tested**; **not validated** | `test_continual_learning`, smoke run | Study results |
| Continual learning across rounds | **Implemented, tested**; study **running** (resumed 12:20Z after an infrastructure crash, recorded as a deviation) | `study.log`, `study_state.json` | Completion; single test-split evaluation |
| Catastrophic forgetting measurement | **Implemented, tested** (gate and study metrics); **no result** | | Study results |

**Metrics.** Dice, IoU, boundary MAE, HD95, calibration (ECE) and CPU inference time were
measured on validation (`03` §5). The following have **no measurement yet**:
- GPU inference time and memory at deployment;
- annotation time;
- learning improvement and regression performance across rounds.

Peak training GPU memory is recorded in the training reports.

### 2.2 Software

| Area | Status | Evidence |
|---|---|---|
| Backend APIs | **Tested** (integration and container end to end) | `05` §9.1 |
| Frontend workflows | **Components tested; workflows not tested in a browser** | vitest 23; smoke test covers the same workflows through the API |
| 3D Slicer integration | **Tested** (5/5 in Slicer 5.12.4) | `reports/audit/slicer-tests.log` |
| Annotation persistence | **Tested** | HITL and smoke tests |
| Model versioning and governance | **Tested** | governance tests; smoke test |
| Access control | **Tested** | authentication, security and governance tests |
| Error handling | **Tested** | observability and deployment tests |
| Data validation | **Tested** | data, QC and continual-learning tests |
| Security controls | **Tested**; **no penetration test**; **regulatory review needed** | `05`; docs 09–16 |
| Backup and recovery | **Backup tested in containers; restore tested on the host only** | `06` §10.2 |
| Deployment (core profile) | **Tested on Docker Desktop**; GPU profile **not verified** | `deploy/README.md` §10 |

### 2.3 Specialist review required

The following are open and need specialists:
- PDPA, consent and agreements **[Legal]**;
- HSA classification and pathway **[RA]**;
- QMS (ISO 13485), risk file (ISO 14971), IEC 62304 class, IEC 62366-1 **[RA]**;
- per-layer error targets and gate limits **[Clinical]**;
- the OPL boundary definition **[Clinical]**.

See docs 11–13 and 16.

## 3. Phase-gate verdict

| Acceptance criterion | Met? | Evidence |
|---|---|---|
| Every created or modified file reviewed | **Yes** | Three independent reviews (engine, backend, clients and deploy), plus the container run |
| All relevant automated tests pass | **Yes** | 383/383 Python, 23/23 web, 5/5 Slicer, lint, types, secret scan |
| No open High-severity defect | **Yes, with one exception**: DEP-H5 is fixed in code but untestable on this host (Linux file modes) | `05` §9.3 |
| Implemented features verified to work, not only generated | **Partly** | Container end to end 30/30. **Not verified:** browser UI, GPU services, container restore |
| README, CHANGELOG and architecture documents updated | **Yes** | this folder; `README.md`; `CHANGELOG.md`; `docs/02-system-architecture.md` |
| Reproduction commands | **Yes** | [09-reproduction.md](09-reproduction.md) |
| Research results for this phase's experiments | **No** | Continual-learning study running (seed 1 of 3); Attention comparison queued |

**Verdict: the phase does not meet its acceptance criteria.** The engineering half is close.
Remaining:
- a browser pass;
- the GPU profile;
- a container restore.

The research half is not done: the experiments that this phase exists for have not produced
results, and no result is claimed for them. Do not start the next development phase until the
study has run its single test-split evaluation, the comparison has finished, and both reports
have been reviewed.

### Incomplete features (consolidated)

1. **Continual-learning study:** results pending (running).
2. **Attention U-Net comparison:** results pending (queued).
3. **Active learning:** not implemented.
4. **Annotation-time measurement:** not implemented.
5. **Browser end-to-end test of the web app:** not done; needs a trusted certificate or the
   owner's sign-in.
6. **GPU inference service and worker in containers:** not verified.
7. **Container restore:** not verified. Recovery-time and recovery-point objectives are not
   defined.
8. **Alerting:** no Alertmanager receiver; no off-host backups; no image signing, SBOM or
   dependency scanning.
9. **Identity:** OIDC identity provider, MFA for all privileged roles, dual control for role
   grants. None implemented.
10. **Platform selection on new data:** platform learning runs choose checkpoints on the
    original validation split only (ADR-0020, known deviations).
11. **Least-privilege tests on the host:** the integration suite runs as the schema owner.
12. **Interactive click-guided refinement (ADR-0006) and 3D context:** not implemented.
