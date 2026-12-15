# app/main.py
# FastAPI application entrypoint
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, BackgroundTasks, Request, Depends, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import settings
from app.database import init_db, close_db, get_session, async_session_maker
from app.schemas import (
    HealthResponse,
    ProcessingResultResponse,
    TicketWebhookPayload,
    KBEntryResponse,
    KBMatchResponse,
    DriftSuggestionResponse,
    SyncResponse,
)
from app.agent.handler import handle_webhook, process_ticket
from app.agent.drift import run_drift_check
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


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    logger.info("Starting Odoo Helpdesk Agent...")
    await init_db()
    
    # Verify connections
    try:
        # Test DB
        async with async_session_maker() as session:
            await session.execute("SELECT 1")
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

    yield

    # Shutdown
    logger.info("Shutting down...")
    await close_db()


app = FastAPI(
    title="Odoo Helpdesk AI Agent",
    description="AI-powered helpdesk automation with KB search and drift detection",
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
async def health_check():
    db_ok = False
    vector_ok = False
    try:
        async with async_session_maker() as session:
            await session.execute("SELECT 1")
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

    return HealthResponse(
        status="healthy" if db_ok and vector_ok else "degraded",
        environment=settings.environment,
        vector_backend=settings.vector_backend,
        database_connected=db_ok,
        vector_db_connected=vector_ok,
    )


# ==================== Webhook ====================

@app.post("/webhook/ticket")
async def ticket_webhook(request: Request, background: BackgroundTasks):
    """Receive Odoo helpdesk.ticket webhook (create/write)."""
    payload = await request.json()
    result = await handle_webhook(payload, background)
    return JSONResponse(content=result)


# ==================== Manual Processing (Testing) ====================

@app.post("/tickets/{ticket_id}/process", response_model=ProcessingResultResponse)
async def process_ticket_manual(ticket_id: int):
    """Manually trigger processing for a ticket (testing)."""
    result = await process_ticket(ticket_id)
    return ProcessingResultResponse(
        ticket_id=result.ticket_id,
        success=result.success,
        kb_matches=result.kb_matches,
        log_note_added=result.log_note_added,
        assigned=result.assigned,
        error=result.error,
    )


# ==================== KB Management ====================

@app.post("/kb/sync", response_model=SyncResponse)
async def sync_kb_endpoint():
    """Manually trigger KB sync from Google Sheets."""
    try:
        count = await sync_kb()
        return SyncResponse(success=True, entries_processed=count, message=f"Synced {count} entries")
    except Exception as e:
        logger.exception("KB sync failed")
        return SyncResponse(success=False, entries_processed=0, message=str(e))


@app.get("/kb/search", response_model=list[KBMatchResponse])
async def search_kb_endpoint(q: str, top_k: int = 3, threshold: float = 0.75):
    """Search KB directly (testing)."""
    matches = await search_kb(q, top_k=top_k, threshold=threshold)
    return [KBMatchResponse(entry=KBEntryResponse(**m.entry.to_dict()), score=m.score) for m in matches]


# ==================== Drift Detection ====================

@app.post("/drift/check")
async def drift_check_endpoint(background: BackgroundTasks):
    """Manually trigger drift check."""
    background.add_task(run_drift_check)
    return {"status": "queued"}


@app.get("/drift/suggestions", response_model=list[DriftSuggestionResponse])
async def get_drift_suggestions(status: str = "pending", limit: int = 50):
    """Get pending drift suggestions for review."""
    from sqlalchemy import select
    from app.database import KBSuggestion
    
    async with async_session_maker() as session:
        stmt = select(KBSuggestion).where(KBSuggestion.status == status).limit(limit)
        result = await session.execute(stmt)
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
async def approve_suggestion(suggestion_id: int, reviewer: str):
    """Approve a drift suggestion and add to KB (placeholder)."""
    from sqlalchemy import select
    from app.database import KBSuggestion
    
    async with async_session_maker() as session:
        stmt = select(KBSuggestion).where(KBSuggestion.id == suggestion_id)
        result = await session.execute(stmt)
        suggestion = result.scalar_one_or_none()
        
        if not suggestion:
            raise HTTPException(404, "Suggestion not found")
        
        suggestion.status = "approved"
        suggestion.reviewed_by = reviewer
        suggestion.reviewed_at = "NOW()"  # Would use func.now() in real impl
        await session.commit()
    
    # TODO: Actually add to Google Sheets / KB
    return {"status": "approved", "message": "Suggestion approved (KB update not yet implemented)"}


# ==================== Odoo Test ====================

@app.get("/odoo/test")
async def test_odoo_connection():
    """Test Odoo connection and fetch a sample ticket."""
    try:
        odoo = OdooClient.from_env()
        # Try to find any ticket
        tickets = await odoo.search_tickets([], limit=1)
        await odoo.close()
        return {"status": "connected", "sample_ticket": tickets[0] if tickets else None}
    except Exception as e:
        return {"status": "failed", "error": str(e)}


# ==================== Root ====================

@app.get("/")
async def root():
    return {
        "name": "Odoo Helpdesk AI Agent",
        "version": "0.1.0",
        "docs": "/docs",
        "health": "/health",
        "webhook": "POST /webhook/ticket",
    }