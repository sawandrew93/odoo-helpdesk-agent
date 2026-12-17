# app/agent/router.py
# Ticket assignment routing - using actual Odoo teams and users
from typing import Optional

from app.config import settings
from app.kb.models import KBMatch
from app.odoo_client import OdooClient


# Routing rules - using actual Odoo teams and users
# Teams available: "Customer Care" (id: 1), "Technical Team" (id: 2)
# Users available: Functional Consultant01 (sawandrew26@gmail.com), Technical Consultant01 (sawandrew93@gmail.com)
ROUTING_RULES = {
    "account_access": {"team": "Customer Care", "user": "sawandrew26@gmail.com"},
    "password_reset": {"team": "Customer Care", "user": "sawandrew26@gmail.com"},
    "billing": {"team": "Customer Care", "user": "sawandrew26@gmail.com"},
    "invoice": {"team": "Customer Care", "user": "sawandrew26@gmail.com"},
    "technical": {"team": "Technical Team", "user": "sawandrew93@gmail.com"},
    "bug": {"team": "Technical Team", "user": "sawandrew93@gmail.com"},
    "feature_request": {"team": "Technical Team", "user": "sawandrew93@gmail.com"},
    "general": {"team": "Customer Care", "user": "sawandrew26@gmail.com"},
    "default": {"team": settings.default_assignee_team, "user": settings.default_assignee_user},
}


def route_ticket(
    ticket: dict,
    matches: list[KBMatch],
) -> dict:
    """
    Determine assignee based on KB match category or ticket tags.
    Returns dict with 'team' and/or 'user' keys.
    """
    # 1. Try KB match category
    if matches:
        category = matches[0].entry.category
        if category and category in ROUTING_RULES:
            return ROUTING_RULES[category]

    # 2. Try ticket tags (Odoo helpdesk.tag)
    tags = ticket.get("tag_ids", [])
    tag_names = [tag[1].lower() for tag in tags if isinstance(tag, (list, tuple))]
    for tag in tag_names:
        if tag in ROUTING_RULES:
            return ROUTING_RULES[tag]

    # 3. Default
    return ROUTING_RULES["default"]


def resolve_assignee_ids(odoo_client: OdooClient, routing: dict) -> tuple[Optional[int], Optional[int]]:
    """Resolve team/user names to Odoo IDs."""
    team_id = None
    user_id = None

    if routing.get("team"):
        team_id = odoo_client.get_team_id(routing["team"])
    if routing.get("user"):
        user_id = odoo_client.get_user_id(routing["user"])

    return team_id, user_id