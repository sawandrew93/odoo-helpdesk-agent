# tests/test_agent_flow.py
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from app.agent.responder import generate_log_note, generate_draft_note
from app.agent.router import route_ticket, ROUTING_RULES
from app.config import settings
from app.kb.models import KBEntry, KBMatch
from app.odoo_client import OdooTicket


def test_generate_log_note_with_matches():
    ticket = OdooTicket(
        id=1,
        name="TEST-001",
        description="Password reset not working",
        partner_id=None,
        team_id=None,
        user_id=None,
        stage_id=None,
        priority="1",
        tag_ids=[],
        create_date="",
        write_date="",
        message_ids=[],
    )
    entry = KBEntry(
        id="KB-001",
        title="Password reset email not received",
        problem="User reports no reset email",
        solution="Check spam folder and resend",
        category="account_access",
    )
    matches = [KBMatch(entry=entry, score=0.92)]

    note = generate_log_note(ticket, matches)
    assert "[AI Agent]" in note
    assert "KB-001" in note
    assert "Check spam folder" in note
    assert "92%" in note


def test_generate_draft_note_no_matches():
    ticket = OdooTicket(
        id=1,
        name="TEST-001",
        description="Unique issue",
        partner_id=None,
        team_id=None,
        user_id=None,
        stage_id=None,
        priority="1",
        tag_ids=[],
        create_date="",
        write_date="",
        message_ids=[],
    )

    note = generate_draft_note(ticket)
    assert "[AI Agent]" in note
    assert "No similar ticket found" in note
    assert "TEST-001" in note


def test_route_ticket_kb_category():
    """Test routing via KB category (procurement module)."""
    entry = KBEntry(
        id="KB-001",
        title="Test",
        problem="Test",
        solution="Test",
        category="procurement",
    )
    matches = [KBMatch(entry=entry, score=0.9)]

    routing = route_ticket({}, matches)
    assert routing["team"] == "SAP S/4 Hana"
    assert routing["user"] == "Louis"
    assert routing["backup"] == "Peter"
    assert routing["holiday"] == "Rashid"


def test_route_ticket_tag_fallback():
    # No KB matches, but ticket has tag matching a module
    ticket = {"tag_ids": [[1, "sales"]], "team_id": None, "user_id": None}
    matches = []

    routing = route_ticket(ticket, matches)
    assert routing["team"] == "SAP S/4 Hana"
    assert routing["user"] == "Kenny"
    assert routing["backup"] == "Kairo"
    assert routing["holiday"] == "Zul"


def test_route_ticket_default():
    ticket = {"tag_ids": [], "team_id": None, "user_id": None}
    matches = []

    routing = route_ticket(ticket, matches)
    assert routing["team"] == settings.default_assignee_team
    assert routing["user"] == settings.default_assignee_user


def test_routing_rules_complete():
    # Ensure all categories in rules have required fields
    for category, config in ROUTING_RULES.items():
        assert config.team, f"Missing team for {category}"
        assert config.primary, f"Missing primary for {category}"