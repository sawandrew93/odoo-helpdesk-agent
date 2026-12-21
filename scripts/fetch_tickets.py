#!/usr/bin/env python3
"""
Fetch helpdesk tickets from Odoo and export to CSV for KB extraction.

Uses Odoo JSON-RPC /json/2 endpoint with Bearer token authentication
(API key only — no username needed). Works with Odoo v19 and v20.

Usage:
    python scripts/fetch_tickets.py                          # interactive mode
    python scripts/fetch_tickets.py --limit 50               # non-interactive, latest N tickets
    python scripts/fetch_tickets.py --since 2026-01-01       # tickets since date
    python scripts/fetch_tickets.py --output tickets.csv     # custom output filename
    python scripts/fetch_tickets.py --assignee-id 42         # filter by assignee
    python scripts/fetch_tickets.py --team-id 5              # filter by team

Output CSV columns match scripts/csv_to_kb.py input:
    Ticket Number, Ticket Name, Customer, Assignee, Team, Description, Log Notes
"""

import argparse
import csv
import html
import os
import re
import sys
from datetime import datetime, timedelta

from dotenv import load_dotenv
import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

load_dotenv()

ODOO_URL = os.getenv("ODOO_URL")
ODOO_DB = os.getenv("ODOO_DB")
ODOO_API_KEY = os.getenv("ODOO_API_KEY")
ODOO_TIMEOUT = int(os.getenv("ODOO_TIMEOUT", "60"))

if not ODOO_URL or not ODOO_DB or not ODOO_API_KEY:
    print("❌ Missing required env vars: ODOO_URL, ODOO_DB, ODOO_API_KEY")
    print("   Copy .env.example to .env and fill in your values.")
    sys.exit(1)

BASE_URL = ODOO_URL.rstrip("/")
API_BASE = f"{BASE_URL}/json/2"

# HTTP client with Bearer token auth (Odoo v19+ /json/2 endpoint)
_client = httpx.Client(
    timeout=ODOO_TIMEOUT,
    headers={
        "Authorization": f"bearer {ODOO_API_KEY}",
        "Content-Type": "application/json",
    },
)


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=10))
def odoo_call(model: str, method: str, **payload) -> object:
    """Call Odoo model method via /json/2 endpoint with Bearer token."""
    clean_payload = {k: v for k, v in payload.items() if v is not None}
    resp = _client.post(f"{API_BASE}/{model}/{method}", json=clean_payload)
    resp.raise_for_status()
    result = resp.json()
    if isinstance(result, dict):
        if "error" in result:
            raise RuntimeError(f"Odoo call failed: {result['error']}")
        return result.get("result", result)
    return result


def clean_html(raw_html: str) -> str:
    """Strip HTML tags and unescape entities."""
    if not raw_html:
        return ""
    text = re.sub(r"<.*?>", "", raw_html)
    return html.unescape(text).strip()


def sanitize_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", name.strip())


def fetch_records(model: str, domain: list, fields: list, limit: int = None, order: str = None):
    """Generic search_read wrapper."""
    payload = {
        "domain": domain,
        "fields": fields,
    }
    if limit is not None:
        payload["limit"] = limit
    if order:
        payload["order"] = order
    return odoo_call(model, "search_read", **payload)


def get_users():
    return fetch_records("res.users", [], ["id", "name", "login"])


def get_teams():
    return fetch_records("helpdesk.team", [], ["id", "name"])


def get_ticket_messages(ticket_id: int):
    """Fetch mail.messages (log notes) for a ticket."""
    return fetch_records(
        "mail.message",
        [
            ["model", "=", "helpdesk.ticket"],
            ["res_id", "=", ticket_id],
            ["message_type", "in", ["comment", "email"]],
        ],
        ["body", "message_type", "date"],
        order="date asc",
    )


def build_domain(args):
    """Build Odoo domain from CLI args."""
    domain = []

    if args.assignee_id:
        domain.append(["user_id", "=", args.assignee_id])
    if args.team_id:
        domain.append(["team_id", "=", args.team_id])
    if args.since:
        domain.append(["create_date", ">=", f"{args.since} 00:00:00"])
    if args.until:
        next_day = (datetime.strptime(args.until, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")
        domain.append(["create_date", "<", f"{next_day} 00:00:00"])
    if args.stage_id:
        domain.append(["stage_id", "=", args.stage_id])

    return domain


def interactive_mode(domain):
    """Prompt user for additional filters interactively."""
    print("\nAvailable Assignees:")
    for u in get_users():
        print(f"  {u['id']} - {u['name']} ({u.get('login', '')})")
    try:
        raw = input("Enter Assignee ID (blank to skip): ").strip()
        if raw:
            domain.append(["user_id", "=", int(raw)])
    except (EOFError, ValueError):
        pass

    print("\nAvailable Helpdesk Teams:")
    for t in get_teams():
        print(f"  {t['id']} - {t['name']}")
    try:
        raw = input("Enter Helpdesk Team ID (blank to skip): ").strip()
        if raw:
            domain.append(["team_id", "=", int(raw)])
    except (EOFError, ValueError):
        pass

    try:
        raw = input("Enter Start Date (YYYY-MM-DD, blank to skip): ").strip()
        if raw:
            domain.append(["create_date", ">=", f"{raw} 00:00:00"])
    except EOFError:
        pass

    try:
        raw = input("Enter End Date (YYYY-MM-DD, blank to skip): ").strip()
        if raw:
            next_day = (datetime.strptime(raw, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")
            domain.append(["create_date", "<", f"{next_day} 00:00:00"])
    except (EOFError, ValueError):
        pass

    return domain


def main():
    parser = argparse.ArgumentParser(description="Fetch Odoo helpdesk tickets to CSV")
    parser.add_argument("--output", type=str, default=None, help="Output CSV filename")
    parser.add_argument("--limit", type=int, default=None, help="Max number of tickets to fetch")
    parser.add_argument("--since", type=str, help="Fetch tickets since date (YYYY-MM-DD)")
    parser.add_argument("--until", type=str, help="Fetch tickets until date (YYYY-MM-DD)")
    parser.add_argument("--assignee-id", type=int, help="Filter by assignee user ID")
    parser.add_argument("--team-id", type=int, help="Filter by helpdesk team ID")
    parser.add_argument("--stage-id", type=int, help="Filter by stage ID")
    parser.add_argument("--interactive", action="store_true", help="Prompt for additional filters interactively")
    args = parser.parse_args()

    domain = build_domain(args)

    if args.interactive:
        domain = interactive_mode(domain)

    # Count total
    ticket_count = odoo_call("helpdesk.ticket", "search_count", domain=domain)
    print(f"Total matching helpdesk tickets: {ticket_count}")

    # Fetch users/teams for display names
    users = {u["id"]: u for u in get_users()}
    teams = {t["id"]: t for t in get_teams()}

    # Fetch tickets
    fields = ["ticket_ref", "name", "description", "partner_id", "user_id", "team_id", "message_ids", "create_date"]
    tickets = fetch_records("helpdesk.ticket", domain, fields, limit=args.limit, order="create_date desc")

    # Determine output filename
    if args.output:
        filename = args.output
    else:
        parts = ["tickets"]
        if args.assignee_id:
            parts.append(f"assignee_{sanitize_name(users.get(args.assignee_id, {}).get('name', f'id{args.assignee_id}'))}")
        if args.team_id:
            parts.append(f"team_{sanitize_name(teams.get(args.team_id, {}).get('name', f'id{args.team_id}'))}")
        if args.since or args.until:
            parts.append(f"{args.since or 'begin'}_to_{args.until or 'now'}")
        if len(parts) == 1:
            parts.append("all")
        filename = "_".join(parts) + ".csv"

    # Export to CSV
    with open(filename, "w", newline="", encoding="utf-8") as csvfile:
        writer = csv.writer(csvfile)
        writer.writerow(["Ticket Number", "Ticket Name", "Customer", "Assignee", "Team", "Description", "Log Notes"])

        for ticket in tickets:
            desc = clean_html(ticket.get("description", ""))
            ticket_id = ticket["id"]

            # Fetch log notes (messages)
            log_notes = []
            message_ids = ticket.get("message_ids", [])
            if message_ids:
                messages = get_ticket_messages(ticket_id)
                for msg in messages:
                    if msg.get("message_type") == "comment":
                        log_notes.append(clean_html(msg.get("body", "")))

            partner = ticket.get("partner_id")
            customer = partner[1] if partner and len(partner) > 1 else ""
            user = ticket.get("user_id")
            assignee = user[1] if user and len(user) > 1 else ""
            team = ticket.get("team_id")
            team_name = team[1] if team and len(team) > 1 else ""
            ticket_number = ticket.get("ticket_ref", "") or ""

            writer.writerow([
                ticket_number,
                ticket.get("name", ""),
                customer,
                assignee,
                team_name,
                desc,
                "\n".join(log_notes),
            ])

    print(f"✅ Export complete → {filename} ({len(tickets)} tickets)")


if __name__ == "__main__":
    main()
