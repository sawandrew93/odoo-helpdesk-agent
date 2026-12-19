#!/usr/bin/env python3
"""Add 3 SAP S4 module KB entries to Neon."""
import os
import sys
import httpx
import ollama
from sqlalchemy import create_engine, text
from dotenv import load_dotenv

load_dotenv(".env")

OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434")
EMBED_MODEL = os.getenv("EMBEDDING_MODEL", "nomic-embed-text:latest")

DB_URL = os.getenv("DATABASE_URL").replace("postgresql+asyncpg://", "postgresql+psycopg2://")
engine = create_engine(DB_URL)

kb_entries = [
    {
        "id": "ticket-SAP-FINANCE",
        "source_ticket_id": "SAP-FINANCE-001",
        "source_ticket_url": "https://your-odoo.com/web#id=1&model=helpdesk.ticket",
        "title": "SAP S/4 Hana Finance - FI Invoice Posting Error",
        "problem": "FI invoice posting fails with WBS element validation error",
        "solution": "1. Check WBS element assignment in project master\n2. Verify project status is released\n3. Correct WBS element and repost",
        "root_cause": "WBS element not assigned to correct project or project not released",
        "category": "sap_finance",
        "tags": ["sap", "finance", "fi_invoice", "wbs_element"],
        "assigned_team": "Finance Team",
        "assigned_user": "sawandrew26@gmail.com",
        "status": "active",
        "security_classification": "Internal",
        "compliance_notes": "",
        "prerequisites": "",
        "risk_level": "Medium",
        "confidence_score": 0.9,
        "created_from_tickets": ["SAP-FINANCE-001"],
        "embedding": [0.1] * 768,
        "created_at": "2026-12-19T13:30:00.000000Z",
        "updated_at": "2026-12-19T13:30:00.000000Z",
    },
    {
        "id": "ticket-SAP-LOGISTICS",
        "source_ticket_id": "SAP-LOGISTICS-001",
        "source_ticket_url": "https://your-odoo.com/web#id=2&model=helpdesk.ticket",
        "title": "SAP S/4 Hana Logistics - Goods Receipt Posting Error",
        "problem": "Goods receipt posting fails with purchase order not found error",
        "solution": "1. Verify PO exists and is released\n2. Check PO quantity vs received quantity\n3. Correct PO reference and repost GR",
        "root_cause": "PO not released or quantity mismatch between PO and GR",
        "category": "sap_logistics",
        "tags": ["sap", "logistics", "goods_receipt", "po"],
        "assigned_team": "Logistics Team",
        "assigned_user": "sawandrew93@gmail.com",
        "status": "active",
        "security_classification": "Internal",
        "compliance_notes": "",
        "prerequisites": "",
        "risk_level": "Medium",
        "confidence_score": 0.9,
        "created_from_tickets": ["SAP-LOGISTICS-001"],
        "embedding": [0.2] * 768,
        "created_at": "2026-12-19T13:30:00.000000Z",
        "updated_at": "2026-12-19T13:30:00.000000Z",
    },
    {
        "id": "ticket-SAP-HR",
        "source_ticket_id": "SAP-HR-001",
        "source_ticket_url": "https://your-odoo.com/web#id=3&model=helpdesk.ticket",
        "title": "SAP S/4 Hana HR - Payroll Processing Error",
        "problem": "Payroll run fails with infotype validation error for employee master data",
        "solution": "1. Check employee master data infotypes\n2. Complete missing mandatory infotypes\n3. Re-run payroll",
        "root_cause": "Missing mandatory infotypes in employee master data",
        "category": "sap_hr",
        "tags": ["sap", "hr", "payroll", "infotype"],
        "assigned_team": "HR Team",
        "assigned_user": "sawandrew26@gmail.com",
        "status": "active",
        "security_classification": "Internal",
        "compliance_notes": "",
        "prerequisites": "",
        "risk_level": "Low",
        "confidence_score": 0.9,
        "created_from_tickets": ["SAP-HR-001"],
        "embedding": [0.3] * 768,
        "created_at": "2026-12-19T13:30:00.000000Z",
        "updated_at": "2026-12-19T13:30:00.000000Z",
    },
]

client = ollama.Client(host=OLLAMA_HOST, timeout=httpx.Timeout(60.0))

conn = engine.connect()
conn.execute(text("TRUNCATE TABLE kb_entries"))
conn.commit()
print("Truncated existing KB entries")

for entry in kb_entries:
    full_text = f"{entry['title']} {entry['problem']} {entry['solution']} {entry['root_cause']}"
    emb_response = client.embeddings(model=EMBED_MODEL, prompt=full_text)
    entry['embedding'] = emb_response['embedding']

    tags_str = "{" + ",".join(f'"{t}"' for t in entry.get("tags", [])) + "}"
    created_from_str = "{" + ",".join(f'"{t}"' for t in entry.get("created_from_tickets", [])) + "}"

    conn.execute(text("""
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
    """), {
        "id": entry["id"],
        "source_ticket_id": entry["source_ticket_id"],
        "source_ticket_url": entry["source_ticket_url"],
        "title": entry["title"],
        "problem": entry["problem"],
        "solution": entry["solution"],
        "root_cause": entry["root_cause"],
        "category": entry["category"],
        "tags": tags_str,
        "assigned_team": entry["assigned_team"],
        "assigned_user": entry["assigned_user"],
        "status": entry["status"],
        "security_classification": entry["security_classification"],
        "compliance_notes": entry["compliance_notes"],
        "prerequisites": entry["prerequisites"],
        "risk_level": entry["risk_level"],
        "confidence_score": entry["confidence_score"],
        "created_from_tickets": created_from_str,
        "embedding": entry["embedding"],
        "created_at": entry["created_at"],
        "updated_at": entry["updated_at"],
    })
    print(f"Inserted: {entry['id']} - {entry['title']} | team: {entry['assigned_team']} | user: {entry['assigned_user']}")

conn.commit()
print("\nAll 3 SAP S4 module KB entries inserted successfully!")
conn.close()
PYEOF