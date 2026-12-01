"""Shared template rendering: injects user, csrf token, community name, flash messages."""

import hashlib

from fastapi import Request
from fastapi.templating import Jinja2Templates

from .config import BASE_DIR, settings
from .security import csrf_token

templates = Jinja2Templates(directory=str(BASE_DIR / "opengate" / "templates"))

_asset_versions: dict[str, str] = {}


def asset(path: str) -> str:
    """Static asset URL with a content-hash version query.

    Static files are cached aggressively by browsers and edge caches
    (Cloudflare), so a changed file must mean a changed URL — otherwise
    deploys leave users looking at a stale frontend for hours. The hash
    is memoized per process; deploys restart the service, so new content
    always yields a new version string.
    """
    if path not in _asset_versions:
        f = BASE_DIR / "opengate" / "static" / path
        try:
            _asset_versions[path] = hashlib.sha256(f.read_bytes()).hexdigest()[:10]
        except OSError:
            _asset_versions[path] = "missing"
    return f"/static/{path}?v={_asset_versions[path]}"


templates.env.globals["asset"] = asset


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
