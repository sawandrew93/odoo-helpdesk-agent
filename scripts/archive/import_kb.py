#!/usr/bin/env python3
"""Import KB entries to PostgreSQL pgvector (idempotent upsert)
Only writes columns that exist in the kb_entries table.
Extra fields (root_cause, risk_level, confidence_score, etc.) are kept in draft JSON
for the responder but NOT stored in the database.
"""
import json
import sys
import os
import re
from datetime import datetime
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from dotenv import load_dotenv

load_dotenv()
DB_URL = os.getenv("DATABASE_URL").replace("postgresql+asyncpg://", "postgresql+psycopg2://")

engine = create_engine(DB_URL)
Session = sessionmaker(bind=engine)

# Only columns that exist in the kb_entries table (per app/database.py)
UPSERT_SQL = """
INSERT INTO kb_entries (
    id, title, problem, solution, category, tags, assigned_team, assigned_user, status,
    source_row_id, embedding, created_at, updated_at
) VALUES (
    :id, :title, :problem, :solution, :category, :tags, :assigned_team, :assigned_user, :status,
    :source_row_id, :embedding, :created_at, :updated_at
)
ON CONFLICT (id) DO UPDATE SET
    title = EXCLUDED.title,
    problem = EXCLUDED.problem,
    solution = EXCLUDED.solution,
    category = EXCLUDED.category,
    tags = EXCLUDED.tags,
    assigned_team = EXCLUDED.assigned_team,
    assigned_user = EXCLUDED.assigned_user,
    status = EXCLUDED.status,
    source_row_id = EXCLUDED.source_row_id,
    embedding = EXCLUDED.embedding,
    updated_at = EXCLUDED.updated_at;
"""

def normalize_timestamp(ts: str) -> str:
    """Normalize ISO timestamp for PostgreSQL.

    Converts '2026-12-18T12:01:09.249399+00:00Z' (invalid) to
    '2026-12-18T12:01:09.249399+00:00' (valid).
    Also handles '2026-12-18T12:01:09.249399Z' (valid as-is).
    """
    if not ts:
        return ts
    # Replace +00:00Z with +00:00 (PostgreSQL doesn't accept both)
    ts = ts.replace("+00:00Z", "+00:00")
    # Replace Z suffix with +00:00 for consistency
    if ts.endswith("Z"):
        ts = ts[:-1] + "+00:00"
    return ts

def main():
    if len(sys.argv) < 2:
        print("Usage: python import_kb.py <kb_final.json>")
        sys.exit(1)

    with open(sys.argv[1]) as f:
        entries = json.load(f)

    session = Session()
    imported = 0
    for entry in entries:
        # Normalize timestamps for PostgreSQL compatibility
        entry["created_at"] = normalize_timestamp(entry.get("created_at", ""))
        entry["updated_at"] = normalize_timestamp(entry.get("updated_at", ""))

        # Ensure solution and root_cause are strings (not lists from LLM)
        for field in ["solution", "root_cause", "title", "problem", "category"]:
            val = entry.get(field, "")
            if isinstance(val, list):
                entry[field] = "\n".join(str(v) for v in val if v)
            elif val is None:
                entry[field] = ""
            elif not isinstance(val, str):
                entry[field] = str(val)

        # Convert tags list to PostgreSQL array format
        entry["tags"] = "{" + ",".join(f'"{t}"' for t in entry.get("tags", [])) + "}"
        # Only include columns that exist in the DB table
        db_params = {
            "id": entry.get("id"),
            "title": entry.get("title", ""),
            "problem": entry.get("problem", ""),
            "solution": entry.get("solution", ""),
            "category": entry.get("category", ""),
            "tags": entry["tags"],
            "assigned_team": entry.get("assigned_team", ""),
            "assigned_user": entry.get("assigned_user", ""),
            "status": entry.get("status", "active"),
            "source_row_id": entry.get("source_row_id"),
            "embedding": entry.get("embedding"),
            "created_at": entry.get("created_at", ""),
            "updated_at": entry.get("updated_at", ""),
        }

        session.execute(text(UPSERT_SQL), db_params)
        imported += 1

    session.commit()
    print(f"✅ Imported/Updated {imported} KB entries")

if __name__ == "__main__":
    main()