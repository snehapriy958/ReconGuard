"""Signed, expiring identities and bounded HTTP requests."""
import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from collections import deque
from dataclasses import dataclass, replace
from threading import Lock

from fastapi import HTTPException, Request, Depends
from sqlalchemy.orm import Session
from backend.app.db import get_db
from starlette.responses import JSONResponse


def production() -> bool:
    return os.getenv("RECONGUARD_ENV", "development").lower() == "production"


def demo_enabled() -> bool:
    return os.getenv("RECONGUARD_DEMO_ENABLED", "0" if production() else "1") == "1"


def validate_staging_configuration() -> None:
    lock = os.getenv("RECONGUARD_STAGING_LOCK", "0")
    secret = os.getenv("RECONGUARD_STAGING_GATE_SECRET", "").encode()
    if lock not in ("0", "1") or (secret and lock != "1"):
        raise RuntimeError("Invalid staging lock configuration")
    if lock == "1":
        if not production() or len(secret) < 32:
            raise RuntimeError("Staging lock requires production mode and a gate secret of at least 32 bytes")
        if demo_enabled():
            raise RuntimeError("Anonymous demo access must be disabled in locked staging")


class StagingAccessMiddleware:
    """Require the server-side proxy's secret for every staging route except liveness."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or os.getenv("RECONGUARD_STAGING_LOCK", "0") != "1":
            return await self.app(scope, receive, send)
        if scope["method"] == "GET" and scope["path"] == "/health":
            return await self.app(scope, receive, send)
        secret = os.getenv("RECONGUARD_STAGING_GATE_SECRET", "").encode()
        if len(secret) < 32:
            return await JSONResponse({"detail": "Staging unavailable"}, status_code=503)(scope, receive, send)
        supplied = dict(scope["headers"]).get(b"x-reconguard-staging-key", b"")
        if not hmac.compare_digest(supplied, secret):
            return await JSONResponse({"detail": "Staging access denied"}, status_code=403)(scope, receive, send)
        return await self.app(scope, receive, send)


_dev_key = secrets.token_bytes(32)


def signing_key() -> bytes:
    key = os.getenv("RECONGUARD_AUTH_SECRET", "").encode()
    if key and len(key) < 32:
        raise RuntimeError("RECONGUARD_AUTH_SECRET must contain at least 32 bytes")
    if not key and production():
        raise RuntimeError("RECONGUARD_AUTH_SECRET is required in production")
    return key or _dev_key


@dataclass(frozen=True)
class Principal:
    workspace_id: str
    subject: str
    role: str
    demo: bool = False


def _encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def issue_token(principal: Principal, ttl: int = 3600) -> str:
    if not all(isinstance(v, str) and 0 < len(v) <= 128 for v in
               (principal.workspace_id, principal.subject)) or principal.role not in ("viewer", "reviewer"):
        raise ValueError("Invalid identity")
    if not 1 <= ttl <= 86400:
        raise ValueError("Token lifetime must be between 1 and 86400 seconds")
    payload = _encode(json.dumps({
        "workspace": principal.workspace_id, "sub": principal.subject,
        "role": principal.role, "exp": int(time.time()) + ttl, "aud": "reconguard",
    }, separators=(",", ":")).encode())
    signature = _encode(hmac.digest(signing_key(), payload.encode(), "sha256"))
    return payload + "." + signature


def verify_token(token: str) -> Principal:
    try:
        if len(token) > 2048:
            raise ValueError()
        payload, signature = token.split(".")
        expected = _encode(hmac.digest(signing_key(), payload.encode("ascii"), "sha256"))
        if not hmac.compare_digest(signature, expected):
            raise ValueError()
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        if (data["aud"] != "reconguard" or type(data["exp"]) is not int
                or data["exp"] <= time.time() or data["role"] not in ("viewer", "reviewer")
                or not all(isinstance(data[k], str) and 0 < len(data[k]) <= 128
                           for k in ("workspace", "sub"))):
            raise ValueError()
        return Principal(data["workspace"], data["sub"], data["role"])
    except (ValueError, KeyError, TypeError, UnicodeError):
        raise HTTPException(401, "Invalid or expired credentials", headers={"WWW-Authenticate": "Bearer"})


def check_origin(request: Request) -> None:
    origin = request.headers.get("origin")
    allowed = os.getenv("RECONGUARD_CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000")
    if not origin or origin not in {v.strip() for v in allowed.split(",") if v.strip()}:
        raise HTTPException(403, "Untrusted request origin")


def get_principal(request: Request, db: Session = Depends(get_db)) -> Principal:
    authorization = request.headers.get("authorization")
    if authorization is not None:
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not token:
            raise HTTPException(401, "Bearer credentials required")
    else:
        token = request.cookies.get("rg_session", "")
        if token and request.method not in ("GET", "HEAD", "OPTIONS"):
            check_origin(request)
    if not token:
        raise HTTPException(401, "Authentication required", headers={"WWW-Authenticate": "Bearer"})
    principal = verify_token(token)
    if principal.workspace_id.startswith("demo-"):
        from backend.app.demo_sessions import active_demo
        if not demo_enabled() or not active_demo(db, principal.workspace_id, principal.subject):
            raise HTTPException(401, "Demo session expired")
        principal = replace(principal, demo=True)
    return principal


def require_reviewer(principal: Principal) -> None:
    if principal.role != "reviewer" or principal.workspace_id == "showcase-v1":
        raise HTTPException(403, "Reviewer permission required")


_demo_attempts: dict[str, deque] = {}
_demo_lock = Lock()


def limit_demo(request: Request) -> None:
    # Per-process bound for the public session endpoint. Keep the cache bounded.
    key = request.client.host if request.client else "unknown"
    now = time.monotonic()
    with _demo_lock:
        for ip in list(_demo_attempts):
            if not _demo_attempts[ip] or _demo_attempts[ip][-1] <= now - 60:
                del _demo_attempts[ip]
        if key not in _demo_attempts and len(_demo_attempts) >= 4096:
            raise HTTPException(429, "Demo capacity reached")
        attempts = _demo_attempts.setdefault(key, deque())
        while attempts and attempts[0] <= now - 60:
            attempts.popleft()
        if len(attempts) >= 10:
            raise HTTPException(429, "Too many demo requests", headers={"Retry-After": "60"})
        attempts.append(now)


MAX_FILE_BYTES = 4 * 1024 * 1024
MAX_REQUEST_BYTES = 9 * 1024 * 1024
MAX_JSON_BYTES = 2 * 1024 * 1024
MAX_ROWS = 1000


class RequestBoundsMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def private_send(message):
            if message["type"] == "http.response.start":
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() != b"cache-control"]
                message = {**message, "headers": headers + [(b"cache-control", b"no-store")]}
            await send(message)

        if len(scope.get("query_string", b"")) > 4096 or len(scope["path"]) > 2048:
            return await JSONResponse({"detail": "Request target too large"}, 414)(scope, receive, private_send)
        if scope["method"] not in ("POST", "PUT", "PATCH", "DELETE"):
            return await self.app(scope, receive, private_send)
        limit = MAX_REQUEST_BYTES if scope["path"] == "/batches/upload" else MAX_JSON_BYTES
        headers = dict(scope["headers"])
        try:
            length = int(headers.get(b"content-length", b"0"))
            if length < 0:
                raise ValueError()
        except ValueError:
            return await JSONResponse({"detail": "Invalid Content-Length"}, 400)(scope, receive, private_send)
        if length > limit:
            return await JSONResponse({"detail": "Request too large"}, 413)(scope, receive, private_send)
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body.extend(message.get("body", b""))
            if len(body) > limit:
                return await JSONResponse({"detail": "Request too large"}, 413)(scope, receive, private_send)
            if not message.get("more_body", False):
                break
        delivered = False

        async def replay():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await receive()

        await self.app(scope, replay, private_send)
