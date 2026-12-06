"""User management (administrators). Users are deactivated, never deleted (audit trail)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session as OrmSession

from rls_api.db import audit
from rls_api.db.models import ApiToken, Session, User, utcnow
from rls_api.security.crypto import PasswordPolicyError, check_password_policy, hash_password
from rls_api.security.deps import Principal, client_ip, ctx, require
from rls_api.security.rbac import ROLES, Perm, valid_roles

router = APIRouter(tags=["users"])
Admin = require(Perm.USER_MANAGE)
USERNAME = r"^[a-z0-9][a-z0-9._-]{2,63}$"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class UserCreate(Strict):
    username: str = Field(pattern=USERNAME)
    display_name: str = Field(min_length=1, max_length=128)
    email: str | None = Field(default=None, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    roles: list[str] = Field(min_length=1)
    temporary_password: str = Field(min_length=12, max_length=256)


class UserUpdate(Strict):
    display_name: str | None = Field(default=None, min_length=1, max_length=128)
    email: str | None = Field(default=None, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    roles: list[str] | None = None
    is_active: bool | None = None


class ResetPassword(Strict):
    temporary_password: str = Field(min_length=12, max_length=256)


def user_admin_out(u: User, active_sessions: int = 0) -> dict[str, Any]:
    return {
        "id": u.id,
        "username": u.username,
        "display_name": u.display_name,
        "email": u.email,
        "roles": list(u.roles),
        "is_active": u.is_active,
        "mfa_enabled": u.mfa_enabled,
        "must_change_password": u.must_change_password,
        "locked_until": u.locked_until,
        "created_at": u.created_at,
        "last_login_at": u.last_login_at,
        "password_changed_at": u.password_changed_at,
        "active_sessions": active_sessions,
    }


def _get(s: OrmSession, user_id: str) -> User:
    u = s.get(User, user_id)
    if u is None:
        raise HTTPException(404, "user not found")
    return u


def _revoke_sessions(s: OrmSession, user_id: str) -> None:
    """Revoke every session AND API token of the user (credential reset, role change)."""
    s.execute(
        update(Session)
        .where(Session.user_id == user_id, Session.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )
    s.execute(
        update(ApiToken)
        .where(ApiToken.user_id == user_id, ApiToken.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )


@router.get("/roles")
def roles(_: Principal = Admin) -> dict[str, Any]:
    return {
        k: {
            "label": v["label"],
            "description": v["description"],
            "permissions": sorted(str(p) for p in v["perms"]),
        }
        for k, v in ROLES.items()
    }


@router.get("/users")
def list_users(request: Request, _: Principal = Admin) -> list[dict[str, Any]]:
    now = utcnow()
    with ctx(request).db.session() as s:
        counts = dict(
            s.execute(
                select(Session.user_id, func.count())
                .where(Session.revoked_at.is_(None), Session.expires_at > now)
                .group_by(Session.user_id)
            ).all()
        )
        return [
            user_admin_out(u, counts.get(u.id, 0))
            for u in s.execute(select(User).order_by(User.username)).scalars()
        ]


@router.post("/users", status_code=201)
def create_user(body: UserCreate, request: Request, p: Principal = Admin) -> dict[str, Any]:
    try:
        roles_ = valid_roles(body.roles)
        check_password_policy(body.temporary_password, body.username)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    with ctx(request).db.session() as s:
        if s.execute(select(User).where(func.lower(User.username) == body.username)).first():
            raise HTTPException(409, "user name already exists")
        u = User(
            username=body.username,
            display_name=body.display_name,
            email=body.email,
            roles=roles_,
            password_hash=hash_password(body.temporary_password),
            must_change_password=True,
            created_by=p.user_id,
        )
        s.add(u)
        s.flush()
        audit.record(
            s,
            p.actor,
            "user.created",
            "user",
            u.id,
            {"username": u.username, "roles": roles_},
            client_ip(request),
        )
        return user_admin_out(u)


@router.patch("/users/{user_id}")
def update_user(
    user_id: str, body: UserUpdate, request: Request, p: Principal = Admin
) -> dict[str, Any]:
    with ctx(request).db.session() as s:
        u = _get(s, user_id)
        changes: dict[str, Any] = {}
        if body.roles is not None:
            try:
                new_roles = valid_roles(body.roles)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            if u.id == p.user_id and "admin" not in new_roles:
                raise HTTPException(409, "you cannot remove your own administrator role")
            if not new_roles:
                raise HTTPException(422, "at least one role is required")
            if sorted(new_roles) != sorted(u.roles):  # the web form always sends the roles
                changes["roles"] = {"from": list(u.roles), "to": new_roles}
                u.roles = new_roles
                if u.id != p.user_id:
                    _revoke_sessions(s, u.id)  # new roles take effect at the next sign-in
        if body.is_active is not None and body.is_active != u.is_active:
            if u.id == p.user_id:
                raise HTTPException(409, "you cannot deactivate your own account")
            changes["is_active"] = body.is_active
            u.is_active = body.is_active
            if not body.is_active:
                _revoke_sessions(s, u.id)
        for field in ("display_name", "email"):
            value = getattr(body, field)
            if value is not None and value != getattr(u, field):
                changes[field] = True
                setattr(u, field, value)
        if changes:
            audit.record(s, p.actor, "user.updated", "user", u.id, changes, client_ip(request))
        return user_admin_out(u)


@router.post("/users/{user_id}/reset-password")
def reset_password(
    user_id: str, body: ResetPassword, request: Request, p: Principal = Admin
) -> dict[str, Any]:
    with ctx(request).db.session() as s:
        u = _get(s, user_id)
        try:
            check_password_policy(body.temporary_password, u.username)
        except PasswordPolicyError as exc:
            raise HTTPException(422, str(exc)) from exc
        u.password_hash = hash_password(body.temporary_password)
        u.must_change_password = True
        _revoke_sessions(s, u.id)
        audit.record(s, p.actor, "user.password_reset", "user", u.id, {}, client_ip(request))
        return user_admin_out(u)


@router.post("/users/{user_id}/unlock")
def unlock(user_id: str, request: Request, p: Principal = Admin) -> dict[str, Any]:
    with ctx(request).db.session() as s:
        u = _get(s, user_id)
        u.locked_until, u.failed_logins = None, 0
        audit.record(s, p.actor, "user.unlocked", "user", u.id, {}, client_ip(request))
        return user_admin_out(u)


@router.post("/users/{user_id}/reset-mfa")
def reset_mfa(user_id: str, request: Request, p: Principal = Admin) -> dict[str, Any]:
    with ctx(request).db.session() as s:
        u = _get(s, user_id)
        if u.id == p.user_id:
            raise HTTPException(409, "ask another administrator to reset your own MFA")
        u.mfa_enabled, u.mfa_secret_enc, u.mfa_pending_secret_enc, u.mfa_last_counter = (
            False,
            None,
            None,
            None,
        )
        _revoke_sessions(s, u.id)
        audit.record(s, p.actor, "user.mfa_reset", "user", u.id, {}, client_ip(request))
        return user_admin_out(u)


@router.post("/users/{user_id}/revoke-sessions")
def revoke_sessions(user_id: str, request: Request, p: Principal = Admin) -> dict[str, Any]:
    with ctx(request).db.session() as s:
        u = _get(s, user_id)
        _revoke_sessions(s, u.id)
        audit.record(s, p.actor, "user.sessions_revoked", "user", u.id, {}, client_ip(request))
        return user_admin_out(u)
