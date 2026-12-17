#!/usr/bin/env python3
"""
Test script: Create a helpdesk ticket in Odoo and process it through the AI agent.
Run: python test_create_ticket.py
"""
import json
import logging
import sys
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)


def create_test_ticket():
    """Create a test ticket in Odoo via JSON-RPC."""
    import httpx

    from app.config import settings

    client = httpx.Client(
        timeout=30.0,
        headers={
            "Authorization": f"bearer {settings.odoo_api_key}",
            "Content-Type": "application/json",
        },
    )

    api_base = f"{settings.odoo_url.rstrip('/')}/json/2"

    # Helper to handle both response formats: {"result": [...]} or [...] directly
    def parse_odoo_response(resp_json):
        if isinstance(resp_json, dict):
            if "error" in resp_json:
                raise RuntimeError(f"Odoo call failed: {resp_json['error']}")
            return resp_json.get("result", resp_json)
        return resp_json

    # 1. Search for an existing helpdesk team to assign
    team_result = parse_odoo_response(client.post(
        f"{api_base}/helpdesk.team/search_read",
        json={
            "domain": [],
            "fields": ["id", "name"],
            "limit": 5,
        },
    ).json())
    teams = team_result if isinstance(team_result, list) else []
    logger.info(f"Available teams: {[(t['id'], t['name']) for t in teams]}")

    # 2. Search for users
    user_result = parse_odoo_response(client.post(
        f"{api_base}/res.users/search_read",
        json={
            "domain": [],
            "fields": ["id", "login", "name"],
            "limit": 5,
        },
    ).json())
    users = user_result if isinstance(user_result, list) else []
    logger.info(f"Available users: {[(u['id'], u['login'], u['name']) for u in users]}")

    # 3. Search for stages
    stage_result = parse_odoo_response(client.post(
        f"{api_base}/helpdesk.ticket.stage/search_read",
        json={
            "domain": [],
            "fields": ["id", "name"],
            "limit": 5,
        },
    ).json())
    stages = stage_result if isinstance(stage_result, list) else []
    logger.info(f"Available stages: {[(s['id'], s['name']) for s in stages]}")

    # 4. Create the ticket
    ticket_vals = {
        "name": "Test: Password reset not working after SAP upgrade",
        "description": "Customer reports they cannot reset their password after the recent SAP S/4HANA upgrade. "
        "The reset email is not being received. This is blocking their ability to access the system.",
        "priority": "1",
    }

    # Add team_id if available
    if teams:
        ticket_vals["team_id"] = teams[0]["id"]
    if users:
        ticket_vals["user_id"] = users[0]["id"]

    # /json/2 create expects vals_list (a list of value dicts)
    create_response = client.post(
        f"{api_base}/helpdesk.ticket/create",
        json={"vals_list": [ticket_vals]},
    ).json()
    create_result = parse_odoo_response(create_response)

    if isinstance(create_result, dict) and "error" in create_result:
        logger.error(f"Failed to create ticket: {create_result['error']}")
        client.close()
        sys.exit(1)

    ticket_id = create_result[0] if isinstance(create_result, list) else create_result if isinstance(create_result, int) else None
    if ticket_id is None:
        logger.error(f"Unexpected create response: {create_result}")
        client.close()
        sys.exit(1)

    logger.info(f"Created test ticket ID: {ticket_id}")
    client.close()
    return ticket_id


def process_ticket(ticket_id: int):
    """Process the ticket through the AI agent."""
    from app.agent.handler import process_ticket

    result = process_ticket(ticket_id)
    return result


def main():
    print("=" * 60)
    print("Odoo Helpdesk AI Agent - Ticket Creation Test")
    print("=" * 60)

    # Step 1: Create ticket in Odoo
    print("\n[1/3] Creating test ticket in Odoo...")
    ticket_id = create_test_ticket()

    # Step 2: Process through AI agent
    print(f"\n[2/3] Processing ticket {ticket_id} through AI agent...")
    result = process_ticket(ticket_id)

    # Step 3: Show results
    print(f"\n[3/3] Results:")
    print(f"  Ticket ID: {result.ticket_id}")
    print(f"  Success: {result.success}")
    print(f"  KB Matches: {result.kb_matches}")
    print(f"  Log Note Added: {result.log_note_added}")
    print(f"  Assigned: {result.assigned}")
    if result.error:
        print(f"  Error: {result.error}")

    if result.success:
        print("\n✅ Ticket processed successfully!")
        print("\nNext steps:")
        print(f"  - Check ticket {ticket_id} in Odoo for the AI log note")
        print(f"  - The note should show rendered HTML (bold, line breaks, etc.)")
        print(f"  - Visit http://localhost:8001/health to verify the agent is running")
    else:
        print("\n❌ Ticket processing failed")
        sys.exit(1)


if __name__ == "__main__":
    main()
