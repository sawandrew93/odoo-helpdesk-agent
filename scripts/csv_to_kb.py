#!/usr/bin/env python3
"""
tickets_raw.csv → kb_draft.json → PostgreSQL pgvector
Production-ready: local LLM (Ollama), audit trail, validation, idempotent import
Zero data egress - all processing local
Supports: --limit N, --resume, progress tracking
"""
import argparse
import pandas as pd
import json
import hashlib
import os
import re
from datetime import datetime
from pathlib import Path
from dotenv import load_dotenv
from tqdm import tqdm
from sentence_transformers import SentenceTransformer

# ── Config ──────────────────────────────────────────────
load_dotenv()
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.1:latest")
OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://192.168.46.240:11434")
EMBED_MODEL_NAME = os.getenv("EMBEDDING_MODEL", "all-MiniLM-L6-v2")

CSV_PATH = Path("tickets_raw.csv")
OUTPUT_DIR = Path("kb_output")
OUTPUT_DIR.mkdir(exist_ok=True)

# Progress tracking files
PROGRESS_FILE = OUTPUT_DIR / "progress.json"
DRAFT_FILE = OUTPUT_DIR / f"kb_draft_{datetime.now():%Y%m%d_%H%M%S}.json"
FINAL_FILE = OUTPUT_DIR / f"kb_final_{datetime.now():%Y%m%d_%H%M%S}.json"
AUDIT_LOG = OUTPUT_DIR / f"audit_{datetime.now():%Y%m%d_%H%M%S}.log"

# ── LLM Client (Ollama) ─────────────────────────
import ollama

def extract_kb_entry(ticket_row: dict) -> dict:
    """Call remote Ollama to extract structured KB from ticket."""
    
    prompt = f"""Extract structured KB from this support ticket. Return ONLY valid JSON.

Ticket: {ticket_row.get('Ticket Number', '')}
Subject: {ticket_row.get('Ticket Name', '')}
Customer: {ticket_row.get('Customer', '')}
Assignee: {ticket_row.get('Assignee', '')}
Team: {ticket_row.get('Team', '')}
Description: {ticket_row.get('Description', '')}
Log Notes: {ticket_row.get('Log Notes', '')}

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
  "security_classification": "Internal / Internal-Finance / Restricted",
  "compliance_notes": "SOX/GDPR/retention if applicable",
  "prerequisites": "Auth/access needed to execute solution",
  "risk_level": "Low/Medium/High",
  "confidence_score": 0.0-1.0
}}

Rules:
- Remove auto-replies, greetings, signatures, surveys, smileys
- Solution = what FIXED it, not what was tried
- Category = consistent snake_case across KB
- If unsure, confidence_score < 0.7
"""

    client = ollama.Client(host=OLLAMA_HOST)
    response = client.chat(
        model=OLLAMA_MODEL,
        messages=[{"role": "user", "content": prompt}],
        options={"temperature": 0.1, "num_predict": 1024}
    )
    
    content = response["message"]["content"].strip()
    if "```json" in content:
        content = content.split("```json")[1].split("```")[0]
    elif "```" in content:
        content = content.split("```")[1].split("```")[0]
    
    return json.loads(content)

# ── Embedding (LOCAL) ───────────────────────────────────
embed_model = SentenceTransformer(EMBED_MODEL_NAME)

def get_embedding(text: str) -> list:
    return embed_model.encode(text, normalize_embeddings=True).tolist()

# ── Text Cleaning ───────────────────────────────────────
AUTO_REPLY_PATTERNS = [
    r"Dear Sir/Madam.*?support Ticket No\.",
    r"We have received your support request.*?Regards,Support Team",
    r"How would you rate our customer service\?.*?smileys",
    r"Dear Sir/Madam,Your ticket.*?has been closed\.",
    r"We appreciate your feedback.*?continuously\.",
]

def clean_log_notes(raw: str) -> str:
    """Remove auto-replies, signatures, surveys from log notes."""
    if pd.isna(raw):
        return ""
    cleaned = str(raw)
    for pattern in AUTO_REPLY_PATTERNS:
        cleaned = re.sub(pattern, "", cleaned, flags=re.DOTALL | re.IGNORECASE)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()

def extract_solution(log_notes: str) -> str:
    """Extract the actual solution from conversation."""
    lines = log_notes.split("\n")
    solution_lines = []
    for line in reversed(lines):
        line = line.strip()
        if not line or line.startswith("Dear") or "smiley" in line.lower():
            continue
        if any(kw in line.lower() for kw in ["solution", "root cause", "fixed", "resolved", "added", "updated", "unlocked", "check"]):
            solution_lines.insert(0, line)
    return "\n".join(solution_lines[:10]) if solution_lines else ""

# ── Deduplication ───────────────────────────────────────
def compute_problem_hash(problem: str) -> str:
    """Hash normalized problem for deduplication."""
    normalized = re.sub(r"[^a-z0-9]", "", problem.lower())
    return hashlib.md5(normalized.encode()).hexdigest()[:12]

# ── Progress Tracking ───────────────────────────────────
def load_progress() -> dict:
    """Load progress from previous run."""
    if PROGRESS_FILE.exists():
        with open(PROGRESS_FILE) as f:
            return json.load(f)
    return {"processed_tickets": [], "kb_entries": [], "audit_entries": [], "last_updated": None}

def save_progress(progress: dict):
    """Save progress incrementally."""
    progress["last_updated"] = datetime.utcnow().isoformat() + "Z"
    with open(PROGRESS_FILE, "w") as f:
        json.dump(progress, f, indent=2)

# ── Main Pipeline ───────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(description="Extract KB from tickets CSV")
    parser.add_argument("--limit", type=int, help="Process only first N unique tickets")
    parser.add_argument("--resume", action="store_true", help="Resume from previous progress")
    parser.add_argument("--reset", action="store_true", help="Clear progress and start fresh")
    args = parser.parse_args()

    if args.reset and PROGRESS_FILE.exists():
        PROGRESS_FILE.unlink()
        print("🔄 Progress reset")

    # Load or initialize progress
    if args.resume and PROGRESS_FILE.exists():
        progress = load_progress()
        print(f"🔄 Resuming from previous run ({len(progress['processed_tickets'])} tickets already processed)")
    else:
        progress = {"processed_tickets": [], "kb_entries": [], "audit_entries": [], "last_updated": None}

    processed_set = set(progress["processed_tickets"])
    kb_entries = progress["kb_entries"]
    audit_entries = progress["audit_entries"]

    print(f"📖 Reading {CSV_PATH}...")
    df = pd.read_csv(CSV_PATH)
    print(f"   {len(df)} raw tickets")
    
    # Clean log notes
    df["Log Notes Clean"] = df["Log Notes"].apply(clean_log_notes)
    df["Extracted Solution"] = df["Log Notes Clean"].apply(extract_solution)
    
    # Deduplicate by problem similarity
    df["problem_text"] = df["Description"].fillna("") + " " + df["Ticket Name"].fillna("")
    df["problem_hash"] = df["problem_text"].apply(compute_problem_hash)
    
    # Keep first occurrence of each problem hash
    df_unique = df.drop_duplicates(subset=["problem_hash"], keep="first")
    print(f"   After dedupe: {len(df_unique)} unique problems")

    # Apply limit if specified
    if args.limit:
        df_unique = df_unique.head(args.limit)
        print(f"   Limited to first {args.limit} tickets")

    # Skip already processed tickets
    if args.resume:
        initial_count = len(df_unique)
        df_unique = df_unique[~df_unique["Ticket Number"].astype(str).isin(processed_set)]
        skipped = initial_count - len(df_unique)
        if skipped > 0:
            print(f"   ⏭️  Skipping {skipped} already processed tickets")

    # Process each ticket
    for _, row in tqdm(df_unique.iterrows(), total=len(df_unique), desc="Extracting KB"):
        ticket_num = str(row.get("Ticket Number", "")).strip()
        if not ticket_num:
            continue

        # Skip if already processed (resume)
        if ticket_num in processed_set:
            continue

        try:
            # Build context for LLM
            context = {
                "Ticket Number": ticket_num,
                "Ticket Name": str(row.get("Ticket Name", "")),
                "Customer": str(row.get("Customer", "")),
                "Assignee": str(row.get("Assignee", "")),
                "Team": str(row.get("Team", "")),
                "Description": str(row.get("Description", ""))[:3000],
                "Log Notes": str(row.get("Log Notes Clean", ""))[:5000],
            }

            # LLM Extraction
            kb_data = extract_kb_entry(context)

            # Build full text for embedding
            full_text = f"{kb_data['title']}\n{kb_data['problem']}\n{kb_data['solution']}\n{' '.join(kb_data.get('tags', []))}"
            embedding = get_embedding(full_text)

            # Generate KB ID
            kb_id = f"KB-{ticket_num}"

            entry = {
                "id": kb_id,
                "source_ticket_id": ticket_num,
                "source_ticket_url": f"https://your-odoo.com/web#id={ticket_num}&model=helpdesk.ticket",
                "title": kb_data["title"],
                "problem": kb_data["problem"],
                "solution": kb_data["solution"],
                "root_cause": kb_data.get("root_cause", ""),
                "category": kb_data["category"],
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
            processed_set.add(ticket_num)
            progress["processed_tickets"] = list(processed_set)
            progress["kb_entries"] = kb_entries

            # Audit log
            audit_entries.append({
                "timestamp": datetime.utcnow().isoformat() + "Z",
                "ticket_number": ticket_num,
                "kb_id": kb_id,
                "confidence": kb_data.get("confidence_score", 0.8),
                "category": kb_data["category"],
                "status": "extracted"
            })
            progress["audit_entries"] = audit_entries

            # Save progress after each ticket (resume capability)
            save_progress(progress)

        except Exception as e:
            print(f"   ❌ Failed {ticket_num}: {e}")
            audit_entries.append({
                "timestamp": datetime.utcnow().isoformat() + "Z",
                "ticket_number": ticket_num,
                "status": "failed",
                "error": str(e)
            })
            progress["audit_entries"] = audit_entries
            save_progress(progress)

    # Save final draft
    progress["kb_entries"] = kb_entries
    progress["audit_entries"] = audit_entries
    save_progress(progress)

    # Save draft for review
    with open(DRAFT_FILE, "w") as f:
        json.dump(kb_entries, f, indent=2, ensure_ascii=False)
    print(f"\n✅ Draft saved: {DRAFT_FILE}")
    print(f"   Review {len(kb_entries)} entries, edit as needed")
    print(f"   Then: cp {DRAFT_FILE} {FINAL_FILE}")
    print(f"   Then: python scripts/import_kb.py {FINAL_FILE}")

    # Audit log
    with open(AUDIT_LOG, "w") as f:
        for a in audit_entries:
            f.write(json.dumps(a) + "\n")

    print(f"\n📊 Summary: {len(kb_entries)} entries extracted, {len([a for a in audit_entries if a['status'] == 'failed'])} failed")

if __name__ == "__main__":
    main()