import uuid

import pytest

from app.db import Database, AuditEvent


@pytest.mark.asyncio
async def test_write_and_read_audit_event():
    db = Database("sqlite+aiosqlite:///:memory:")
    await db.create_all()
    rid = uuid.uuid4()

    await db.write_audit(AuditEvent(
        request_id=rid, user_login="alice", action="auth.login.success",
        resource=None, result="success", metadata={"ip": "127.0.0.1"},
    ))

    rows = await db.recent_events(limit=10)
    assert len(rows) == 1
    assert rows[0].user_login == "alice"
    assert rows[0].action == "auth.login.success"
    assert rows[0].result == "success"
    assert rows[0].metadata == {"ip": "127.0.0.1"}
