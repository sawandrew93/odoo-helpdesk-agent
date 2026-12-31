#!/usr/bin/env python3
"""
CSV → KB extraction using Ollama LLM (quality-focused, not speed-focused).
Reads raw tickets CSV, uses Ollama LLM to extract structured KB fields,
generates 768-dim embeddings via Ollama, saves JSON for import.

Features:
- Single LLM call per ticket extracting ALL fields (title, problem, solution, root_cause, category, tags, etc.)
- Proper retry logic with timeout
- Progress tracking with resume support
- Deduplication by problem hash
- Audit log for failed/skipped entries

Usage:
    python scripts/csv_to_kb.py --input tickets_raw.csv --limit 5
    python scripts/csv_to_kb.py --input tickets_raw.csv --limit 5 --resume
    python scripts/csv_to_kb.py --input tickets_raw.csv --reset
"""

import argparse
import csv
import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
import httpx
import ollama

load_dotenv()

OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.1:latest")
EMBED_MODEL = os.getenv("EMBEDDING_MODEL", "nomic-embed-text:latest")
OLLAMA_API_KEY = os.getenv("OLLAMA_API_KEY")

OUTPUT_DIR = Path("kb_output")
OUTPUT_DIR.mkdir(exist_ok=True)


def _ollama_headers() -> dict:
    """Build authorization headers for Ollama if API key is configured."""
    if OLLAMA_API_KEY:
        return {"Authorization": f"Bearer {OLLAMA_API_KEY}"}
    return {}

# Progress tracking files
PROGRESS_FILE = OUTPUT_DIR / "progress.json"


def clean_text(text: str) -> str:
    """Clean ticket text for LLM processing."""
    if not text:
        return ""
    text = text.replace("\xa0", " ")
    text = re.sub(r"\r\n|\r|\n", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def extract_kb_entry(row: dict, max_retries: int = 3, retry_delay: int = 10):
    """
    Call Ollama LLM to extract ALL structured KB fields from a raw ticket row.
    Returns the KB entry dict on success, or None if ticket has no content.
    Raises the last exception if all retries fail for a ticket WITH content.
    """
    description = clean_text(str(row.get("Description", "")))
    log_notes = clean_text(str(row.get("Log Notes", "")))
    ticket_name = clean_text(str(row.get("Ticket Name", "")))

    if not description and not log_notes and not ticket_name:
        return None  # Graceful skip - empty content is not a failure

    prompt = f"""You are an expert support knowledge base author. Extract structured KB from this support ticket. Return ONLY valid JSON, no markdown, no extra text.

Ticket Number: {row.get('Ticket Number', '')}
Subject: {ticket_name[:3000]}
Customer: {row.get('Customer', '')}
Assignee: {row.get('Assignee', '')}
Team: {row.get('Team', '')}
Description: {description[:3000]}
Log Notes: {log_notes[:5000]}

Extract these fields:

1. title: Concise problem summary (max 80 chars)
2. problem: Clean problem description - symptoms only, no greetings/auto-replies/signatures
3. solution: Numbered actionable steps that FIXED the issue. Look at the LAST consultant reply in Log Notes for the actual resolution.
4. root_cause: Technical/business reason why the issue happened. Look for phrases like "root cause", "due to", "because of", "caused by" in consultant replies.
5. category: snake_case (e.g., ap_invoice_reversal, rpa_automation, sap_access_issues, journal_upload_error)
6. tags: Relevant keywords from the ticket (max 5)
7. assigned_team: Team name from ticket
8. assigned_user: Assignee email or name from ticket
9. risk_level: Low/Medium/High
10. confidence_score: 0.0-1.0 (how confident you are in this extraction)

CRITICAL RULES:
- Read Log Notes conversation carefully. The solution and root cause are often in consultant replies, not customer description.
- Solution = what actually FIXED it (numbered steps), not what was tried.
- Root cause = the underlying business/technical reason.
- Remove auto-replies, greetings, signatures, surveys, smileys.
- ALWAYS provide solution and root_cause - never leave empty. If unsure, provide your best reasonable assessment.
- Write solution in customer-friendly language. Never include internal team names like "PMG IN Team", "AP Team", etc. Use generic language like "Support Team", "IT Team", or describe the action without naming internal teams.
- Return EXACTLY this JSON structure:
{{
  "title": "...",
  "problem": "...",
  "solution": "...",
  "root_cause": "...",
  "category": "...",
  "tags": ["...", "..."],
  "assigned_team": "...",
  "assigned_user": "...",
  "risk_level": "...",
  "confidence_score": 0.0
}}

Return ONLY the JSON object, nothing else."""

    client = ollama.Client(host=OLLAMA_HOST, timeout=httpx.Timeout(600.0), headers=_ollama_headers())

    last_exception = None
    for attempt in range(1, max_retries + 1):
        try:
            response = client.chat(
                model=OLLAMA_MODEL,
                messages=[{"role": "user", "content": prompt}],
                options={"temperature": 0.1, "num_predict": 2048},
            )

            content = response["message"]["content"].strip()

            if not content:
                raise ValueError(f"Ollama returned empty response (attempt {attempt}/{max_retries})")

            # Strip markdown code fences if present
            if "```json" in content:
                content = content.split("```json")[1].split("```")[0]
            elif "```" in content:
                content = content.split("```")[1].split("```")[0]

            # Strip <thinking>...</thinking> blocks (qwen models emit reasoning here)
            content = re.sub(r"<thinking>.*?</thinking>", "", content, flags=re.DOTALL)

            content = content.strip()
            if not content:
                raise ValueError(f"Ollama returned empty response after stripping markdown (attempt {attempt}/{max_retries})")

            kb_data = json.loads(content)

            # Validate required fields exist
            required_fields = ["title", "problem", "solution", "root_cause", "category", "tags", "assigned_team", "assigned_user", "risk_level", "confidence_score"]
            for field in required_fields:
                if field not in kb_data:
                    kb_data[field] = "" if field != "tags" and field != "confidence_score" else ([] if field == "tags" else 0.5)

            # Ensure tags is a list
            if not isinstance(kb_data.get("tags"), list):
                kb_data["tags"] = []

            return kb_data

        except (json.JSONDecodeError, ValueError, KeyError, IndexError) as e:
            last_exception = e
            print(f"      ⚠️  Attempt {attempt}/{max_retries} failed: {e}")
            if attempt < max_retries:
                print(f"      ⏳ Retrying in {retry_delay}s...")
                time.sleep(retry_delay)
        except Exception as e:
            last_exception = e
            print(f"      ❌ Non-retryable error: {e}")
            break

    raise last_exception or ValueError(f"All {max_retries} attempts failed")


def get_embedding(text: str) -> list:
    """Generate 768-dim embedding via Ollama."""
    client = ollama.Client(host=OLLAMA_HOST, timeout=httpx.Timeout(120.0), headers=_ollama_headers())
    response = client.embeddings(model=EMBED_MODEL, prompt=text)
    return response["embedding"]


def compute_problem_hash(problem: str) -> str:
    """Hash normalized problem for deduplication."""
    normalized = re.sub(r"[^a-z0-9]", "", problem.lower())
    return hashlib.md5(normalized.encode()).hexdigest()[:12]


def load_progress() -> dict:
    """Load progress from previous run."""
    if PROGRESS_FILE.exists():
        with open(PROGRESS_FILE) as f:
            return json.load(f)
    return {
        "processed_tickets": [],
        "kb_entries": [],
        "audit_entries": [],
        "last_updated": None,
    }


def save_progress(progress: dict):
    """Save progress incrementally after each ticket."""
    progress["last_updated"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    with open(PROGRESS_FILE, "w") as f:
        json.dump(progress, f, indent=2)


def main():
    parser = argparse.ArgumentParser(description="Extract KB from tickets CSV (Ollama LLM, quality-focused)")
    parser.add_argument("--input", type=str, required=True, help="Input CSV file path")
    parser.add_argument("--limit", type=int, default=10, help="Process only first N unique tickets")
    parser.add_argument("--output", type=str, default=None, help="Output JSON file path")
    parser.add_argument("--resume", action="store_true", help="Resume from previous progress")
    parser.add_argument("--reset", action="store_true", help="Clear progress and start fresh")
    args = parser.parse_args()

    input_path = Path(args.input)
    if not input_path.exists():
        print(f"❌ Input file not found: {input_path}")
        sys.exit(1)

    if args.reset and PROGRESS_FILE.exists():
        PROGRESS_FILE.unlink()
        print("🔄 Progress reset")

    if args.resume and PROGRESS_FILE.exists():
        progress = load_progress()
        print(f"🔄 Resuming from previous run ({len(progress['processed_tickets'])} tickets already processed)")
    else:
        progress = {"processed_tickets": [], "kb_entries": [], "audit_entries": [], "last_updated": None}

    processed_set = set(progress["processed_tickets"])
    kb_entries = progress["kb_entries"]
    audit_entries = progress["audit_entries"]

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

    # Skip already processed tickets (resume)
    if args.resume:
        initial_count = len(unique_rows)
        unique_rows = [r for r in unique_rows if str(r.get("Ticket Number", "")).strip() not in processed_set]
        skipped = initial_count - len(unique_rows)
        if skipped > 0:
            print(f"   ⏭️  Skipping {skipped} already processed tickets")

    # Process each ticket
    run_extracted = 0
    run_failed = 0
    run_skipped = 0

    for i, row in enumerate(unique_rows, 1):
        ticket_num = str(row.get("Ticket Number", "")).strip()
        if not ticket_num:
            continue

        if ticket_num in processed_set:
            continue

        print(f"   [{i}/{len(unique_rows)}] Processing ticket {ticket_num}...")

        try:
            kb_data = extract_kb_entry(row)

            if kb_data is None:
                print(f"      ⏭️  Skipped {ticket_num}: no content to extract")
                run_skipped += 1
                audit_entries.append({
                    "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
                    "ticket_number": ticket_num,
                    "status": "skipped",
                    "reason": "empty_content",
                })
                progress["audit_entries"] = audit_entries
                save_progress(progress)
                continue

            # Build full text for embedding
            full_text = f"{kb_data.get('title', '')} {kb_data.get('problem', '')} {kb_data.get('solution', '')} {kb_data.get('root_cause', '')}"
            embedding = get_embedding(full_text)

            kb_id = f"ticket-{ticket_num}"
            entry = {
                "id": kb_id,
                "source_ticket_id": ticket_num,
                "source_ticket_url": f"https://your-odoo.com/web#id={ticket_num}&model=helpdesk.ticket",
                "title": kb_data.get("title", "")[:200],
                "problem": kb_data.get("problem", "")[:2000],
                "solution": kb_data.get("solution", "")[:5000],
                "root_cause": kb_data.get("root_cause", "")[:2000],
                "category": kb_data.get("category", ""),
                "tags": kb_data.get("tags", []),
                "assigned_team": kb_data.get("assigned_team", ""),
                "assigned_user": kb_data.get("assigned_user", ""),
                "status": "active",
                "security_classification": "Internal",
                "compliance_notes": kb_data.get("compliance_notes", ""),
                "prerequisites": kb_data.get("prerequisites", ""),
                "risk_level": kb_data.get("risk_level", "Medium"),
                "confidence_score": kb_data.get("confidence_score", 0.8),
                "created_from_tickets": [ticket_num],
                "embedding": embedding,
                "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
                "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            }
            kb_entries.append(entry)
            processed_set.add(ticket_num)
            progress["processed_tickets"] = list(processed_set)
            progress["kb_entries"] = kb_entries

            audit_entries.append({
                "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
                "ticket_number": ticket_num,
                "kb_id": kb_id,
                "confidence": kb_data.get("confidence_score", 0.8),
                "category": kb_data.get("category", ""),
                "status": "extracted",
            })
            progress["audit_entries"] = audit_entries

            save_progress(progress)

            sol = "✅" if kb_data.get("solution") else "❌"
            root = "✅" if kb_data.get("root_cause") else "❌"
            print(f"      ✅ Extracted: {kb_data.get('title', '')[:60]} | sol:{sol} root:{root} | cat={kb_data.get('category', 'N/A')} | conf={kb_data.get('confidence_score', 0.8)}")
            run_extracted += 1

        except Exception as e:
            print(f"      ❌ Failed {ticket_num}: {e}")
            run_failed += 1
            audit_entries.append({
                "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
                "ticket_number": ticket_num,
                "status": "failed",
                "error": str(e),
            })
            progress["audit_entries"] = audit_entries
            save_progress(progress)

    # Save final draft
    progress["kb_entries"] = kb_entries
    progress["audit_entries"] = audit_entries
    save_progress(progress)

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    output_path = Path(args.output) if args.output else OUTPUT_DIR / f"kb_draft_{timestamp}.json"
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(kb_entries, f, indent=2, ensure_ascii=False)

    audit_log = OUTPUT_DIR / f"audit_{timestamp}.log"
    with open(audit_log, "w") as f:
        for a in audit_entries:
            f.write(json.dumps(a) + "\n")

    lifetime_extracted = len(progress["kb_entries"])
    lifetime_failed = len([a for a in progress["audit_entries"] if a["status"] == "failed"])
    lifetime_skipped = len([a for a in progress["audit_entries"] if a["status"] == "skipped"])

    print(f"\n✅ Draft saved: {output_path}")
    print(f"   This run: {run_extracted} extracted, {run_failed} failed, {run_skipped} skipped")
    print(f"   Lifetime: {lifetime_extracted} extracted, {lifetime_failed} failed, {lifetime_skipped} skipped")
    print(f"   Audit log: {audit_log}")
    print(f"\n   Next step: python scripts/import_kb.py {output_path}")


if __name__ == "__main__":
    main()
