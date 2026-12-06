"""Session, CSRF and login rate limiting."""

from __future__ import annotations

import secrets
import threading
import time
from collections import defaultdict, deque

from fastapi import Depends, HTTPException, Request, Response
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db.models import AdminUser
from ..db.session import get_db
from ..security import verify_password

SESSION_COOKIE = "wa_session"
CSRF_COOKIE = "wa_csrf"
SESSION_MAX_AGE = 8 * 3600
_serializer = None
_attempts: dict[str, deque[float]] = defaultdict(deque)
_attempts_lock = threading.Lock()


def _get_serializer() -> URLSafeTimedSerializer:
    global _serializer
    if _serializer is None:
        _serializer = URLSafeTimedSerializer(
            get_settings().secret_key, salt="wechat-archive-session"
        )
    return _serializer


def create_session(user: AdminUser) -> str:
    return _get_serializer().dumps(
        {"uid": user.id, "username": user.username, "ver": user.session_version}
    )


def read_session(token: str) -> dict | None:
    try:
        return _get_serializer().loads(token, max_age=SESSION_MAX_AGE)
    except (BadSignature, SignatureExpired):
        return None


def set_session_cookies(response: Response, user: AdminUser) -> str:
    csrf = secrets.token_urlsafe(32)
    response.set_cookie(
        SESSION_COOKIE,
        create_session(user),
        max_age=SESSION_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=get_settings().cookie_secure,
    )
    response.set_cookie(
        CSRF_COOKIE,
        csrf,
        max_age=SESSION_MAX_AGE,
        httponly=False,
        samesite="lax",
    )
    return csrf


def clear_session_cookies(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE)
    response.delete_cookie(CSRF_COOKIE)


def validate_origin(request: Request) -> None:
    origin = request.headers.get("origin")
    if not origin:
        raise HTTPException(status_code=403, detail="origin header required")
    from urllib.parse import urlsplit

    parsed = urlsplit(origin)
    expected = f"{request.url.scheme}://{request.headers.get('host', '')}"
    if f"{parsed.scheme}://{parsed.netloc}" != expected:
        raise HTTPException(status_code=403, detail="origin validation failed")


def _client_key(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def check_login_rate(request: Request) -> None:
    now = time.time()
    key = _client_key(request)
    with _attempts_lock:
        for ip in [ip for ip, items in _attempts.items() if not items or now - items[-1] > 300]:
            _attempts.pop(ip, None)
        attempts = _attempts[key]
        while attempts and now - attempts[0] > 300:
            attempts.popleft()
        if len(attempts) >= 5:
            raise HTTPException(status_code=429, detail="too many login attempts")
        # Reserve before authentication so concurrent attempts cannot bypass.
        attempts.append(now)


def record_login_failure(request: Request) -> None:
    # Reservation happens in check_login_rate.
    return None


def authenticate(db: Session, username: str, password: str) -> AdminUser | None:
    user = db.query(AdminUser).filter(AdminUser.username == username).first()
    if user is None or not verify_password(password, user.password_hash):
        return None
    return user


def current_admin(
    request: Request, db: Session = Depends(get_db)
) -> AdminUser:
    token = request.cookies.get(SESSION_COOKIE)
    data = read_session(token) if token else None
    if not data:
        raise HTTPException(status_code=401, detail="not authenticated")
    user = db.get(AdminUser, data.get("uid"))
    if user is None or data.get("ver") != user.session_version:
        raise HTTPException(status_code=401, detail="not authenticated")
    return user


def require_csrf(request: Request) -> None:
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    cookie = request.cookies.get(CSRF_COOKIE)
    header = request.headers.get("x-csrf-token")
    if not cookie or not header or not secrets.compare_digest(cookie, header):
        raise HTTPException(status_code=403, detail="csrf validation failed")
    validate_origin(request)


def require_admin(
    request: Request,
    db: Session = Depends(get_db),
) -> AdminUser:
    user = current_admin(request, db)
    require_csrf(request)
    return user
