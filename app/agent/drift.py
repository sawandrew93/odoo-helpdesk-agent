# app/agent/drift.py
# Drift detection: compare AI log note vs actual human reply
import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import List, Optional

from app.config import settings
from app.database import KBSuggestion, ProcessedTicket, async_session_maker
from app.odoo_client import OdooClient, OdooTicket

logger = logging.getLogger(__name__)


@dataclass
class DriftResult:
    significant: bool
    summary: str
    suggestion: dict


def extract_ai_note(messages: List[dict]) -> Optional[str]:
    """Find the AI agent's log note in ticket messages."""
    prefix = settings.agent_log_prefix
    for msg in messages:
        body = msg.get("body", "")
        if prefix in body:
            # Clean HTML tags
            clean = re.sub(r"<[^>]+>", "", body)
            return clean.strip()
    return None


def extract_human_replies(messages: List[dict], ai_note_date: str = None) -> List[str]:
    """Extract human replies after AI note (or all if no date)."""
    replies = []
    for msg in messages:
        body = msg.get("body", "")
        msg_type = msg.get("message_type", "")
        author = msg.get("author_id", [])
        date_str = msg.get("date", "")

        # Skip AI notes and system messages
        if settings.agent_log_prefix in body:
            continue
        if msg_type in ["notification", "system"]:
            continue
        # Skip if author is the bot user (would need bot user ID)
        
        # If we have AI note date, only take replies after
        if ai_note_date and date_str:
            try:
                msg_date = datetime.fromisoformat(date_str.replace("Z", "+00:00"))
                ai_date = datetime.fromisoformat(ai_note_date.replace("Z", "+00:00"))
                if msg_date <= ai_date:
                    continue
            except Exception:
                pass

        clean = re.sub(r"<[^>]+>", "", body).strip()
        if clean:
            replies.append(clean)

    return replies


async def llm_compare(ai_note: str, human_replies: List[str]) -> DriftResult:
    """
    Compare AI suggestion vs human response using LLM.
    Returns drift detection result.
    """
    # For local dev without LLM API, use heuristic
    if not human_replies:
        return DriftResult(
            significant=False,
            summary="No human replies found after AI note",
            suggestion={},
        )

    # Heuristic: check if human reply contains key terms from AI solution
    # In production, replace with actual LLM call (OpenAI/Anthropic/local)
    combined_reply = " ".join(human_replies).lower()
    
    # Simple keyword overlap check
    ai_keywords = set(re.findall(r"\b\w{4,}\b", ai_note.lower()))
    reply_keywords = set(re.findall(r"\b\w{4,}\b", combined_reply))
    overlap = len(ai_keywords & reply_keywords) / max(len(ai_keywords), 1)

    if overlap < 0.3:  # Low overlap = potential drift
        return DriftResult(
            significant=True,
            summary=f"Low keyword overlap ({overlap:.0%}) between AI suggestion and human response",
            suggestion={
                "title": "Drift detected - review needed",
                "problem": "AI suggestion differed from actual resolution",
                "solution": f"AI suggested: {ai_note[:200]}...\nHuman replied: {combined_reply[:200]}...",
                "category": "drift_review",
                "tags": ["drift", "review"],
            },
        )

    return DriftResult(
        significant=False,
        summary=f"Good alignment (overlap: {overlap:.0%})",
        suggestion={},
    )


# Production LLM version (uncomment and add openai/anthropic to requirements)
# async def llm_compare(ai_note: str, human_replies: List[str]) -> DriftResult:
#     from openai import AsyncOpenAI
#     client = AsyncOpenAI()
#     
#     prompt = f"""
#     Compare the AI agent's suggested solution with the actual human response.
#     
#     AI Suggestion:
#     {ai_note}
#     
#     Human Response(s):
#     {chr(10).join(human_replies)}
#     
#     Did the human resolve the ticket differently than the AI suggested?
#     Return JSON: {{"significant": bool, "summary": str, "suggestion": {{"title", "problem", "solution", "category", "tags"}}}}
#     """
#     response = await client.chat.completions.create(
#         model="gpt-4o-mini",
#         messages=[{"role": "user", "content": prompt}],
#         response_format={"type": "json_object"},
#         temperature=0.1,
#     )
#     return DriftResult(**json.loads(response.choices[0].message.content))


async def check_drift_for_ticket(odoo: OdooClient, ticket: OdooTicket) -> Optional[DriftResult]:
    """Check drift for a single closed ticket."""
    ai_note = extract_ai_note(ticket.message_ids)
    if not ai_note:
        return None

    # Find AI note date for filtering replies after
    ai_note_date = None
    for msg in ticket.message_ids:
        if settings.agent_log_prefix in msg.get("body", ""):
            ai_note_date = msg.get("date")
            break

    human_replies = extract_human_replies(ticket.message_ids, ai_note_date)
    return await llm_compare(ai_note, human_replies)


async def run_drift_check() -> int:
    """Main drift check job: find recently closed tickets with AI notes."""
    logger.info("Starting drift check...")

    odoo = OdooClient.from_env()
    try:
        # Find tickets closed in last N hours that have AI notes
        since = datetime.utcnow() - timedelta(hours=settings.drift_check_hours)
        since_str = since.strftime("%Y-%m-%d %H:%M:%S")

        domain = [
            ["stage_id.closed", "=", True],
            ["write_date", ">=", since_str],
        ]
        tickets_data = await odoo.search_tickets(domain, limit=200)

        suggestions_created = 0

        for t_data in tickets_data:
            # Check if already processed for drift
            async with async_session_maker() as session:
                from sqlalchemy import select
                existing = await session.execute(
                    select(ProcessedTicket).where(ProcessedTicket.ticket_id == t_data["id"])
                )
                pt = existing.scalar_one_or_none()
                if pt and pt.drift_checked:
                    continue

            # Fetch full ticket with messages
            ticket = await odoo.get_ticket(t_data["id"])
            drift = await check_drift_for_ticket(odoo, ticket)

            if drift and drift.significant:
                # Save suggestion
                async with async_session_maker() as session:
                    suggestion = KBSuggestion(
                        ticket_id=ticket.id,
                        ticket_title=ticket.name,
                        ai_log_note=extract_ai_note(ticket.message_ids) or "",
                        human_reply="\n---\n".join(extract_human_replies(ticket.message_ids)),
                        drift_summary=drift.summary,
                        suggested_kb_entry=drift.suggestion,
                        status="pending",
                    )
                    session.add(suggestion)
                    
                    # Update processed ticket
                    if pt:
                        pt.drift_checked = True
                    else:
                        pt = ProcessedTicket(ticket_id=ticket.id, drift_checked=True)
                        session.add(pt)
                    await session.commit()
                    
                suggestions_created += 1
                logger.info(f"Drift detected for ticket {ticket.id}: {drift.summary}")

        logger.info(f"Drift check completed: {suggestions_created} suggestions created")
        return suggestions_created

    finally:
        await odoo.close()


async def main():
    """CLI entry point."""
    import sys
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        count = await run_drift_check()
        logger.info(f"Drift check completed: {count} suggestions created")
    except Exception as e:
        logger.exception("Drift check failed")
        sys.exit(1)


if __name__ == "__main__":
    import asyncio
    asyncio.run(main())