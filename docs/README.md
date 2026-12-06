# Documentation Index

**Product (working title):** Dynamic Interactive CNN for Automated Retinal Layer Segmentation in OCT Images (code name **RLS**)

> **Status (2026-11-21):** Draft documents for a working research prototype (engine, platform, web app, 3D Slicer extension). ADRs 0001–0021 are accepted by the project owner; all other documents are **drafts** awaiting review by accountable specialists. Research Use Only. **No regulatory compliance, certification or approval is claimed.**

| # | Document | ID |
|---|---|---|
| 00 | [Development Environment Assessment](00-environment-assessment.md) | RLS-ENV-001 |
| 01 | [Product Requirements Document](01-product-requirements.md) | RLS-PRD-001 |
| 02 | [System Architecture Document](02-system-architecture.md) | RLS-SAD-001 |
| 03 | [Technical Stack Document](03-technical-stack.md) | RLS-TSD-001 |
| 04 | [Repository Structure](04-repository-structure.md) | RLS-REPO-001 |
| 05 | [Development Roadmap](05-development-roadmap.md) | RLS-RDM-001 |
| 06 | [Risk Register](06-risk-register.md) | RLS-RSK-001 |
| 07 | [Regulatory Considerations](07-regulatory-considerations.md) | RLS-REG-001 |
| 08 | [Phase 1 Implementation Plan](08-phase-1-implementation-plan.md) | RLS-P1-001 |
| 09 | [Security Architecture (incl. data flow diagram)](09-security-architecture.md) | RLS-SEC-001 |
| 10 | [Threat Model (STRIDE)](10-threat-model.md) | RLS-THM-001 |
| 11 | [Data Protection Assessment (draft DPIA, PDPA)](11-data-protection-assessment.md) | RLS-DPA-001 |
| 12 | [Regulatory Classification and Standards Readiness](12-regulatory-classification-assessment.md) | RLS-RCA-001 |
| 13 | [Software Quality Documentation (IEC 62304-oriented, SOUP)](13-software-quality-documentation.md) | RLS-SQD-001 |
| 14 | [Operations Security Procedures (access, keys, backup, retention)](14-operations-security-procedures.md) | RLS-OPS-001 |
| 15 | [Incident Response Procedure](15-incident-response.md) | RLS-IRP-001 |
| 16 | [Security and Regulatory-Readiness Review](16-security-regulatory-readiness-review.md) | RLS-SRR-001 |
| — | [Research and engineering audit, phase gate](audit/README.md) (results, test report, deployment readiness, paper draft, roadmap, reproduction) | RLS-AUD-001 |
| — | [Deployment](../deploy/README.md) | RLS-DEPLOY-001 |
| — | [Deployment guide (containers, monitoring, backup, rollback)](../deploy/README.md) | RLS-DEPLOY-001 |
| — | [Dependency Documentation (SOUP register v0)](dependencies.md) | RLS-DEP-001 |
| — | [Dataset datasheet: OCT5k + Rasti 2018 (research-only)](datasets/oct5k.md) | RLS-DS-OCT5K-001 |
| — | [Architecture Decision Records](adr/README.md) | ADR-0001 … ADR-0021 |

## Document control (interim)

Until a formal QMS document-control procedure exists:

- Each controlled document carries an ID, version, status, date, owner, and approvers in its header.
- Changes are made by version-controlled edits (once git is initialised), with the reason in the commit message.
- Version increments: `0.x` drafts; `1.0` on first approval; minor/major increments for later approved changes.
- These drafts were **AI-assisted** and must be reviewed by accountable humans before approval.
