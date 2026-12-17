# app/odoo_client.py
# Odoo JSON-RPC client using /json/2 endpoint with Bearer token auth (no username needed)
import json
import logging
from dataclasses import dataclass
from typing import Any, Optional

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from app.config import settings

logger = logging.getLogger(__name__)


@dataclass
class OdooTicket:
    id: int
    name: str
    description: str
    partner_id: tuple[int, str] | None
    team_id: tuple[int, str] | None
    user_id: tuple[int, str] | None
    stage_id: tuple[int, str] | None
    priority: str
    tag_ids: list[tuple[int, str]]
    create_date: str
    write_date: str
    message_ids: list[dict]  # mail.messages


class OdooClient:
    """JSON-RPC client for Odoo using /json/2 endpoint with Bearer token auth.
    
    Works with Odoo SaaS v20 (and v19). No username needed - just API key.
    """

    def __init__(
        self,
        url: str | None = None,
        db: str | None = None,
        username: str | None = None,
        api_key: str | None = None,
    ):
        base_url = (url or settings.odoo_url).rstrip("/")
        # Use /json/2 endpoint for bearer token auth
        self.api_base = f"{base_url}/json/2"
        self.db = db or settings.odoo_db
        self.api_key = api_key or settings.odoo_api_key
        self._client = httpx.Client(timeout=30.0, headers={
            "Authorization": f"bearer {self.api_key}",
            "Content-Type": "application/json",
        })

    @classmethod
    def from_env(cls) -> "OdooClient":
        return cls()

    @retry(
        wait=wait_exponential(multiplier=1, min=1, max=10),
        stop=stop_after_attempt(3),
    )
    def _call(self, model: str, method: str, **payload) -> Any:
        """Call Odoo model method via /json/2 endpoint."""
        # Remove None values from payload
        clean_payload = {k: v for k, v in payload.items() if v is not None}
        
        resp = self._client.post(
            f"{self.api_base}/{model}/{method}",
            json=clean_payload,
        )
        resp.raise_for_status()
        result = resp.json()
        # Handle both response formats: {"result": [...]} or [...] directly
        if isinstance(result, dict):
            if "error" in result:
                raise RuntimeError(f"Odoo call failed: {result['error']}")
            return result.get("result", result)
        return result

    # ==================== Ticket Operations ====================

    def get_ticket(self, ticket_id: int) -> OdooTicket:
        """Fetch ticket with all fields needed for processing."""
        fields = [
            "id", "name", "description", "partner_id", "team_id", "user_id",
            "stage_id", "priority", "tag_ids", "create_date", "write_date"
        ]
        result = self._call("helpdesk.ticket", "search_read",
            domain=[["id", "=", ticket_id]],
            fields=fields,
            limit=1
        )
        if not result:
            raise ValueError(f"Ticket {ticket_id} not found")
        data = result[0]
        # Fetch messages separately for full body
        messages = self.get_ticket_messages(ticket_id)
        data["message_ids"] = messages
        return OdooTicket(**data)

    def get_ticket_messages(self, ticket_id: int) -> list[dict]:
        """Fetch mail.messages for a ticket."""
        domain = [
            ["model", "=", "helpdesk.ticket"],
            ["res_id", "=", ticket_id],
            ["message_type", "in", ["comment", "email"]],
        ]
        fields = ["id", "body", "author_id", "email_from", "date", "subtype_id", "message_type"]
        return self._call("mail.message", "search_read",
            domain=domain,
            fields=fields,
            order="date asc"
        )

    def add_log_note(self, ticket_id: int, body: str, author_id: int | None = None) -> int:
        """Add an internal log note (comment) to ticket with HTML support."""
        payload = {
            "ids": [ticket_id],
            "body": body,
            "body_is_html": True,
            "message_type": "comment",
            "subtype_xmlid": "mail.mt_note",
        }
        if author_id is not None:
            payload["author_id"] = author_id
        return self._call("helpdesk.ticket", "message_post", **payload)

    def assign_ticket(self, ticket_id: int, user_id: int | None = None, team_id: int | None = None) -> bool:
        """Assign ticket to user and/or team."""
        vals = {}
        if user_id:
            vals["user_id"] = user_id
        if team_id:
            vals["team_id"] = team_id
        if not vals:
            return False
        self._call("helpdesk.ticket", "write",
            ids=[ticket_id],
            vals=vals
        )
        return True

    def get_user_id(self, login: str) -> int | None:
        """Get user ID by login email."""
        result = self._call("res.users", "search_read",
            domain=[["login", "=", login]],
            fields=["id"],
            limit=1
        )
        return result[0]["id"] if result else None

    def get_team_id(self, name: str) -> int | None:
        """Get helpdesk team ID by name."""
        result = self._call("helpdesk.team", "search_read",
            domain=[["name", "=", name]],
            fields=["id"],
            limit=1
        )
        return result[0]["id"] if result else None

    def search_tickets(self, domain: list, fields: list | None = None, limit: int = 100) -> list[dict]:
        """Search tickets with domain."""
        fields = fields or ["id", "name", "stage_id", "write_date", "message_ids"]
        return self._call("helpdesk.ticket", "search_read",
            domain=domain,
            fields=fields,
            limit=limit
        )

    def get_ticket_by_key(self, key: str) -> OdooTicket | None:
        """Find ticket by custom key (if you add one) or name."""
        result = self._call("helpdesk.ticket", "search_read",
            domain=[["name", "=", key]],
            fields=["id"],
            limit=1
        )
        if result:
            return self.get_ticket(result[0]["id"])
        return None

    # ==================== Polling Support ====================

    def get_new_tickets(self, since_write_date: str, limit: int = None) -> list[dict]:
        """Get tickets created/updated since a given timestamp.
        
        Args:
            since_write_date: ISO format datetime string (e.g., "2024-01-15 10:30:00")
            limit: Max tickets to return
        
        Returns:
            List of ticket dicts with basic fields
        """
        domain = [
            ["write_date", ">=", since_write_date],
        ]
        fields = ["id", "name", "description", "stage_id", "team_id", "user_id", "tag_ids", "write_date", "create_date"]
        return self._call("helpdesk.ticket", "search_read",
            domain=domain,
            fields=fields,
            limit=limit or settings.polling_batch_size,
            order="write_date asc"
        )

    def close(self):
        self._client.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()