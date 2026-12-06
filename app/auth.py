"""Owner-only authentication: one bcrypt-hashed password, signed session cookie."""
import time

import bcrypt
from fastapi import HTTPException, Request

_failures: dict[str, list[float]] = {}
MAX_FAILURES, WINDOW = 5, 900


def hash_password(pw: str) -> str:
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode()


def verify_password(pw: str, hashed: str) -> bool:
    if not hashed:
        return False
    try:
        return bcrypt.checkpw(pw.encode(), hashed.encode())
    except ValueError:
        return False


def rate_limited(ip: str) -> bool:
    now = time.time()
    _failures[ip] = [t for t in _failures.get(ip, []) if now - t < WINDOW]
    return len(_failures[ip]) >= MAX_FAILURES


def note_failure(ip: str) -> None:
    _failures.setdefault(ip, []).append(time.time())


def clear_failures(ip: str) -> None:
    _failures.pop(ip, None)


def is_owner(request: Request) -> bool:
    return request.session.get("owner") is True


def require_owner(request: Request) -> None:
    if not is_owner(request):
        raise HTTPException(status_code=401, detail="owner login required")
