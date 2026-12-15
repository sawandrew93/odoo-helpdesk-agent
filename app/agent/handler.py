# app/agent/handler.py
# Main ticket processing handler (webhook + background task)
import logging
from dataclasses import dataclass
from typing import Optional

from fastapi import BackgroundTasks

from app.config import settings
from app.database import ProcessedTicket, async_session_maker
from app.kb.models import KBMatch
from app.kb.search import search_kb
from app.odoo_client import OdooClient, OdooTicket
from app.agent.responder import generate_log_note, generate_draft_note
from app.agent.router import route_ticket, resolve_assignee_ids

logger = logging.getLogger(__name__)


@dataclass
class ProcessingResult:
    ticket_id: int
    success: bool
    kb_matches: int
    log_note_added: bool
    assigned: bool
    error: Optional[str] = None


async def process_ticket(ticket_id: int) -> ProcessingResult:
    """
    Main ticket processing pipeline:
    1. Fetch ticket from Odoo
    2. Search KB for similar issues
    3. Generate and post log note
    4. Assign to team/user
    5. Track in processed_tickets table
    """
    odoo = OdooClient.from_env()
    try:
        # Check idempotency
        async with async_session_maker() as session:
            from sqlalchemy import select
            existing = await session.execute(
                select(ProcessedTicket).where(ProcessedTicket.ticket_id == ticket_id)
            )
            if existing.scalar_one_or_none():
                logger.info(f"Ticket {ticket_id} already processed, skipping")
                return ProcessingResult(ticket_id, True, 0, False, False, "already processed")

        # 1. Fetch ticket
        ticket = await odoo.get_ticket(ticket_id)
        logger.info(f"Processing ticket {ticket_id}: {ticket.name}")

        # 2. Search KB
        query_text = f"{ticket.name}\n{ticket.description}"
        matches = await search_kb(query_text)
        logger.info(f"Found {len(matches)} KB matches for ticket {ticket_id}")

        # 3. Generate and post log note
        if matches:
            log_note = generate_log_note(ticket, matches)
        else:
            log_note = generate_draft_note(ticket)

        await odoo.add_log_note(ticket_id, log_note)
        log_note_added = True
        logger.info(f"Added log note to ticket {ticket_id}")

        # 4. Assign ticket
        routing = route_ticket(
            {"tag_ids": ticket.tag_ids, "team_id": ticket.team_id, "user_id": ticket.user_id},
            matches,
        )
        team_id, user_id = await resolve_assignee_ids(odoo, routing)
        
        assigned = False
        if team_id or user_id:
            await odoo.assign_ticket(ticket_id, user_id=user_id, team_id=team_id)
            assigned = True
            logger.info(f"Assigned ticket {ticket_id} to team={team_id}, user={user_id}")

        # 5. Track processed ticket
        async with async_session_maker() as session:
            pt = ProcessedTicket(
                ticket_id=ticket_id,
                odoo_ticket_key=ticket.name,
                kb_matches=[m.to_dict() for m in matches],
                log_note_added=log_note_added,
                assigned_to=f"team:{team_id},user:{user_id}" if assigned else None,
            )
            session.add(pt)
            await session.commit()

        return ProcessingResult(
            ticket_id=ticket_id,
            success=True,
            kb_matches=len(matches),
            log_note_added=log_note_added,
            assigned=assigned,
        )

    except Exception as e:
        logger.exception(f"Failed to process ticket {ticket_id}")
        return ProcessingResult(ticket_id, False, 0, False, False, str(e))

    finally:
        await odoo.close()


async def handle_webhook(payload: dict, background: BackgroundTasks) -> dict:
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
    background.add_task(process_ticket, ticket_id)
    return {"status": "queued", "ticket_id": ticket_id}