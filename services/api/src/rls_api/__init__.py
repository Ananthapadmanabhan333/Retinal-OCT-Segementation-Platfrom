"""RLS backend API - development slice (ADR-0017). RESEARCH USE ONLY.

Development substitutions (SQLite, local blobs, static API key, self-declared user,
synchronous inference, localhost binding) are documented in ADR-0017 and must be
replaced by the Phase 2 stack before any non-local use.
"""

from __future__ import annotations

API_PREFIX = "/api/v1"
API_VERSION = "0.1.0-dev"
