# app/main.py
# FastAPI application entrypoint
import logging
from contextlib import contextmanager
from typing import Generator

# Must be imported FIRST to patch pydantic before FastAPI loads
from app.pydantic_patch import *  # noqa: F403,F401

from fastapi import FastAPI, BackgroundTasks, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import settings
from app.database import init_db, close_db, session_maker
from app.schemas import (
    HealthResponse,
    ProcessingResultResponse,
    KBEntryResponse,
    KBMatchResponse,
    DriftSuggestionResponse,
    SyncResponse,
)
from app.agent.handler import process_ticket
from app.agent.drift import run_drift_check
from app.agent.poller import start_poller, stop_poller, get_poller
from app.kb.sheets_sync import sync_kb
from app.kb.search import search_kb, get_vector_client, VectorBackend
from app.kb.models import KBEntry
from app.odoo_client import OdooClient

# Logging
logging.basicConfig(
    level=getattr(logging, settings.log_level),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


@contextmanager
def lifespan(app: FastAPI) -> Generator[None, None, None]:
    # Startup
    logger.info("Starting Odoo Helpdesk Agent...")
    init_db()

    # Verify connections
    try:
        # Test DB
        with session_maker() as session:
            session.execute("SELECT 1")
        logger.info("Database connection OK")
    except Exception as e:
        logger.error(f"Database connection failed: {e}")

    try:
        # Test Vector DB
        client = get_vector_client()
        if client.backend == VectorBackend.QDRANT:
            client.client.get_collection("kb_entries")
        logger.info(f"Vector DB ({client.backend.value}) connection OK")
    except Exception as e:
        logger.warning(f"Vector DB connection failed: {e}")

    # Start poller if enabled
    if settings.polling_enabled:
        start_poller()
        logger.info("Ticket poller started")
    else:
        logger.info("Polling disabled (POLLING_ENABLED=false)")

    yield

    # Shutdown
    logger.info("Shutting down...")
    stop_poller()
    close_db()


app = FastAPI(
    title="Odoo Helpdesk AI Agent",
    description="AI-powered helpdesk automation with KB search and drift detection (polling mode)",
    version="0.1.0",
    lifespan=lifespan,
)

# CORS for local testing
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ==================== Health & Status ====================

@app.get("/health", response_model=HealthResponse)
def health_check():
    db_ok = False
    vector_ok = False
    try:
        with session_maker() as session:
            session.execute("SELECT 1")
        db_ok = True
    except Exception:
        pass

    try:
        client = get_vector_client()
        if client.backend == VectorBackend.QDRANT:
            client.client.get_collection("kb_entries")
        vector_ok = True
    except Exception:
        pass

    poller_stats = get_poller().get_stats()

    return HealthResponse(
        status="healthy" if db_ok and vector_ok else "degraded",
        environment=settings.environment,
        vector_backend=settings.vector_backend,
        database_connected=db_ok,
        vector_db_connected=vector_ok,
    )


# ==================== Manual Processing (Testing) ====================

@app.post("/tickets/{ticket_id}/process", response_model=ProcessingResultResponse)
def process_ticket_manual(ticket_id: int):
    """Manually trigger processing for a ticket (testing)."""
    result = process_ticket(ticket_id)
    return ProcessingResultResponse(
        ticket_id=result.ticket_id,
        success=result.success,
        kb_matches=result.kb_matches,
        log_note_added=result.log_note_added,
        assigned=result.assigned,
        error=result.error,
    )


@app.post("/tickets/batch-process")
def batch_process_tickets(ticket_ids: list[int]):
    """Process multiple tickets at once."""
    results = []
    for tid in ticket_ids:
        result = process_ticket(tid)
        results.append({
            "ticket_id": result.ticket_id,
            "success": result.success,
            "kb_matches": result.kb_matches,
            "assigned": result.assigned,
            "error": result.error,
        })
    return {"processed": len(results), "results": results}


# ==================== KB Management ====================

@app.post("/kb/sync", response_model=SyncResponse)
def sync_kb_endpoint():
    """Manually trigger KB sync from Google Sheets."""
    try:
        count = sync_kb()
        return SyncResponse(success=True, entries_processed=count, message=f"Synced {count} entries")
    except Exception as e:
        logger.exception("KB sync failed")
        return SyncResponse(success=False, entries_processed=0, message=str(e))


@app.get("/kb/search", response_model=list[KBMatchResponse])
def search_kb_endpoint(q: str, top_k: int = 3, threshold: float = 0.75):
    """Search KB directly (testing)."""
    matches = search_kb(q, top_k=top_k, threshold=threshold)
    return [KBMatchResponse(entry=KBEntryResponse(**m.entry.to_dict()), score=m.score) for m in matches]


# ==================== Poller Control ====================

@app.get("/poller/status")
def poller_status():
    """Get poller status and statistics."""
    return get_poller().get_stats()


@app.post("/poller/start")
def poller_start():
    """Manually start the poller."""
    start_poller()
    return {"status": "started", "stats": get_poller().get_stats()}


@app.post("/poller/stop")
def poller_stop():
    """Manually stop the poller."""
    stop_poller()
    return {"status": "stopped"}


@app.post("/poller/trigger")
def poller_trigger():
    """Manually trigger a single poll cycle (for testing)."""
    # This would require exposing the poll_once method
    return {"status": "triggered", "message": "Use /tickets/batch-process for manual processing"}


# ==================== Drift Detection ====================

@app.post("/drift/check")
async def drift_check_endpoint(background: BackgroundTasks):
    """Manually trigger drift check."""
    background.add_task(run_drift_check)
    return {"status": "queued"}


@app.get("/drift/suggestions", response_model=list[DriftSuggestionResponse])
def get_drift_suggestions(status: str = "pending", limit: int = 50):
    """Get pending drift suggestions for review."""
    from sqlalchemy import select
    from app.database import KBSuggestion

    with session_maker() as session:
        stmt = select(KBSuggestion).where(KBSuggestion.status == status).limit(limit)
        result = session.execute(stmt)
        suggestions = result.scalars().all()

    return [
        DriftSuggestionResponse(
            id=s.id,
            ticket_id=s.ticket_id,
            ticket_title=s.ticket_title,
            ai_log_note=s.ai_log_note,
            human_reply=s.human_reply,
            drift_summary=s.drift_summary,
            suggested_kb_entry=s.suggested_kb_entry,
            status=s.status,
            created_at=s.created_at.isoformat() if s.created_at else "",
            reviewed_at=s.reviewed_at.isoformat() if s.reviewed_at else None,
            reviewed_by=s.reviewed_by,
        )
        for s in suggestions
    ]


@app.post("/drift/suggestions/{suggestion_id}/approve")
def approve_suggestion(suggestion_id: int, reviewer: str):
    """Approve a drift suggestion and add to KB (placeholder)."""
    from sqlalchemy import select
    from app.database import KBSuggestion

    with session_maker() as session:
        stmt = select(KBSuggestion).where(KBSuggestion.id == suggestion_id)
        result = session.execute(stmt)
        suggestion = result.scalar_one_or_none()

        if not suggestion:
            raise HTTPException(404, "Suggestion not found")

        suggestion.status = "approved"
        suggestion.reviewed_by = reviewer
        suggestion.reviewed_at = "NOW()"
        session.commit()

    return {"status": "approved", "message": "Suggestion approved (KB update not yet implemented)"}


# ==================== Odoo Test ====================

@app.get("/odoo/test")
def test_odoo_connection():
    """Test Odoo connection and fetch a sample ticket."""
    try:
        odoo = OdooClient.from_env()
        tickets = odoo.search_tickets([], limit=1)
        odoo.close()
        return {"status": "connected", "sample_ticket": tickets[0] if tickets else None}
    except Exception as e:
        return {"status": "failed", "error": str(e)}


@app.get("/odoo/poll-test")
def test_poll():
    """Test polling by fetching recent tickets."""
    try:
        odoo = OdooClient.from_env()
        from datetime import datetime, timedelta
        since = datetime.utcnow() - timedelta(hours=24)
        since_str = since.strftime("%Y-%m-%d %H:%M:%S")
        tickets = odoo.get_new_tickets(since_str, limit=5)
        odoo.close()
        return {"status": "ok", "tickets_found": len(tickets), "tickets": tickets}
    except Exception as e:
        return {"status": "failed", "error": str(e)}


# ==================== Root ====================

@app.get("/")
def root():
    return {
        "name": "Odoo Helpdesk AI Agent",
        "version": "0.1.0",
        "mode": "polling" if settings.polling_enabled else "manual",
        "docs": "/docs",
        "health": "/health",
        "poller": "/poller/status",
        "manual_process": "POST /tickets/{id}/process",
        "kb_sync": "POST /kb/sync",
    }