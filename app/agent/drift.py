# app/agent/drift.py
# Drift detection: compare AI log note vs actual human reply
import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import List, Optional

from app.config import settings
from app.database import KBSuggestion, ProcessedTicket, get_sync_session
from app.odoo_client import OdooClient, OdooTicket

logger = logging.getLogger(__name__)


@dataclass
class DriftResult:
    significant: bool
    summary: str
    suggestion: dict


def extract_ai_note(messages: List[dict], api_user_id: int | None = None) -> Optional[str]:
    """Find the AI agent's log note in ticket messages.

    Identifies AI notes by:
    1. The invisible HTML comment marker <!-- AI_AGENT_NOTE --> (reliable)
    2. The author_id matching the dedicated API user (if configured)
    """
    for msg in messages:
        body = msg.get("body", "")
        author = msg.get("author_id", [])
        msg_author_id = author[0] if isinstance(author, (list, tuple)) and len(author) > 0 else None

        # Check for invisible HTML comment marker
        if "<!-- AI_AGENT_NOTE -->" in body:
            # Clean HTML tags
            clean = re.sub(r"<[^>]+>", "", body)
            return clean.strip()

        # Check if authored by the dedicated API user
        if api_user_id is not None and msg_author_id == api_user_id:
            clean = re.sub(r"<[^>]+>", "", body)
            if clean.strip():
                return clean.strip()

    return None


def extract_human_replies(messages: List[dict], ai_note_date: str = None, api_user_id: int | None = None) -> List[str]:
    """Extract human replies after AI note (or all if no date)."""
    replies = []
    for msg in messages:
        body = msg.get("body", "")
        msg_type = msg.get("message_type", "")
        author = msg.get("author_id", [])
        date_str = msg.get("date", "")

        # Skip AI notes (HTML comment marker or API user author)
        if "<!-- AI_AGENT_NOTE -->" in body:
            continue
        if api_user_id is not None:
            msg_author_id = author[0] if isinstance(author, (list, tuple)) and len(author) > 0 else None
            if msg_author_id == api_user_id:
                continue
        if msg_type in ["notification", "system"]:
            continue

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


def llm_compare(ai_note: str, human_replies: List[str]) -> DriftResult:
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
# def llm_compare(ai_note: str, human_replies: List[str]) -> DriftResult:
#     from openai import OpenAI
#     client = OpenAI()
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
#     response = client.chat.completions.create(
#         model="gpt-4o-mini",
#         messages=[{"role": "user", "content": prompt}],
#         response_format={"type": "json_object"},
#         temperature=0.1,
#     )
#     return DriftResult(**json.loads(response.choices[0].message.content))


def check_drift_for_ticket(odoo: OdooClient, ticket: OdooTicket, api_user_id: int | None = None) -> Optional[DriftResult]:
    """Check drift for a single closed ticket."""
    ai_note = extract_ai_note(ticket.message_ids, api_user_id=api_user_id)
    if not ai_note:
        return None

    # Find AI note date for filtering replies after
    ai_note_date = None
    for msg in ticket.message_ids:
        body = msg.get("body", "")
        author = msg.get("author_id", [])
        msg_author_id = author[0] if isinstance(author, (list, tuple)) and len(author) > 0 else None
        if "<!-- AI_AGENT_NOTE -->" in body or (api_user_id is not None and msg_author_id == api_user_id):
            ai_note_date = msg.get("date")
            break

    human_replies = extract_human_replies(ticket.message_ids, ai_note_date, api_user_id=api_user_id)
    return llm_compare(ai_note, human_replies)


def run_drift_check() -> int:
    """Main drift check job: find recently closed tickets with AI notes."""
    logger.info("Starting drift check...")

    odoo = OdooClient.from_env()
    try:
        # Get dedicated API user ID (if configured) for identifying AI notes
        api_user_id = None
        if settings.odoo_api_user_login:
            api_user_id = odoo.get_user_id(settings.odoo_api_user_login)

        # Find tickets closed in last N hours that have AI notes
        since = datetime.utcnow() - timedelta(hours=settings.drift_check_hours)
        since_str = since.strftime("%Y-%m-%d %H:%M:%S")

        domain = [
            ["stage_id.closed", "=", True],
            ["write_date", ">=", since_str],
        ]
        tickets_data = odoo.search_tickets(domain, limit=200)

        suggestions_created = 0

        for t_data in tickets_data:
            # Check if already processed for drift
            with get_sync_session() as session:
                from sqlalchemy import select
                existing = session.execute(
                    select(ProcessedTicket).where(ProcessedTicket.ticket_id == t_data["id"])
                )
                pt = existing.scalar_one_or_none()
                if pt and pt.drift_checked:
                    continue

            # Fetch full ticket with messages
            ticket = odoo.get_ticket(t_data["id"])
            drift = check_drift_for_ticket(odoo, ticket, api_user_id=api_user_id)

            if drift and drift.significant:
                # Save suggestion
                with get_sync_session() as session:
                    suggestion = KBSuggestion(
                        ticket_id=ticket.id,
                        ticket_title=ticket.name,
                        ai_log_note=extract_ai_note(ticket.message_ids, api_user_id=api_user_id) or "",
                        human_reply="\n---\n".join(extract_human_replies(ticket.message_ids, api_user_id=api_user_id)),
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
                    session.commit()

                suggestions_created += 1
                logger.info(f"Drift detected for ticket {ticket.id}: {drift.summary}")

        logger.info(f"Drift check completed: {suggestions_created} suggestions created")
        return suggestions_created

    finally:
        odoo.close()


def main():
    """CLI entry point."""
    import sys
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        count = run_drift_check()
        logger.info(f"Drift check completed: {count} suggestions created")
    except Exception as e:
        logger.exception("Drift check failed")
        sys.exit(1)


if __name__ == "__main__":
    main()