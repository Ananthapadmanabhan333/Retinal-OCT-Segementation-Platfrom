"""RLS platform backend (ADR-0018; evolved from the ADR-0017 slice). RESEARCH USE ONLY.

FastAPI + PostgreSQL. Local accounts with RBAC (IdP-ready), append-only hash-chained audit,
content-addressed blob storage, MC-dropout inference with the active registered model, and a
GPU job worker. Localhost deployment only until ADR-0012 controls are in place.
"""

from __future__ import annotations

API_PREFIX = "/api/v1"
API_VERSION = "0.2.0-dev"
__version__ = API_VERSION
