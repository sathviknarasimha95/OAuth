import logging

from fastapi import FastAPI
from pythonjsonlogger import jsonlogger

from app.routes import router

logger = logging.getLogger()
if not logger.handlers:
    h = logging.StreamHandler()
    h.setFormatter(jsonlogger.JsonFormatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    logger.addHandler(h)
logger.setLevel(logging.INFO)

app = FastAPI(title="Access Service")
app.include_router(router)


@app.get("/healthz")
def healthz():
    return {"status": "ok"}
