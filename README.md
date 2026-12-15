# Odoo Helpdesk AI Agent

AI-powered automation for Odoo Helpdesk tickets:
- **KB Search**: Semantic search against Google Sheets knowledge base
- **Auto-Response**: Log notes with suggested solutions
- **Smart Routing**: Assign to teams/users based on KB category or tags
- **Drift Detection**: Compare AI suggestions vs human replies, suggest KB updates

## Architecture

```
┌─────────────┐     Webhook      ┌──────────────┐     KB Search     ┌─────────────┐
│   Odoo      │ ──────────────►  │  FastAPI     │ ──────────────►  │  Vector DB  │
│  (SaaS v20) │   helpdesk.ticket│  (Agent)     │   (cosine sim)    │  (Qdrant/   │
└─────────────┘                  └──────────────┘                   │  pgvector)  │
       ▲                              │                              └─────────────┘
       │                              │                                      ▲
       │         Odoo JSON-RPC        │                                      │
       └──────────────────────────────┘                                      │
                                                                  ┌─────────┴─────────┐
                                                                  │  Google Sheets  │
                                                                  │  (KB Source)    │
                                                                  └─────────────────┘
```

## Quick Start (Local)

```bash
# 1. Clone and enter
cd odoo-helpdesk-agent

# 2. Run setup script
chmod +x scripts/setup_local.sh
./scripts/setup_local.sh

# 3. Edit .env with your credentials
#    - Odoo URL, DB, username, API key
#    - Google Sheets URL
#    - Place Google Service Account key at secrets/google-sa-key.json

# 4. Create Google Sheet with KB columns (see below)

# 5. Sync KB
cd docker && docker compose --profile jobs run --rm kb-sync

# 6. Start API
docker compose up api

# 7. Test
curl -X POST http://localhost:8000/webhook/ticket \
  -H "Content-Type: application/json" \
  -d '{"id": 123}'

# API docs: http://localhost:8000/docs
```

## Google Sheets KB Format

Create a Google Sheet with these columns (case-insensitive):

| Column | Required | Description |
|--------|----------|-------------|
| `id` | Yes | Unique ID (e.g., `KB-001`) |
| `title` | Yes | Short summary |
| `problem` | Yes | Detailed symptoms |
| `solution` | Yes | Resolution steps |
| `category` | No | Routing category (matches `ROUTING_RULES`) |
| `tags` | No | Comma-separated keywords |
| `assigned_team` | No | Default team for this KB entry |
| `assigned_user` | No | Default user for this KB entry |
| `status` | No | `active`, `draft`, `archived` (default: `active`) |

**Important**: Share the sheet with your Google Service Account email (from `secrets/google-sa-key.json`).

## Configuration

All settings via `.env` (see `.env.example`):

| Variable | Description |
|----------|-------------|
| `ODOO_URL` | Odoo SaaS URL (e.g., `https://mycompany.odoo.com`) |
| `ODOO_DB` | Database name |
| `ODOO_USERNAME` | Dedicated agent user login |
| `ODOO_API_KEY` | API key from user preferences |
| `DATABASE_URL` | PostgreSQL connection (local: `postgresql+asyncpg://postgres:postgres@localhost:5432/odoo_agent`) |
| `VECTOR_BACKEND` | `qdrant` or `pgvector` |
| `QDRANT_URL` | Qdrant endpoint (local: `http://localhost:6333`) |
| `GOOGLE_SHEETS_URL` | Full Google Sheets URL |
| `GOOGLE_SERVICE_ACCOUNT_KEY_PATH` | Path to service account JSON |
| `SIMILARITY_THRESHOLD` | Minimum cosine similarity (default: 0.75) |
| `TOP_K_MATCHES` | Max KB results (default: 3) |

## Odoo Setup

1. **Create dedicated user**: Settings → Users → New
   - Name: "AI Helpdesk Agent"
   - Login: `agent@yourcompany.com`
   - Access Rights: Helpdesk / User (or Administrator for full access)
2. **Generate API Key**: As that user, go to Preferences → API Keys → Generate
3. **Configure Webhook** (in Odoo):
   - Settings → Technical → Webhooks → New
   - Model: `helpdesk.ticket`
   - Events: `On Creation`, `On Update`
   - URL: `https://your-agent-url/webhook/ticket`
   - Secret: (optional, add validation later)

## Local Development

```bash
# Run tests
cd odoo-helpdesk-agent
pip install -e ".[dev]"
pytest -v

# Run API with hot reload (outside Docker)
uvicorn app.main:app --reload --port 8000

# Run jobs manually
python -m jobs.kb_sync
python -m jobs.drift_check
```

## Huawei Cloud Deployment

```bash
# Build deployment packages
chmod +x scripts/deploy_huawei.sh
./scripts/deploy_huawei.sh

# Creates in build_huawei/:
# - api.zip        → FunctionGraph HTTP function
# - kb_sync.zip    → FunctionGraph Timer (daily 2 AM)
# - drift_check.zip → FunctionGraph Timer (daily 3 AM)
```

### Huawei Resources Needed

| Resource | Purpose |
|----------|---------|
| **FunctionGraph** | Serverless functions (API, KB Sync, Drift Check) |
| **RDS PostgreSQL** | Primary DB + pgvector extension |
| **CCE (Kubernetes)** | Qdrant vector DB (or use pgvector-only mode) |
| **VPC** | Network isolation for RDS/CCE |
| **Secret Manager** | Store credentials securely |

### FunctionGraph Configuration

1. **API Function**:
   - Runtime: Python 3.10
   - Handler: `main.handler`
   - ZIP: `api.zip`
   - Trigger: HTTP
   - Env vars: All from `.env`
   - VPC: Attach to RDS/CCE VPC

2. **KB Sync Function**:
   - Runtime: Python 3.10
   - Handler: `main.handler`
   - ZIP: `kb_sync.zip`
   - Trigger: Timer (Cron: `0 2 * * *`)

3. **Drift Check Function**:
   - Runtime: Python 3.10
   - Handler: `main.handler`
   - ZIP: `drift_check.zip`
   - Trigger: Timer (Cron: `0 3 * * *`)

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/health` | Health check |
| `POST` | `/webhook/ticket` | Odoo webhook receiver |
| `POST` | `/tickets/{id}/process` | Manual ticket processing |
| `POST` | `/kb/sync` | Trigger KB sync |
| `GET` | `/kb/search?q=...` | Search KB |
| `POST` | `/drift/check` | Trigger drift check |
| `GET` | `/drift/suggestions` | List drift suggestions |
| `POST` | `/drift/suggestions/{id}/approve` | Approve suggestion |
| `GET` | `/odoo/test` | Test Odoo connection |

## Customization

### Routing Rules
Edit `app/agent/router.py`:
```python
ROUTING_RULES = {
    "your_category": {"team": "Your Team", "user": "user@company.com"},
    # ...
}
```

### Drift Detection
Replace `llm_compare` in `app/agent/drift.py` with your LLM (OpenAI, Anthropic, local).

### Embedding Model
Change `EMBEDDING_MODEL` in `.env`:
- `all-MiniLM-L6-v2` (384-dim, fast, default)
- `BAAI/bge-small-en-v1.5` (384-dim, better quality)
- `intfloat/multilingual-e5-small` (multilingual)

## Project Structure

```
odoo-helpdesk-agent/
├── app/                    # Main FastAPI application
│   ├── main.py             # Entry point + routes
│   ├── config.py           # Settings
│   ├── database.py         # SQLAlchemy + pgvector models
│   ├── odoo_client.py      # Odoo JSON-RPC client
│   ├── kb/                 # Knowledge base module
│   │   ├── models.py       # KBEntry, KBMatch
│   │   ├── embeddings.py   # Sentence-transformers
│   │   ├── sheets_sync.py  # Google Sheets → Vector DB
│   │   └── search.py       # Vector search (Qdrant/pgvector)
│   ├── agent/              # Ticket processing
│   │   ├── handler.py      # Webhook + pipeline
│   │   ├── responder.py    # Log note generation
│   │   ├── router.py       # Assignment routing
│   │   └── drift.py        # Drift detection
│   └── schemas.py          # Pydantic models
├── jobs/                   # CLI jobs
│   ├── kb_sync.py
│   └── drift_check.py
├── tests/                  # Unit tests
├── docker/                 # Docker configs
│   ├── Dockerfile
│   ├── Dockerfile.jobs
│   ├── docker-compose.yml
│   └── init-pgvector.sql
├── scripts/
│   ├── setup_local.sh      # One-command local setup
│   └── deploy_huawei.sh    # Huawei deployment helper
├── .env.example
├── requirements.txt
├── pyproject.toml
└── README.md
```

## License

MIT