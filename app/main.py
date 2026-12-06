from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from app.config import get_settings
from app.routes import api, content_api, web

ROOT = Path(__file__).resolve().parents[1]


def run_migrations() -> None:
    from alembic import command
    from alembic.config import Config
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", get_settings().database_url)
    command.upgrade(cfg, "head")


@asynccontextmanager
async def lifespan(_: FastAPI):
    s = get_settings()
    if s.auto_migrate:
        run_migrations()
    yield


def create_app() -> FastAPI:
    s = get_settings()
    if s.secret_key in ("", "change-me", "dev-insecure-change-me") and s.owner_password_hash:
        raise RuntimeError("Set a real SECRET_KEY before configuring an owner password.")
    app = FastAPI(title="AI Dropshipping OS", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.add_middleware(SessionMiddleware, secret_key=s.secret_key, same_site="strict",
                       https_only=s.cookie_secure, max_age=60 * 60 * 12)
    app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")
    app.include_router(api.router)
    app.include_router(content_api.router)
    app.include_router(web.router)

    @app.exception_handler(401)
    async def _unauth(request: Request, exc):
        if request.url.path.startswith("/api/"):
            if getattr(exc, "detail", None) == "invalid content token":
                from fastapi.responses import JSONResponse
                return JSONResponse({"detail": "invalid content token"}, status_code=401)
            from fastapi.responses import JSONResponse
            return JSONResponse({"detail": "owner login required"}, status_code=401)
        return RedirectResponse("/login", status_code=303)

    return app


app = create_app()
