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

from app.config import settings
from app.db import Database
from app.routes.auth import router as auth_router
from app.routes.internal import router as internal_router
from app.routes.jwks import router as jwks_router

db = Database(settings.postgres_dsn)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Tables already exist in compose Postgres via init.sql; no-op in dev/compose,
    # but ensures sqlite tests are able to create them on demand.
    yield


app = FastAPI(title="GitHub Management Console — BFF", lifespan=lifespan)
app.include_router(auth_router)
app.include_router(jwks_router)
app.include_router(internal_router)


@app.get("/healthz")
def healthz():
    return {"status": "ok"}
