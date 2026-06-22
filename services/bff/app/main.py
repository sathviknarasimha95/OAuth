import asyncio
import logging
import os

from pythonjsonlogger import jsonlogger

logger = logging.getLogger()
if not logger.handlers:
    h = logging.StreamHandler()
    h.setFormatter(jsonlogger.JsonFormatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    logger.addHandler(h)
logger.setLevel(logging.INFO)

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.auth.github_oauth import GitHubOAuthClient
from app.config import settings
from app.db import Database
from app.deps import get_session_store
from app.routes.auth import router as auth_router
from app.routes.internal import router as internal_router
from app.routes.jwks import router as jwks_router
from app.routes.proxy import router as proxy_router
from app.tasks.refresh_user_tokens import refresh_loop

db = Database(settings.postgres_dsn)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Skip background refresh in tests — Redis URL points at compose hostname
    # unreachable from host pytest, and tests override session store per-fixture.
    if settings.env == "test":
        yield
        return

    task = asyncio.create_task(refresh_loop(
        get_session_store(),
        GitHubOAuthClient(client_id=settings.github_client_id, client_secret=settings.github_client_secret),
    ))
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


app = FastAPI(title="GitHub Management Console — BFF", lifespan=lifespan)
app.include_router(auth_router)
app.include_router(jwks_router)
app.include_router(internal_router)
app.include_router(proxy_router)


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


# Serve the vanilla-JS UI when bundled (Docker mounts /app/web). The directory
# is absent in the pytest environment, so we guard the mount to avoid breaking
# the existing BFF unit tests.
_WEB_DIR = "/app/web" if os.path.isdir("/app/web") else "web"
if os.path.isdir(_WEB_DIR):
    app.mount("/static", StaticFiles(directory=_WEB_DIR), name="static")

    @app.get("/")
    def root():
        return FileResponse(f"{_WEB_DIR}/index.html")
