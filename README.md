# Odoo Helpdesk AI Agent

AI-powered automation for Odoo Helpdesk tickets:
- **KB Search**: Semantic search against knowledge base using pgvector
- **Auto-Response**: Rich HTML log notes with suggested solutions
- **Smart Routing**: Auto-assign to teams/users based on KB category
- **Drift Detection**: Compare AI suggestions vs human replies, suggest KB updates

## Architecture

```
┌─────────────┐     Polling (60s)     ┌──────────────────┐
│   Odoo      │ ──────────────────►  │  Starlette API   │
│  (SaaS v20) │   helpdesk.ticket    │  (port 8000)     │
└─────────────┘                       └────────┬─────────┘
       ▲                                       │
       │            Odoo JSON-RPC              │
       └───────────────────────────────────────┘
              ▲                    ▲
              │                    │
       ┌──────┴──────┐      ┌──────┴──────┐
       │ PostgreSQL  │      │   Ollama    │
       │ + pgvector  │      │  (embeddings │
       └─────────────┘      │   + LLM)    │
                            └─────────────┘
```

**Zero Data Egress**: All ML runs on your Ollama server (embeddings + LLM). No data leaves your network.

## Quick Start (Local)

```bash
# 1. Clone and enter
cd odoo-helpdesk-agent

# 2. Start infrastructure (PostgreSQL + pgvector)
cd docker && docker compose up -d postgres

# 3. Set up Python environment
cd ..
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# 4. Configure environment
cp .env.example .env
# Edit .env with your credentials (see below)

# 5. Ensure Ollama server has required model
# On your Ollama server (192.168.46.240):
#   ollama pull bge-m3:latest             # for embeddings (1024-dim, default)
#   ollama pull nomic-embed-text:latest   # alternative (768-dim)
#   ollama pull llama3.1:latest            # for KB extraction

# 6. Create tickets_raw.csv with your ticket export
# (see CSV Format below)

# 7. Extract KB from tickets (test with 10 first)
python scripts/csv_to_kb.py --limit 10

# 8. Review draft, then finalize
cp kb_output/kb_draft_*.json kb_output/kb_final_*.json

# 9. Import KB to database
python scripts/import_kb.py kb_output/kb_final_*.json

# 10. Start API server (keeps running)
python run_app.py

# 11. Test processing / search (server must be running from step 10)
curl -X POST http://localhost:8000/tickets/9/process
curl "http://localhost:8000/kb/search?q=wbs+element"
# NOTE: `localhost` is the API server on your machine. The database it talks to
# is set by DATABASE_URL in .env (local Postgres or Neon).
```

## Configuration (.env)

```bash
# --- Odoo (SaaS v20) ---
ODOO_URL=https://your-company.odoo.com
ODOO_DB=your-company
ODOO_API_KEY=your_api_key_here

# --- Polling ---
POLLING_ENABLED=true
POLLING_INTERVAL_SECONDS=60
POLLING_BATCH_SIZE=50

# --- Database ---
DATABASE_URL=postgresql+psycopg2://postgres:postgres@localhost:5432/odoo_agent

# --- Vector Search ---
VECTOR_BACKEND=pgvector
QDRANT_URL=http://localhost:6333

# --- Ollama (Remote) ---
OLLAMA_HOST=http://192.168.46.240:11434
OLLAMA_MODEL=llama3.1:latest
EMBEDDING_MODEL=bge-m3:latest

# --- Google Sheets (Optional KB Source) ---
GOOGLE_SHEETS_URL=https://docs.google.com/spreadsheets/d/YOUR_SHEET_ID/edit
GOOGLE_SERVICE_ACCOUNT_KEY_PATH=./secrets/google-sa-key.json

# --- Embedding model & vector dimension (important) ---
# EMBEDDING_MODEL=bge-m3:latest  -> 1024-dim vectors
# EMBEDDING_MODEL=nomic-embed-text:latest  -> 768-dim vectors
# Pick ONE and keep it consistent. Your kb_entries.embedding column must match:
#   ALTER TABLE kb_entries ALTER COLUMN embedding TYPE vector(1024);  -- for bge-m3
#   ALTER TABLE kb_entries ALTER COLUMN embedding TYPE vector(768);   -- for nomic-embed-text

# --- Agent Behavior ---
AGENT_LOG_PREFIX="[AI Agent] "
DEFAULT_ASSIGNEE_TEAM=Customer Care
DEFAULT_ASSIGNEE_USER=helpdesk@your-company.com
SIMILARITY_THRESHOLD=0.30
TOP_K_MATCHES=3

# --- App ---
APP_HOST=0.0.0.0
APP_PORT=8000
LOG_LEVEL=INFO
ENVIRONMENT=local
```

### Key Settings:
- **OLLAMA_HOST**: Your remote Ollama server (default: http://192.168.46.240:11434)
- **EMBEDDING_MODEL**: Must be pre-loaded on Ollama server (`bge-m3:latest` recommended, 1024-dim; or `nomic-embed-text:latest`, 768-dim)
- **OLLAMA_MODEL**: LLM for KB extraction (`llama3.1:latest` recommended)
- **SIMILARITY_THRESHOLD**: Lower = more matches (0.25-0.35 for broader matching)

## CSV Format (tickets_raw.csv)

Required columns:
```csv
Ticket Number,Ticket Name,Customer,Assignee,Team,Description,Log Notes
08199,"Reversal and Reposting...","PMG ASIA PACIFIC...",Fang Lu,"SAP S/4 Hana...","Description...\nLog Notes..."
```

**Required columns**: `Ticket Number`, `Ticket Name`, `Description`, `Log Notes`, `Assignee`, `Team`

## KB Extraction Pipeline

```bash
# 1. Test with 10 tickets
python scripts/csv_to_kb.py --limit 10

# 2. Review draft
cat kb_output/kb_draft_*.json | jq .

# 3. Resume if interrupted
python scripts/csv_to_kb.py --resume --limit 100

# 4. Full run
python scripts/csv_to_kb.py

# 5. Import to DB
cp kb_output/kb_draft_*.json kb_output/kb_final_*.json
python scripts/import_kb.py kb_output/kb_final_*.json
```

### Features:
- **Resume Support**: `--resume` skips already processed tickets
- **Progress Tracking**: Saves progress after each ticket
- **Deduplication**: Groups similar tickets by problem hash
- **LLM Extraction**: Uses Ollama (configurable: `KB_LLM_MODEL` for quality, `RESPONDER_MODEL` for speed)
- **Embeddings**: Uses Ollama (`bge-m3:latest` 1024-dim or `nomic-embed-text:latest` 768-dim) - zero data egress

## KB Data Flow Quick Reference

### Data Sources → Knowledge Base (PostgreSQL + pgvector)

| Source | Command | Direction | Use Case |
|--------|---------|-----------|----------|
| **Raw Tickets CSV** | `kb_create.py csv import tickets_raw.csv --kind tickets` | CSV → DB | Initial KB build from Odoo export |
| **Structured KB CSV** | `kb_create.py csv import kb_entries.csv --kind kb` | CSV → DB | Bulk import curated KB entries |
| **Google Sheets** | `kb_create.py google-sheet sync` | Sheets → DB | Team-maintained KB in Sheets |
| **Database** | `kb_create.py google-sheet export` | DB → Sheets | Backup / share with non-tech users |

### Google Sheets ↔ Database (Bidirectional)

```bash
# 1. Setup: Create service account, share Sheet, set GOOGLE_SHEETS_URL in .env

# 2. Preview Sheet data (no DB writes)
python scripts/kb_create.py google-sheet inspect

# 3. Import from Google Sheets → Database
python scripts/kb_create.py google-sheet sync --dry-run   # Preview
python scripts/kb_create.py google-sheet sync              # Execute

# 4. Export from Database → Google Sheets (for review/editing)
python scripts/kb_create.py google-sheet export

# 5. Team edits in Google Sheets → Re-import
python scripts/kb_create.py google-sheet sync
```

### Raw Tickets CSV → KB (LLM Extraction)

```bash
# Test with 5 tickets (dry-run: no DB, no embeddings)
python scripts/kb_create.py csv import tickets_raw.csv --kind tickets --limit 5 --dry-run

# Extract with quality model (gpt-oss-20b via KB_LLM_MODEL)
python scripts/kb_create.py csv import tickets_raw.csv --kind tickets --limit 50

# Resume if interrupted
python scripts/kb_create.py csv import tickets_raw.csv --kind tickets --limit 500 --resume

# Full run (all ~16k tickets)
python scripts/kb_create.py csv import tickets_raw.csv --kind tickets
```

### Structured KB CSV → Database

```bash
# Preview
python scripts/kb_create.py csv import kb_entries.csv --kind kb --dry-run

# Import (idempotent upsert)
python scripts/kb_create.py csv import kb_entries.csv --kind kb

# With reset (truncate first)
python scripts/kb_create.py csv import kb_entries.csv --kind kb --reset
```

### Model Configuration (Quality vs Speed)

| Task | Env Var | Recommended Model | Speed |
|------|---------|-------------------|-------|
| **KB Extraction** (batch) | `KB_LLM_MODEL` | `gpt-oss-20b`, `llama3.3:70b` | Slow OK |
| **Drift Detection** (batch) | `DRIFT_LLM_MODEL` | `gpt-oss-20b`, `llama3.3:70b` | Slow OK |
| **Log Notes** (real-time) | `RESPONDER_MODEL` | `llama3.1:8b`, `qwen2.5:7b` | Fast needed |
| **Embeddings** | `EMBEDDING_MODEL` | `bge-m3:latest` (1024-dim) | Fast |

```bash
# Pull models on Ollama server
ollama pull bge-m3:latest             # Embeddings (1024-dim)
ollama pull gpt-oss-20b               # KB extraction (quality)
ollama pull llama3.1:8b               # Responder (speed)
```

## KB Creation — Google Sheets or CSV (unified)

`scripts/kb_create.py` merges the best of this repo and the `agy_agent` GitHub version into a single KB creation entry point. It supports two sources: **Google Sheets** and **CSV**, and can generate embeddings via **Ollama or any OpenAI-compatible LLM API**.

```bash
# 1. See what data is in your KB Google Sheet (columns + preview, no DB writes)
python scripts/kb_create.py google-sheet inspect

# 2. Update KB from Google Sheet (fetch rows -> embed -> upsert)
python scripts/kb_create.py google-sheet sync

# 3a. Import a structured KB CSV (columns: id,title,problem,solution,category,tags,...)
python scripts/kb_create.py csv import kb_entries.csv --kind kb

# 3b. Extract KB from a raw tickets CSV via LLM, then import
python scripts/kb_create.py csv import tickets_raw.csv --kind tickets --limit 20

# Preview without writing to the DB (useful before you have a DB/Ollama running)
python scripts/kb_create.py csv import tickets_raw.csv --kind tickets --dry-run
python scripts/kb_create.py google-sheet sync --dry-run
```

### Google Sheets setup (required for `google-sheet inspect|sync`)
Your `.env` already defines `GOOGLE_SHEETS_URL` and `GOOGLE_SERVICE_ACCOUNT_KEY_PATH`, but the sheet and credentials must be provisioned first:

1. Create a Google service account in the Google Cloud Console and download its JSON key.
2. Save it to `./secrets/google-sa-key.json` (or set `GOOGLE_SERVICE_ACCOUNT_KEY_JSON`).
3. Share your Google Sheet with the service account email (Viewer access).
4. Set `GOOGLE_SHEETS_URL` in `.env` to your sheet URL.
5. Expected Sheet columns: `id, title, problem, solution, category, tags, assigned_team, assigned_user, status, source_url, root_cause, risk_level, compliance_notes, prerequisites, confidence_score`.

### LLM provider (for `csv import --kind tickets`)
Set `LLM_PROVIDER=ollama` (default) or `LLM_PROVIDER=openai`, plus `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_CHAT_MODEL`, and `EMBEDDING_MODEL`. This matches the multi-provider support in the `agy_agent` repo (Ollama, OpenAI, vLLM, LiteLLM, OpenRouter, Groq).

**Embedding dimensions:** `bge-m3:latest` produces 1024-dim vectors; `nomic-embed-text:latest` produces 768-dim. Your `kb_entries.embedding` column must match the model you choose (`ALTER TABLE kb_entries ALTER COLUMN embedding TYPE vector(1024);` for bge-m3).

The legacy `scripts/csv_to_kb.py` + `scripts/import_kb.py` two-step flow still works unchanged; `kb_create.py` is the unified replacement going forward.

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | `/health` | Health check (DB, Vector DB, Poller) |
| POST | `/tickets/{id}/process` | Manually process a ticket |
| POST | `/tickets/batch-process` | Process multiple tickets |
| POST | `/kb/sync` | Sync KB from Google Sheets |
| GET | `/kb/search?q=...` | Semantic search KB |
| POST | `/drift/check` | Trigger drift detection |
| GET | `/drift/suggestions` | Get pending drift suggestions |
| GET | `/poller/status` | Poller statistics |
| GET | `/odoo/test` | Test Odoo connection |
| GET | `/odoo/poll-test` | Test polling fetch |

## KB Search Test

```bash
curl "http://localhost:8000/kb/search?q=wbs+element&top_k=3&threshold=0.25"
```

## Processing Pipeline

```
New Ticket Created
       │
       ▼
Polling (60s) ──────► Fetch new/updated tickets
       │
       ▼
Search KB ─────────► Semantic search (pgvector)
       │
       ▼
Generate Log Note ──► HTML with solution, root cause, internal notes, customer draft
       │
       ▼
Assign Team/User ───► Based on KB category or ticket tags
       │
       ▼
Track in DB ────────► Idempotency via processed_tickets table
```

## Assignment Routing

Edit `app/agent/router.py`:

```python
ROUTING_RULES = {
    "ap_invoice_reversal": {"team": "Finance/AP", "user": "ap@company.com"},
    "rpa_automation": {"team": "RPA Team", "user": "rpa@company.com"},
    "journal_upload_tax": {"team": "Finance/Journal", "user": "journal@company.com"},
    "user_access_roles": {"team": "User Access", "user": "access@company.com"},
    "tungsten_csv_integration": {"team": "Integration", "user": "integration@company.com"},
    "default": {"team": "Customer Care", "user": "helpdesk@company.com"},
}
```

## Drift Detection

```bash
# Manual trigger
curl -X POST http://localhost:8000/drift/check

# View suggestions
curl http://localhost:8000/drift/suggestions

# Approve suggestion
curl -X POST http://localhost:8000/drift/suggestions/1/approve -d '{"reviewer": "john@company.com"}'
```

## Production Deployment (Huawei Cloud)

```bash
# Build deployment packages
./scripts/deploy_huawei.sh

# Creates in build_huawei/:
# - api.zip          → FunctionGraph HTTP function
# - kb_sync.zip      → FunctionGraph Timer (daily 2 AM)
# - drift_check.zip  → FunctionGraph Timer (daily 3 AM)

# Deploy to:
# - FunctionGraph (API + scheduled jobs)
# - RDS PostgreSQL + pgvector
# - CCE (Qdrant) or pgvector-only mode
```

## Security

| Layer | Implementation |
|-------|----------------|
| **Data Egress** | Zero - Ollama runs on your network |
| **PII** | Stripped before embedding |
| **Auth** | Odoo API key only (no username needed) |
| **DB** | TLS + pgcrypto for sensitive cols |
| **Audit** | All searches/imports logged |

## Project Structure

```
odoo-helpdesk-agent/
├── app/
│   ├── main.py              # Starlette app + routes
│   ├── config.py            # Settings (no pydantic v2)
│   ├── database.py          # SQLAlchemy + pgvector models
│   ├── odoo_client.py       # JSON-RPC client (Bearer token)
│   ├── starlette_app.py     # App factory
│   ├── agent/
│   │   ├── handler.py       # Ticket processing pipeline
│   │   ├── responder.py     # HTML log note generation
│   │   ├── router.py        # Assignment rules
│   │   ├── drift.py         # Drift detection
│   │   └── poller.py        # Background polling
│   ├── kb/
│   │   ├── models.py        # KBEntry, KBMatch
│   │   ├── embeddings.py    # Ollama embeddings
│   │   ├── search.py        # pgvector search
│   │   └── sheets_sync.py   # Google Sheets sync
│   ├── schemas.py           # Pydantic v1 models
│   └── pydantic_patch.py    # Compatibility patch
├── scripts/
│   ├── csv_to_kb.py         # CSV → KB extraction (--limit, --resume)
│   └── import_kb.py         # JSON → pgvector import
├── docker/
│   ├── docker-compose.yml   # PostgreSQL + Qdrant
│   └── init-pgvector.sql    # Schema + HNSW index
├── run_app.py               # Entry point
├── requirements.txt         # No ML deps (Ollama only)
├── .env.example
└── README.md
```

## FAQ

### Do I need to delete/recreate KB after column changes?

**No.** The columns removed (`security_classification`, `compliance_notes`) were never in the database table - they only existed in draft JSON and Google Sheets export. The database schema is unchanged for the columns that matter.

**What changed:**
- Removed unused columns from code paths (cleaner code)
- Kept all useful fields in draft JSON: `risk_level`, `confidence_score`, `created_from_tickets`, `root_cause`, `prerequisites`, `source_url`, `status`, timestamps
- Database table still has: `id, title, problem, solution, category, tags, assigned_team, assigned_user, status, source_url, source_row_id, embedding, created_at, updated_at`

**If you previously used `import_kb.py` with old code:** The new version only writes columns that exist in the table, so it's safe to re-import existing drafts.

### How to reset KB completely (all data stores)

Use this when switching models, changing embedding dimensions, or starting fresh:

```bash
# 1. Clear database tables (KB entries, drift suggestions, processed tickets)
docker exec odoo-agent-postgres psql -U postgres -d odoo_agent -c \
  "TRUNCATE TABLE kb_entries, kb_suggestions, processed_tickets RESTART IDENTITY CASCADE;"

# 2. Clear progress tracking & draft files
rm -f kb_output/progress.json kb_output/kb_draft_*.json kb_output/audit_*.log

# 3. Verify empty
docker exec odoo-agent-postgres psql -U postgres -d odoo_agent -c "SELECT count(*) FROM kb_entries;"
# Should return 0
```

**Quick one-liner:**
```bash
docker exec odoo-agent-postgres psql -U postgres -d odoo_agent -c "TRUNCATE TABLE kb_entries, kb_suggestions, processed_tickets RESTART IDENTITY CASCADE;" && rm -f kb_output/progress.json kb_output/kb_draft_*.json kb_output/audit_*.log
```

### Alternative: Using kb_create.py --reset flag

```bash
# Truncates kb_entries only, keeps drift/processed tables
python scripts/kb_create.py csv import tickets_raw.csv --kind tickets --reset
```

## Troubleshooting

| Issue | Solution |
|-------|----------|
| `connection refused` Ollama | Check `OLLAMA_HOST`, ensure `ollama serve` running on remote |
| `model not found` | `ollama pull bge-m3:latest` (or `nomic-embed-text:latest`) on remote |
| Low KB matches | Lower `SIMILARITY_THRESHOLD` (try 0.30) |
| Ticket not assigned | Check `ROUTING_RULES` category mapping |
| DB connection failed | Ensure PostgreSQL + pgvector running |
| Embedding dimension mismatch | Run `ALTER TABLE kb_entries ALTER COLUMN embedding TYPE vector(1024);` for bge-m3 |

## License

MIT