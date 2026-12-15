# app/odoo_client.py
# Odoo JSON-RPC client (compatible with v19 and v20 SaaS)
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
    """JSON-RPC client for Odoo (works with v19 and v20 SaaS)."""

    def __init__(
        self,
        url: str | None = None,
        db: str | None = None,
        username: str | None = None,
        api_key: str | None = None,
    ):
        self.url = (url or settings.odoo_url).rstrip("/")
        self.db = db or settings.odoo_db
        self.username = username or settings.odoo_username
        self.api_key = api_key or settings.odoo_api_key
        self._client = httpx.AsyncClient(timeout=30.0)
        self._uid: int | None = None

    @classmethod
    def from_env(cls) -> "OdooClient":
        return cls()

    @retry(
        wait=wait_exponential(multiplier=1, min=1, max=10),
        stop=stop_after_attempt(3),
    )
    async def _authenticate(self) -> int:
        """Authenticate and get user ID."""
        payload = {
            "jsonrpc": "2.0",
            "method": "call",
            "params": {
                "service": "common",
                "method": "authenticate",
                "args": [self.db, self.username, self.api_key, {}],
            },
            "id": 1,
        }
        resp = await self._client.post(f"{self.url}/web/session/authenticate", json=payload)
        resp.raise_for_status()
        result = resp.json()
        if "error" in result:
            raise RuntimeError(f"Odoo auth failed: {result['error']}")
        self._uid = result["result"]
        if not self._uid:
            raise RuntimeError("Odoo authentication returned False (invalid credentials)")
        logger.info(f"Authenticated as uid={self._uid}")
        return self._uid

    async def _ensure_auth(self) -> int:
        if self._uid is None:
            await self._authenticate()
        return self._uid

    @retry(
        wait=wait_exponential(multiplier=1, min=1, max=10),
        stop=stop_after_attempt(3),
    )
    async def _call_kw(
        self,
        model: str,
        method: str,
        args: list | None = None,
        kwargs: dict | None = None,
    ) -> Any:
        """Execute execute_kw on Odoo model."""
        uid = await self._ensure_auth()
        payload = {
            "jsonrpc": "2.0",
            "method": "call",
            "params": {
                "service": "object",
                "method": "execute_kw",
                "args": [self.db, uid, self.api_key, model, method, args or [], kwargs or {}],
            },
            "id": 1,
        }
        resp = await self._client.post(f"{self.url}/web/dataset/call_kw", json=payload)
        resp.raise_for_status()
        result = resp.json()
        if "error" in result:
            raise RuntimeError(f"Odoo call failed: {result['error']}")
        return result["result"]

    # ==================== Ticket Operations ====================

    async def get_ticket(self, ticket_id: int) -> OdooTicket:
        """Fetch ticket with all fields needed for processing."""
        fields = [
            "id", "name", "description", "partner_id", "team_id", "user_id",
            "stage_id", "priority", "tag_ids", "create_date", "write_date", "message_ids"
        ]
        result = await self._call_kw("helpdesk.ticket", "read", [[ticket_id]], {"fields": fields})
        if not result:
            raise ValueError(f"Ticket {ticket_id} not found")
        data = result[0]
        # Fetch messages separately for full body
        messages = await self.get_ticket_messages(ticket_id)
        data["message_ids"] = messages
        return OdooTicket(**data)

    async def get_ticket_messages(self, ticket_id: int) -> list[dict]:
        """Fetch mail.messages for a ticket."""
        domain = [
            ["model", "=", "helpdesk.ticket"],
            ["res_id", "=", ticket_id],
            ["message_type", "in", ["comment", "email"]],
        ]
        fields = ["id", "body", "author_id", "email_from", "date", "subtype_id", "message_type"]
        return await self._call_kw("mail.message", "search_read", [domain], {"fields": fields, "order": "date asc"})

    async def add_log_note(self, ticket_id: int, body: str) -> int:
        """Add an internal log note (comment) to ticket."""
        # Use message_post on helpdesk.ticket
        return await self._call_kw(
            "helpdesk.ticket",
            "message_post",
            [[ticket_id]],
            {
                "body": body,
                "message_type": "comment",
                "subtype_xmlid": "mail.mt_note",
            },
        )

    async def assign_ticket(self, ticket_id: int, user_id: int | None = None, team_id: int | None = None) -> bool:
        """Assign ticket to user and/or team."""
        vals = {}
        if user_id:
            vals["user_id"] = user_id
        if team_id:
            vals["team_id"] = team_id
        if not vals:
            return False
        await self._call_kw("helpdesk.ticket", "write", [[ticket_id], vals])
        return True

    async def get_user_id(self, login: str) -> int | None:
        """Get user ID by login email."""
        result = await self._call_kw("res.users", "search_read", [[["login", "=", login]]], {"fields": ["id"], "limit": 1})
        return result[0]["id"] if result else None

    async def get_team_id(self, name: str) -> int | None:
        """Get helpdesk team ID by name."""
        result = await self._call_kw("helpdesk.team", "search_read", [[["name", "=", name]]], {"fields": ["id"], "limit": 1})
        return result[0]["id"] if result else None

    async def search_tickets(self, domain: list, fields: list | None = None, limit: int = 100) -> list[dict]:
        """Search tickets with domain."""
        fields = fields or ["id", "name", "stage_id", "write_date", "message_ids"]
        return await self._call_kw("helpdesk.ticket", "search_read", [domain], {"fields": fields, "limit": limit})

    async def get_ticket_by_key(self, key: str) -> OdooTicket | None:
        """Find ticket by custom key (if you add one) or name."""
        result = await self._call_kw("helpdesk.ticket", "search_read", [[["name", "=", key]]], {"fields": ["id"], "limit": 1})
        if result:
            return await self.get_ticket(result[0]["id"])
        return None

    async def close(self):
        await self._client.aclose()

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.close()