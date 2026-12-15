# app/schemas.py
# Pydantic request/response models
from typing import Any, List, Optional

from pydantic import BaseModel, Field


class KBEntryBase(BaseModel):
    id: str
    title: str
    problem: str
    solution: str
    category: Optional[str] = None
    tags: List[str] = []
    assigned_team: Optional[str] = None
    assigned_user: Optional[str] = None
    status: str = "active"


class KBEntryCreate(KBEntryBase):
    pass


class KBEntryResponse(KBEntryBase):
    source_url: Optional[str] = None
    source_row_id: Optional[int] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


class KBMatchResponse(BaseModel):
    entry: KBEntryResponse
    score: float


class TicketWebhookPayload(BaseModel):
    # Flexible payload - Odoo webhooks vary
    id: Optional[int] = None
    data: Optional[dict] = None
    model: Optional[str] = None
    ids: Optional[List[int]] = None
    # Allow extra fields
    class Config:
        extra = "allow"


class ProcessingResultResponse(BaseModel):
    ticket_id: int
    success: bool
    kb_matches: int
    log_note_added: bool
    assigned: bool
    error: Optional[str] = None


class DriftSuggestionResponse(BaseModel):
    id: int
    ticket_id: int
    ticket_title: Optional[str]
    ai_log_note: str
    human_reply: str
    drift_summary: str
    suggested_kb_entry: dict
    status: str
    created_at: str
    reviewed_at: Optional[str] = None
    reviewed_by: Optional[str] = None


class HealthResponse(BaseModel):
    status: str
    environment: str
    vector_backend: str
    database_connected: bool
    vector_db_connected: bool


class SyncResponse(BaseModel):
    success: bool
    entries_processed: int
    message: str