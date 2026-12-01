"""Authentication, password hashing, CSRF protection, and role guards.

Passwords: PBKDF2-HMAC-SHA256 from the stdlib (no native dependencies).
Sessions: starlette signed-cookie SessionMiddleware, SameSite=Lax.
CSRF: per-session token embedded in every mutating form; verified on POST.
"""

import hashlib
import hmac
import secrets
from typing import Optional

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from .db import get_db
from .models import ROLE_ADMIN, ROLE_GUARD, ROLE_RESIDENT, User

_PBKDF2_ITERATIONS = 210_000


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), _PBKDF2_ITERATIONS)
    return f"pbkdf2${_PBKDF2_ITERATIONS}${salt}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, iterations, salt, expected = stored.split("$")
        if scheme != "pbkdf2":
            return False
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(iterations))
        return hmac.compare_digest(digest.hex(), expected)
    except (ValueError, TypeError):
        return False


# ---------- session helpers ----------

def login_user(request: Request, user: User) -> None:
    request.session.clear()
    request.session["user_id"] = user.id
    request.session["csrf"] = secrets.token_urlsafe(24)


def logout_user(request: Request) -> None:
    request.session.clear()


def csrf_token(request: Request) -> str:
    token = request.session.get("csrf")
    if not token:
        token = secrets.token_urlsafe(24)
        request.session["csrf"] = token
    return token


def verify_csrf(request: Request, submitted: str) -> None:
    expected = request.session.get("csrf")
    if not expected or not submitted or not hmac.compare_digest(expected, submitted):
        raise HTTPException(status_code=403, detail="Invalid or missing CSRF token")


# ---------- current-user dependencies ----------

def get_current_user(request: Request, db: Session = Depends(get_db)) -> Optional[User]:
    user_id = request.session.get("user_id")
    if not user_id:
        return None
    user = db.get(User, user_id)
    if not user or not user.active:
        return None
    return user


_PASSWORD_CHANGE_EXEMPT = ("/change-password", "/logout")


def require_user(
    request: Request,
    user: Optional[User] = Depends(get_current_user),
) -> User:
    """Any logged-in user. Raises a redirect exception for HTML flows."""
    if not user:
        raise HTTPException(status_code=303, headers={"Location": f"/login?next={request.url.path}"})
    # One-time generated passwords must be replaced before anything else is usable
    if user.must_change_password and not request.url.path.startswith(_PASSWORD_CHANGE_EXEMPT):
        raise HTTPException(status_code=303, headers={"Location": "/change-password"})
    return user


def require_resident(user: User = Depends(require_user)) -> User:
    # Strict: roles are exclusive. A board member who is also a resident gets
    # two accounts (documented in README) rather than a confusing merged role.
    if user.role != ROLE_RESIDENT:
        raise HTTPException(status_code=403, detail="Residents only")
    return user


def require_guard(user: User = Depends(require_user)) -> User:
    # Admins can use the guard interface too (small HOAs double up roles).
    if user.role not in (ROLE_GUARD, ROLE_ADMIN):
        raise HTTPException(status_code=403, detail="Guards only")
    return user


def require_admin(user: User = Depends(require_user)) -> User:
    if user.role != ROLE_ADMIN:
        raise HTTPException(status_code=403, detail="Admins only")
    return user
