# app/kb/models.py
# Knowledge Base data models
from dataclasses import dataclass, field
from typing import Optional
from datetime import datetime


@dataclass
class KBEntry:
    """Knowledge base entry from Google Sheets / vector DB."""
    id: str
    title: str
    problem: str
    solution: str
    category: Optional[str] = None
    tags: list[str] = field(default_factory=list)
    assigned_team: Optional[str] = None
    assigned_user: Optional[str] = None
    status: str = "active"
    source_url: Optional[str] = None
    source_row_id: Optional[int] = None
    embedding: Optional[list[float]] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    # Additional fields used by responder and drift detection
    root_cause: Optional[str] = None
    risk_level: Optional[str] = None
    compliance_notes: Optional[str] = None
    prerequisites: Optional[str] = None
    confidence_score: Optional[float] = None

    @property
    def full_text(self) -> str:
        """Combined text for embedding/search."""
        parts = [self.title, self.problem, self.solution]
        if self.tags:
            parts.append(" ".join(self.tags))
        return "\n".join(parts)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "problem": self.problem,
            "solution": self.solution,
            "category": self.category,
            "tags": self.tags,
            "assigned_team": self.assigned_team,
            "assigned_user": self.assigned_user,
            "status": self.status,
            "source_url": self.source_url,
            "source_row_id": self.source_row_id,
            "root_cause": self.root_cause,
            "risk_level": self.risk_level,
            "compliance_notes": self.compliance_notes,
            "prerequisites": self.prerequisites,
            "confidence_score": self.confidence_score,
        }

    @classmethod
    def from_sheets_row(cls, row: dict, row_id: int) -> "KBEntry":
        """Create from Google Sheets row (dict with column headers as keys)."""
        return cls(
            id=row.get("id", f"ticket-{row_id}"),
            title=row.get("title", ""),
            problem=row.get("problem", ""),
            solution=row.get("solution", ""),
            category=row.get("category"),
            tags=[t.strip() for t in row.get("tags", "").split(",")] if row.get("tags") else [],
            assigned_team=row.get("assigned_team"),
            assigned_user=row.get("assigned_user"),
            status=row.get("status", "active"),
            source_row_id=row_id,
            root_cause=row.get("root_cause"),
            risk_level=row.get("risk_level"),
            compliance_notes=row.get("compliance_notes"),
            prerequisites=row.get("prerequisites"),
            confidence_score=float(row.get("confidence_score", 0.8)) if row.get("confidence_score") else None,
        )


@dataclass
class KBMatch:
    """Search result with similarity score."""
    entry: KBEntry
    score: float

    def to_dict(self) -> dict:
        return {
            "entry": self.entry.to_dict(),
            "score": round(self.score, 4),
        }