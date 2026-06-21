from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel
from sqlalchemy import JSON, BigInteger, DateTime, Integer, String, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class AuditEventRow(Base):
    __tablename__ = "audit_events"
    # BigInteger maps to Postgres BIGSERIAL via the BIGINT IDENTITY column
    # already provisioned in init.sql. SQLite can't auto-increment a plain
    # BIGINT primary key, so we down-cast to INTEGER on the sqlite dialect
    # (sqlite's `INTEGER PRIMARY KEY` aliases the rowid and autoincrements).
    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    request_id: Mapped[str] = mapped_column(String(36))
    user_login: Mapped[str] = mapped_column(String(255))
    action: Mapped[str] = mapped_column(String(64))
    resource: Mapped[str | None] = mapped_column(String(512), nullable=True)
    result: Mapped[str] = mapped_column(String(16))
    # JSONB on Postgres, JSON on sqlite — SQLAlchemy chooses by dialect.
    metadata_json: Mapped[dict[str, Any] | None] = mapped_column("metadata", JSON().with_variant(JSONB, "postgresql"), nullable=True)


# NOTE: SQLAlchemy reserves the class-level `metadata` attribute on
# DeclarativeBase subclasses (it's the `MetaData` registry used at table
# build time), so the JSON column is stored as `metadata_json` on the ORM
# side and mapped to the actual `metadata` DB column. To let callers (and
# the unit test) read the JSON payload via `row.metadata` for symmetry with
# the `AuditEvent` pydantic field, we install a tiny descriptor *after*
# class construction that returns `MetaData` on the class and the JSON dict
# on instances. Documented deviation from the plan, which spec'd a plain
# `@property` — a property would shadow `Base.metadata` and break mapping.
class _MetadataAlias:
    def __get__(self, instance: Any, owner: Any) -> Any:
        if instance is None:
            return owner.__table__.metadata
        return instance.metadata_json


AuditEventRow.metadata = _MetadataAlias()  # type: ignore[assignment]


class AuditEvent(BaseModel):
    request_id: uuid.UUID
    user_login: str
    action: str
    resource: str | None = None
    result: str
    metadata: dict[str, Any] | None = None


class Database:
    def __init__(self, dsn: str):
        self._engine = create_async_engine(dsn, future=True)
        self._Session = async_sessionmaker(self._engine, class_=AsyncSession, expire_on_commit=False)

    async def create_all(self) -> None:
        async with self._engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    async def write_audit(self, evt: AuditEvent) -> None:
        async with self._Session() as session:
            session.add(AuditEventRow(
                request_id=str(evt.request_id),
                user_login=evt.user_login,
                action=evt.action,
                resource=evt.resource,
                result=evt.result,
                metadata_json=evt.metadata,
            ))
            await session.commit()

    async def recent_events(self, limit: int = 50) -> list[AuditEventRow]:
        async with self._Session() as session:
            res = await session.execute(select(AuditEventRow).order_by(AuditEventRow.ts.desc()).limit(limit))
            return list(res.scalars())
