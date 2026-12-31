# app/main.py
# FastAPI application with security, dependency injection, and OpenAPI
import logging
from contextlib import asynccontextmanager
from typing import Optional
from concurrent.futures import ThreadPoolExecutor

from fastapi import Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from sqlalchemy import select, text

from app.config import settings
from app.database import close_db, get_session, init_db
from app.kb.search import search_kb, get_vector_client, VectorBackend
from app.agent.handler import process_ticket, handle_webhook
from app.agent.drift import run_drift_check
from app.agent.poller import start_poller, stop_poller, get_poller
from app.kb.sheets_sync import sync_kb
from app.odoo_client import OdooClient
from app.schemas import (
    HealthResponse,
    TicketProcessRequest,
    TicketProcessResult,
    BatchProcessResponse,
    KBMatchResponse,
    KBHSSyncResponse,
    DriftSuggestionResponse,
    DriftApproveRequest,
    DriftApproveResponse,
    PollerStatusResponse,
    OdooTestResponse,
    PollTestResponse,
    RootResponse,
    ErrorResponse,
)
from app.security import (
    verify_api_key,
    check_rate_limit,
    sanitize_ticket_content,
    setup_security,
    SecurityConfig,
)

# Logging
logging.basicConfig(
    level=getattr(logging, settings.log_level),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

# Thread pool for sync DB operations
_thread_pool = ThreadPoolExecutor(max_workers=4)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan events."""
    # Startup
    logger.info("Starting Odoo Helpdesk Agent (FastAPI)...")
    init_db()

    # Verify connections
    try:
        with get_session() as session:
            session.execute(text("SELECT 1"))
        logger.info("Database connection OK")
    except Exception as e:
        logger.error(f"Database connection failed: {e}")

    try:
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
    _thread_pool.shutdown(wait=True)


app = FastAPI(
    title="Odoo Helpdesk AI Agent",
    description="AI-powered automation for Odoo Helpdesk tickets with KB search, drift detection, and auto-assignment",
    version="0.1.0",
    lifespan=lifespan,
    docs_url="/docs" if settings.is_local else None,
    redoc_url="/redoc" if settings.is_local else None,
    openapi_url="/openapi.json" if settings.is_local else None,
)

# Setup security middleware
setup_security(app)


# ==================== Dependency Helpers ====================

async def get_current_api_key(
    api_key: Optional[str] = Depends(verify_api_key),
) -> Optional[str]:
    """Get verified API key (or None for public endpoints)."""
    return api_key


async def enforce_rate_limit(
    request: Request,
    _: None = Depends(check_rate_limit),
) -> None:
    """Enforce rate limiting."""
    pass


# ==================== Route Handlers ====================

@app.get("/health", response_model=HealthResponse, tags=["Health"])
async def health_check(
    _: None = Depends(enforce_rate_limit),
):
    """Health check endpoint."""
    db_ok = False
    vector_ok = False
    try:
        with get_session() as session:
            session.execute(text("SELECT 1"))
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
        poller=poller_stats,
    )


@app.post("/webhook/ticket", tags=["Webhooks"])
async def ticket_webhook(
    request: Request,
    payload: dict,
    api_key: Optional[str] = Depends(get_current_api_key),
    _: None = Depends(enforce_rate_limit),
):
    """Receive Odoo helpdesk.ticket webhook (create/write)."""
    result = handle_webhook(payload, api_key=api_key)
    return JSONResponse(result)


@app.post("/tickets/{ticket_id}/process", response_model=TicketProcessResult, tags=["Tickets"])
async def process_ticket_manual(
    ticket_id: int,
    api_key: Optional[str] = Depends(get_current_api_key),
    _: None = Depends(enforce_rate_limit),
):
    """Manually trigger processing for a ticket (testing)."""
    from app.agent.handler import ProcessingResult
    result: ProcessingResult = await run_in_threadpool(process_ticket, ticket_id)
    return TicketProcessResult(
        ticket_id=result.ticket_id,
        success=result.success,
        kb_matches=result.kb_matches,
        log_note_added=result.log_note_added,
        assigned=result.assigned,
        error=result.error,
    )


@app.post("/tickets/batch-process", response_model=BatchProcessResponse, tags=["Tickets"])
async def batch_process_tickets(
    request: TicketProcessRequest,
    api_key: Optional[str] = Depends(get_current_api_key),
    _: None = Depends(enforce_rate_limit),
):
    """Process multiple tickets at once."""
    from app.agent.handler import ProcessingResult
    results = []
    for tid in request.ticket_ids:
        result: ProcessingResult = await run_in_threadpool(process_ticket, tid)
        results.append(TicketProcessResult(
            ticket_id=result.ticket_id,
            success=result.success,
            kb_matches=result.kb_matches,
            assigned=result.assigned,
            error=result.error,
        ))
    return BatchProcessResponse(processed=len(results), results=results)


@app.post("/kb/sync", response_model=KBHSSyncResponse, tags=["Knowledge Base"])
async def sync_kb_endpoint(
    api_key: Optional[str] = Depends(get_current_api_key),
    _: None = Depends(enforce_rate_limit),
):
    """Manually trigger KB sync from Google Sheets."""
    try:
        count = await run_in_threadpool(sync_kb)
        return KBHSSyncResponse(
            success=True,
            entries_processed=count,
            message=f"Synced {count} entries",
        )
    except Exception as e:
        logger.exception("KB sync failed")
        return KBHSSyncResponse(
            success=False,
            entries_processed=0,
            message=str(e),
        )


@app.get("/kb/search", response_model=list[KBMatchResponse], tags=["Knowledge Base"])
async def search_kb_endpoint(
    q: str = Query(..., min_length=1, max_length=1000, description="Search query"),
    top_k: int = Query(default=3, ge=1, le=20),
    threshold: float = Query(default=0.30, ge=0.0, le=1.0),
    api_key: Optional[str] = Depends(get_current_api_key),
    _: None = Depends(enforce_rate_limit),
):
    """Search KB directly (testing)."""
    from app.security import sanitize_input
    safe_query = sanitize_input(q, max_length=1000)
    matches = await run_in_threadpool(search_kb, safe_query, top_k, threshold)
    return [
        KBMatchResponse(entry=m.entry, score=m.score)
        for m in matches
    ]


@app.post("/drift/check", tags=["Drift Detection"])
async def drift_check_endpoint(
    api_key: Optional[str] = Depends(get_current_api_key),
    _: None = Depends(enforce_rate_limit),
):
    """Manually trigger drift check."""
    import threading
    thread = threading.Thread(target=run_drift_check)
    thread.start()
    return JSONResponse({"status": "queued"})


@app.get("/drift/suggestions", response_model=list[DriftSuggestionResponse], tags=["Drift Detection"])
async def get_drift_suggestions(
    status: str = Query(default="pending", pattern="^(pending|approved|rejected)$"),
    limit: int = Query(default=50, ge=1, le=200),
    api_key: Optional[str] = Depends(get_current_api_key),
    _: None = Depends(enforce_rate_limit),
):
    """Get pending drift suggestions for review."""
    from app.database import KBSuggestion

    def _get_suggestions():
        with get_session() as session:
            stmt = select(KBSuggestion).where(KBSuggestion.status == status).limit(limit)
            result = session.execute(stmt)
            return result.scalars().all()

    suggestions = await run_in_threadpool(_get_suggestions)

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


@app.post("/drift/suggestions/{suggestion_id}/approve", response_model=DriftApproveResponse, tags=["Drift Detection"])
async def approve_suggestion(
    suggestion_id: int,
    request: DriftApproveRequest,
    api_key: Optional[str] = Depends(get_current_api_key),
    _: None = Depends(enforce_rate_limit),
):
    """Approve a drift suggestion and add to KB (placeholder)."""
    from app.database import KBSuggestion

    def _approve():
        with get_session() as session:
            stmt = select(KBSuggestion).where(KBSuggestion.id == suggestion_id)
            result = session.execute(stmt)
            suggestion = result.scalar_one_or_none()

            if not suggestion:
                raise HTTPException(status_code=404, detail="Suggestion not found")

            suggestion.status = "approved"
            suggestion.reviewed_by = request.reviewer
            suggestion.reviewed_at = "NOW()"
            session.commit()
            return suggestion

    await run_in_threadpool(_approve)

    return DriftApproveResponse(
        status="approved",
        message="Suggestion approved (KB update not yet implemented)",
    )


@app.get("/odoo/test", response_model=OdooTestResponse, tags=["Odoo"])
async def test_odoo_connection(
    api_key: Optional[str] = Depends(get_current_api_key),
    _: None = Depends(enforce_rate_limit),
):
    """Test Odoo connection and fetch a sample ticket."""
    def _test():
        try:
            odoo = OdooClient.from_env()
            tickets = odoo.search_tickets([], limit=1)
            odoo.close()
            return OdooTestResponse(
                status="connected",
                sample_ticket=tickets[0] if tickets else None,
            )
        except Exception as e:
            return OdooTestResponse(status="failed", error=str(e))

    return await run_in_threadpool(_test)


@app.get("/odoo/poll-test", response_model=PollTestResponse, tags=["Odoo"])
async def test_poll(
    api_key: Optional[str] = Depends(get_current_api_key),
    _: None = Depends(enforce_rate_limit),
):
    """Test polling by fetching recent tickets."""
    def _test_poll():
        try:
            odoo = OdooClient.from_env()
            from datetime import datetime, timedelta
            since = datetime.utcnow() - timedelta(hours=24)
            since_str = since.strftime("%Y-%m-%d %H:%M:%S")
            tickets = odoo.get_new_tickets(since_str, limit=5)
            odoo.close()
            return PollTestResponse(
                status="ok",
                tickets_found=len(tickets),
                tickets=tickets,
            )
        except Exception as e:
            return PollTestResponse(status="failed", error=str(e), tickets_found=0, tickets=[])

    return await run_in_threadpool(_test_poll)


@app.get("/poller/status", response_model=PollerStatusResponse, tags=["Poller"])
async def poller_status(
    api_key: Optional[str] = Depends(get_current_api_key),
    _: None = Depends(enforce_rate_limit),
):
    """Get poller status and statistics."""
    return PollerStatusResponse(**get_poller().get_stats())


@app.post("/poller/start", response_model=PollerStatusResponse, tags=["Poller"])
async def poller_start(
    api_key: Optional[str] = Depends(get_current_api_key),
    _: None = Depends(enforce_rate_limit),
):
    """Manually start the poller."""
    start_poller()
    return PollerStatusResponse(**get_poller().get_stats())


@app.post("/poller/stop", tags=["Poller"])
async def poller_stop(
    api_key: Optional[str] = Depends(get_current_api_key),
    _: None = Depends(enforce_rate_limit),
):
    """Manually stop the poller."""
    stop_poller()
    return JSONResponse({"status": "stopped"})


@app.get("/", response_model=RootResponse, tags=["Root"])
async def root(
    _: None = Depends(enforce_rate_limit),
):
    """Root endpoint with API information."""
    return RootResponse(
        name="Odoo Helpdesk AI Agent",
        version="0.1.0",
        mode="polling" if settings.polling_enabled else "manual",
        framework="FastAPI",
        endpoints={
            "health": "GET /health",
            "poller": "GET /poller/status",
            "manual_process": "POST /tickets/{id}/process",
            "batch_process": "POST /tickets/batch-process",
            "kb_sync": "POST /kb/sync",
            "kb_search": "GET /kb/search?q=...",
            "drift_check": "POST /drift/check",
            "drift_suggestions": "GET /drift/suggestions",
            "odoo_test": "GET /odoo/test",
            "poll_test": "GET /odoo/poll-test",
            "docs": "GET /docs",
            "openapi": "GET /openapi.json",
        },
    )


# ==================== Error Handlers ====================

@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    """Custom HTTP exception handler with request ID."""
    request_id = request.headers.get("X-Request-ID", "unknown")
    return JSONResponse(
        status_code=exc.status_code,
        content=ErrorResponse(
            detail=exc.detail,
            error_code=f"HTTP_{exc.status_code}",
            request_id=request_id,
        ).model_dump(),
    )


@app.exception_handler(Exception)
async def generic_exception_handler(request: Request, exc: Exception):
    """Generic exception handler."""
    logger.exception(f"Unhandled exception: {exc}")
    request_id = request.headers.get("X-Request-ID", "unknown")
    return JSONResponse(
        status_code=500,
        content=ErrorResponse(
            detail="Internal server error",
            error_code="INTERNAL_ERROR",
            request_id=request_id,
        ).model_dump(),
    )


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "app.main:app",
        host=settings.app_host,
        port=settings.app_port,
        reload=settings.is_local,
    )