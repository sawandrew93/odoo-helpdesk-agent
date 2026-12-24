#!/usr/bin/env python3
"""
Unified KB creation: import / update the Knowledge Base from Google Sheets or CSV.

Merges the best of:
- odoo-helpdesk-agent (this repo): Google Sheets KB source, csv_to_kb LLM extraction,
  import_kb idempotent upsert, nomic-embed-text (768-dim) embeddings, pgvector
- sawandrew93/agy_agent (GitHub): multi-provider LLM (Ollama + OpenAI-compatible),
  draft/approved status workflow, rich KB fields

Usage examples:
  # See what data is in the KB Google Sheet (columns + preview, no DB writes)
  python scripts/kb_create.py google-sheet inspect

  # Update KB from Google Sheet (fetch rows -> embed -> upsert)
  python scripts/kb_create.py google-sheet sync

  # Import a structured KB CSV (columns: id,title,problem,solution,category,...)
  python scripts/kb_create.py csv import kb_entries.csv --kind kb

  # Extract KB from raw tickets CSV via LLM, then import
  python scripts/kb_create.py csv import tickets_raw.csv --kind tickets --limit 20

  # Dry-run: preview what would be written without touching the DB
  python scripts/kb_create.py google-sheet sync --dry-run
  python scripts/kb_create.py csv import tickets_raw.csv --kind tickets --dry-run
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

load_dotenv()

# Local imports (this script lives in scripts/ alongside kb_llm.py)
sys.path.insert(0, str(Path(__file__).resolve().parent))          # scripts/  -> kb_llm
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # repo root -> app package
from kb_llm import KBLLMClient, KBLLMError  # noqa: E402

# ---------------------------------------------------------------- config
KB_OUTPUT_DIR = Path("kb_output")
KB_OUTPUT_DIR.mkdir(exist_ok=True)

# Columns that exist in the `kb_entries` table (app/database.py).
# Kept exactly in sync with UPSERT_SQL below. Extra metadata fields
# (root_cause, security_classification, risk_level, confidence_score, ...)
# live in the entry dict / draft JSON but are NOT written to DB unless
# you add those columns via migration.
KB_COLUMNS = [
    "id", "title", "problem", "solution", "category", "tags", "assigned_team",
    "assigned_user", "status", "source_url", "source_row_id",
    "embedding", "created_at", "updated_at",
]

REQUIRED_KB_FIELDS = ("title", "problem", "solution")

DEFAULT_STATUS = "active"
DEFAULT_EMBED_MODEL = os.getenv("EMBEDDING_MODEL", "nomic-embed-text:latest")
DEFAULT_CHAT_MODEL = os.getenv("OLLAMA_MODEL", "llama3.1:latest")


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def normalize_timestamp(ts: str | None) -> str | None:
    """Make an ISO timestamp PostgreSQL-friendly (drop trailing 'Z' / '+00:00Z')."""
    if not ts:
        return None
    ts = str(ts).replace("+00:00Z", "+00:00")
    if ts.endswith("Z"):
        ts = ts[:-1] + "+00:00"
    return ts


# ---------------------------------------------------------------- progress tracking (resume support)
PROGRESS_FILE = KB_OUTPUT_DIR / "progress.json"


def load_progress() -> dict[str, Any]:
    """Load progress from a previous run (for resume/skip already-processed tickets)."""
    if PROGRESS_FILE.exists():
        try:
            with open(PROGRESS_FILE) as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            pass
    return {
        "processed_tickets": [],
        "kb_entries": [],
        "audit_entries": [],
        "last_updated": None,
    }


def save_progress(progress: dict[str, Any]):
    """Save progress incrementally after each ticket."""
    progress["last_updated"] = now_iso()
    with open(PROGRESS_FILE, "w") as f:
        json.dump(progress, f, indent=2)


def clear_progress():
    """Clear saved progress (use with --reset to start fresh)."""
    if PROGRESS_FILE.exists():
        PROGRESS_FILE.unlink()


# ---------------------------------------------------------------- Google Sheets
def get_google_credentials() -> dict[str, Any]:
    """Read Google service-account credentials from file or JSON env var."""
    import json as _json

    key_json = _env("GOOGLE_SERVICE_ACCOUNT_KEY_JSON")
    if key_json:
        return _json.loads(key_json)
    key_path = _env("GOOGLE_SERVICE_ACCOUNT_KEY_PATH", "./secrets/google-sa-key.json")
    path = Path(key_path)
    if not path.exists():
        raise FileNotFoundError(
            f"Google service-account key not found at {path}. "
            "Set GOOGLE_SERVICE_ACCOUNT_KEY_PATH or GOOGLE_SERVICE_ACCOUNT_KEY_JSON."
        )
    return _json.loads(path.read_text())


def fetch_sheet_rows(spreadsheet_url: str | None = None) -> list[dict[str, Any]]:
    """Fetch all rows from the Google Sheet as a list of dicts."""
    from google.oauth2.service_account import Credentials
    import gspread

    spreadsheet_url = spreadsheet_url or _env("GOOGLE_SHEETS_URL")
    if not spreadsheet_url or "YOUR_SHEET_ID" in spreadsheet_url:
        raise ValueError(
            "GOOGLE_SHEETS_URL is not configured. Set it to your Google Sheet URL "
            "(e.g. https://docs.google.com/spreadsheets/d/<SHEET_ID>/edit)."
        )

    creds = Credentials.from_service_account_info(
        get_google_credentials(),
        scopes=[
            "https://www.googleapis.com/auth/spreadsheets.readonly",
            "https://www.googleapis.com/auth/drive.readonly",
        ],
    )
    gc = gspread.authorize(creds)
    sh = gc.open_by_url(spreadsheet_url)
    try:
        ws = sh.worksheet("KB")
    except Exception:
        ws = sh.sheet1
    rows = ws.get_all_records()
    return rows


def sheet_row_to_entry(row: dict[str, Any], row_idx: int) -> dict[str, Any]:
    """Convert a Google Sheets row into a KB entry dict."""
    tags_raw = row.get("tags") or ""
    tags = [t.strip() for t in str(tags_raw).split(",") if t.strip()] if tags_raw else []
    confidence = row.get("confidence_score")
    try:
        confidence = float(confidence) if confidence not in (None, "") else 0.8
    except (TypeError, ValueError):
        confidence = 0.8

    entry = {
        "id": str(row.get("id") or f"ticket-{row_idx}"),
        "source_ticket_id": str(row.get("source_ticket_id") or row.get("id") or f"ticket-{row_idx}"),
        "source_url": row.get("source_url") or "",
        "title": str(row.get("title") or ""),
        "problem": str(row.get("problem") or ""),
        "solution": str(row.get("solution") or ""),
        "root_cause": str(row.get("root_cause") or ""),
        "category": str(row.get("category") or ""),
        "tags": tags,
        "assigned_team": str(row.get("assigned_team") or ""),
        "assigned_user": str(row.get("assigned_user") or ""),
        "status": str(row.get("status") or DEFAULT_STATUS) or DEFAULT_STATUS,
        "security_classification": str(row.get("security_classification") or "Internal"),
        "compliance_notes": str(row.get("compliance_notes") or ""),
        "prerequisites": str(row.get("prerequisites") or ""),
        "risk_level": str(row.get("risk_level") or "Medium"),
        "confidence_score": confidence,
        "created_from_tickets": [str(row.get("source_ticket_id") or f"ticket-{row_idx}")],
        "source_row_id": row_idx,
        "created_at": now_iso(),
        "updated_at": now_iso(),
        "embedding": None,
    }
    return entry


# ---------------------------------------------------------------- CSV
def read_csv_rows(path: str) -> list[dict[str, Any]]:
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def csv_row_to_kb_entry(row: dict[str, Any]) -> dict[str, Any]:
    """Convert a structured KB CSV row into a KB entry dict."""
    tags_raw = row.get("tags") or ""
    tags = [t.strip() for t in str(tags_raw).split(",") if t.strip()] if tags_raw else []
    created_from = row.get("created_from_tickets") or row.get("source_ticket_id") or row.get("id") or ""
    created_from_list = [t.strip() for t in str(created_from).split(",") if t.strip()] if created_from else []
    confidence = row.get("confidence_score")
    try:
        confidence = float(confidence) if confidence not in (None, "") else 0.8
    except (TypeError, ValueError):
        confidence = 0.8
    entry_id = str(row.get("id") or f"ticket-{created_from_list[0]}" if created_from_list else "ticket-unk")
    return {
        "id": entry_id,
        "source_ticket_id": str(row.get("source_ticket_id") or entry_id),
        "source_url": str(row.get("source_url") or ""),
        "title": str(row.get("title") or ""),
        "problem": str(row.get("problem") or ""),
        "solution": str(row.get("solution") or ""),
        "root_cause": str(row.get("root_cause") or ""),
        "category": str(row.get("category") or ""),
        "tags": tags,
        "assigned_team": str(row.get("assigned_team") or ""),
        "assigned_user": str(row.get("assigned_user") or ""),
        "status": str(row.get("status") or DEFAULT_STATUS) or DEFAULT_STATUS,
        "security_classification": str(row.get("security_classification") or "Internal"),
        "compliance_notes": str(row.get("compliance_notes") or ""),
        "prerequisites": str(row.get("prerequisites") or ""),
        "risk_level": str(row.get("risk_level") or "Medium"),
        "confidence_score": confidence,
        "created_from_tickets": created_from_list,
        "source_row_id": None,
        "created_at": normalize_timestamp(row.get("created_at")) or now_iso(),
        "updated_at": normalize_timestamp(row.get("updated_at")) or now_iso(),
        "embedding": None,
    }


# ---------------------------------------------------------------- LLM extraction (tickets CSV)
KB_EXTRACTION_SYSTEM = """You are an expert support knowledge base author. Extract structured KB from this support ticket. Return ONLY valid JSON, no markdown, no extra text."""

KB_EXTRACTION_TEMPLATE = """Ticket Number: {ticket_number}
Subject: {ticket_name}
Customer: {customer}
Assignee: {assignee}
Team: {team}
Description: {description}
Log Notes: {log_notes}

Extract these fields:
1. title: Concise problem summary (max 80 chars)
2. problem: Clean problem description - symptoms only, no greetings/auto-replies/signatures
3. solution: Numbered actionable steps that FIXED the issue. Look at the LAST consultant reply in Log Notes for the actual resolution.
4. root_cause: Technical/business reason why the issue happened.
5. category: snake_case (e.g., ap_invoice_reversal, rpa_automation, sap_access_issues)
6. tags: Relevant keywords (max 5)
7. assigned_team: Team name from ticket
8. assigned_user: Assignee email or name from ticket
9. risk_level: Low/Medium/High
10. confidence_score: 0.0-1.0

CRITICAL RULES:
- Solution = what actually FIXED it (numbered steps), not what was tried.
- Root cause = the underlying business/technical reason.
- Remove auto-replies, greetings, signatures, surveys.
- Write solution in customer-friendly language; do not name internal teams.
- Return EXACTLY this JSON structure:
{{"title": "...", "problem": "...", "solution": "...", "root_cause": "...",
 "category": "...", "tags": ["...", "..."], "assigned_team": "...",
 "assigned_user": "...", "risk_level": "...", "confidence_score": 0.0}}
Return ONLY the JSON object, nothing else."""


def clean_text(text: str) -> str:
    if not text:
        return ""
    text = text.replace("\xa0", " ")
    text = re.sub(r"\r\n|\r|\n", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def compute_problem_hash(problem: str) -> str:
    normalized = re.sub(r"[^a-z0-9]", "", problem.lower())
    return hashlib.md5(normalized.encode()).hexdigest()[:12]


def extract_kb_from_ticket(row: dict[str, Any], llm: KBLLMClient) -> dict[str, Any] | None:
    """Use the LLM to extract structured KB fields from a raw ticket row."""
    description = clean_text(str(row.get("Description", "")))
    log_notes = clean_text(str(row.get("Log Notes", "")))
    ticket_name = clean_text(str(row.get("Ticket Name", "")))

    if not description and not log_notes and not ticket_name:
        return None  # empty content -> skip, not a failure

    user_prompt = KB_EXTRACTION_TEMPLATE.format(
        ticket_number=row.get("Ticket Number", ""),
        ticket_name=ticket_name[:3000],
        customer=row.get("Customer", ""),
        assignee=row.get("Assignee", ""),
        team=row.get("Team", ""),
        description=description[:3000],
        log_notes=log_notes[:5000],
    )
    try:
        kb_data = llm.chat_json(KB_EXTRACTION_SYSTEM, user_prompt, temperature=0.1)
    except KBLLMError as exc:
        raise KBLLMError(f"LLM extraction failed: {exc}") from exc

    # Validate / fill required fields
    for field in REQUIRED_KB_FIELDS:
        if field not in kb_data or kb_data[field] in (None, ""):
            kb_data[field] = ""
    if not isinstance(kb_data.get("tags"), list):
        kb_data["tags"] = []
    kb_data.setdefault("category", "")
    kb_data.setdefault("assigned_team", "")
    kb_data.setdefault("assigned_user", "")
    kb_data.setdefault("risk_level", "Medium")
    kb_data.setdefault("confidence_score", 0.8)
    try:
        kb_data["confidence_score"] = float(kb_data.get("confidence_score") or 0.8)
    except (TypeError, ValueError):
        kb_data["confidence_score"] = 0.8

    return kb_data


# ---------------------------------------------------------------- embeddings
def embed_texts(llm: KBLLMClient, texts: list[str]) -> list[list[float]]:
    if not texts:
        return []
    return llm.embed_batch(texts) if hasattr(llm, "embed_batch") else [llm.embed(t) for t in texts]


# ---------------------------------------------------------------- DB upsert
def _pg_array(values: list[str]) -> str:
    quoted = ",".join(f'"{str(v).replace(chr(34), chr(34)+chr(34))}"' for v in values)
    return "{" + quoted + "}"


UPSERT_SQL = """
INSERT INTO kb_entries (
    id, source_url, title, problem, solution, category,
    tags, assigned_team, assigned_user, status,
    source_row_id, embedding, created_at, updated_at
) VALUES (
    :id, :source_url, :title, :problem, :solution,
    :category, :tags, :assigned_team, :assigned_user, :status,
    :source_row_id, :embedding, :created_at, :updated_at
)
ON CONFLICT (id) DO UPDATE SET
    source_url = EXCLUDED.source_url,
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

# NOTE: UPSERT_SQL mirrors KB_COLUMNS exactly (the columns that exist in the
# `kb_entries` table per app/database.py). `root_cause`, `security_classification`,
# `risk_level`, `confidence_score`, `compliance_notes`, `prerequisites`,
# `source_ticket_id`, `created_from_tickets` are kept in the entry dict (useful
# draft metadata) but are not table columns, so they are intentionally excluded
# from the INSERT. They are preserved in kb_output/kb_draft_*.json.


def prepare_entry_params(entry: dict[str, Any], embedding: list[float] | None) -> dict[str, Any]:
    params = dict(entry)
    params["tags"] = _pg_array(params.get("tags") or [])
    params["created_from_tickets"] = _pg_array(params.get("created_from_tickets") or [])
    params["embedding"] = embedding
    params["created_at"] = normalize_timestamp(params.get("created_at"))
    params["updated_at"] = normalize_timestamp(params.get("updated_at"))
    # Only keep columns that exist in kb_entries
    return {k: v for k, v in params.items() if k in KB_COLUMNS}


def upsert_entries(entries: list[dict[str, Any]], dry_run: bool = False) -> int:
    """Upsert KB entries into PostgreSQL + pgvector. Returns count processed."""
    from app.database import session_maker
    from sqlalchemy import text

    count = 0
    if dry_run:
        for entry in entries:
            print(f"  [dry-run] would upsert id={entry.get('id')} title={entry.get('title')!r}")
            count += 1
        return count

    with session_maker() as session:
        for entry in entries:
            session.execute(text(UPSERT_SQL), prepare_entry_params(entry, entry.get("embedding")))
            count += 1
        session.commit()
    return count


# ---------------------------------------------------------------- commands
def cmd_google_sheet_inspect(args: argparse.Namespace) -> int:
    """Display what data is in the KB Google Sheet (columns + preview). No DB writes."""
    try:
        rows = fetch_sheet_rows(args.sheet_url)
    except Exception as exc:
        print(f"ERROR: Could not read Google Sheet: {exc}")
        print("\nSetup needed:")
        print("  1. Create a Google service account and download its JSON key")
        print("  2. Save it to ./secrets/google-sa-key.json (or set GOOGLE_SERVICE_ACCOUNT_KEY_JSON)")
        print("  3. Share your Google Sheet with the service account email (Viewer access)")
        print("  4. Set GOOGLE_SHEETS_URL in .env to your sheet URL")
        return 1

    if not rows:
        print("INFO: The Google Sheet has no data rows.")
        return 0

    # Columns = union of all keys, ordered by first appearance
    columns: list[str] = []
    for row in rows:
        for key in row.keys():
            if key not in columns:
                columns.append(key)

    limit = args.limit if args.limit else 5
    print(f"Connected to Google Sheet. Rows: {len(rows)}")
    print(f"Columns ({len(columns)}): {', '.join(columns)}")
    print(f"\nPreview (first {min(limit, len(rows))} rows):")
    for i, row in enumerate(rows[:limit], 1):
        print(f"\n  Row {i}:")
        for col in columns:
            val = row.get(col, "")
            val_str = str(val)
            if len(val_str) > 90:
                val_str = val_str[:90] + "..."
            print(f"    {col}: {val_str}")
    print(f"\nTo sync these into the KB:  python scripts/kb_create.py google-sheet sync")
    return 0


def cmd_google_sheet_sync(args: argparse.Namespace) -> int:
    """Fetch Google Sheet rows and upsert into kb_entries."""
    try:
        rows = fetch_sheet_rows(args.sheet_url)
    except Exception as exc:
        print(f"ERROR: Could not read Google Sheet: {exc}")
        return 1

    if not rows:
        print("No rows in the Google Sheet to sync.")
        return 0

    status_filter = args.status
    entries: list[dict[str, Any]] = []
    skipped = 0
    for idx, row in enumerate(rows, 1):
        entry = sheet_row_to_entry(row, idx)
        if status_filter and entry["status"] != status_filter:
            skipped += 1
            continue
        if args.limit and len(entries) >= args.limit:
            break
        entries.append(entry)

    if skipped:
        print(f"Skipped {skipped} rows not matching status={status_filter}")

    print(f"{len(entries)} entries from Google Sheet (status={args.status or 'as-is'})")

    # Embeddings (skipped in dry-run so the preview works without an embedding service)
    if not args.dry_run:
        embed_model = args.embed_model or DEFAULT_EMBED_MODEL
        llm = KBLLMClient(provider=args.llm_provider, chat_model=args.llm_model, embed_model=embed_model)
        missing_emb = [e for e in entries if e.get("embedding") is None]
        if missing_emb:
            print(f"Generating embeddings ({embed_model}) for {len(missing_emb)} entries...")
            texts = [f"{e['title']} {e['problem']} {e['solution']} {e.get('root_cause','')}" for e in missing_emb]
            vectors = embed_texts(llm, texts)
            for entry, vec in zip(missing_emb, vectors):
                entry["embedding"] = vec
    else:
        print("Dry-run: skipping embedding generation")

    count = upsert_entries(entries, dry_run=args.dry_run)
    verb = "would upsert" if args.dry_run else "upserted"
    print(f"{verb.capitalize()} {count} KB entries from Google Sheet")
    return 0


def cmd_google_sheet_export(args: argparse.Namespace) -> int:
    """Export KB entries from the database to the Google Sheet."""
    from app.database import session_maker, KBEntry as DBKBEntry

    try:
        with session_maker() as session:
            rows = session.query(DBKBEntry).all()
    except Exception as exc:
        print(f"ERROR: Could not read KB from database: {exc}")
        return 1

    if not rows:
        print("No KB entries in database to export.")
        return 0

    sheet_rows = []
    for r in rows:
        tags = getattr(r, "tags", None) or []
        if isinstance(tags, str):
            tags = [t.strip() for t in tags.strip("{}").split(",") if t.strip()]
        created_from = getattr(r, "created_from_tickets", None) or []
        if isinstance(created_from, str):
            created_from = [t.strip() for t in created_from.strip("{}").split(",") if t.strip()]
        sheet_rows.append({
            "id": r.id,
            "source_ticket_id": getattr(r, "source_ticket_id", r.id) or r.id,
            "source_url": getattr(r, "source_url", None) or "",
            "title": r.title,
            "problem": r.problem,
            "solution": r.solution,
            "root_cause": getattr(r, "root_cause", None) or "",
            "category": getattr(r, "category", None) or "",
            "tags": ",".join(tags),
            "assigned_team": getattr(r, "assigned_team", None) or "",
            "assigned_user": getattr(r, "assigned_user", None) or "",
            "status": r.status,
            "security_classification": getattr(r, "security_classification", None) or "",
            "compliance_notes": getattr(r, "compliance_notes", None) or "",
            "prerequisites": getattr(r, "prerequisites", None) or "",
            "risk_level": getattr(r, "risk_level", None) or "",
            "confidence_score": getattr(r, "confidence_score", None) or "",
            "created_from_tickets": ",".join(created_from),
            "created_at": r.created_at.isoformat() if r.created_at else "",
            "updated_at": r.updated_at.isoformat() if r.updated_at else "",
        })

    from google.oauth2.service_account import Credentials
    import gspread

    spreadsheet_url = args.sheet_url or _env("GOOGLE_SHEETS_URL")
    if not spreadsheet_url or "YOUR_SHEET_ID" in spreadsheet_url:
        print("ERROR: GOOGLE_SHEETS_URL is not configured. Set it in .env.")
        return 1

    creds = Credentials.from_service_account_info(
        get_google_credentials(),
        scopes=[
            "https://www.googleapis.com/auth/spreadsheets",
            "https://www.googleapis.com/auth/drive",
        ],
    )
    gc = gspread.authorize(creds)
    sh = gc.open_by_url(spreadsheet_url)
    try:
        ws = sh.worksheet("KB")
    except Exception:
        ws = sh.add_worksheet(title="KB", rows=str(len(sheet_rows) + 1), cols="20")

    ws.clear()
    header = list(sheet_rows[0].keys())
    values = [header] + [[row.get(col, "") for col in header] for row in sheet_rows]
    ws.update(values)
    print(f"Exported {len(sheet_rows)} KB entries to Google Sheet")
    return 0


def cmd_csv_import(args: argparse.Namespace) -> int:
    """Import KB from CSV. --kind kb: structured KB CSV. --kind tickets: raw tickets (LLM extract)."""
    rows = read_csv_rows(args.file)
    if not rows:
        print("The CSV has no data rows.")
        return 0

    # Deduplicate (tickets kind) by problem hash
    seen_hashes: set[str] = set()
    unique_rows: list[dict[str, Any]] = []
    for row in rows:
        if args.kind == "tickets":
            problem_text = f"{row.get('Ticket Name','')} {row.get('Description','')}"
            h = compute_problem_hash(problem_text)
            if h in seen_hashes:
                continue
            seen_hashes.add(h)
        unique_rows.append(row)

    if args.limit:
        unique_rows = unique_rows[: args.limit]

    print(f"Read {len(rows)} rows from {args.file} -> {len(unique_rows)} to process (kind={args.kind})")

    # Resume support: skip tickets already processed in a previous run
    progress = load_progress()
    processed_set = set(progress.get("processed_tickets", []))
    entries: list[dict[str, Any]] = list(progress.get("kb_entries", []))
    audit: list[dict[str, Any]] = list(progress.get("audit_entries", []))
    skipped_already = 0

    if args.kind == "tickets":
        # LLM extraction step (multi-provider: Ollama or OpenAI-compatible)
        llm = KBLLMClient(provider=args.llm_provider, chat_model=args.llm_model)
        print(f"Extracting KB via LLM ({args.llm_provider} / {llm.chat_model})...")
        for i, row in enumerate(unique_rows, 1):
            ticket_num = str(row.get("Ticket Number", "")).strip()
            if not ticket_num:
                continue
            if ticket_num in processed_set:
                skipped_already += 1
                print(f"   [{i}/{len(unique_rows)}] Ticket {ticket_num} ... already processed, skipping")
                continue
            print(f"   [{i}/{len(unique_rows)}] Ticket {ticket_num} ...")
            try:
                kb_data = extract_kb_from_ticket(row, llm)
            except KBLLMError as exc:
                print(f"      Failed {ticket_num}: {exc}")
                audit.append({"ticket_number": ticket_num, "status": "failed", "error": str(exc)})
                continue
            if kb_data is None:
                print(f"      Skipped {ticket_num}: no content")
                audit.append({"ticket_number": ticket_num, "status": "skipped", "reason": "empty_content"})
                continue

            entry = {
                "id": f"ticket-{ticket_num}",
                "source_ticket_id": ticket_num,
                "source_url": f"https://your-odoo.com/web#id={ticket_num}&model=helpdesk.ticket",
                "title": str(kb_data.get("title", ""))[:200],
                "problem": str(kb_data.get("problem", ""))[:2000],
                "solution": str(kb_data.get("solution", ""))[:5000],
                "root_cause": str(kb_data.get("root_cause", ""))[:2000],
                "category": str(kb_data.get("category", "")),
                "tags": kb_data.get("tags", []),
                "assigned_team": str(kb_data.get("assigned_team", "")),
                "assigned_user": str(kb_data.get("assigned_user", "")),
                "status": args.status or DEFAULT_STATUS,
                "security_classification": "Internal",
                "compliance_notes": "",
                "prerequisites": "",
                "risk_level": str(kb_data.get("risk_level", "Medium")),
                "confidence_score": float(kb_data.get("confidence_score", 0.8)),
                "created_from_tickets": [ticket_num],
                "source_row_id": None,
                "created_at": now_iso(),
                "updated_at": now_iso(),
                "embedding": None,
            }
            entries.append(entry)
            processed_set.add(ticket_num)
            progress["processed_tickets"] = list(processed_set)
            progress["kb_entries"] = entries
            progress["audit_entries"] = audit
            save_progress(progress)
            audit.append({
                "ticket_number": ticket_num,
                "kb_id": entry["id"],
                "category": entry["category"],
                "confidence": entry["confidence_score"],
                "status": "extracted",
            })
            sol = "yes" if entry["solution"] else "no"
            root = "yes" if entry["root_cause"] else "no"
            print(f"      {entry['title'][:60]} | sol:{sol} root:{root} | cat={entry['category']} | conf={entry['confidence_score']}")
    else:
        # kind == kb: structured KB CSV, direct mapping
        for row in unique_rows:
            entry = csv_row_to_kb_entry(row)
            if args.status:
                entry["status"] = args.status
            # validate required
            if not entry["title"] or not entry["problem"] or not entry["solution"]:
                print(f"      Skipping row missing required fields: {row.get('id','?')}")
                continue
            entries.append(entry)

    if skipped_already:
        print(f"Skipped {skipped_already} tickets already processed in a previous run.")

    if not entries:
        print("No KB entries to import.")
        return 0

    # Embeddings (skipped in dry-run so the preview works without an embedding service)
    if not args.dry_run:
        embed_model = args.embed_model or DEFAULT_EMBED_MODEL
        llm = KBLLMClient(provider=args.llm_provider, chat_model=args.llm_model, embed_model=embed_model)
        print(f"Generating embeddings ({embed_model}) for {len(entries)} entries...")
        texts = [f"{e['title']} {e['problem']} {e['solution']} {e.get('root_cause','')}" for e in entries]
        vectors = embed_texts(llm, texts)
        for entry, vec in zip(entries, vectors):
            entry["embedding"] = vec
    else:
        print("Dry-run: skipping embedding generation")

    # Optional reset (truncate before import)
    if args.reset:
        from app.database import engine
        from sqlalchemy import text
        with engine.begin() as conn:
            conn.execute(text("TRUNCATE TABLE kb_entries"))
        clear_progress()
        print("Truncated existing KB entries")

    count = upsert_entries(entries, dry_run=args.dry_run)
    verb = "would upsert" if args.dry_run else "upserted"
    print(f"{verb.capitalize()} {count} KB entries")

    # Write audit + draft for review (mirrors csv_to_kb.py output convention)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    draft_path = KB_OUTPUT_DIR / f"kb_draft_{timestamp}.json"
    with open(draft_path, "w", encoding="utf-8") as f:
        json.dump(entries, f, indent=2, ensure_ascii=False)
    audit_path = KB_OUTPUT_DIR / f"audit_{timestamp}.log"
    with open(audit_path, "w") as f:
        for a in audit:
            f.write(json.dumps(a) + "\n")
    print(f"Draft: {draft_path}")
    print(f"Audit: {audit_path}")
    print(f"\n   Next step (to search): curl 'http://localhost:8000/kb/search?q=<query>'")
    return 0


# ---------------------------------------------------------------- arg parsing
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Unified KB creation: Google Sheets or CSV")
    sub = parser.add_subparsers(dest="command", required=True)

    # ---- google-sheet
    gs = sub.add_parser("google-sheet", help="Google Sheet KB source")
    gs_sub = gs.add_subparsers(dest="action", required=True)

    p_inspect = gs_sub.add_parser("inspect", help="Show Sheet columns + row preview (no DB writes)")
    p_inspect.add_argument("--sheet-url", default=None, help="Override GOOGLE_SHEETS_URL")
    p_inspect.add_argument("--limit", type=int, default=5, help="Max preview rows")
    p_inspect.set_defaults(func=cmd_google_sheet_inspect)

    p_sync = gs_sub.add_parser("sync", help="Fetch Sheet rows -> embed -> upsert KB")
    p_sync.add_argument("--sheet-url", default=None, help="Override GOOGLE_SHEETS_URL")
    p_sync.add_argument("--limit", type=int, default=None, help="Max rows to sync")
    p_sync.add_argument("--status", default=None, help="Only sync rows with this status")
    p_sync.add_argument("--dry-run", action="store_true", help="Preview without writing to DB")
    p_sync.add_argument("--llm-provider", default=os.getenv("LLM_PROVIDER", "ollama"), choices=["ollama", "openai"])
    p_sync.add_argument("--llm-model", default=DEFAULT_CHAT_MODEL, help="Chat model (unused for sheet sync; kept for symmetry)")
    p_sync.add_argument("--embed-model", default=None, help="Embedding model")
    p_sync.set_defaults(func=cmd_google_sheet_sync)

    p_export = gs_sub.add_parser("export", help="Export KB entries from DB to Google Sheet")
    p_export.add_argument("--sheet-url", default=None, help="Override GOOGLE_SHEETS_URL")
    p_export.set_defaults(func=cmd_google_sheet_export)

    # ---- csv
    csvp = sub.add_parser("csv", help="CSV KB source")
    csv_sub = csvp.add_subparsers(dest="action", required=True)

    p_import = csv_sub.add_parser("import", help="Import KB from CSV")
    p_import.add_argument("file", help="Path to CSV file")
    p_import.add_argument(
        "--kind", choices=["kb", "tickets"], default="kb",
        help="kb: structured KB CSV (direct import). tickets: raw tickets CSV (LLM extraction).",
    )
    p_import.add_argument("--limit", type=int, default=None, help="Max rows to process")
    p_import.add_argument("--status", default=None, help="Default status for new entries (active|draft)")
    p_import.add_argument("--dry-run", action="store_true", help="Preview without writing to DB")
    p_import.add_argument("--reset", action="store_true", help="Truncate kb_entries before import")
    p_import.add_argument("--llm-provider", default=os.getenv("LLM_PROVIDER", "ollama"), choices=["ollama", "openai"])
    p_import.add_argument("--llm-model", default=DEFAULT_CHAT_MODEL, help="Chat model for ticket extraction")
    p_import.add_argument("--embed-model", default=None, help="Embedding model")
    p_import.set_defaults(func=cmd_csv_import)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
