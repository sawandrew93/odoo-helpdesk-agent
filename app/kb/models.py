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
        }

    @classmethod
    def from_sheets_row(cls, row: dict, row_id: int) -> "KBEntry":
        """Create from Google Sheets row (dict with column headers as keys)."""
        return cls(
            id=row.get("id", f"KB-{row_id}"),
            title=row.get("title", ""),
            problem=row.get("problem", ""),
            solution=row.get("solution", ""),
            category=row.get("category"),
            tags=[t.strip() for t in row.get("tags", "").split(",")] if row.get("tags") else [],
            assigned_team=row.get("assigned_team"),
            assigned_user=row.get("assigned_user"),
            status=row.get("status", "active"),
            source_row_id=row_id,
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