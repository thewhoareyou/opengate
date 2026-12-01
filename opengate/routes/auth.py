from typing import Optional

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import ROLE_ADMIN, ROLE_GUARD, User
from ..security import get_current_user, hash_password, login_user, logout_user, require_user, verify_csrf, verify_password
from ..templating import flash, render

router = APIRouter()


def role_home(user: User) -> str:
    if user.role == ROLE_ADMIN:
        return "/admin"
    if user.role == ROLE_GUARD:
        return "/guard"
    return "/resident"


@router.get("/")
def index(user: Optional[User] = Depends(get_current_user)):
    if not user:
        return RedirectResponse("/login", status_code=303)
    return RedirectResponse(role_home(user), status_code=303)


@router.get("/login")
def login_form(request: Request, user: Optional[User] = Depends(get_current_user)):
    if user:
        return RedirectResponse(role_home(user), status_code=303)
    return render(request, "login.html")


@router.post("/login")
def login_submit(
    request: Request,
    username: str = Form(""),
    password: str = Form(""),
    next: str = Form("/"),
    csrf: str = Form("", alias="_csrf"),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf)
    user = db.scalar(select(User).where(User.username == username.strip().lower()))
    if not user or not verify_password(password, user.password_hash) or not user.active:
        flash(request, "Invalid username or password", "error")
        return render(request, "login.html", status_code=401)
    login_user(request, user)
    target = next if next.startswith("/") and not next.startswith("//") else role_home(user)
    return RedirectResponse(target, status_code=303)


@router.post("/logout")
def logout(request: Request, csrf: str = Form("", alias="_csrf")):
    verify_csrf(request, csrf)
    logout_user(request)
    return RedirectResponse("/login", status_code=303)


def _get_app_url(request: Request) -> str:
    from ..config import settings

    base = settings.public_base_url or str(request.base_url).rstrip("/")
    return f"{base}/get-app"


@router.get("/get-app")
def get_app(request: Request, user: Optional[User] = Depends(get_current_user)):
    """Public install guide: detects the phone/browser and shows one next step."""
    from ..qrcodes import qr_svg

    url = _get_app_url(request)
    return render(request, "get_app.html", user=user, app_url=url, qr=qr_svg(url, box_size=6))


@router.get("/get-app/flyer")
def get_app_flyer(request: Request):
    """Printable one-page flyer with a QR code, for mailboxes and the clubhouse."""
    from ..qrcodes import qr_svg

    url = _get_app_url(request)
    return render(request, "get_app_flyer.html", app_url=url, qr=qr_svg(url, box_size=10))


@router.get("/change-password")
def change_password_form(request: Request, user: User = Depends(get_current_user)):
    if not user:
        return RedirectResponse("/login", status_code=303)
    return render(request, "change_password.html")


@router.post("/change-password")
def change_password_submit(
    request: Request,
    new_password: str = Form(...),
    csrf: str = Form("", alias="_csrf"),
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    verify_csrf(request, csrf)
    if len(new_password) < 8:
        flash(request, "New password must be at least 8 characters", "error")
        return RedirectResponse("/change-password", status_code=303)
    user.password_hash = hash_password(new_password)
    user.must_change_password = False
    db.commit()
    flash(request, "Password updated")
    return RedirectResponse(role_home(user), status_code=303)


@router.get("/photos/{user_id}")
def resident_photo(user_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    """Serve a resident photo. Guards/admins verify identity; residents see their own."""
    from pathlib import Path

    from fastapi.responses import FileResponse

    from ..config import settings
    from ..models import ROLE_RESIDENT

    subject = db.get(User, user_id)
    if not subject or not subject.photo_filename:
        raise HTTPException(status_code=404)
    is_self = user.id == user_id
    same_unit = user.role == ROLE_RESIDENT and user.unit_id and user.unit_id == subject.unit_id
    if not (is_self or user.is_guard or same_unit):
        raise HTTPException(status_code=403)
    path = Path(settings.photos_dir) / subject.photo_filename
    if not path.exists():
        raise HTTPException(status_code=404)
    return FileResponse(path)
