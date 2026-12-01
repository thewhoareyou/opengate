from typing import Optional

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import ROLE_ADMIN, ROLE_GUARD, User
from ..security import get_current_user, login_user, logout_user, verify_csrf, verify_password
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
