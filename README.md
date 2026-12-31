# Odoo Helpdesk AI Agent

AI-powered automation for Odoo Helpdesk tickets:
- **KB Search**: Semantic search against knowledge base using pgvector
- **Auto-Response**: Rich HTML log notes with suggested solutions
- **Smart Routing**: Auto-assign to teams/users based on KB category (with leave-aware fallback)
- **Drift Detection**: Compare AI suggestions vs human replies, suggest KB updates
- **Tool Calling Framework**: Structured tool registry with permissions, approval workflows, and audit logging (Phase 3)
- **Skills Architecture**: Reusable workflow instructions (SKILL.md) with dynamic loading and selection (Phase 4)

## Architecture

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                            EXTERNAL INTERFACES                               │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌──────────────────┐  │
│  │   Odoo      │  │  Webhook    │  │  REST API   │  │  AG-UI / MCP     │  │
│  │  (SaaS v20) │  │  (future)   │  │  (FastAPI)  │  │  (planned)       │  │
│  └──────┬──────┘  └──────┬──────┘  └──────┬──────┘  └────────┬─────────┘  │
└─────────┼────────────────┼────────────────┼─────────────────┼────────────┘
          │                │                │                 │
          ▼                ▼                ▼                 ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                           FASTAPI APPLICATION                                │
│  ┌─────────────────┐  ┌─────────────────┐  ┌────────────────────────────┐  │
│  │  Auth & Rate    │  │  Tool Registry  │  │  Pipeline Orchestrator     │  │
│  │  Limiting       │  │  (13 tools)     │  │  (10 pluggable steps +     │  │
│  └────────┬────────┘  └────────┬────────┘  │  skills injection)         │  │
│           │                    │                          │                 │
│           ▼                    ▼                          ▼                 │
│  ┌─────────────────────────────────────────────────────────────────────┐  │
│  │                    TOOL EXECUTION ENGINE                             │  │
│  │  ┌─────────┐ ┌─────────┐ ┌─────────┐ ┌─────────┐ ┌──────────────┐  │  │
│  │  │Validate │ │Permiss. │ │ Approve │ │ Execute │ │ Audit Log    │  │  │
│  │  │Params   │ │ Check   │ │ Workflow│ │ Tool    │ │ (immutable)  │  │  │
│  │  └─────────┘ └─────────┘ └─────────┘ └─────────┘ └──────────────┘  │  │
│  └─────────────────────────────────────────────────────────────────────┘  │
│           │                          │                                       │
│           ▼                          ▼                                       │
│  ┌─────────────────────────────────────────────────────────────────────┐  │
│  │                    SKILLS INJECTION LAYER                            │  │
│  │  ┌─────────────────┐ ┌─────────────────┐ ┌──────────────────────┐  │  │
│  │  │ Skill Loader    │ │ Skill Injector  │ │ Active Skill Context │  │  │
│  │  │ (dynamic load   │ │ (inject into    │ │ (category, tags,     │  │  │
│  │  │  from skills/   │ │  LLM prompts)   │ │  system, issue_type) │  │  │
│  │  └─────────────────┘ └─────────────────┘ └──────────────────────┘  │  │
│  └─────────────────────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────────────────────┘
          │                    │                          │
          ▼                    ▼                          ▼
┌──────────────────┐ ┌──────────────────┐ ┌──────────────────────────────┐
│   PostgreSQL     │ │   Ollama         │ │   Odoo Helpdesk              │
│   + pgvector     │ │   (embeddings    │ │   (JSON-RPC /json/2)         │
│   (KB, Audit,    │ │    + LLM)        │ │   • get_ticket               │
│    Approvals,    │ │                  │ │   • assign_ticket            │
│    Processed)    │ │  Models:         │ │   • add_log_note             │
└──────────────────┘ └──────────────────┘ └──────────────────────────────┘
```

**Zero Data Egress**: All ML runs on your Ollama server (embeddings + LLM). No data leaves your network.

## How It Works

### KB Extraction Pipeline (Batch - runs once or periodically)

```
tickets_raw.csv (334 unique tickets)
        │
        ▼
┌─────────────────────────────────────────┐
│  Deduplication                          │
│  - Hash: ticket_name + description      │
│  - Keeps first occurrence               │
└─────────────────────────────────────────┘
        │
        ▼
┌─────────────────────────────────────────┐
│  LLM Extraction (per ticket)            │
│  Model: KB_LLM_MODEL (gpt-oss:20b)      │
│  Input: Ticket Number, Subject, Customer,│
│         Assignee, Team, Description,    │
│         Log Notes                       │
│  Output: Structured JSON:               │
│  {                                       │
│    title: "Concise summary",            │
│    problem: "Clean symptoms",           │
│    solution: ["Step 1", "Step 2", ...], │
│    root_cause: "Technical reason",      │
│    category: "procurement|finance_fi_co| │
│              sales|project|...",         │
│    tags: ["keyword1", "keyword2"],      │
│    assigned_team: "Team from ticket",   │
│    assigned_user: "User from ticket",   │
│    risk_level: "Low/Medium/High",       │
│    confidence_score: 0.0-1.0            │
│  }                                       │
└─────────────────────────────────────────┘
        │
        ▼
┌─────────────────────────────────────────┐
│  Embedding Generation                   │
│  Model: EMBEDDING_MODEL (bge-m3:latest) │
│  Input: title + problem + solution +    │
│         root_cause (concatenated)       │
│  Output: 1024-dim vector (normalized)   │
└─────────────────────────────────────────┘
        │
        ▼
┌─────────────────────────────────────────┐
│  Database Upsert (pgvector)             │
│  Table: kb_entries                      │
│  Columns: id, title, problem, solution, │
│           category, tags, assigned_team,│
│           assigned_user, status,        │
│           source_row_id, embedding,     │
│           created_at, updated_at        │
└─────────────────────────────────────────┘
```

### Ticket Processing Pipeline (Real-time - runs on each new ticket)

```
New Ticket Created in Odoo
        │
        ▼
┌─────────────────────────────────────────┐
│  Poller (60s interval)                  │
│  - Fetches new/updated tickets          │
│  - Checks processed_tickets (idempotent)│
└─────────────────────────────────────────┘
        │
        ▼
┌─────────────────────────────────────────┐
│  1. Fetch Ticket from Odoo              │
│     - get_ticket(ticket_id)             │
│     - Includes: name, description,      │
│       tags, messages                    │
└─────────────────────────────────────────┘
        │
        ▼
┌─────────────────────────────────────────┐
│  2. Search KB (Semantic Search)         │
│     Query: ticket.name + "\n" +         │
│            ticket.description           │
│     Embedding: bge-m3:latest            │
│     Search: pgvector cosine similarity  │
│     Filter: score >= SIMILARITY_THRESHOLD│
│     Limit: TOP_K_MATCHES (3)            │
│     Returns: KBMatch[] with score       │
└─────────────────────────────────────────┘
        │
        ▼
┌─────────────────────────────────────────┐
│  3. Classify Ticket (Phase 2)           │
│     - Category: 9 SAP S/4 modules       │
│     - Priority: Critical/High/Med/Low   │
│     - Missing info detection            │
│     - Entity extraction (error codes,   │
│       tcodes, modules, versions)        │
└─────────────────────────────────────────┘
        │
        ▼
┌─────────────────────────────────────────┐
│  4. Generate Log Note                   │
│     If matches: generate_log_note()     │
│       - Shows best match + confidence   │
│       - Root cause, solution steps      │
│       - Other possible matches          │
│       - Internal review notes           │
│       - Customer draft response         │
│     If NO matches: generate_draft_note()│
└─────────────────────────────────────────┘
        │
        ▼
┌─────────────────────────────────────────┐
│  5. Evaluate Response Quality (Phase 2) │
│     - 7 dimensions: accuracy, relevance,│
│       completeness, clarity, evidence,  │
│       safety, tone                      │
│     - Heuristic or LLM-as-judge         │
│     - Escalation trigger if low quality │
└─────────────────────────────────────────┘
        │
        ▼
┌─────────────────────────────────────────┐
│  6. Post Log Note to Odoo (Phase 3)     │
│     Tool: add_log_note                  │
│     - Requires approval for write ops   │
│     - Audit logged                      │
└─────────────────────────────────────────┘
        │
        ▼
┌─────────────────────────────────────────┐
│  7. Assign Ticket (Leave-Aware)         │
│     Tool: assign_ticket                 │
│     - Requires approval                 │
│     - route_ticket() → category →       │
│       ROUTING_RULES[category]           │
│     - resolve_assignee_ids():           │
│       1. Try PRIMARY                    │
│       2. If on leave → BACKUP           │
│       3. If on leave → HOLIDAY          │
│       4. Fallback to PRIMARY            │
└─────────────────────────────────────────┘
        │
        ▼
┌─────────────────────────────────────────┐
│  8. Track Processed (Idempotency)       │
└─────────────────────────────────────────┘
```

## Phase Status

| Phase | Status | Description |
|-------|--------|-------------|
| **Phase 1** | ✅ Complete | Security hardening, FastAPI migration, config fixes, script consolidation |
| **Phase 2** | ✅ Complete | Pluggable pipeline (10 steps), ticket classification, response evaluation, hybrid search |
| **Phase 3** | ✅ Complete | Tool calling framework: 13 tools, permissions, approval workflow, audit logging |
| **Phase 4** | ✅ Complete | Skills architecture: 9 skills, dynamic loader, SKILL.md format, LLM injection |
| **Phase 5** | 📋 Planned | Memory system, multi-agent evaluation |
| **Phase 6** | 📋 Planned | AG-UI/MCP/OpenBot integration |
| **Phase 5** | 📋 Planned | Memory system, multi-agent evaluation |
| **Phase 6** | 📋 Planned | AG-UI/MCP/OpenBot integration |

## Quick Start (Local)

```bash
# 1. Clone and enter
cd odoo-helpdesk-agent

# 2. Start infrastructure (PostgreSQL + pgvector + Redis)
cd docker && docker compose up -d

# 3. Set up Python environment
cd ..
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# 4. Configure environment
cp .env.example .env
# Edit .env with your credentials

# 5. Ensure Ollama server has required models
# On your Ollama server:
#   ollama pull bge-m3:latest             # embeddings (1024-dim)
#   ollama pull gpt-oss:20b               # KB extraction (quality)
#   ollama pull llama3.1:8b               # Responder (speed)

# 6. Initialize database tables
python -c "from app.database import init_db; init_db()"

# 7. Start API server
python run_app.py

# 8. Test
curl http://localhost:8000/health
curl -H "X-API-Key: test" http://localhost:8000/odoo/test
```

## Configuration (.env)

```bash
# --- Odoo ---
ODOO_URL=https://your-company.odoo.com
ODOO_DB=your-company
ODOO_API_KEY=your_api_key_here

# --- PostgreSQL + pgvector ---
DATABASE_URL=postgresql+psycopg2://postgres:postgres@localhost:5432/odoo_agent
VECTOR_BACKEND=pgvector

# --- Ollama ---
OLLAMA_HOST=http://localhost:11434
KB_LLM_MODEL=gpt-oss:20b        # Quality extraction
RESPONDER_MODEL=llama3.1:8b     # Fast response
EMBEDDING_MODEL=bge-m3:latest   # 1024-dim embeddings

# --- Agent Behavior ---
SIMILARITY_THRESHOLD=0.60       # Minimum cosine similarity for KB match
TOP_K_MATCHES=3

# --- Security ---
API_KEYS=key1,key2,key3         # Comma-separated API keys (required in prod)
RATE_LIMIT_REQUESTS=100         # Per window
RATE_LIMIT_WINDOW=60            # Seconds
```

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | `/health` | Health check (DB, Vector DB, Poller) |
| POST | `/webhook/ticket` | Receive Odoo webhook |
| POST | `/tickets/{id}/process` | Manually process ticket |
| POST | `/tickets/batch-process` | Process multiple tickets |
| GET | `/kb/search?q=...` | Semantic KB search |
| POST | `/kb/sync` | Sync KB from Google Sheets |
| POST | `/drift/check` | Trigger drift detection |
| GET | `/drift/suggestions` | Get pending drift suggestions |
| GET | `/poller/status` | Poller statistics |
| GET | `/odoo/test` | Test Odoo connection |

## Tool Calling (Phase 3)

The agent now has **13 structured tools** with full governance:

### Odoo Tools
| Tool | Category | Approval | Description |
|------|----------|----------|-------------|
| `get_ticket` | Read | No | Fetch full ticket details |
| `search_kb` | Read | No | Semantic KB search |
| `search_similar_tickets` | Read | No | Search historical Odoo tickets |
| `get_user_id` | Read | No | Lookup user by email |
| `get_team_id` | Read | No | Lookup team by name |
| `add_log_note` | Write | **Yes** | Post internal log note |
| `assign_ticket` | Write | **Yes** | Assign ticket to user/team |
| `update_ticket_status` | Write | **Yes** | Change ticket stage |
| `update_ticket_priority` | Write | **Yes** | Change priority (1-4) |
| `create_ticket_activity` | Write | **Yes** | Create follow-up activity |
| `escalate_ticket` | Admin | **Yes** | Escalate with reason |

### KB Tools
| Tool | Category | Approval | Description |
|------|----------|----------|-------------|
| `create_kb_entry` | Write | No | Create KB entry from resolution |
| `update_kb_entry` | Write | No | Update existing KB entry |

### Tool Governance
- **Validation**: JSON Schema parameter validation with sanitization
- **Permissions**: Role-based (Admin, Senior, Agent, Team Lead, Viewer, System)
- **Approval**: Human-in-the-loop for all write operations
- **Audit**: Immutable log of every tool execution (call_id, params, result, timing)

## Skills Setup & Testing (Phase 4)

### Skill Setup

Skills auto-discover on startup. No configuration needed:

```bash
# Skills load automatically from skills/ directory
cd /home/andrew/odoo-helpdesk-agent
python -c "
from app.skills import get_skill_loader
loader = get_skill_loader()
print(f'Loaded {len(loader._skills)} skills')
print(f'Skills: {list(loader._skills.keys())}')
"
```

### Skill Testing

Test skill selection for different ticket contexts:

```bash
python -c "
from app.skills import get_skill_loader

loader = get_skill_loader()

# Test SAP B1 ticket context
skills = loader.get_skills_for_context({
    'category': 'sap_b1',
    'tags': ['sap', 'b1'],
    'system': 'SAP Business One'
})
print('SAP B1 skills:', [s.metadata.name for s in skills])

# Test network ticket context
skills = loader.get_skills_for_context({
    'category': 'network',
    'tags': ['network', 'connectivity'],
    'issue_type': 'connectivity'
})
print('Network skills:', [s.metadata.name for s in skills])

# Test HANA ticket context
skills = loader.get_skills_for_context({
    'category': 'hana',
    'tags': ['hana', 'database']
})
print('HANA skills:', [s.metadata.name for s in skills])

# Test Windows ticket context
skills = loader.get_skills_for_context({
    'category': 'windows',
    'tags': ['windows', 'server']
})
print('Windows skills:', [s.metadata.name for s in skills])
")
```

### Creating a New Skill

1. Create directory:
```bash
mkdir -p skills/my-skill
```

2. Create `skills/my-skill/SKILL.md`:
```markdown
---
name: my-skill
version: 1.0.0
description: My custom skill
trigger:
  - always
priority: 50
tools:
  - search_kb
required_permissions:
  - read
---

# My Skill

## Purpose
What this skill does.

## Workflow
Step-by-step procedures.
```

3. Restart the application (skills auto-discover on startup).

### Example: Calling a Tool via API
```bash
# Search KB (no approval needed)
curl -H "X-API-Key: test" "http://localhost:8000/kb/search?q=wbs+element&top_k=3&threshold=0.60"

# Add log note (requires approval workflow)
# 1. Request approval
curl -X POST -H "X-API-Key: test" http://localhost:8000/tools/approval \
  -d '{"tool_name": "add_log_note", "parameters": {"ticket_id": 123, "body": "<p>Solution...</p>"}}'

# 2. Approve (by reviewer)
curl -X POST -H "X-API-Key: test" http://localhost:8000/tools/approval/{approval_id}/approve \
  -d '{"reviewer": "lead@company.com", "reason": "Verified solution"}'

# 3. Tool executes automatically after approval
```

## Skills Architecture (Phase 4)

The agent now supports **reusable skills** — self-contained workflow instructions that can be dynamically loaded and selected based on ticket context.

### Skill Format (SKILL.md)

Each skill lives in `skills/<skill-name>/SKILL.md` with frontmatter and markdown sections:

```markdown
---
name: skill-name
version: 1.0.0
description: Brief description
trigger:
  - category: "sap_b1"
  - tags: ["sap", "b1"]
  - condition: "system == 'SAP Business One'"
priority: 30
tools:
  - search_kb
  - get_ticket
required_permissions:
  - read
---

# Skill Name

## Purpose
What this skill does.

## Workflow
Step-by-step procedures.

## Tool Usage
Which tools this skill uses.
```

### Skill Loading & Selection

Skills are loaded dynamically at startup and selected based on ticket context:

| Skill | Trigger | Priority | Tools |
|-------|---------|----------|-------|
| `triage` | Always | 10 | `search_kb`, `get_ticket` |
| `kb-research` | Always | 20 | `search_kb`, `search_similar_tickets`, `get_ticket` |
| `sap-b1-troubleshooting` | Category `sap_b1` | 30 | `search_kb`, `search_similar_tickets`, `get_ticket` |
| `hana-troubleshooting` | Category `hana` | 30 | `search_kb`, `search_similar_tickets`, `get_ticket` |
| `linux-troubleshooting` | Category `linux` | 30 | `search_kb`, `search_similar_tickets`, `get_ticket` |
| `windows-troubleshooting` | Category `windows` | 30 | `search_kb`, `search_similar_tickets`, `get_ticket` |
| `network-troubleshooting` | Category `network` | 30 | `search_kb`, `search_similar_tickets`, `get_ticket` |
| `incident-escalation` | Conditions (SLA breach, 3+ attempts) | 90 | `escalate_ticket`, `create_ticket_activity`, `assign_ticket`, `add_log_note` |
| `resolution-quality` | Always | 50 | `search_kb`, `get_ticket` |

### Skill Selection Example

For a ticket with category `sap_b1` and tags `["sap", "b1"]`:
- **Always-run skills**: `triage`, `kb-research`, `resolution-quality`
- **Category match**: `sap-b1-troubleshooting`
- **Total active skills**: 4 (executed in priority order: 10, 20, 30, 50)

For a network connectivity ticket:
- **Always-run skills**: `triage`, `kb-research`, `resolution-quality`
- **Category match**: `network-troubleshooting`
- **Total active skills**: 4

### Skill Injection into LLM

Active skills are formatted into a prompt injected into the LLM system prompt:

```python
skill_prompt = skill_injector.build_skill_prompt({
    "category": "sap_b1",
    "tags": ["sap", "b1"],
    "system": "SAP Business One"
})
```

This provides the LLM with structured workflow guidance, tool availability, and best practices specific to the ticket type.

### Adding New Skills

1. Create directory: `skills/my-skill/`
2. Create `SKILL.md` with frontmatter and workflow
3. Restart application (skills auto-discovered on startup)

### Skill Design Principles

- **Single Responsibility**: Each skill covers one domain/troubleshooting area
- **Declarative Triggers**: Define when skill applies via category, tags, conditions
- **Tool Contracts**: List required tools in frontmatter for validation
- **Priority Ordering**: Lower number = higher priority (runs first)
- **Reusability**: Skills are stateless, composable, and reusable across pipelines

```
odoo-helpdesk-agent/
├── app/
│   ├── main.py              # FastAPI application
│   ├── config.py            # Pydantic Settings v2
│   ├── database.py          # SQLAlchemy + pgvector models
│   ├── security.py          # Auth, rate limiting, input sanitization
│   ├── schemas.py           # Pydantic v2 API models
│   ├── odoo_client.py       # JSON-RPC client
│   ├── kb/
│   │   ├── search.py        # Vector search (pgvector)
│   │   ├── embeddings.py    # Ollama embeddings
│   │   ├── hybrid_search.py # BM25 + vector fusion
│   │   ├── models.py        # KBEntry, KBMatch
│   │   └── sheets_sync.py   # Google Sheets sync
│   ├── agent/
│   │   ├── pipeline.py      # 10-step pluggable pipeline
│   │   ├── classifier.py    # Ticket classification (Phase 2)
│   │   ├── evaluator.py     # Response quality eval (Phase 2)
│   │   ├── tool_calling.py  # LLM tool integration (Phase 3)
│   │   ├── handler.py       # Webhook/poller handler
│   │   ├── responder.py     # HTML log note generation
│   │   ├── router.py        # Assignment routing
│   │   ├── drift.py         # Drift detection
│   │   └── poller.py        # Background polling
│   └── tools/               # Tool calling framework (Phase 3)
│       ├── schema.py        # Tool definitions (13 tools)
│       ├── executor.py      # Execution engine
│       ├── permissions.py   # RBAC
│       ├── approval.py      # Human approval workflow
│       └── __init__.py
│   └── skills/              # Skills architecture (Phase 4)
│       ├── loader.py        # Dynamic skill discovery & loading
│       ├── injector.py      # Skill context injection into LLM prompts
│       └── __init__.py
├── skills/                  # Skill definitions (Phase 4)
│   ├── triage/SKILL.md
│   ├── kb-research/SKILL.md
│   ├── sap-b1-troubleshooting/SKILL.md
│   ├── hana-troubleshooting/SKILL.md
│   ├── linux-troubleshooting/SKILL.md
│   ├── windows-troubleshooting/SKILL.md
│   ├── network-troubleshooting/SKILL.md
│   ├── incident-escalation/SKILL.md
│   └── resolution-quality/SKILL.md
├── scripts/
│   ├── kb_create.py         # Unified KB creation (CSV + Google Sheets)
│   ├── kb_llm.py            # Multi-provider LLM client
│   └── archive/             # Legacy scripts
├── jobs/                    # CLI entry points
├── docker/                  # Docker Compose + Dockerfiles
├── tests/                   # Unit tests (13 passing)
└── README.md
```

## Deployment

### Docker (Local)
```bash
cd docker && docker compose up -d
```

### Production (Neon + Ollama)
1. Provision Neon PostgreSQL with pgvector
2. Set `DATABASE_URL` to Neon connection string
3. Run `CREATE EXTENSION IF NOT EXISTS vector;` in Neon SQL Editor
4. Configure `OLLAMA_HOST` to your Ollama server
5. Set `API_KEYS` with secure random keys (`openssl rand -hex 32`)
6. Set `ENVIRONMENT=production`

## License

MIT