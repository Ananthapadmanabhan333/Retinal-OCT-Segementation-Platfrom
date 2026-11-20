# ADR-0011: PostgreSQL-backed job queue; Redis deferred until justified

- **Status:** Accepted
- **Approved:** 2026-11-20 — approved by the project owner (recorded from chat approval; formal sign-off by named approvers still required under document control)
- **Date:** 2026-11-20
- **Deciders:** TBD (Technical Lead)
- **Related:** NFR-PERF-001…003; AQ-1; ADR-0006

## Context

Volume inference and training are long-running and must run asynchronously on GPU workers. The stack lists "Redis where justified". Every extra component adds operational load and attack surface, and needs securing, monitoring, and backups. Job volumes for single-site deployments are expected to be modest.

## Decision

1. Phases 1–4: async jobs use a **PostgreSQL job table** with workers claiming jobs via `SELECT … FOR UPDATE SKIP LOCKED`. Jobs, results, and audit stay transactionally consistent in one database.
2. **Redis is introduced only when at least one trigger is met**, by a superseding ADR:
   - interactive refinement (Phase 5) cannot meet NFR-PERF-002 with direct API→worker communication;
   - measured job throughput or polling load is too high for PostgreSQL;
   - multi-replica API needs shared rate limiting / pub-sub that PostgreSQL `LISTEN/NOTIFY` cannot handle.
3. If introduced, Redis runs internal-only, with authentication and TLS, and no PHI stored in it.

## Alternatives considered

| Option | Pros | Cons | Why not chosen now |
|---|---|---|---|
| Celery + Redis | Popular, feature-rich | Extra infra; Celery complexity; another SOUP | No current need |
| RQ / Dramatiq + Redis | Simpler than Celery | Still needs Redis | Same |
| Kafka / RabbitMQ | Robust messaging | Heavy | Overkill |

## Consequences

- Positive: fewer components; transactional consistency; simpler security story.
- Negative: polling-based progress until SSE/`LISTEN/NOTIFY` is added; may need migration later.
- Follow-up: keep a `JobQueue` interface so the backend can be swapped.

## Regulatory / safety impact

Fewer SOUP items and a smaller attack surface. Job state is auditable in the same DB.
