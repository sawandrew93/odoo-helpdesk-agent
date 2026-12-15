# app/database.py
# Database setup with SQLAlchemy + pgvector
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from sqlalchemy import Column, DateTime, Index, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from pgvector.sqlalchemy import Vector

from app.config import settings


class Base(DeclarativeBase):
    pass


class KBEntry(Base):
    __tablename__ = "kb_entries"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    problem: Mapped[str] = mapped_column(Text, nullable=False)
    solution: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str | None] = mapped_column(String(128), nullable=True)
    tags: Mapped[list[str] | None] = mapped_column(ARRAY(Text), nullable=True)
    assigned_team: Mapped[str | None] = mapped_column(String(128), nullable=True)
    assigned_user: Mapped[str | None] = mapped_column(String(256), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_row_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(384), nullable=True)
    created_at: Mapped[str] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[str] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    __table_args__ = (
        Index("kb_entries_embedding_idx", "embedding", postgresql_using="hnsw", 
              postgresql_with={"m": 16, "ef_construction": 64},
              postgresql_ops={"embedding": "vector_cosine_ops"}),
        Index("kb_entries_category_idx", "category"),
        Index("kb_entries_status_idx", "status"),
    )


class KBSuggestion(Base):
    __tablename__ = "kb_suggestions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticket_id: Mapped[int] = mapped_column(Integer, nullable=False)
    ticket_title: Mapped[str | None] = mapped_column(Text, nullable=True)
    ai_log_note: Mapped[str] = mapped_column(Text, nullable=False)
    human_reply: Mapped[str] = mapped_column(Text, nullable=False)
    drift_summary: Mapped[str] = mapped_column(Text, nullable=False)
    suggested_kb_entry: Mapped[dict] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    created_at: Mapped[str] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    reviewed_at: Mapped[str | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reviewed_by: Mapped[str | None] = mapped_column(String(256), nullable=True)

    __table_args__ = (
        Index("kb_suggestions_status_idx", "status"),
        Index("kb_suggestions_ticket_idx", "ticket_id"),
    )


class ProcessedTicket(Base):
    __tablename__ = "processed_tickets"

    ticket_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    odoo_ticket_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    processed_at: Mapped[str] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    kb_matches: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    log_note_added: Mapped[bool] = mapped_column(default=False, nullable=False)
    assigned_to: Mapped[str | None] = mapped_column(String(256), nullable=True)
    drift_checked: Mapped[bool] = mapped_column(default=False, nullable=False)

    __table_args__ = (
        Index("processed_tickets_odoo_key_idx", "odoo_ticket_key"),
    )


# Engine and session
engine = create_async_engine(
    settings.database_url,
    echo=settings.is_local,
    pool_pre_ping=True,
    pool_recycle=3600,
)

async_session_maker = async_sessionmaker(
    engine, class_=AsyncSession, expire_on_commit=False
)


async def init_db() -> None:
    """Create tables (run once on startup)."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


@asynccontextmanager
async def get_session() -> AsyncGenerator[AsyncSession, None]:
    """Dependency for FastAPI routes."""
    async with async_session_maker() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


async def close_db() -> None:
    await engine.dispose()