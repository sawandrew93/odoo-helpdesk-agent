# app/schemas.py
# Pydantic v2 models for API requests/responses
from datetime import datetime
from typing import Any, Optional, List
from pydantic import BaseModel, Field, field_validator, ConfigDict


class HealthResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    status: str
    environment: str
    vector_backend: str
    database_connected: bool
    vector_db_connected: bool
    poller: dict


class TicketProcessRequest(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    ticket_ids: List[int] = Field(..., min_length=1, max_length=100)


class TicketProcessResult(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    ticket_id: int
    success: bool
    kb_matches: int
    log_note_added: bool
    assigned: bool
    error: Optional[str] = None


class BatchProcessResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    processed: int
    results: List[TicketProcessResult]


class KBSearchRequest(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    q: str = Field(..., min_length=1, max_length=1000, description="Search query")
    top_k: int = Field(default=3, ge=1, le=20, description="Number of results")
    threshold: float = Field(default=0.30, ge=0.0, le=1.0, description="Minimum similarity score")

    @field_validator("q")
    @classmethod
    def validate_query(cls, v: str) -> str:
        from app.security import sanitize_input
        return sanitize_input(v, max_length=1000)


class KBEntryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    problem: str
    solution: str
    category: Optional[str] = None
    tags: List[str] = []
    assigned_team: Optional[str] = None
    assigned_user: Optional[str] = None
    status: str = "active"
    source_url: Optional[str] = None
    source_row_id: Optional[int] = None
    root_cause: Optional[str] = None
    risk_level: Optional[str] = None
    prerequisites: Optional[str] = None
    confidence_score: Optional[float] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class KBMatchResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    entry: KBEntryResponse
    score: float


class KBHSSyncResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    success: bool
    entries_processed: int
    message: str


class DriftSuggestionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    ticket_id: int
    ticket_title: str
    ai_log_note: str
    human_reply: str
    drift_summary: str
    suggested_kb_entry: dict
    status: str
    created_at: str
    reviewed_at: Optional[str] = None
    reviewed_by: Optional[str] = None


class DriftApproveRequest(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    reviewer: str = Field(..., min_length=1, max_length=256)


class DriftApproveResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    status: str
    message: str


class PollerStatusResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    running: bool
    last_poll_time: Optional[str] = None
    processed_count: int
    error_count: int
    interval_seconds: int
    batch_size: int


class OdooTestResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    status: str
    sample_ticket: Optional[dict] = None
    error: Optional[str] = None


class PollTestResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    status: str
    tickets_found: int
    tickets: List[dict]
    error: Optional[str] = None


class RootResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    version: str
    mode: str
    framework: str
    endpoints: dict


class ErrorResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    detail: str
    error_code: Optional[str] = None
    request_id: Optional[str] = None