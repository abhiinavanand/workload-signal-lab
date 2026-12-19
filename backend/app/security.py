"""Local sessions and backend authorization."""
import hashlib
import hmac
import secrets
import time
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select

from .db import Session, settings
from .security_models import AuditLog, AuthState, LoginLimit, User, UserSession

router = APIRouter(prefix="/auth")
SESSION = "tm_session"
CSRF = "tm_csrf"
Role = Literal["administrator", "viewer"]


def secret():
    value = settings.session_secret.get_secret_value()
    if len(value) < 32:
        raise HTTPException(503, {"code": "invalid_configuration", "message": "Authentication is not configured."})
    return value.encode()


def digest(value):
    return hmac.new(secret(), value.encode(), hashlib.sha256).hexdigest()


def password_hash(password):
    salt = secrets.token_bytes(16)
    raw = hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=128*1024*1024)
    return "scrypt$" + salt.hex() + "$" + raw.hex()


def verify_password(password, encoded):
    try:
        algorithm, salt, expected = encoded.split("$")
        if algorithm != "scrypt":
            return False
        raw = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**15, r=8, p=1,
                             maxmem=128*1024*1024)
        return hmac.compare_digest(raw.hex(), expected)
    except (ValueError, TypeError):
        return False


def audit(s, request, actor, action, outcome):
    s.add(AuditLog(actor=actor[:64], action=action[:100], outcome=outcome,
                   timestamp=time.time(), request_id=getattr(request.state, "request_id", "internal")[:64]))


def public_user(user):
    return {"id": user.id, "username": user.username, "role": user.role}


def principal(request, s):
    token = request.cookies.get(SESSION)
    if not token or len(token) > 128:
        return None
    row = s.get(UserSession, digest(token))
    if not row or row.expires_at <= time.time():
        return None
    return s.get(User, row.user_id), row


def session_active(request):
    try:
        with Session() as s:
            pair = principal(request, s)
            return bool(pair and pair[0])
    except Exception:
        return False


def security_gate(request: Request):
    path = request.url.path
    if path in ("/health", "/ready", "/auth/setup-status", "/auth/setup", "/auth/login"):
        return
    with Session() as s:
        pair = principal(request, s)
        if not pair or not pair[0]:
            raise HTTPException(401, "Sign in required")
        user, session = pair
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            csrf = request.headers.get("x-csrf-token", "")
            if not csrf or not hmac.compare_digest(digest(csrf), session.csrf_hash):
                raise HTTPException(403, "CSRF validation failed")
            if user.role != "administrator" and path not in ("/auth/logout", "/rca/investigations"):
                raise HTTPException(403, "Administrator permission required")
        if path.startswith(("/auth/users", "/security/", "/notifications", "/retention")) and user.role != "administrator":
            raise HTTPException(403, "Administrator permission required")
        request.state.user = public_user(user)


def issue(s, response, user):
    token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    s.add(UserSession(token_hash=digest(token), user_id=user.id, csrf_hash=digest(csrf),
                      expires_at=time.time() + settings.session_seconds))
    options = dict(secure=settings.cookie_secure, samesite="strict", max_age=settings.session_seconds, path="/")
    response.set_cookie(SESSION, token, httponly=True, **options)
    response.set_cookie(CSRF, csrf, httponly=False, **options)


class Credentials(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[a-zA-Z0-9_.-]+$")
    password: str = Field(min_length=12, max_length=128)


class Setup(Credentials):
    token: str = Field(min_length=1, max_length=256)


class NewUser(Credentials):
    role: Role


class ChangeRole(BaseModel):
    role: Role


class PasswordReset(BaseModel):
    password: str = Field(min_length=12, max_length=128)


def limit_key(request):
    # Trust forwarded addresses only at the explicitly configured reverse proxy.
    return digest("login:" + (request.client.host if request.client else "unknown"))


def check_limit(s, request):
    from sqlalchemy.dialects.postgresql import insert
    key, now = limit_key(request), time.time()
    if s.bind.dialect.name == "postgresql":
        s.execute(insert(LoginLimit).values(key=key, failures=0, window_start=now)
                  .on_conflict_do_nothing(index_elements=["key"]))
    row = s.get(LoginLimit, key, with_for_update=True)
    if not row:
        row = LoginLimit(key=key, failures=0, window_start=now)
        s.add(row)
        s.flush()
    if now - row.window_start >= settings.login_window_seconds:
        row.failures, row.window_start = 0, now
    return row


@router.get("/setup-status")
def setup_status():
    secret()
    with Session() as s:
        return {"setup_required": not bool(s.scalar(select(func.count()).select_from(User))),
                "setup_enabled": len(settings.bootstrap_token.get_secret_value()) >= 32}


@router.post("/setup")
def setup(body: Setup, request: Request, response: Response):
    secret()
    with Session.begin() as s:
        limit = check_limit(s, request)
        if limit.failures >= settings.login_attempts:
            raise HTTPException(429, "Too many attempts")
        s.execute(select(AuthState).where(AuthState.id == 1).with_for_update()).scalar_one()
        configured = settings.bootstrap_token.get_secret_value()
        if (len(configured) < 32 or not hmac.compare_digest(body.token, configured)
                or s.scalar(select(func.count()).select_from(User))):
            limit.failures += 1
            audit(s, request, "anonymous", "administrator_setup", "failed")
            failed = True
        else:
            user = User(id=str(uuid4()), username=body.username.lower(), password_hash=password_hash(body.password),
                        role="administrator", created_at=time.time())
            s.add(user)
            s.flush()
            issue(s, response, user)
            limit.failures = 0
            audit(s, request, user.id, "administrator_setup", "success")
            result = public_user(user)
            failed = False
    if failed:
        raise HTTPException(403, "Administrator setup unavailable")
    return result


_DUMMY = password_hash(secrets.token_urlsafe(32))


@router.post("/login")
def login(body: Credentials, request: Request, response: Response):
    secret()
    with Session.begin() as s:
        limit = check_limit(s, request)
        if limit.failures >= settings.login_attempts:
            raise HTTPException(429, "Too many attempts")
        user = s.scalar(select(User).where(User.username == body.username.lower()))
        valid = verify_password(body.password, user.password_hash if user else _DUMMY)
        if not user or not valid:
            limit.failures += 1
            audit(s, request, "anonymous", "login", "failed")
            failed = True
        else:
            limit.failures = 0
            issue(s, response, user)
            audit(s, request, user.id, "login", "success")
            result = public_user(user)
            failed = False
    if failed:
        raise HTTPException(401, "Invalid credentials")
    return result


@router.get("/me")
def me(request: Request):
    return request.state.user


@router.post("/logout")
def logout(request: Request, response: Response):
    with Session.begin() as s:
        s.execute(delete(UserSession).where(UserSession.token_hash == digest(request.cookies[SESSION])))
        audit(s, request, request.state.user["id"], "logout", "success")
    response.delete_cookie(SESSION, path="/")
    response.delete_cookie(CSRF, path="/")
    return {"ok": True}


@router.get("/users")
def users():
    with Session() as s:
        return {"users": [public_user(u) for u in s.scalars(select(User).order_by(User.username))]}


@router.post("/users", status_code=201)
def create_user(body: NewUser, request: Request):
    with Session.begin() as s:
        s.execute(select(AuthState).where(AuthState.id == 1).with_for_update()).scalar_one()
        if s.scalar(select(User).where(User.username == body.username.lower())):
            raise HTTPException(409, "Username already exists")
        user = User(id=str(uuid4()), username=body.username.lower(), password_hash=password_hash(body.password),
                    role=body.role, created_at=time.time())
        s.add(user)
        audit(s, request, request.state.user["id"], "user_created", "success")
        return public_user(user)


@router.put("/users/{user_id}")
def change_role(user_id: str, body: ChangeRole, request: Request):
    with Session.begin() as s:
        s.execute(select(AuthState).where(AuthState.id == 1).with_for_update()).scalar_one()
        user = s.get(User, user_id)
        if not user:
            raise HTTPException(404, "User not found")
        if user.role == "administrator" and body.role != user.role and s.scalar(
                select(func.count()).select_from(User).where(User.role == "administrator")) <= 1:
            raise HTTPException(409, "At least one administrator is required")
        user.role = body.role
        s.execute(delete(UserSession).where(UserSession.user_id == user.id))
        audit(s, request, request.state.user["id"], "user_role_changed", "success")
        return public_user(user)


@router.post("/users/{user_id}/password")
def reset_password(user_id: str, body: PasswordReset, request: Request):
    with Session.begin() as s:
        user = s.get(User, user_id, with_for_update=True)
        if not user:
            raise HTTPException(404, "User not found")
        user.password_hash = password_hash(body.password)
        s.execute(delete(UserSession).where(UserSession.user_id == user.id))
        audit(s, request, request.state.user["id"], "user_password_reset", "success")
    return {"ok": True}
