"""Request authentication and authorisation (FastAPI dependencies).

Two credentials are accepted:
* a session cookie (web app) - mutating requests must also send ``X-CSRF-Token``;
* ``Authorization: Bearer rls_...`` per-user API token (3D Slicer extension).

Sessions have stages: only ``full`` sessions may call normal endpoints. ``password_change``,
``mfa_pending`` and ``mfa_enroll`` sessions may only call the endpoints that complete that step.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from typing import TYPE_CHECKING, Annotated, Any

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select

from rls_api.db.models import ApiToken, Session, User, utcnow
from rls_api.security.crypto import constant_eq, token_hash
from rls_api.security.rbac import permissions_for

if TYPE_CHECKING:
    from rls_api.context import AppContext

COOKIE = "rls_session"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


@dataclass
class Principal:
    user_id: str
    username: str
    display_name: str
    roles: list[str]
    perms: set[str]
    via: str  # session | token
    session_id: str | None = None
    stage: str = "full"
    csrf_token: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def actor(self) -> tuple[str, str]:
        return (self.user_id, self.username)

    def can(self, perm: str) -> bool:
        return perm in self.perms


def ctx(request: Request) -> AppContext:
    return request.app.state.ctx  # type: ignore[no-any-return]


def client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _resolve(request: Request) -> Principal | None:
    c = ctx(request)
    now = utcnow()
    auth = request.headers.get("authorization", "")
    with c.db.session() as s:
        if auth.lower().startswith("bearer "):
            token = auth[7:].strip()
            row = s.execute(
                select(ApiToken, User)
                .join(User, User.id == ApiToken.user_id)
                .where(ApiToken.token_hash == token_hash(token))
            ).first()
            if row is None:
                _deny(request, (None, "anonymous"), "auth.token_rejected", {"reason": "unknown"})
                raise HTTPException(401, "invalid API token")
            tok, user = row
            if tok.revoked_at or tok.expires_at <= now or not user.is_active:
                _deny(
                    request,
                    (user.id, user.username),
                    "auth.token_rejected",
                    {"token_id": tok.id, "reason": "expired, revoked or user inactive"},
                )
                raise HTTPException(401, "API token expired, revoked, or user deactivated")
            if user.must_change_password:
                raise HTTPException(
                    403, "password change required: sign in to the web application first"
                )
            if tok.last_used_at is None or now - tok.last_used_at > timedelta(minutes=1):
                tok.last_used_at = now
            return Principal(
                user.id,
                user.username,
                user.display_name,
                list(user.roles),
                permissions_for(list(user.roles)) - TOKEN_EXCLUDED_PERMISSIONS,
                "token",
            )
        cookie = request.cookies.get(COOKIE)
        if not cookie:
            return None
        srow = s.execute(
            select(Session, User)
            .join(User, User.id == Session.user_id)
            .where(Session.token_hash == token_hash(cookie))
        ).first()
        if srow is None:
            return None
        sess, user = srow
        idle = timedelta(minutes=c.settings.session_idle_minutes)
        if (
            sess.revoked_at
            or sess.expires_at <= now
            or now - sess.last_seen_at > idle
            or not user.is_active
        ):
            return None
        if now - sess.last_seen_at > timedelta(seconds=30):
            sess.last_seen_at = now
        return Principal(
            user.id,
            user.username,
            user.display_name,
            list(user.roles),
            permissions_for(list(user.roles)),
            "session",
            sess.id,
            sess.stage,
            sess.csrf_token,
        )


# API tokens are for clients such as 3D Slicer and skip MFA, so they never carry account,
# system-policy or model-approval powers: those need an interactive, MFA-capable session.
TOKEN_EXCLUDED_PERMISSIONS = frozenset({"user:manage", "settings:manage", "model:approve"})


def _deny(
    request: Request, actor: tuple[str | None, str], action: str, details: dict[str, Any]
) -> None:
    """Audit a refused request in its own transaction (it must survive the error)."""
    from rls_api.db import audit

    audit.record_now(
        ctx(request).db,
        actor,
        action,
        "request",
        f"{request.method} {request.url.path}"[:80],
        details,
        client_ip(request),
    )


def _check_csrf(request: Request, p: Principal) -> None:
    if p.via == "session" and request.method not in SAFE_METHODS:
        sent = request.headers.get("x-csrf-token", "")
        if not sent or not p.csrf_token or not constant_eq(sent, p.csrf_token):
            _deny(request, p.actor, "auth.csrf_rejected", {})
            raise HTTPException(403, "missing or invalid CSRF token")


def any_stage(request: Request) -> Principal:
    """Authenticated in any session stage (used by the login-completion endpoints)."""
    p = _resolve(request)
    if p is None:
        raise HTTPException(401, "not signed in or session expired")
    _check_csrf(request, p)
    return p


def principal(request: Request) -> Principal:
    p = any_stage(request)
    if p.stage != "full":
        raise HTTPException(403, f"sign-in not complete: {p.stage.replace('_', ' ')} required")
    return p


Auth = Annotated[Principal, Depends(principal)]
AnyStage = Annotated[Principal, Depends(any_stage)]


def require(*perms: str) -> Any:
    """Dependency factory: the principal must hold every listed permission."""

    def check(p: Auth, request: Request) -> Principal:
        missing = [perm for perm in perms if not p.can(perm)]
        if missing:
            _deny(request, p.actor, "auth.permission_denied", {"missing": missing, "via": p.via})
            raise HTTPException(403, f"permission required: {', '.join(missing)}")
        return p

    return Depends(check)
