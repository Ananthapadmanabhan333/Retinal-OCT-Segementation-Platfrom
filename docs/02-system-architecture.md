# System Architecture Document

| Field | Value |
|---|---|
| Document ID | RLS-SAD-001 |
| Version | 0.2 (Draft): §9.3 as built, 2026-11-21 |
| Status | Draft — architecture **proposed**, awaiting approval |
| Date | 2026-11-20 |
| Prepared by | AI-assisted draft (Claude Code) — requires human review |
| Owner | TBD (Technical Lead / Software Architect) |
| Related | PRD RLS-PRD-001, ADRs in [adr/](adr/README.md) |

> Every architectural decision here is recorded as an ADR with status **Proposed**. Nothing is final until approved.

---

## 1. Architectural goals

| Goal | How the architecture addresses it |
|---|---|
| One AI engine, many clients | The engine is a Python library used **only** by server-side services. Web and Slicer are thin clients over one HTTP API (ADR-0003) |
| Safety and traceability | Every result carries model version, engine version, config hash, input hash. Append-only, hash-chained audit log (ADR-0012) |
| Never overwrite data | Content-addressed, immutable object storage. Annotations and datasets are versioned, never updated in place (ADR-0008, ADR-0009) |
| Governed learning | Fine-tuning produces *candidate* models. Release needs evaluation gates plus human approval (ADR-0007, ADR-0010) |
| Regulatory readiness | Clear software-item boundaries for IEC 62304; SOUP isolated behind interfaces; requirements traceable to tests |
| Deployability in Singapore healthcare | Containerised; on-premises first; Singapore-region cloud possible; no dependence on foreign SaaS for PHI (ADR-0014) |

## 2. System context (C4 level 1)

```mermaid
flowchart LR
    reader([Clinical reader])
    grader([Expert annotator / reviewer])
    mle([ML engineer])
    gov([Governance approver])
    admin([Site admin / auditor])

    subgraph RLS["RLS Platform"]
        web["Web application"]
        slicer["3D Slicer extension"]
        core["Central platform<br/>(API + AI engine + data)"]
    end

    idp[["Identity provider<br/>(hospital IdP / Keycloak)"]]
    src[["OCT sources<br/>(DICOM files / PACS export / research datasets)"]]

    reader --> web
    grader --> web
    grader --> slicer
    mle --> web
    gov --> web
    admin --> web
    web --> core
    slicer --> core
    core --> idp
    src --> core
```

## 3. Containers (C4 level 2)

```mermaid
flowchart TB
    subgraph Clients
        WEB["Web App<br/>React + TS + Tailwind<br/>(static SPA)"]
        SLC["3D Slicer Extension<br/>(scripted Python module,<br/>HTTP client only)"]
    end

    RP["Reverse proxy / TLS termination<br/>(e.g. Nginx or Traefik)"]

    subgraph Platform["Server side (containerised)"]
        API["API Service<br/>FastAPI<br/>auth · studies · images · jobs ·<br/>annotations · models · audit"]
        WINF["Inference Worker(s)<br/>GPU · model kept in memory"]
        WTRN["Training Worker<br/>GPU · fine-tuning / evaluation"]
        ENG[["retinaseg engine library<br/>(imported by API + workers)"]]
        MLF["MLflow Tracking Server<br/>(internal network only)"]
    end

    subgraph Data
        PG[("PostgreSQL<br/>app DB: metadata, annotations index,<br/>jobs, model registry, audit")]
        PGM[("PostgreSQL<br/>MLflow backend DB")]
        OBJ[("Object storage<br/>content-addressed, immutable<br/>images · masks · model artefacts")]
    end

    IDP[["OIDC Identity Provider"]]

    WEB --> RP
    SLC --> RP
    RP --> API
    API --> PG
    API --> OBJ
    API -. enqueue job via DB queue .-> PG
    WINF -. claim job .-> PG
    WTRN -. claim job .-> PG
    WINF --> OBJ
    WTRN --> OBJ
    WTRN --> MLF
    MLF --> PGM
    MLF --> OBJ
    API --> IDP
    API --- ENG
    WINF --- ENG
    WTRN --- ENG
```

### 3.1 Container responsibilities

| Container | Responsibility | Must NOT |
|---|---|---|
| **Web App** | UI: worklists, viewer, correction tools, governance, admin, audit views | Run models; hold PHI beyond the session; talk to DB/storage directly |
| **3D Slicer Extension** | Slicer-native workflow: load volume, request segmentation, show results, edit, submit corrections | Embed PyTorch/model weights; bypass API auth |
| **API Service** | AuthN/AuthZ, request validation, orchestration, data access, audit logging, model-governance state machine | Run heavy GPU work in-request (except the interactive path, see §6.3) |
| **Inference Worker** | Load **approved** model versions (hash-verified), run inference + uncertainty + post-processing, write results | Load unapproved models in clinical deployment mode |
| **Training Worker** | Fine-tune / train / evaluate; log to MLflow; register *candidate* model versions | Promote models to Approved |
| **Engine library** | Pure ML/domain logic: I/O, transforms, models, training, inference, uncertainty, evaluation, post-processing, provenance | Depend on FastAPI, DB, or UI code |
| **MLflow** | Experiment tracking, run artefacts, metric history | Act as the governance source of truth (that role belongs to the app DB) |
| **PostgreSQL (app)** | System of record for metadata, annotation versions, dataset versions, model registry/governance, jobs, audit | Store image pixel data |
| **Object storage** | Immutable blobs keyed by SHA-256 | Allow overwrite or delete outside retention procedures |

## 4. AI engine (component view)

The engine is the core software item. It is a Python package (`retinaseg`) with strict internal layering. Lower layers never import from higher ones.

```mermaid
flowchart TB
    cli["cli (Typer) — Phase 1 entry point"]
    subgraph Pipelines
        train["training"]
        infer["inference"]
        evalm["evaluation"]
        cont["continual (Phase 6)"]
        inter["interactive (Phase 5)"]
    end
    subgraph Core
        models["models<br/>(Attention U-Net factory, registry)"]
        unc["uncertainty<br/>(MC dropout, TTA, metrics)"]
        post["postprocessing<br/>(topology, boundaries, thickness)"]
        data["data<br/>(readers, canonical volume, transforms,<br/>datasets, manifests, splits)"]
        onto["ontology<br/>(canonical layers + dataset mappings)"]
        prov["provenance<br/>(hashing, lineage records, env capture)"]
        cfg["config<br/>(pydantic schemas, YAML loading, config hash)"]
    end
    cli --> Pipelines
    Pipelines --> Core
    models --> cfg
    data --> onto
    data --> prov
    post --> onto
```

### 4.1 Segmentation model

- **Architecture:** 2D Attention U-Net (Oktay et al., 2018) via MONAI `AttentionUnet` (ADR-0004).
- **Input:** single-channel B-scan, intensity-normalised, resized/padded to a configured size while keeping the axial-to-lateral aspect ratio recorded. **Interactive variant (Phase 5):** extra guidance channels (positive/negative click heatmaps per layer) concatenated to the image (ADR-0006).
- **Output:** per-pixel class probabilities over the canonical layer set + background classes (vitreous above the ILM, sub-retinal tissue below the deepest segmented boundary).
- **Dropout:** active in decoder blocks so MC-dropout sampling is possible at inference (ADR-0005).
- **Loss (initial):** Dice + cross-entropy. Topology-aware or boundary losses are later experiments, tracked in MLflow.

### 4.2 Canonical layer ontology

Public datasets label different layer sets (e.g. some merge GCL and IPL; some include choroid). The engine defines a **canonical, versioned, hierarchical ontology**. Each dataset declares a mapping to it, so models trained on different label granularities can be compared and combined without re-labelling.

Example (to be confirmed by the Clinical Lead — PRD Q-3):

| Canonical ID | Layer | Parent (for merged labels) |
|---|---|---|
| `vitreous` | Above ILM (background) | — |
| `rnfl` | Retinal nerve fibre layer | — |
| `gcl` | Ganglion cell layer | `gcipl` |
| `ipl` | Inner plexiform layer | `gcipl` |
| `inl` | Inner nuclear layer | — |
| `opl` | Outer plexiform layer | — |
| `onl` | Outer nuclear layer (incl. Henle fibre layer) | — |
| `is` | Photoreceptor inner segments | `isos` |
| `os` | Photoreceptor outer segments | `isos` |
| `rpe` | Retinal pigment epithelium (to Bruch's membrane) | — |
| `choroid` | Choroid (optional) | — |
| `below` | Below deepest boundary (background) | — |

### 4.3 Post-processing

1. **Topology enforcement:** layers must appear in anatomical order along each A-scan (column). Probability maps are converted to monotonically ordered boundaries per column. Columns that needed correction are flagged (FR-SEG-003).
2. **Boundary extraction:** surfaces as per-column depth positions (sub-pixel where possible).
3. **Thickness:** per-A-scan thickness in µm using recorded axial spacing. Disabled if spacing is missing (FR-SEG-005).

### 4.4 Uncertainty

- **Method (initial):** Monte-Carlo dropout with *N* stochastic forward passes (N configurable, e.g. 10–20), optionally combined with test-time augmentation (lateral flip only, since vertical flip would break layer order).
- **Outputs:** mean probabilities → final segmentation; predictive entropy and mutual information maps; per-layer and per-B-scan aggregates; review flag above threshold.
- **Validation:** calibration (ECE, reliability diagrams) and uncertainty–error discrimination (AUROC of uncertainty for detecting erroneous pixels), reported per model version.

## 5. Data architecture

### 5.1 Storage principles (ADR-0008)

- **Pixel data** goes in object storage, keyed by `sha256` of content. Writes are create-only. A write with an existing key is a no-op after hash verification. This makes "never silently overwrite" structural.
- **Metadata, relationships, workflow state** go in PostgreSQL.
- **Canonical internal image format:** de-identified source file kept as received (immutable). Derived canonical volume `(n_bscans, H, W)` stored as compressed NIfTI with spacing metadata (readable by MONAI and 3D Slicer). Masks are stored as aligned NIfTI label volumes (`uint8`).
- **Axis convention** (documented once, enforced in readers): axis 0 = B-scan index (slow scan), axis 1 = axial depth (A-scan direction, top = vitreous), axis 2 = lateral (fast scan). Laterality and scan orientation are stored as metadata and never inferred from pixels.

### 5.2 Core entities (logical model, Phase 2 implementation)

```mermaid
erDiagram
    SUBJECT ||--o{ STUDY : has
    STUDY ||--o{ IMAGE_SERIES : contains
    IMAGE_SERIES ||--o{ BSCAN : contains
    IMAGE_SERIES }o--|| BLOB : "source file"
    BSCAN ||--o{ ANNOTATION_VERSION : "annotated by"
    ANNOTATION_VERSION }o--o| ANNOTATION_VERSION : "parent"
    ANNOTATION_VERSION }o--|| BLOB : "mask"
    ANNOTATION_VERSION }o--o| MODEL_VERSION : "AI-generated/assisted by"
    DATASET_VERSION }o--o{ ANNOTATION_VERSION : includes
    DATASET_VERSION ||--o{ SPLIT_ASSIGNMENT : defines
    MODEL_VERSION }o--|| DATASET_VERSION : "trained on"
    MODEL_VERSION }o--o| MODEL_VERSION : "parent (fine-tuned from)"
    MODEL_VERSION ||--o{ APPROVAL : "approved via"
    MODEL_VERSION ||--o{ EVALUATION_REPORT : "evaluated by"
    INFERENCE_RESULT }o--|| MODEL_VERSION : "produced by"
    INFERENCE_RESULT }o--|| IMAGE_SERIES : "for"
    JOB ||--o| INFERENCE_RESULT : produces
    AUDIT_EVENT }o--o| USER : "actor"
```

- `SUBJECT` holds only a **pseudonymous ID**. Any re-identification key, if held at all, stays at the data-source site, outside this platform.
- `SPLIT_ASSIGNMENT` is at **subject level**, so B-scans from the same patient/eye never cross train/val/test (ADR-0009).

### 5.3 Data flows

#### Ingestion

```mermaid
sequenceDiagram
    participant U as User / Import job
    participant API
    participant DEID as De-identification (engine)
    participant OBJ as Object storage
    participant DB as PostgreSQL
    U->>API: Upload file(s) + source/licence declaration
    API->>DEID: Validate format, de-identify (profile vN)
    DEID-->>API: De-identified file + report (or reject)
    alt verification failed
        API->>DB: Quarantine record + audit event
        API-->>U: Rejected (reason)
    else ok
        API->>OBJ: Put blob (sha256 key, create-only)
        API->>DB: Image/provenance records + audit event
        API-->>U: Accepted (IDs)
    end
```

#### Inference

```mermaid
sequenceDiagram
    participant C as Client (Web / Slicer)
    participant API
    participant DB as PostgreSQL (jobs)
    participant W as Inference worker
    participant OBJ as Object storage
    C->>API: POST /segmentations {series_id}
    API->>DB: Insert job (model version pinned for site) + audit
    API-->>C: 202 Accepted {job_id}
    W->>DB: Claim job (FOR UPDATE SKIP LOCKED)
    W->>OBJ: Read canonical volume
    W->>W: Verify model hash, MC-dropout inference, topology post-process
    W->>OBJ: Write mask + uncertainty maps (create-only)
    W->>DB: Inference result + lineage, job done
    C->>API: GET /jobs/{job_id} (poll or SSE)
    API-->>C: Result links + summaries + review flags
```

#### Correction → training → release (human-in-the-loop)

```mermaid
flowchart LR
    A["AI result"] --> B["Expert edits<br/>(new annotation version)"]
    B --> C["Review / adjudication"]
    C -->|Approved-for-training| D["Dataset version N+1<br/>(immutable manifest)"]
    D --> E["Fine-tune from released model<br/>+ replay buffer"]
    E --> F["Candidate model"]
    F --> G{"Gates:<br/>locked test set ≥ champion?<br/>forgetting within limit?<br/>calibration OK?"}
    G -->|fail| H["Rejected (kept for record)"]
    G -->|pass| I["Validated"]
    I --> J{"Human approval<br/>(clinical + QA/RA)"}
    J -->|approve| K["Released → sites pin version"]
    J -->|reject| H
```

## 6. Interfaces

### 6.1 Public API (Phase 2+)

- REST over HTTPS, JSON. **OpenAPI 3** schema generated by FastAPI is the contract. A TypeScript client is generated from it for the web app. A small hand-written Python client is used in Slicer.
- Versioned path prefix `/api/v1`.
- Long-running operations (volume inference, training) follow the async job pattern: `202 Accepted` + job resource. Progress via polling first, Server-Sent Events later.
- Binary data (images, masks) is transferred through dedicated endpoints with content hashes in headers.

Indicative resources: `/auth`, `/subjects`, `/studies`, `/series`, `/bscans`, `/segmentations`, `/jobs`, `/annotations`, `/datasets`, `/models`, `/models/{id}/approvals`, `/evaluations`, `/audit-events`, `/admin`.

### 6.2 3D Slicer integration (Phase 4)

- **Scripted loadable module** (Python) inside Slicer. It uses only an HTTP client and Slicer APIs. **No PyTorch inside Slicer**, which avoids conflicts with Slicer's bundled Python and keeps one governed engine (ADR-0003).
- OCT volume → `vtkMRMLScalarVolumeNode` with correct spacing/orientation. Results → `vtkMRMLSegmentationNode` (one segment per layer). Uncertainty → scalar volume overlay.
- Edits in Segment Editor are exported as a labelmap and submitted as a new annotation version with `tool=slicer-manual` and the parent version ID.
- Auth: OIDC Authorization Code + PKCE via system browser (loopback redirect), or device authorisation flow. To be decided in the Phase 4 spike.
- Optional "local engine" mode for offline research is **not** planned. It would need its own ADR and governance review.

### 6.3 Interactive refinement path (Phase 5)

Click-guided refinement needs sub-second latency, which the DB-polled job queue cannot deliver. Planned design:

- The inference worker exposes an **internal** low-latency endpoint (or a persistent connection from API to worker) with the interactive model kept hot in GPU memory.
- The API forwards authenticated interactive requests, writes the audit event, and returns the refined mask.
- If measured latency or scaling needs it, introduce Redis (request/response channel, pub/sub) — the trigger condition in ADR-0011.

## 7. Model governance and versioning

| Concern | Mechanism |
|---|---|
| Identity | `model_version_id` (UUID) + semantic label (e.g. `rls-attunet-1.3.0`) |
| Lineage | parent model, dataset version hash, git commit, config hash, lockfile hash, MLflow run ID |
| Artefact integrity | SHA-256 of weights + manifest. Signature (Phase 7). Verified at load |
| Lifecycle | Draft → Candidate → Validated → Approved/Released → Deprecated → Retired. Transitions enforced by API state machine and audited |
| Approval | Named approvers (role-checked), rationale, linked evaluation report. Two-person rule for release *(proposed)* |
| Deployment | Per-site pinned released version. Rollback = re-pin previous released version (audited) |
| Source of truth | App DB `model_versions` table. MLflow holds experiment detail and is referenced by run ID (ADR-0010) |

## 8. Security architecture (summary)

| Area | Control |
|---|---|
| Identity | OIDC (Keycloak in dev / hospital IdP in prod). MFA at IdP. Short-lived access tokens |
| Authorisation | RBAC with roles from PRD §4. Endpoint-level permission checks. Deny by default |
| Transport | TLS everywhere, including internal service traffic in production |
| At rest | Encrypted volumes/DB. Object store server-side encryption |
| Secrets | Environment variables / secret manager. `.env` files git-ignored. `.env.example` committed with dummy values. Secret scanning in CI and pre-commit |
| Supply chain | Locked dependencies, SBOM (CycloneDX), vulnerability scanning, container image scanning, licence policy check, model artefact hashing/signing |
| Network | MLflow, DB, object store, and workers on an internal network only. Only the reverse proxy is exposed |
| Audit | Append-only audit table with hash chaining (each row stores hash of previous). Periodic chain verification. Export for SIEM |
| Privacy | De-identification at ingest. Pseudonymous IDs. No PHI in logs/MLflow. Data minimisation |
| Threat modelling | STRIDE per container, updated each phase (IEC 81001-5-1 activity) |

## 9. Deployment views

### 9.1 Development (single workstation)

- Python engine and API run natively from the uv environment (Windows), with GPU via the CUDA PyTorch build.
- PostgreSQL, MLflow, Keycloak via Docker Compose.
- Object storage = local filesystem backend under `data/` (git-ignored).

### 9.2 Production (reference, ADR-0014)

- Linux GPU server(s) on hospital premises or in a Singapore-region cloud.
- Containers orchestrated by Docker Compose (single site, early) → Kubernetes (multi-site, later).
- Managed PostgreSQL or on-prem HA PostgreSQL. S3-compatible object storage.
- Web SPA served as static assets behind the reverse proxy. Slicer extension distributed as a signed package to workstations.

### 9.3 As built (2026-11-21, ADR-0021; verification in `deploy/README.md` §10)

This section records what was actually built, and where it differs from the proposal above.
The audit's architecture view is [audit/01-system-architecture.md](audit/01-system-architecture.md).

| Part | As built | Difference from §9.1/§9.2 |
|---|---|---|
| Web proxy | nginx in the `rls-web` image: TLS 1.2/1.3, security headers, CSP with `'wasm-unsafe-eval'` only, rate limits (429), `/metrics` not exposed | As proposed |
| API | `rls-runtime` image, `python -m rls_api serve`, behind the proxy; CPU inference in process unless `RLS_INFERENCE_URL` is set | No separate public API gateway |
| GPU inference | Separate internal service (`rls_api inference`, profile `gpu`). Token-protected; serves only the approved champion (`check_deployable`) | New in ADR-0021 |
| Workers | Job worker inside the same image (`rls_api worker`, profile `gpu`); PostgreSQL job queue; orphan reaper | No separate `services/worker` package (SI-3 lives in `services/api`) |
| Database | PostgreSQL 17 container. **TLS required for network clients** (`hostssl`, deployment CA, `verify-full`). Owner role for migrations, app role with least privilege | Not managed or HA yet |
| Record locking | Append-only tables are locked with transaction-scoped advisory locks (`rls_api.db.locks`). Row locks would need an UPDATE privilege the app role must not have | Found in container testing |
| File storage | Content-addressed blob store on a volume, AES-256-GCM at rest | No S3-compatible store yet |
| Experiment tracking | MLflow with a local SQLite file (`mlruns/mlflow.db`) | No MLflow server |
| Identity | Local accounts, TOTP MFA, API tokens | **No Keycloak or OIDC yet** (open) |
| Queue and cache | PostgreSQL only | Redis deferred (ADR-0011) |
| Monitoring | Prometheus (bearer-token scrape), alert rules, Grafana dashboard; DCGM exporter optional | No Alertmanager receiver yet |
| Backup | Encrypted, HMAC-signed backup job (profile `ops`) with verification | Off-host copies not set up |
| Cloud | Not deployed. ADR-0021 describes a Singapore-region option for later | — |

## 10. Cross-cutting concerns

- **Configuration:** Pydantic-validated YAML configs. Every run records the resolved config and its hash.
- **Logging:** structured JSON logs with correlation IDs. PHI-free by policy and by automated tests on log output.
- **Reproducibility:** seeded RNGs, deterministic cuDNN flags in evaluation/inference, environment capture (package versions, CUDA, GPU model, driver).
- **Error handling:** explicit failure states. No silent fallbacks to a different model version.
- **Internationalisation:** English UI first. Text externalised for later localisation.

## 11. IEC 62304 software items (provisional decomposition)

| Software item | Container/package | Notes |
|---|---|---|
| SI-1 AI Engine | `src/retinaseg` | Highest safety relevance. Detailed design and unit verification |
| SI-2 API Service | `services/api` | Governance state machine and audit are safety/security relevant |
| SI-3 Workers | `services/worker` | Model loading/verification |
| SI-4 Web App | `interfaces/web_app` | Displays results; use-error risks (IEC 62366) |
| SI-5 Slicer Extension | `interfaces/slicer_extension` | Same as SI-4 |
| SOUP | PyTorch, MONAI, FastAPI, PostgreSQL, MLflow, React, 3D Slicer, … | Listed in SOUP register with versions and known-anomaly review |

## 12. Open architecture questions

| # | Question | Target phase |
|---|---|---|
| AQ-1 | Interactive refinement transport: direct worker endpoint vs Redis-backed channel? Decide after latency measurement | 5 |
| AQ-2 | Slicer authentication flow: PKCE loopback vs device flow | 4 |
| AQ-3 | Kubernetes adoption timing and GPU scheduling | 7 |
| AQ-4 | Volume-level 3D consistency post-processing (smoothing boundaries across adjacent B-scans) | 5–6 |
| AQ-5 | Which vendor formats to support beyond DICOM, given legal constraints on reverse-engineered readers | 2 |
