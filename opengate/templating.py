"""Shared template rendering: injects user, csrf token, community name, flash messages."""

from fastapi import Request
from fastapi.templating import Jinja2Templates

from .config import BASE_DIR, settings
from .security import csrf_token

templates = Jinja2Templates(directory=str(BASE_DIR / "opengate" / "templates"))


def flash(request: Request, message: str, category: str = "info") -> None:
    request.session.setdefault("flash", []).append({"message": message, "category": category})


def render(request: Request, template: str, status_code: int = 200, **context):
    flashes = request.session.pop("flash", []) if hasattr(request, "session") else []
    base = {
        "request": request,
        "community_name": settings.community_name,
        "csrf": csrf_token(request),
        "flashes": flashes,
    }
    base.update(context)
    return templates.TemplateResponse(request, template, base, status_code=status_code)
