#!/usr/bin/env python3
"""Import KB entries to PostgreSQL pgvector (idempotent upsert)"""
import json
import sys
import os
from datetime import datetime
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from dotenv import load_dotenv

load_dotenv()
DB_URL = os.getenv("DATABASE_URL").replace("postgresql+asyncpg://", "postgresql+psycopg2://")

engine = create_engine(DB_URL)
Session = sessionmaker(bind=engine)

UPSERT_SQL = """
INSERT INTO kb_entries (
    id, source_ticket_id, source_ticket_url, title, problem, solution,
    root_cause, category, tags, assigned_team, assigned_user, status,
    security_classification, compliance_notes, prerequisites, risk_level,
    confidence_score, created_from_tickets, embedding, created_at, updated_at
) VALUES (
    :id, :source_ticket_id, :source_ticket_url, :title, :problem, :solution,
    :root_cause, :category, :tags, :assigned_team, :assigned_user, :status,
    :security_classification, :compliance_notes, :prerequisites, :risk_level,
    :confidence_score, :created_from_tickets, :embedding, :created_at, :updated_at
)
ON CONFLICT (id) DO UPDATE SET
    source_ticket_id = EXCLUDED.source_ticket_id,
    source_ticket_url = EXCLUDED.source_ticket_url,
    title = EXCLUDED.title,
    problem = EXCLUDED.problem,
    solution = EXCLUDED.solution,
    root_cause = EXCLUDED.root_cause,
    category = EXCLUDED.category,
    tags = EXCLUDED.tags,
    assigned_team = EXCLUDED.assigned_team,
    assigned_user = EXCLUDED.assigned_user,
    status = EXCLUDED.status,
    security_classification = EXCLUDED.security_classification,
    compliance_notes = EXCLUDED.compliance_notes,
    prerequisites = EXCLUDED.prerequisites,
    risk_level = EXCLUDED.risk_level,
    confidence_score = EXCLUDED.confidence_score,
    created_from_tickets = EXCLUDED.created_from_tickets,
    embedding = EXCLUDED.embedding,
    updated_at = EXCLUDED.updated_at;
"""

def main():
    if len(sys.argv) < 2:
        print("Usage: python import_kb.py <kb_final.json>")
        sys.exit(1)
    
    with open(sys.argv[1]) as f:
        entries = json.load(f)
    
    session = Session()
    imported = 0
    for entry in entries:
        # Convert tags list to PostgreSQL array format
        entry["tags"] = "{" + ",".join(f'"{t}"' for t in entry.get("tags", [])) + "}"
        entry["created_from_tickets"] = "{" + ",".join(f'"{t}"' for t in entry.get("created_from_tickets", [])) + "}"
        
        session.execute(text(UPSERT_SQL), entry)
        imported += 1
    
    session.commit()
    print(f"✅ Imported/Updated {imported} KB entries")

if __name__ == "__main__":
    main()