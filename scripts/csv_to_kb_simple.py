#!/usr/bin/env python3
"""
Simple CSV → KB extraction using Ollama only (no sentence-transformers).
Reads raw tickets CSV, extracts structured KB via Ollama LLM,
generates 768-dim embeddings via Ollama, saves JSON for import.

Usage:
    python scripts/csv_to_kb_simple.py --limit 10
    python scripts/csv_to_kb_simple.py --limit 10 --input tickets_team_SAP_S_4_Hana_Public_Cloud_-_SG.csv
"""

import argparse
import csv
import hashlib
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
import ollama

load_dotenv()

OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.1:latest")
EMBED_MODEL = os.getenv("EMBEDDING_MODEL", "nomic-embed-text:latest")

OUTPUT_DIR = Path("kb_output")
OUTPUT_DIR.mkdir(exist_ok=True)


def extract_kb_entry(row: dict) -> dict:
    """Call Ollama LLM to extract structured KB from a raw ticket row."""
    prompt = f"""Extract structured KB from this support ticket. Return ONLY valid JSON.

Ticket Number: {row.get('Ticket Number', '')}
Subject: {row.get('Ticket Name', '')}
Customer: {row.get('Customer', '')}
Assignee: {row.get('Assignee', '')}
Team: {row.get('Team', '')}
Description: {row.get('Description', '')[:3000]}
Log Notes: {row.get('Log Notes', '')[:5000]}

Return EXACTLY this JSON structure (no markdown, no extra text):
{{
  "title": "Concise problem summary (max 80 chars)",
  "problem": "Cleaned problem - symptoms only, no greetings/auto-replies/signatures",
  "solution": "Numbered actionable steps - what FIXED it",
  "root_cause": "Technical/business reason it happened",
  "category": "snake_case (e.g., ap_invoice_reversal, rpa_automation)",
  "tags": ["tag1", "tag2"],
  "assigned_team": "Team name from ticket",
  "assigned_user": "Assignee email from ticket",
  "risk_level": "Low/Medium/High",
  "confidence_score": 0.0-1.0
}}

Rules:
- Remove auto-replies, greetings, signatures, surveys
- Solution = what FIXED it, not what was tried
- Category = consistent snake_case across KB
- If unsure, confidence_score < 0.7
"""

    client = ollama.Client(host=OLLAMA_HOST)
    response = client.chat(
        model=OLLAMA_MODEL,
        messages=[{"role": "user", "content": prompt}],
        options={"temperature": 0.1, "num_predict": 1024},
    )

    content = response["message"]["content"].strip()
    if "```json" in content:
        content = content.split("```json")[1].split("```")[0]
    elif "```" in content:
        content = content.split("```")[1].split("```")[0]

    return json.loads(content)


def get_embedding(text: str) -> list:
    """Generate 768-dim embedding via Ollama."""
    client = ollama.Client(host=OLLAMA_HOST)
    response = client.embeddings(model=EMBED_MODEL, prompt=text)
    return response["embedding"]


def compute_problem_hash(problem: str) -> str:
    """Hash normalized problem for deduplication."""
    normalized = re.sub(r"[^a-z0-9]", "", problem.lower())
    return hashlib.md5(normalized.encode()).hexdigest()[:12]


def main():
    parser = argparse.ArgumentParser(description="Extract KB from tickets CSV (Ollama only)")
    parser.add_argument("--input", type=str, default="tickets_team_SAP_S_4_Hana_Public_Cloud_-_SG.csv",
                        help="Input CSV file path")
    parser.add_argument("--limit", type=int, default=10,
                        help="Process only first N unique tickets")
    parser.add_argument("--output", type=str, default=None,
                        help="Output JSON file path (default: kb_output/kb_draft_<timestamp>.json)")
    args = parser.parse_args()

    input_path = Path(args.input)
    if not input_path.exists():
        print(f"❌ Input file not found: {input_path}")
        sys.exit(1)

    print(f"📖 Reading {input_path}...")
    with open(input_path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
    print(f"   {len(rows)} raw tickets")

    # Deduplicate by problem hash (title + description)
    seen_hashes = set()
    unique_rows = []
    for row in rows:
        problem_text = f"{row.get('Ticket Name', '')} {row.get('Description', '')}"
        h = compute_problem_hash(problem_text)
        if h not in seen_hashes:
            seen_hashes.add(h)
            unique_rows.append(row)
    print(f"   After dedupe: {len(unique_rows)} unique problems")

    # Limit
    if args.limit:
        unique_rows = unique_rows[: args.limit]
        print(f"   Limited to first {args.limit} tickets")

    # Process each ticket
    kb_entries = []
    for i, row in enumerate(unique_rows, 1):
        ticket_num = str(row.get("Ticket Number", "")).strip()
        if not ticket_num:
            continue

        print(f"   [{i}/{len(unique_rows)}] Processing ticket {ticket_num}...")

        try:
            kb_data = extract_kb_entry(row)

            # Build full text for embedding
            full_text = f"{kb_data.get('title', '')} {kb_data.get('problem', '')} {kb_data.get('solution', '')}"
            embedding = get_embedding(full_text)

            kb_id = f"KB-{ticket_num}"
            entry = {
                "id": kb_id,
                "source_ticket_id": ticket_num,
                "source_ticket_url": f"https://your-odoo.com/web#id={ticket_num}&model=helpdesk.ticket",
                "title": kb_data.get("title", ""),
                "problem": kb_data.get("problem", ""),
                "solution": kb_data.get("solution", ""),
                "root_cause": kb_data.get("root_cause", ""),
                "category": kb_data.get("category", ""),
                "tags": kb_data.get("tags", []),
                "assigned_team": kb_data.get("assigned_team", ""),
                "assigned_user": kb_data.get("assigned_user", ""),
                "status": "active",
                "security_classification": kb_data.get("security_classification", "Internal"),
                "compliance_notes": kb_data.get("compliance_notes", ""),
                "prerequisites": kb_data.get("prerequisites", ""),
                "risk_level": kb_data.get("risk_level", "Medium"),
                "confidence_score": kb_data.get("confidence_score", 0.8),
                "created_from_tickets": [ticket_num],
                "embedding": embedding,
                "created_at": datetime.utcnow().isoformat() + "Z",
                "updated_at": datetime.utcnow().isoformat() + "Z",
            }
            kb_entries.append(entry)
            print(f"      ✅ Extracted: {kb_data.get('title', '')[:60]} (confidence: {kb_data.get('confidence_score', 0.8)})")

        except Exception as e:
            print(f"      ❌ Failed {ticket_num}: {e}")

    # Save JSON
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_path = Path(args.output) if args.output else OUTPUT_DIR / f"kb_draft_{timestamp}.json"
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(kb_entries, f, indent=2, ensure_ascii=False)

    print(f"\n✅ Draft saved: {output_path}")
    print(f"   {len(kb_entries)} entries extracted")
    print(f"\n   Next step: python scripts/import_kb.py {output_path}")


if __name__ == "__main__":
    main()
