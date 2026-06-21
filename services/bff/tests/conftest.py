import os

# Tell SQLAlchemy to use an in-memory sqlite for unit tests; the real Postgres
# DSN is only used in compose.
os.environ.setdefault("BFF_POSTGRES_DSN", "sqlite+aiosqlite:///:memory:")

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client():
    return TestClient(app)
