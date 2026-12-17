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
#   ollama pull nomic-embed-text:latest    # for embeddings
#   ollama pull llama3.1:latest            # for KB extraction

# 6. Create tickets_raw.csv with your ticket export
# (see CSV Format below)

# 7. Extract KB from tickets (test with 10 first)
python scripts/csv_to_kb.py --limit 10

# 8. Review draft, then finalize
cp kb_output/kb_draft_*.json kb_output/kb_final_*.json

# 9. Import KB to database
python scripts/import_kb.py kb_output/kb_final_*.json

# 10. Start API server
python run_app.py

# 11. Test processing
curl -X POST http://localhost:8000/tickets/9/process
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
EMBEDDING_MODEL=nomic-embed-text:latest

# --- Google Sheets (Optional KB Source) ---
GOOGLE_SHEETS_URL=https://docs.google.com/spreadsheets/d/YOUR_SHEET_ID/edit
GOOGLE_SERVICE_ACCOUNT_KEY_PATH=./secrets/google-sa-key.json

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
- **EMBEDDING_MODEL**: Must be pre-loaded on Ollama server (`nomic-embed-text:latest` recommended)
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
- **LLM Extraction**: Uses Ollama (llama3.1:latest) for structured KB
- **Embeddings**: Uses Ollama (nomic-embed-text:latest) - zero data egress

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

## Troubleshooting

| Issue | Solution |
|-------|----------|
| `connection refused` Ollama | Check `OLLAMA_HOST`, ensure `ollama serve` running on remote |
| `model not found` | `ollama pull nomic-embed-text:latest` on remote |
| Low KB matches | Lower `SIMILARITY_THRESHOLD` (try 0.25) |
| Ticket not assigned | Check `ROUTING_RULES` category mapping |
| DB connection failed | Ensure PostgreSQL + pgvector running |

## License

MIT