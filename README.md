# Odoo Helpdesk AI Agent

AI-powered automation for Odoo Helpdesk tickets:
- **KB Search**: Semantic search against Google Sheets knowledge base
- **Auto-Response**: Log notes with suggested solutions
- **Smart Routing**: Assign to teams/users based on KB category or tags
- **Drift Detection**: Compare AI suggestions vs human replies, suggest KB updates

## What We've Built (Working Locally)

✅ **Core Infrastructure**
- Starlette-based API (port 8000) - lightweight, no FastAPI/pydantic v2 issues
- PostgreSQL + pgvector in Docker (port 5432)
- Qdrant vector database in Docker (port 6333)
- Database tables auto-created: `kb_entries`, `kb_suggestions`, `processed_tickets`

✅ **Odoo Integration** (Bearer token auth, no username needed)
- Uses `/json/2` endpoint with `Authorization: bearer <API_KEY>`
- Polling every 60s for new/updated tickets
- Search, read, write, message_post operations
- Tested: `200 OK` responses from Odoo SaaS v20

✅ **Ticket Processing Pipeline**
- Fetch ticket → Search KB (semantic) → Generate log note → Assign team/user → Track in DB
- Idempotency via `processed_tickets` table
- Manual processing endpoints for testing

✅ **Knowledge Base Management**
- Google Sheets → Vector DB sync job
- Semantic search with cosine similarity (threshold: 0.75)
- Configurable embedding models (default: `all-MiniLM-L6-v2`)

✅ **Drift Detection**
- Scheduled job checks recently closed tickets
- Heuristic comparison (keyword overlap) between AI note and human reply
- Saves suggestions to `kb_suggestions` table for review

✅ **Assignment Routing**
- Category-based routing (from KB match or ticket tags)
- Configurable `ROUTING_RULES` in `app/agent/router.py`

## Architecture

```
┌─────────────┐     Polling (60s)     ┌──────────────────┐
│   Odoo      │ ──────────────────►  │  Starlette API   │
│  (SaaS v20) │   /json/2/...        │  (port 8000)     │
└─────────────┘   Bearer token       └────────┬─────────┘
                                               │
                    ┌────────────┬─────────────┼─────────────┐
                    ▼            ▼             ▼             ▼
              ┌─────────┐  ┌───────────┐  ┌──────────┐  ┌──────────┐
              │PostgreSQL│  │  Qdrant   │  │Google    │  │  Odoo    │
              │+ pgvector│  │           │  │Sheets    │  │  API     │
              └─────────┘  └───────────┘  └──────────┘  └──────────┘
```

## Quick Start (Local)

```bash
# 1. Clone and enter
cd odoo-helpdesk-agent

# 2. Start infrastructure
cd docker && docker compose up -d postgres qdrant

# 3. Set up Python environment
cd ..
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# 4. Copy .env.example to .env and fill in your values
cp .env.example .env
# Edit .env with:
#   ODOO_URL, ODOO_DB, ODOO_API_KEY
#   GOOGLE_SHEETS_URL
#   Place Google Service Account key at secrets/google-sa-key.json

# 5. Run the API
python run_app.py

# 6. Test health
curl http://localhost:8000/health

# 7. Sync KB (after creating Google Sheet)
curl -X POST http://localhost:8000/kb/sync

# API docs not available (Starlette), use endpoints directly
```

## Next Steps (To Complete)

### 1. Configure Odoo Credentials
Edit `.env`:
```bash
ODOO_URL=https://your-company.odoo.com
ODOO_DB=your-company
# No username needed - Bearer token auth only
ODOO_API_KEY=your_api_key_here  # API key for dedicated user
```

**Odoo Setup:**
1. Create dedicated user: Settings → Users → New
   - Name: "AI Helpdesk Agent"
   - Access Rights: Helpdesk / User
2. Generate API Key: As that user → Preferences → API Keys → Generate
3. Copy API key to `.env`

### 2. Create Knowledge Base (Google Sheets)
Create a Google Sheet with these columns:

| Column | Required | Description |
|--------|----------|-------------|
| `id` | Yes | Unique ID (e.g., `KB-001`) |
| `title` | Yes | Short summary |
| `problem` | Yes | Detailed symptoms |
| `solution` | Yes | Resolution steps |
| `category` | No | Routing category (matches `ROUTING_RULES`) |
| `tags` | No | Comma-separated keywords |
| `assigned_team` | No | Default team |
| `assigned_user` | No | Default user |
| `status` | No | `active`, `draft`, `archived` (default: `active`) |

**Important**: Share the sheet with your Google Service Account email (from `secrets/google-sa-key.json`).

### 3. Add Google Service Account Key
1. Google Cloud Console → IAM → Service Accounts → Create Key (JSON)
2. Save as `secrets/google-sa-key.json`

### 4. Run KB Sync
```bash
curl -X POST http://localhost:8000/kb/sync
# Or: python -m jobs.kb_sync
```

### 5. Configure Routing Rules
Edit `app/agent/router.py`:
```python
ROUTING_RULES = {
    "account_access": {"team": "IT Support", "user": "it@company.com"},
    "billing": {"team": "Finance", "user": "finance@company.com"},
    "technical": {"team": "Engineering", "user": "eng@company.com"},
    "default": {"team": "Helpdesk", "user": "helpdesk@company.com"},
}
```

### 6. Test Full Pipeline
```bash
# Test Odoo connection
curl http://localhost:8000/odoo/test

# Test polling (fetches recent tickets)
curl http://localhost:8000/odoo/poll-test

# Manually process a ticket
curl -X POST http://localhost:8000/tickets/123/process
```

### 7. Enable Drift Detection (Optional)
```bash
# Run drift check manually
curl -X POST http://localhost:8000/drift/check

# View suggestions
curl http://localhost:8000/drift/suggestions
```

## Configuration

All settings via `.env` (see `.env.example`):

| Variable | Description |
|----------|-------------|
| `ODOO_URL` | Odoo SaaS URL (e.g., `https://mycompany.odoo.com`) |
| `ODOO_DB` | Database name |
| `ODOO_API_KEY` | API key from dedicated user preferences |
| `DATABASE_URL` | PostgreSQL connection |
| `VECTOR_BACKEND` | `qdrant` or `pgvector` |
| `QDRANT_URL` | Qdrant endpoint (local: `http://localhost:6333`) |
| `GOOGLE_SHEETS_URL` | Full Google Sheets URL |
| `GOOGLE_SERVICE_ACCOUNT_KEY_PATH` | Path to service account JSON |
| `SIMILARITY_THRESHOLD` | Minimum cosine similarity (default: 0.75) |
| `TOP_K_MATCHES` | Max KB results (default: 3) |
| `POLLING_ENABLED` | Enable/disable polling (default: true) |
| `POLLING_INTERVAL_SECONDS` | Poll interval (default: 60) |

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/health` | Health check (DB, Vector DB, Poller) |
| `POST` | `/tickets/{id}/process` | Manual ticket processing |
| `POST` | `/tickets/batch-process` | Process multiple tickets |
| `POST` | `/kb/sync` | Trigger KB sync from Google Sheets |
| `GET` | `/kb/search?q=...` | Search KB directly |
| `POST` | `/drift/check` | Trigger drift check |
| `GET` | `/drift/suggestions` | List drift suggestions |
| `POST` | `/drift/suggestions/{id}/approve` | Approve suggestion |
| `GET` | `/poller/status` | Poller statistics |
| `GET` | `/odoo/test` | Test Odoo connection |
| `GET` | `/odoo/poll-test` | Test polling fetch |

## Running Jobs Manually

```bash
# Sync KB from Google Sheets
python -m jobs.kb_sync

# Check drift on closed tickets
python -m jobs.drift_check
```

## Customization

### Embedding Model
Change `EMBEDDING_MODEL` in `.env`:
- `all-MiniLM-L6-v2` (384-dim, fast, default)
- `BAAI/bge-small-en-v1.5` (384-dim, better quality)
- `intfloat/multilingual-e5-small` (multilingual)

### Drift Detection
Replace `llm_compare` in `app/agent/drift.py` with your LLM (OpenAI, Anthropic, local).

## Project Structure

```
odoo-helpdesk-agent/
├── app/                    # Main Starlette application
│   ├── main.py             # (Legacy FastAPI entry - not used)
│   ├── starlette_app.py    # Actual entry point + routes
│   ├── config.py           # Settings (no pydantic)
│   ├── database.py         # SQLAlchemy + pgvector models
│   ├── odoo_client.py      # Odoo /json/2 client (Bearer token)
│   ├── pydantic_patch.py   # Compatibility patch
│   ├── kb/                 # Knowledge base module
│   │   ├── models.py       # KBEntry, KBMatch
│   │   ├── embeddings.py   # Sentence-transformers
│   │   ├── sheets_sync.py  # Google Sheets → Vector DB
│   │   └── search.py       # Vector search (Qdrant/pgvector)
│   ├── agent/              # Ticket processing
│   │   ├── handler.py      # Pipeline + webhook handler
│   │   ├── responder.py    # Log note generation
│   │   ├── router.py       # Assignment routing
│   │   ├── drift.py        # Drift detection
│   │   └── poller.py       # Background polling loop
│   └── schemas.py          # Response models
├── jobs/                   # CLI jobs
│   ├── kb_sync.py
│   └── drift_check.py
├── docker/                 # Docker configs
│   ├── Dockerfile
│   ├── Dockerfile.jobs
│   ├── docker-compose.yml
│   └── init-pgvector.sql
├── scripts/
│   ├── setup_native.sh     # Native Ubuntu setup
│   ├── start_services.sh   # Start API + poller
│   └── deploy_huawei.sh    # Huawei deployment helper
├── run_app.py              # Main entry point
├── .env.example
├── requirements.txt
└── README.md
```

## License

MIT