# app/database.py
# Database setup with SQLAlchemy + pgvector (synchronous for Python 3.14 compat)
# Using sync psycopg2 - FastAPI runs sync DB calls in threadpool
from contextlib import contextmanager
from typing import Generator, Optional

from sqlalchemy import Column, DateTime, Index, Integer, String, Text, Boolean, func, create_engine
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from pgvector.sqlalchemy import Vector

from app.config import settings


class Base(DeclarativeBase):
    pass


class KBEntry(Base):
    __tablename__ = "kb_entries"

    id = Column(String(64), primary_key=True)  # ticket-{number}, serves as both ID and source reference
    title = Column(Text, nullable=False)
    problem = Column(Text, nullable=False)
    solution = Column(Text, nullable=False)
    category = Column(String(128), nullable=True)
    tags = Column(ARRAY(Text), nullable=True)
    assigned_team = Column(String(128), nullable=True)
    assigned_user = Column(String(256), nullable=True)
    status = Column(String(32), default="active", nullable=False)
    source_row_id = Column(Integer, nullable=True)  # Google Sheets row number
    embedding = Column(Vector(settings.embedding_dim), nullable=True)  # dimension from EMBEDDING_DIM or auto-detected
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at = Column(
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

    id = Column(Integer, primary_key=True, autoincrement=True)
    ticket_id = Column(Integer, nullable=False)
    ticket_title = Column(Text, nullable=True)
    ai_log_note = Column(Text, nullable=False)
    human_reply = Column(Text, nullable=False)
    drift_summary = Column(Text, nullable=False)
    suggested_kb_entry = Column(JSONB, nullable=False)
    status = Column(String(32), default="pending", nullable=False)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    reviewed_at = Column(DateTime(timezone=True), nullable=True)
    reviewed_by = Column(String(256), nullable=True)

    __table_args__ = (
        Index("kb_suggestions_status_idx", "status"),
        Index("kb_suggestions_ticket_idx", "ticket_id"),
    )


class ProcessedTicket(Base):
    __tablename__ = "processed_tickets"

    ticket_id = Column(Integer, primary_key=True)
    odoo_ticket_key = Column(String(64), nullable=True)
    processed_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    kb_matches = Column(JSONB, nullable=True)
    log_note_added = Column(Boolean, default=False, nullable=False)
    assigned_to = Column(String(256), nullable=True)
    drift_checked = Column(Boolean, default=False, nullable=False)

    __table_args__ = (
        Index("processed_tickets_odoo_key_idx", "odoo_ticket_key"),
    )


class AuditLog(Base):
    """Immutable audit log for tool executions."""
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    call_id = Column(String(32), nullable=False, index=True)
    tool_name = Column(String(128), nullable=False, index=True)
    parameters = Column(JSONB, nullable=False)
    requested_by = Column(String(256), nullable=False, index=True)
    status = Column(String(32), nullable=False, index=True)
    result = Column(JSONB, nullable=True)
    error = Column(Text, nullable=True)
    approval_id = Column(String(64), nullable=True, index=True)
    execution_time_ms = Column(Integer, nullable=True)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        Index("audit_logs_created_at_idx", "created_at"),
        Index("audit_logs_tool_status_idx", "tool_name", "status"),
    )


class ApprovalRequest(Base):
    """Approval requests for sensitive tool operations."""
    __tablename__ = "approval_requests"

    id = Column(Integer, primary_key=True, autoincrement=True)
    approval_id = Column(String(64), unique=True, nullable=False, index=True)
    call_id = Column(String(32), nullable=True, index=True)
    tool_name = Column(String(128), nullable=False, index=True)
    parameters = Column(JSONB, nullable=False)
    requested_by = Column(String(256), nullable=False, index=True)
    status = Column(String(32), default="pending", nullable=False, index=True)
    reviewed_by = Column(String(256), nullable=True)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)
    review_reason = Column(Text, nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=True, index=True)
    request_metadata = Column(JSONB, nullable=True)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        Index("approval_requests_status_created_idx", "status", "created_at"),
        Index("approval_requests_requested_by_idx", "requested_by"),
    )


# Sync engine and session (for Python 3.14 compatibility)
sync_db_url = settings.database_url
if sync_db_url.startswith("postgresql+asyncpg://"):
    sync_db_url = sync_db_url.replace("postgresql+asyncpg://", "postgresql+psycopg2://")
elif not sync_db_url.startswith("postgresql+psycopg2://"):
    sync_db_url = sync_db_url.replace("postgresql://", "postgresql+psycopg2://")

engine = create_engine(
    sync_db_url,
    echo=settings.is_local,
    pool_pre_ping=True,
    pool_recycle=3600,
)

session_maker = sessionmaker(engine, class_=Session, expire_on_commit=False)


def init_db() -> None:
    """Create tables (run once on startup)."""
    Base.metadata.create_all(engine)


@contextmanager
def get_session() -> Generator[Session, None, None]:
    """Dependency for FastAPI routes (runs in threadpool)."""
    session = session_maker()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def close_db() -> None:
    engine.dispose()


# Backward compatibility aliases
get_sync_session = get_session
sync_engine = engine
sync_session_maker = session_maker