# app/starlette_app.py
# Minimal Starlette-based API (avoids FastAPI/pydantic v2 issues)
import logging
from typing import Callable, Awaitable

from sqlalchemy import text

from starlette.applications import Starlette
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.requests import Request
from starlette.status import HTTP_404_NOT_FOUND, HTTP_500_INTERNAL_SERVER_ERROR

from app.config import settings
from app.database import init_db, close_db, session_maker
from app.agent.handler import process_ticket, handle_webhook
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


# ==================== Startup/Shutdown Events ====================

async def startup():
    """Application startup."""
    logger.info("Starting Odoo Helpdesk Agent (Starlette)...")
    init_db()

    # Verify connections
    try:
        with session_maker() as session:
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


async def shutdown():
    """Application shutdown."""
    logger.info("Shutting down...")
    stop_poller()
    close_db()


# ==================== Route Handlers ====================

async def health_check(request: Request):
    db_ok = False
    vector_ok = False
    try:
        with session_maker() as session:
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

    return JSONResponse({
        "status": "healthy" if db_ok and vector_ok else "degraded",
        "environment": settings.environment,
        "vector_backend": settings.vector_backend,
        "database_connected": db_ok,
        "vector_db_connected": vector_ok,
        "poller": poller_stats,
    })


async def ticket_webhook(request: Request):
    """Receive Odoo helpdesk.ticket webhook (create/write)."""
    payload = await request.json()
    result = handle_webhook(payload, None)
    return JSONResponse(result)


async def process_ticket_manual(request: Request):
    """Manually trigger processing for a ticket (testing)."""
    ticket_id = int(request.path_params["ticket_id"])
    result = process_ticket(ticket_id)
    return JSONResponse({
        "ticket_id": result.ticket_id,
        "success": result.success,
        "kb_matches": result.kb_matches,
        "log_note_added": result.log_note_added,
        "assigned": result.assigned,
        "error": result.error,
    })


async def batch_process_tickets(request: Request):
    """Process multiple tickets at once."""
    data = await request.json()
    ticket_ids = data.get("ticket_ids", [])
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
    return JSONResponse({"processed": len(results), "results": results})


async def sync_kb_endpoint(request: Request):
    """Manually trigger KB sync from Google Sheets."""
    try:
        count = sync_kb()
        return JSONResponse({"success": True, "entries_processed": count, "message": f"Synced {count} entries"})
    except Exception as e:
        logger.exception("KB sync failed")
        return JSONResponse({"success": False, "entries_processed": 0, "message": str(e)}, status_code=500)


async def search_kb_endpoint(request: Request):
    """Search KB directly (testing)."""
    q = request.query_params.get("q", "")
    top_k = int(request.query_params.get("top_k", 3))
    threshold = float(request.query_params.get("threshold", 0.75))
    matches = search_kb(q, top_k=top_k, threshold=threshold)
    return JSONResponse([
        {"entry": m.entry.to_dict(), "score": m.score}
        for m in matches
    ])


async def drift_check_endpoint(request: Request):
    """Manually trigger drift check."""
    import threading
    thread = threading.Thread(target=run_drift_check)
    thread.start()
    return JSONResponse({"status": "queued"})


async def get_drift_suggestions(request: Request):
    """Get pending drift suggestions for review."""
    status = request.query_params.get("status", "pending")
    limit = int(request.query_params.get("limit", 50))
    from sqlalchemy import select
    from app.database import KBSuggestion

    with session_maker() as session:
        stmt = select(KBSuggestion).where(KBSuggestion.status == status).limit(limit)
        result = session.execute(stmt)
        suggestions = result.scalars().all()

    return JSONResponse([
        {
            "id": s.id,
            "ticket_id": s.ticket_id,
            "ticket_title": s.ticket_title,
            "ai_log_note": s.ai_log_note,
            "human_reply": s.human_reply,
            "drift_summary": s.drift_summary,
            "suggested_kb_entry": s.suggested_kb_entry,
            "status": s.status,
            "created_at": s.created_at.isoformat() if s.created_at else "",
            "reviewed_at": s.reviewed_at.isoformat() if s.reviewed_at else None,
            "reviewed_by": s.reviewed_by,
        }
        for s in suggestions
    ])


async def approve_suggestion(request: Request):
    """Approve a drift suggestion and add to KB (placeholder)."""
    suggestion_id = int(request.path_params["suggestion_id"])
    data = await request.json()
    reviewer = data.get("reviewer", "unknown")

    from sqlalchemy import select
    from app.database import KBSuggestion

    with session_maker() as session:
        stmt = select(KBSuggestion).where(KBSuggestion.id == suggestion_id)
        result = session.execute(stmt)
        suggestion = result.scalar_one_or_none()

        if not suggestion:
            return JSONResponse({"error": "Suggestion not found"}, status_code=404)

        suggestion.status = "approved"
        suggestion.reviewed_by = reviewer
        suggestion.reviewed_at = "NOW()"
        session.commit()

    return JSONResponse({"status": "approved", "message": "Suggestion approved (KB update not yet implemented)"})


async def test_odoo_connection(request: Request):
    """Test Odoo connection and fetch a sample ticket."""
    try:
        odoo = OdooClient.from_env()
        tickets = odoo.search_tickets([], limit=1)
        odoo.close()
        return JSONResponse({"status": "connected", "sample_ticket": tickets[0] if tickets else None})
    except Exception as e:
        return JSONResponse({"status": "failed", "error": str(e)})


async def test_poll(request: Request):
    """Test polling by fetching recent tickets."""
    try:
        odoo = OdooClient.from_env()
        from datetime import datetime, timedelta
        since = datetime.utcnow() - timedelta(hours=24)
        since_str = since.strftime("%Y-%m-%d %H:%M:%S")
        tickets = odoo.get_new_tickets(since_str, limit=5)
        odoo.close()
        return JSONResponse({"status": "ok", "tickets_found": len(tickets), "tickets": tickets})
    except Exception as e:
        return JSONResponse({"status": "failed", "error": str(e)})


async def poller_status(request: Request):
    """Get poller status and statistics."""
    return JSONResponse(get_poller().get_stats())


async def poller_start(request: Request):
    """Manually start the poller."""
    start_poller()
    return JSONResponse({"status": "started", "stats": get_poller().get_stats()})


async def poller_stop(request: Request):
    """Manually stop the poller."""
    stop_poller()
    return JSONResponse({"status": "stopped"})


async def root(request: Request):
    return JSONResponse({
        "name": "Odoo Helpdesk AI Agent",
        "version": "0.1.0",
        "mode": "polling" if settings.polling_enabled else "manual",
        "framework": "Starlette",
        "endpoints": {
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
        }
    })


# ==================== Create App ====================

routes = [
    Route("/", root, methods=["GET"]),
    Route("/health", health_check, methods=["GET"]),
    Route("/webhook/ticket", ticket_webhook, methods=["POST"]),
    Route("/tickets/{ticket_id:int}/process", process_ticket_manual, methods=["POST"]),
    Route("/tickets/batch-process", batch_process_tickets, methods=["POST"]),
    Route("/kb/sync", sync_kb_endpoint, methods=["POST"]),
    Route("/kb/search", search_kb_endpoint, methods=["GET"]),
    Route("/drift/check", drift_check_endpoint, methods=["POST"]),
    Route("/drift/suggestions", get_drift_suggestions, methods=["GET"]),
    Route("/drift/suggestions/{suggestion_id:int}/approve", approve_suggestion, methods=["POST"]),
    Route("/odoo/test", test_odoo_connection, methods=["GET"]),
    Route("/odoo/poll-test", test_poll, methods=["GET"]),
    Route("/poller/status", poller_status, methods=["GET"]),
    Route("/poller/start", poller_start, methods=["POST"]),
    Route("/poller/stop", poller_stop, methods=["POST"]),
]

app = Starlette(
    debug=settings.is_local,
    routes=routes,
    on_startup=[startup],
    on_shutdown=[shutdown],
)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# For uvicorn to find the app
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "app.starlette_app:app",
        host=settings.app_host,
        port=settings.app_port,
        reload=settings.is_local,
    )