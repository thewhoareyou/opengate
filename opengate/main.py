"""FastAPI application factory."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from .config import BASE_DIR, settings
from .db import init_db
from .routes import admin, api, auth, guard, resident
from .seed import bootstrap_if_empty

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    bootstrap_if_empty()
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="OpenGate", docs_url=None, redoc_url=None, lifespan=lifespan)
    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.secret_key,
        max_age=settings.session_max_age_days * 86400,
        same_site="lax",
        https_only=settings.secure_cookies,
    )

    app.mount("/static", StaticFiles(directory=str(BASE_DIR / "opengate" / "static")), name="static")

    @app.get("/healthz")
    def healthz():
        return {"ok": True}

    @app.get("/sw.js")
    def service_worker():
        from fastapi.responses import FileResponse

        return FileResponse(
            str(BASE_DIR / "opengate" / "static" / "sw.js"),
            media_type="application/javascript",
            headers={"Cache-Control": "no-cache"},
        )

    @app.get("/manifest.json")
    def pwa_manifest():
        """Installable-web-app manifest, named for the deployment's community."""
        from fastapi.responses import JSONResponse

        from .templating import asset

        return JSONResponse(
            {
                "name": f"{settings.community_name} — OpenGate",
                "short_name": settings.community_name[:12],
                "description": "Community visitor management",
                "start_url": "/",
                "scope": "/",
                "display": "standalone",
                "background_color": "#eef2f6",
                "theme_color": "#1e88e5",
                "icons": [
                    {"src": asset("icons/icon-192.png"), "sizes": "192x192", "type": "image/png"},
                    {"src": asset("icons/icon-512.png"), "sizes": "512x512", "type": "image/png"},
                ],
            },
            # .json is in Cloudflare's default-cached extensions; the manifest
            # must not go stale at the edge.
            headers={"Cache-Control": "no-cache"},
        )

    app.include_router(auth.router)
    app.include_router(resident.router)
    app.include_router(guard.router)
    app.include_router(admin.router)
    app.include_router(api.router)

    return app


app = create_app()
