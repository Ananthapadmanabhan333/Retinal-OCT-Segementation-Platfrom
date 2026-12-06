# 1. Final system architecture (as built, 2026-11-21)

Part of the audit RLS-AUD-001 ([index](README.md)). Describes the system **as implemented**
in the working tree on 2026-11-21 (branch `feat/unet-baseline`, last commit `aa6fcf7`; most
work since then is uncommitted).

## 1.1 Components

```mermaid
flowchart TB
  subgraph Clients
    WEB[Web application<br/>React 19, TypeScript, Vite, Tailwind]
    SL[3D Slicer extension<br/>RetinaLayerSeg, Slicer 5.12.4]
  end
  subgraph Platform["Platform backend (services/api, FastAPI)"]
    AUTH[Auth: Argon2id, TOTP MFA, sessions, API tokens,<br/>RBAC, CSRF, rate limits]
    IMG[Images, uploads, B-scan rendering]
    PRED[Predictions + uncertainty]
    HITL[Annotations: versions, QC, two-person review,<br/>ground truth, learning queue]
    GOV[Model registry, champion–challenger lifecycle,<br/>gates, approval, rollback]
    OPS[Backup/restore, retention, metrics, errors]
    WK[Job worker: train, compare, uncertainty, learn, gates]
  end
  INF[GPU inference service<br/>approved champion only]
  subgraph Engine["AI engine (src/retinaseg)"]
    DATA[OCT5k pipeline, splits, validation]
    MODELS[U-Net (MONAI), in-house U-Net / Attention U-Net]
    TRAIN[Training loop, comparison runner]
    UNC[MC-dropout uncertainty, calibration]
    CL[Continual learning: ingestion, replay, gates, study]
  end
  DB[(PostgreSQL 17<br/>append-only records, hash-chained audit)]
  BS[(Blob store<br/>AES-256-GCM)]
  MON[Prometheus + Grafana]
  WEB --> AUTH
  SL --> AUTH
  PRED --> INF
  INF --> MODELS
  WK --> TRAIN & UNC & CL
  Platform --> DB & BS
  MON -.-> Platform & INF
```

| Layer | Implemented as | Key decisions |
|---|---|---|
| AI engine | `src/retinaseg` (Python 3.11, PyTorch 2.14 + CUDA 13, MONAI 1.6) | ADR-0004, 0005, 0016, 0020 |
| Platform API | `services/api` (FastAPI, SQLAlchemy 2.1, Alembic, psycopg 3) | ADR-0017, 0018, 0019, 0020, 0021 |
| Database | PostgreSQL 17.11, migrations 0001–0004 | ADR-0008, 0011, 0012 |
| Storage | Content-addressed blob store, AES-256-GCM at rest | RLS-SEC-001 §5 |
| Web | React app, 15+ pages, design system | ADR-0013, 0018 |
| 3D Slicer | Scripted module + stdlib/numpy client library | ADR-0003, 0018 |
| Deployment | Docker images (runtime, web), Compose, Prometheus/Grafana | ADR-0014, 0021 |

## 1.2 Data and model lineage

Every artefact is identified by a content hash:
- dataset version `oct5k@333023d671fd`; split `1452ba0402a2`;
- model weights (`sha256:…`) with a manifest recording config hash, dataset, split, git commit
  and lineage;
- blobs addressed by plaintext SHA-256;
- correction sets, replay buffers and gate policies hashed into lineage records.

## 1.3 Safety-relevant architecture

| Concern | Mechanism | Evidence |
|---|---|---|
| Unvalidated model in use | Champion–challenger: gates + second-person approval + explicit activation; inference refuses anything else; DB allows one active model | ADR-0020/0021; `test_model_governance.py`, `test_deployment.py` |
| Wrong ground truth | Only the latest approved annotation version is ground truth; versions immutable | ADR-0019; `test_hitl_annotation.py` |
| Overwritten records | Append-only triggers on records and audit; hash chain | `test_platform_api.py`, `test_operations_security.py` |
| Model confidence mistaken for clinical certainty | UI, API, reports and Slicer state it explicitly; no validated threshold | Uncertainty report §1; UI text |
| Tampering with lifecycle history by the application | App role without UPDATE/DELETE on append-only tables. State changes are serialised with advisory locks, so no row-lock privilege is needed | `grant_app_role`; `test_no_row_locks_on_append_only_tables`; container smoke test |
| Interception between services | PostgreSQL requires TLS for network clients (`verify-full` against a deployment CA); the proxy terminates TLS for users | `deploy/README.md` §10 (TLS 1.3, plaintext refused) |
| Data leakage between training and evaluation | Group-disjoint splits; duplicate detection; leakage checks on corrections | Dataset audit; `test_continual_learning.py` |
