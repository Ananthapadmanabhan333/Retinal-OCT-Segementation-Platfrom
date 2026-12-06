"""Authentication: sign-in (password -> MFA -> password change), sessions, MFA, API tokens."""

from __future__ import annotations

import secrets
from datetime import timedelta
from typing import Any, TypeVar

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, update

from rls_api.db import audit
from rls_api.db.models import ApiToken, Session, User, UserPreference, utcnow
from rls_api.observability import AUTH_EVENTS
from rls_api.security.crypto import (
    PasswordPolicyError,
    check_password_policy,
    hash_password,
    needs_rehash,
    new_token,
    new_totp_secret,
    token_hash,
    totp_uri,
    verify_password,
    verify_totp,
)
from rls_api.security.deps import COOKIE, AnyStage, Auth, client_ip, ctx
from rls_api.security.rbac import ROLES, permissions_for

T = TypeVar("T")
router = APIRouter(tags=["auth"])
GENERIC_FAILURE = "Invalid user name or password."
STEP_MINUTES = 10  # lifetime of a not-yet-complete sign-in


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class LoginBody(Strict):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class CodeBody(Strict):
    code: str = Field(min_length=6, max_length=8)


class PasswordBody(Strict):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


class TokenBody(Strict):
    name: str = Field(min_length=1, max_length=80)
    days: int = Field(default=90, ge=1, le=365)


class PrefsBody(Strict):
    prefs: dict[str, Any]


def _next_stage(request: Request, user: User, after: str | None = None) -> str:
    """Order: MFA verification -> forced password change -> mandatory MFA enrolment -> full."""
    if after is None and user.mfa_enabled:
        return "mfa_pending"
    if after in (None, "mfa_pending") and user.must_change_password:
        return "password_change"
    if (
        "admin" in user.roles
        and not user.mfa_enabled
        and ctx(request).system_setting("security.require_mfa_for_admins")
    ):
        return "mfa_enroll"
    return "full"


def _set_cookie(request: Request, response: Response, token: str, max_age: int) -> None:
    response.set_cookie(
        COOKIE,
        token,
        max_age=max_age,
        httponly=True,
        samesite="strict",
        path="/api",
        secure=ctx(request).settings.cookie_secure,
    )


def _session_lifetime(request: Request, stage: str) -> timedelta:
    if stage == "full":
        return timedelta(hours=ctx(request).settings.session_absolute_hours)
    return timedelta(minutes=STEP_MINUTES)


def _must(obj: T | None) -> T:
    """Rows of an authenticated principal must exist; fail closed (401) if one vanished."""
    if obj is None:
        raise HTTPException(401, "session no longer valid")
    return obj


def _user_out(user: User) -> dict[str, Any]:
    return {
        "id": user.id,
        "username": user.username,
        "display_name": user.display_name,
        "email": user.email,
        "roles": list(user.roles),
        "mfa_enabled": user.mfa_enabled,
        "must_change_password": user.must_change_password,
        "last_login_at": user.last_login_at,
    }


def _throttle(request: Request, ip: str | None, username: str) -> None:
    c = ctx(request)
    waits = [c.ip_limiter.hit(ip or "unknown"), c.user_limiter.hit(username.lower())]
    wait = max((w for w in waits if w is not None), default=None)
    if wait is not None:
        AUTH_EVENTS.inc(event="rate_limited")
        audit.record_now(
            ctx(request).db,
            (None, "anonymous"),
            "auth.rate_limited",
            "system",
            request.url.path,
            {},
            client_ip(request),
        )
        raise HTTPException(
            429,
            "Too many sign-in attempts. Wait a few minutes and try again.",
            headers={"Retry-After": str(int(wait) + 1)},
        )


@router.post("/auth/login")
def login(body: LoginBody, request: Request, response: Response) -> dict[str, Any]:
    c = ctx(request)
    now = utcnow()
    ip = client_ip(request)
    _throttle(request, ip, body.username)
    locked: tuple[str, str] | None = None
    with c.db.session() as s:
        user = s.execute(
            select(User).where(func.lower(User.username) == body.username.lower())
        ).scalar_one_or_none()
        if user is not None and user.locked_until and user.locked_until > now:
            locked = (user.id, user.username)
    if locked is not None:
        audit.record_now(c.db, locked, "auth.login_locked", "user", locked[0], {}, ip)
        # Same response as a wrong password: does not reveal that the account exists (L2).
        raise HTTPException(401, GENERIC_FAILURE)
    with c.db.session() as s:
        user = s.execute(
            select(User).where(func.lower(User.username) == body.username.lower())
        ).scalar_one_or_none()
        ok = verify_password(user.password_hash if user else None, body.password)
        if user is None or not ok or not user.is_active:
            if user is not None:
                user.failed_logins += 1
                details: dict[str, Any] = {"failed_logins": user.failed_logins}
                if user.failed_logins >= c.settings.max_failed_logins:
                    user.locked_until = now + timedelta(minutes=c.settings.lockout_minutes)
                    user.failed_logins = 0
                    details["locked_until"] = user.locked_until
                audit.record(
                    s, (user.id, user.username), "auth.login_failed", "user", user.id, details, ip
                )
                AUTH_EVENTS.inc(event="login_failed")
            else:
                audit.record(s, (None, "anonymous"), "auth.login_failed", "user", "unknown", {}, ip)
                AUTH_EVENTS.inc(event="login_failed")
        else:
            # The failure counter is reset only once sign-in is COMPLETE: a correct password
            # must not reset the MFA attempt budget (otherwise TOTP could be brute-forced).
            if needs_rehash(user.password_hash):
                user.password_hash = hash_password(body.password)
            stage = _next_stage(request, user)
            token = new_token("rlss")
            csrf = secrets.token_urlsafe(32)
            sess = Session(
                user_id=user.id,
                token_hash=token_hash(token),
                csrf_token=csrf,
                stage=stage,
                expires_at=now + _session_lifetime(request, stage),
                ip=ip,
                user_agent=(request.headers.get("user-agent") or "")[:200],
            )
            s.add(sess)
            s.flush()
            if stage == "full":
                user.last_login_at = now
                user.failed_logins, user.locked_until = 0, None
            audit.record(
                s, (user.id, user.username), "auth.login", "session", sess.id, {"stage": stage}, ip
            )
            AUTH_EVENTS.inc(event="login_password_ok")
            s.flush()
            _set_cookie(
                request, response, token, int(_session_lifetime(request, stage).total_seconds())
            )
            return {"stage": stage, "csrf_token": csrf, "user": _user_out(user)}
    raise HTTPException(401, GENERIC_FAILURE)


def _advance(request: Request, response: Response, sess: Session, user: User, after: str) -> str:
    """Move the session to its next stage with a NEW token (no session fixation) and a
    cookie lifetime matching that stage."""
    stage = _next_stage(request, user, after)
    sess.stage = stage
    lifetime = _session_lifetime(request, stage)
    sess.expires_at = utcnow() + lifetime
    token = new_token("rlss")
    sess.token_hash = token_hash(token)
    _set_cookie(request, response, token, int(lifetime.total_seconds()))
    if stage == "full":
        user.last_login_at = utcnow()
        user.failed_logins, user.locked_until = 0, None
    return stage


@router.get("/auth/me")
def me(p: AnyStage, request: Request) -> dict[str, Any]:
    c = ctx(request)
    with c.db.session() as s:
        user = s.get(User, p.user_id)
        user = _must(user)
        sess = s.get(Session, p.session_id) if p.session_id else None
        prefs = s.get(UserPreference, p.user_id)
        return {
            "user": _user_out(user),
            "permissions": sorted(permissions_for(list(user.roles))),
            "stage": p.stage,
            "csrf_token": p.csrf_token,
            "via": p.via,
            "session_expires_at": sess.expires_at if sess else None,
            "idle_timeout_minutes": c.settings.session_idle_minutes,
            "preferences": prefs.prefs if prefs else {},
            "roles_catalog": {
                k: {"label": v["label"], "description": v["description"]} for k, v in ROLES.items()
            },
        }


@router.post("/auth/logout")
def logout(p: AnyStage, request: Request, response: Response) -> dict[str, str]:
    with ctx(request).db.session() as s:
        if p.session_id:
            sess = s.get(Session, p.session_id)
            if sess is not None:
                sess.revoked_at = utcnow()
        audit.record(
            s, p.actor, "auth.logout", "session", p.session_id or "-", {}, client_ip(request)
        )
    response.delete_cookie(COOKIE, path="/api")
    return {"status": "signed_out"}


@router.post("/auth/mfa/verify")
def mfa_verify(body: CodeBody, p: AnyStage, request: Request, response: Response) -> dict[str, Any]:
    if p.stage != "mfa_pending":
        raise HTTPException(409, "no MFA verification pending")
    _throttle(request, client_ip(request), p.username)
    c = ctx(request)
    with c.db.session() as s:
        user = s.get(User, p.user_id)
        sess = s.get(Session, p.session_id)
        user, sess = _must(user), _must(sess)
        if not user.mfa_secret_enc:
            raise HTTPException(409, "MFA is not enabled")
        if user.locked_until and user.locked_until > utcnow():
            sess.revoked_at = utcnow()
            locked = True
        else:
            locked = False
        counter = (
            None
            if locked
            else verify_totp(c.box.open(user.mfa_secret_enc), body.code, user.mfa_last_counter)
        )
        if counter is None:
            failures = s.execute(  # atomic: parallel wrong codes are all counted
                update(User)
                .where(User.id == user.id)
                .values(failed_logins=User.failed_logins + 1)
                .returning(User.failed_logins)
            ).scalar_one()
            if failures >= c.settings.max_failed_logins:
                s.execute(
                    update(User)
                    .where(User.id == user.id)
                    .values(
                        locked_until=utcnow() + timedelta(minutes=c.settings.lockout_minutes),
                        failed_logins=0,
                    )
                )
                # every unfinished sign-in of this user ends, not only this one
                s.execute(
                    update(Session)
                    .where(
                        Session.user_id == user.id,
                        Session.stage != "full",
                        Session.revoked_at.is_(None),
                    )
                    .values(revoked_at=utcnow())
                )
            audit.record(s, p.actor, "auth.mfa_failed", "user", user.id, {}, client_ip(request))
            AUTH_EVENTS.inc(event="mfa_failed")
            # Commit the failure count before reporting the error.
        else:
            user.mfa_last_counter = counter
            stage = _advance(request, response, sess, user, "mfa_pending")
            audit.record(
                s,
                p.actor,
                "auth.mfa_verified",
                "session",
                sess.id,
                {"stage": stage},
                client_ip(request),
            )
            return {"stage": stage, "csrf_token": sess.csrf_token}
    raise HTTPException(401, "Invalid or already used code.")


@router.post("/auth/password")
def change_password(
    body: PasswordBody, p: AnyStage, request: Request, response: Response
) -> dict[str, Any]:
    if p.stage not in ("password_change", "full") or p.via != "session":
        raise HTTPException(409, "password change not allowed in this state")
    _throttle(request, client_ip(request), p.username)
    c = ctx(request)
    with c.db.session() as s:
        current_ok = verify_password(
            _must(s.get(User, p.user_id)).password_hash, body.current_password
        )
    if not current_ok:
        audit.record_now(
            c.db, p.actor, "auth.password_change_failed", "user", p.user_id, {}, client_ip(request)
        )
        raise HTTPException(422, "Current password is incorrect.")
    with c.db.session() as s:
        user = s.get(User, p.user_id)
        user = _must(user)
        if verify_password(user.password_hash, body.new_password):
            raise HTTPException(422, "The new password must differ from the current one.")
        try:
            check_password_policy(body.new_password, user.username)
        except PasswordPolicyError as exc:
            raise HTTPException(422, str(exc)) from exc
        user.password_hash = hash_password(body.new_password)
        user.must_change_password = False
        user.password_changed_at = utcnow()
        # Sign out every other session of this user.
        s.execute(
            update(Session)
            .where(
                Session.user_id == user.id, Session.id != p.session_id, Session.revoked_at.is_(None)
            )
            .values(revoked_at=utcnow())
        )
        # ...and revoke the user's API tokens: a password change is a credential reset (M1).
        s.execute(
            update(ApiToken)
            .where(ApiToken.user_id == user.id, ApiToken.revoked_at.is_(None))
            .values(revoked_at=utcnow())
        )
        sess = s.get(Session, p.session_id)
        sess = _must(sess)
        stage = _advance(request, response, sess, user, "password_change")
        audit.record(s, p.actor, "auth.password_changed", "user", user.id, {}, client_ip(request))
        return {"stage": stage, "csrf_token": sess.csrf_token}


@router.post("/auth/mfa/setup")
def mfa_setup(p: AnyStage, request: Request) -> dict[str, str]:
    if p.stage not in ("mfa_enroll", "full") or p.via != "session":
        raise HTTPException(409, "MFA setup not allowed in this state")
    c = ctx(request)
    with c.db.session() as s:
        user = s.get(User, p.user_id)
        user = _must(user)
        if user.mfa_enabled:
            raise HTTPException(409, "MFA is already enabled")
        # Idempotent: a repeated setup call (double render, retry) returns the same pending secret,
        # so the key the user scans is always the one that will be verified.
        if user.mfa_pending_secret_enc:
            secret = c.box.open(user.mfa_pending_secret_enc)
        else:
            secret = new_totp_secret()
            user.mfa_pending_secret_enc = c.box.seal(secret)
        return {"secret": secret, "otpauth_uri": totp_uri(secret, user.username)}


@router.post("/auth/mfa/enable")
def mfa_enable(body: CodeBody, p: AnyStage, request: Request, response: Response) -> dict[str, Any]:
    if p.stage not in ("mfa_enroll", "full") or p.via != "session":
        raise HTTPException(409, "MFA enrolment not allowed in this state")
    c = ctx(request)
    with c.db.session() as s:
        user = s.get(User, p.user_id)
        sess = s.get(Session, p.session_id)
        user, sess = _must(user), _must(sess)
        if not user.mfa_pending_secret_enc:
            raise HTTPException(409, "start MFA setup first")
        secret = c.box.open(user.mfa_pending_secret_enc)
        counter = verify_totp(secret, body.code)
        if counter is None:
            raise HTTPException(
                422, "The code does not match. Check the device clock and try again."
            )
        user.mfa_secret_enc, user.mfa_pending_secret_enc = user.mfa_pending_secret_enc, None
        user.mfa_enabled, user.mfa_last_counter = True, counter
        stage = (
            _advance(request, response, sess, user, "mfa_enroll") if p.stage != "full" else "full"
        )
        audit.record(s, p.actor, "auth.mfa_enabled", "user", user.id, {}, client_ip(request))
        return {"stage": stage, "csrf_token": sess.csrf_token}


# --- API tokens (3D Slicer and other clients) ---------------------------------------------
def _token_out(t: ApiToken) -> dict[str, Any]:
    return {
        "id": t.id,
        "name": t.name,
        "prefix": t.prefix,
        "created_at": t.created_at,
        "expires_at": t.expires_at,
        "last_used_at": t.last_used_at,
        "revoked_at": t.revoked_at,
    }


@router.get("/auth/tokens")
def list_tokens(p: Auth, request: Request) -> list[dict[str, Any]]:
    with ctx(request).db.session() as s:
        rows = s.execute(
            select(ApiToken)
            .where(ApiToken.user_id == p.user_id)
            .order_by(ApiToken.created_at.desc())
        ).scalars()
        return [_token_out(t) for t in rows]


@router.post("/auth/tokens", status_code=201)
def create_token(body: TokenBody, p: Auth, request: Request) -> dict[str, Any]:
    if p.via != "session":
        raise HTTPException(403, "API tokens can only be created from a signed-in web session")
    token = new_token("rls")
    with ctx(request).db.session() as s:
        t = ApiToken(
            user_id=p.user_id,
            name=body.name,
            prefix=token[:10],
            token_hash=token_hash(token),
            expires_at=utcnow() + timedelta(days=body.days),
        )
        s.add(t)
        s.flush()
        audit.record(
            s,
            p.actor,
            "auth.token_created",
            "api_token",
            t.id,
            {"name": body.name, "days": body.days},
            client_ip(request),
        )
        return _token_out(t) | {
            "token": token,
            "notice": "Copy this token now; it is not shown again.",
        }


@router.delete("/auth/tokens/{token_id}")
def revoke_token(token_id: str, p: Auth, request: Request) -> dict[str, Any]:
    with ctx(request).db.session() as s:
        t = s.get(ApiToken, token_id)
        if t is None or t.user_id != p.user_id:
            raise HTTPException(404, "token not found")
        if t.revoked_at is None:
            t.revoked_at = utcnow()
            audit.record(
                s, p.actor, "auth.token_revoked", "api_token", t.id, {}, client_ip(request)
            )
        return _token_out(t)


@router.get("/me/preferences")
def get_prefs(p: Auth, request: Request) -> dict[str, Any]:
    with ctx(request).db.session() as s:
        row = s.get(UserPreference, p.user_id)
        return row.prefs if row else {}


@router.put("/me/preferences")
def put_prefs(body: PrefsBody, p: Auth, request: Request) -> dict[str, Any]:
    allowed = {
        "overlay_opacity",
        "uncertainty_opacity",
        "colormap",
        "show_outline",
        "default_mc_samples",
        "density",
    }
    unknown = set(body.prefs) - allowed
    if unknown:
        raise HTTPException(422, f"unknown preference(s): {', '.join(sorted(unknown))}")
    with ctx(request).db.session() as s:
        row = s.get(UserPreference, p.user_id)
        if row is None:
            row = UserPreference(user_id=p.user_id, prefs={})
            s.add(row)
        row.prefs = {**row.prefs, **body.prefs}
        row.updated_at = utcnow()
        return row.prefs
