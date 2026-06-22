import asyncio
import logging

from pythonjsonlogger import jsonlogger

logger = logging.getLogger()
if not logger.handlers:
    h = logging.StreamHandler()
    h.setFormatter(jsonlogger.JsonFormatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    logger.addHandler(h)
logger.setLevel(logging.INFO)

from contextlib import asynccontextmanager

from fastapi import FastAPI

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
