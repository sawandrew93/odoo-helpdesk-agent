# app/agent/handler.py
# Main ticket processing handler (webhook + background task)
import logging
import threading
from dataclasses import dataclass
from typing import Optional, Any

from app.config import settings
from app.agent.pipeline import TicketPipeline

logger = logging.getLogger(__name__)


@dataclass
class ProcessingResult:
    ticket_id: int
    success: bool
    kb_matches: int
    log_note_added: bool
    assigned: bool
    error: Optional[str] = None


class BackgroundTasks:
    """Simple background task replacement for FastAPI's BackgroundTasks."""

    def __init__(self):
        self._tasks = []

    def add_task(self, func: callable, *args: Any, **kwargs: Any) -> None:
        """Add a task to run in background thread."""

        def run_task():
            try:
                func(*args, **kwargs)
            except Exception as e:
                logger.exception(f"Background task failed: {e}")

        thread = threading.Thread(target=run_task, daemon=True)
        thread.start()
        self._tasks.append(thread)


def process_ticket(ticket_id: int) -> ProcessingResult:
    """
    Process ticket through the pipeline.
    This is a thin wrapper for backward compatibility.
    """
    pipeline = TicketPipeline()
    return pipeline.run(ticket_id)


def handle_webhook(payload: dict, api_key: Optional[str] = None, background: Optional[BackgroundTasks] = None) -> dict:
    """
    Webhook entry point for Odoo helpdesk.ticket create/write.
    Odoo webhook payload format varies; adapt as needed.
    """
    # Extract ticket ID from various possible payload formats
    ticket_id = None
    if isinstance(payload, dict):
        # Direct: {"id": 123, ...}
        ticket_id = payload.get("id")
        # Nested: {"data": {"id": 123}}
        if ticket_id is None:
            ticket_id = payload.get("data", {}).get("id")
        # Odoo webhook: {"model": "helpdesk.ticket", "ids": [123], ...}
        if ticket_id is None and payload.get("model") == "helpdesk.ticket":
            ids = payload.get("ids", [])
            if ids:
                ticket_id = ids[0]

    if ticket_id is None:
        logger.warning(f"Could not extract ticket_id from payload: {payload}")
        return {"status": "ignored", "reason": "no ticket_id"}

    # Queue background processing
    if background is None:
        background = BackgroundTasks()
    background.add_task(process_ticket, ticket_id)
    return {"status": "queued", "ticket_id": ticket_id}