# Odoo Helpdesk AI Agent - Architectural Assessment

**Date:** 2026-12-31  
**Version:** 1.0  
**Status:** Assessment Complete - Ready for Review

---

## Executive Summary

The project implements a **functional Odoo Helpdesk automation agent** with:
- ✅ Odoo SaaS v20 integration (polling + webhooks)
- ✅ Semantic KB search via pgvector/Qdrant + Ollama embeddings
- ✅ HTML log note generation with solutions/root causes
- ✅ Auto-assignment with leave-aware fallback
- ✅ Drift detection (AI vs human reply comparison)
- ✅ KB creation from raw tickets via LLM extraction
- ✅ Google Sheets bidirectional KB sync

**Key Architectural Gap:** The current system is a **monolithic single-agent pipeline** with hard-coded logic. It lacks the **tool calling framework**, **skills architecture**, **multi-agent orchestration**, **memory system**, and **security/approval layers** required for the target "Intelligent IT Support Assistant" vision.

---

## 1. Current Architecture

### 1.1 System Overview

```mermaid
flowchart TB
    subgraph External["External Systems"]
        Odoo["Odoo Helpdesk\n(SaaS v20)"]
        Ollama["Ollama Server\n(Embeddings + LLM)"]
        Sheets["Google Sheets\n(KB Source)"]
    end

    subgraph App["Odoo Helpdesk Agent (Starlette)"]
        API["Starlette API\nPort 8000"]
        
        subgraph Core["Core Services"]
            Poller["Ticket Poller\n(60s interval)"]
            Handler["Ticket Handler\n(Pipeline)"]
            Responder["HTML Log Note\nGenerator"]
            Router["Assignment\nRouter"]
            Drift["Drift\nDetector"]
        end
        
        subgraph KB["Knowledge Base"]
            Search["Vector Search\n(pgvector/Qdrant)"]
            Embed["Embeddings\n(Ollama bge-m3)"]
            Sync["Sheets Sync"]
        end
        
        subgraph Data["Data Layer"]
            DB[("PostgreSQL\n+ pgvector")]
            Processed[("Processed\nTickets")]
            Suggestions[("Drift\nSuggestions")]
        end
    end

    %% Connections
    Odoo -- "JSON-RPC /json/2\nBearer Token" --> Poller
    Odoo -- "JSON-RPC /json/2\nBearer Token" --> Handler
    Poller --> Handler
    Handler --> Search
    Handler --> Responder
    Handler --> Router
    Handler --> Odoo
    Responder --> Search
    Router --> Odoo
    Drift --> Odoo
    Drift --> Suggestions
    Search --> DB
    Embed --> Ollama
    Sync --> Sheets
    Sync --> DB
    Sync --> Embed
    Handler --> DB
    Handler --> Processed
    API --> Poller
    API --> Handler
    API --> Search
    API --> Sync
    API --> Drift
```

### 1.2 Ticket Processing Pipeline (Current)

```mermaid
sequenceDiagram
    participant Odoo
    participant Poller
    participant Handler
    participant Search
    participant Responder
    participant Router
    participant DB
    
    loop Every 60s
        Poller->>Odoo: get_new_tickets(since)
        Odoo-->>Poller: Ticket[] (id, name, description, tags, team, user)
    end
    
    Poller->>Handler: process_ticket(ticket_id)
    Handler->>DB: Check processed_tickets (idempotency)
    Handler->>Odoo: get_ticket(ticket_id) - full details
    Handler->>Search: search_kb(query = name + description)
    Search->>Embed: embed_text(query)
    Embed->>Ollama: embeddings API
    Search->>DB: pgvector cosine similarity
    DB-->>Search: KBMatch[] (top_k=3, threshold=0.4)
    Search-->>Handler: matches
    
    alt Has Matches
        Handler->>Responder: generate_log_note(ticket, matches)
    else No Matches
        Handler->>Responder: generate_draft_note(ticket)
    end
    
    Responder-->>Handler: HTML log note
    Handler->>Odoo: add_log_note(ticket_id, body, author_id)
    
    Handler->>Router: route_ticket(ticket, matches)
    Router-->>Handler: routing {team, user, backup, holiday}
    Handler->>Router: resolve_assignee_ids(odoo, routing)
    Router->>Odoo: get_user_id / get_team_id
    Router->>Odoo: check hr.leave (leave-aware)
    Router-->>Handler: (team_id, user_id, assignment_info)
    Handler->>Odoo: assign_ticket(ticket_id, user_id, team_id)
    
    Handler->>DB: INSERT processed_tickets (idempotency tracking)
```

### 1.3 Component Details

| Component | File | Responsibility | Key Characteristics |
|-----------|------|----------------|---------------------|
| **API Layer** | `app/starlette_app.py` | REST endpoints, startup/shutdown | Starlette (not FastAPI), CORS enabled |
| **Config** | `app/config.py` | Settings from .env | No Pydantic v2, simple class with lru_cache |
| **Database** | `app/database.py` | SQLAlchemy + pgvector models | Sync psycopg2, HNSW index, 3 tables |
| **Odoo Client** | `app/odoo_client.py` | JSON-RPC /json/2 Bearer auth | httpx + tenacity retry, v19/v20 compatible |
| **Poller** | `app/agent/poller.py` | Background polling thread | Global singleton, daemon thread |
| **Handler** | `app/agent/handler.py` | Main pipeline orchestration | Sync processing, BackgroundTasks wrapper |
| **Responder** | `app/agent/responder.py` | HTML log note generation | Template-based, confidence tiers, customer draft |
| **Router** | `app/agent/router.py` | Assignment with leave fallback | Hard-coded ROUTING_RULES, HR leave check |
| **Drift** | `app/agent/drift.py` | AI vs human reply comparison | Heuristic keyword overlap + LLM placeholder |
| **KB Search** | `app/kb/search.py` | Vector search abstraction | Strategy pattern (Qdrant/pgvector) |
| **Embeddings** | `app/kb/embeddings.py` | Ollama embeddings | LRU cached client, L2 normalization |
| **KB Models** | `app/kb/models.py` | Dataclasses for KBEntry/KBMatch | Full metadata (root_cause, risk, confidence) |
| **Sheets Sync** | `app/kb/sheets_sync.py` | Google Sheets ↔ DB | gspread, service account auth |

### 1.4 Data Models

```mermaid
erDiagram
    KB_ENTRY {
        string id PK "ticket-{number}"
        text title
        text problem
        text solution
        string category
        text[] tags
        string assigned_team
        string assigned_user
        string status "active/draft"
        integer source_row_id
        vector embedding "1024-dim (bge-m3)"
        timestamp created_at
        timestamp updated_at
    }
    
    KB_SUGGESTION {
        integer id PK
        integer ticket_id
        text ticket_title
        text ai_log_note
        text human_reply
        text drift_summary
        jsonb suggested_kb_entry
        string status "pending/approved/rejected"
        timestamp created_at
        timestamp reviewed_at
        string reviewed_by
    }
    
    PROCESSED_TICKET {
        integer ticket_id PK
        string odoo_ticket_key
        timestamp processed_at
        jsonb kb_matches
        boolean log_note_added
        string assigned_to
        boolean drift_checked
    }
```

---

## 2. Gap Analysis: Current vs Target Architecture

### 2.1 Capability Matrix

| Target Capability | Current Status | Gap Severity |
|-------------------|----------------|--------------|
| **Ticket Understanding** | Basic (name + description only) | 🔴 Critical - No classification, extraction, or follow-up questions |
| **Semantic Search** | ✅ Working (pgvector/Qdrant) | 🟢 Minor - No hybrid search, no re-ranking |
| **Similar Ticket Search** | ✅ Via KB matches | 🟡 Medium - No historical incident linking |
| **Source References** | ✅ KB entry ID + score | 🟡 Medium - No citation format, no evidence tracing |
| **Response Quality Eval** | ❌ Missing | 🔴 Critical - No accuracy/relevance evaluation |
| **Tool Calling Framework** | ❌ Missing | 🔴 Critical - No tool registry, validation, permissions |
| **Odoo Operations as Tools** | Direct function calls | 🔴 Critical - No abstraction, no approval, no audit |
| **Multi-Agent Architecture** | ❌ Single monolithic handler | 🔴 Critical - No agent separation, no orchestration |
| **Skills Architecture** | ❌ Hard-coded routing/rules | 🔴 Critical - No reusable skills, no dynamic loading |
| **Memory/Conversation Context** | ❌ Only processed_tickets table | 🔴 Critical - No conversation history, user context |
| **Human Approval Workflow** | ❌ Direct execution | 🔴 Critical - No approval gates for write operations |
| **AG-UI/MCP Integration** | ❌ Not exposed | 🔴 Critical - Not an independent backend agent |
| **Security/RBAC** | ❌ Minimal (API key only) | 🔴 Critical - No tenant isolation, no tool permissions |
| **Prompt Injection Protection** | ❌ None | 🔴 Critical - Ticket content directly embedded |
| **Observability** | Basic logging only | 🟡 Medium - No metrics, tracing, structured logs |

### 2.2 Technical Debt & Architectural Weaknesses

#### A. Monolithic Handler (`app/agent/handler.py`)
```python
# Current: Single 130-line function doing everything
def process_ticket(ticket_id: int) -> ProcessingResult:
    # 1. Idempotency check
    # 2. Fetch ticket from Odoo
    # 3. Search KB
    # 4. Generate log note
    # 5. Post to Odoo
    # 6. Route & assign
    # 7. Track in DB
```
**Problems:**
- Violates Single Responsibility Principle
- Hard to test individual steps
- No pluggable workflow steps
- Difficult to add new capabilities (e.g., escalation, SLA tracking)

#### B. No Tool Abstraction Layer
```python
# Current: Direct Odoo client calls everywhere
odoo.add_log_note(ticket_id, log_note, author_id=author_id)
odoo.assign_ticket(ticket_id, user_id=user_id, team_id=team_id)
```
**Problems:**
- No parameter validation
- No permission checks
- No audit logging
- No human approval gates
- Tightly coupled to Odoo API

#### C. Hard-Coded Business Logic
```python
# app/agent/router.py - 75 lines of hard-coded routing rules
ROUTING_RULES: dict[str, AssigneeConfig] = {
    "procurement": AssigneeConfig(team="SAP S/4 Hana", primary="Louis", ...),
    "supply_chain": AssigneeConfig(team="SAP S/4 Hana", primary="Louis", ...),
    # ... 9 categories hard-coded
}
```
**Problems:**
- Business rules in code (not config/skills)
- No dynamic skill loading
- Category mapping fixed to SAP modules
- Can't extend without code changes

#### D. Incomplete Drift Detection
```python
# app/agent/drift.py - Heuristic only, LLM version commented out
def llm_compare(ai_note: str, human_replies: List[str]) -> DriftResult:
    # Simple keyword overlap (production LLM version commented)
    ai_keywords = set(re.findall(r"\b\w{4,}\b", ai_note.lower()))
    overlap = len(ai_keywords & reply_keywords) / max(len(ai_keywords), 1)
```
**Problems:**
- No actual LLM comparison in production
- No KB update workflow from approved suggestions
- No feedback loop to improve KB quality

#### E. Configuration Inconsistencies
- Two similarity thresholds: `.env.example` has `0.75`, README says `0.30`
- Vector backend config supports Qdrant but code defaults to pgvector
- Duplicate KB creation scripts (`csv_to_kb.py`, `import_kb.py`, `kb_create.py`)
- `add_kb_entries.py` has hard-coded test data with 768-dim embeddings but DB expects 1024-dim

#### F. Security Weaknesses
| Issue | Location | Risk |
|-------|----------|------|
| No input sanitization on ticket content | `handler.py:74` query_text | Prompt injection via ticket description |
| Direct HTML rendering in Odoo | `responder.py` generates raw HTML | XSS if KB content compromised |
| No authentication on API endpoints | `starlette_app.py` | Anyone can trigger ticket processing |
| API keys in .env (no secret manager) | `.env.example` | Credential leakage risk |
| No rate limiting | All endpoints | DoS vulnerability |
| No tenant isolation | Single DB schema | Multi-tenant not supported |

---

## 3. Current Architecture Diagram (Detailed)

```mermaid
flowchart TB
    subgraph Client["Clients"]
        C1["Odoo Webhook\n(POST /webhook/ticket)"]
        C2["Manual API\n(POST /tickets/{id}/process)"]
        C3["Admin UI\n(KB Search, Drift)"]
    end

    subgraph API["Starlette Application (app/starlette_app.py)"]
        R1["/health"]
        R2["/webhook/ticket"]
        R3["/tickets/{id}/process"]
        R4["/tickets/batch-process"]
        R5["/kb/search"]
        R6["/kb/sync"]
        R7["/drift/check"]
        R8["/drift/suggestions"]
        R9["/poller/status"]
        R10["/odoo/test"]
    end

    subgraph Services["Background Services"]
        Poller["TicketPoller (daemon thread)\n- 60s interval\n- batch_size=50\n- idempotency via processed_tickets"]
    end

    subgraph Core["Core Processing (app/agent/)"]
        Handler["process_ticket()\n- Monolithic pipeline\n- Sync execution"]
        Responder["generate_log_note()\n- HTML template\n- Confidence tiers\n- Customer draft"]
        Router["route_ticket()\n- Hard-coded rules\n- Tag/category fallback\n- leave-aware assignment"]
        Drift["run_drift_check()\n- Keyword heuristic\n- LLM placeholder\n- KBSuggestion storage"]
    end

    subgraph KB["Knowledge Base (app/kb/)"]
        Search["search_kb()\n- Strategy: Qdrant/pgvector\n- Cosine similarity\n- top_k=3, threshold"]
        Embed["embed_text()\n- Ollama Client (LRU cached)\n- bge-m3:latest (1024-dim)\n- L2 normalization"]
        Models["KBEntry, KBMatch\n- Dataclasses\n- Rich metadata"]
        Sync["sync_kb()\n- Google Sheets → DB\n- gspread + service account"]
    end

    subgraph Data["Data Layer"]
        DB[("PostgreSQL + pgvector\n- kb_entries (HNSW index)\n- kb_suggestions\n- processed_tickets")]
        Ollama["Ollama Server\n- Embeddings: bge-m3\n- KB LLM: gpt-oss:20b\n- Responder: llama3.1:8b"]
        Odoo["Odoo SaaS v20\n- /json/2 endpoint\n- Bearer token auth\n- helpdesk.ticket, mail.message,\n  res.users, helpdesk.team, hr.leave"]
    end

    %% Connections
    C1 --> R2
    C2 --> R3
    C3 --> R5
    C3 --> R6
    C3 --> R7
    C3 --> R8
    
    R2 --> Handler
    R3 --> Handler
    R4 --> Handler
    R5 --> Search
    R6 --> Sync
    R7 --> Drift
    R8 --> DB
    R9 --> Poller
    R10 --> Odoo
    
    Poller --> Handler
    
    Handler --> Search
    Handler --> Responder
    Handler --> Router
    Handler --> Odoo
    Handler --> DB
    
    Search --> Embed
    Search --> DB
    Sync --> Embed
    Sync --> DB
    Embed --> Ollama
    Router --> Odoo
    Drift --> Odoo
    Drift --> DB
```

---

## 4. Recommended Target Architecture

### 4.1 High-Level Target Architecture

```mermaid
flowchart TB
    subgraph Interfaces["User Interfaces"]
        WebChat["Web Chat"]
        OdooUI["Odoo Helpdesk UI"]
        OpenBot["OpenBot / OpenClaw"]
        APIGateway["REST / AG-UI / MCP"]
    end

    subgraph AgentBackend["Agent Backend (FastAPI/Starlette)"]
        Auth["Auth & RBAC\n(JWT, API Keys, Tenant Isolation)"]
        RateLimit["Rate Limiting\n& Quotas"]
        Gateway["API Gateway\n(Request Routing, Validation)"]
        
        subgraph Orchestration["Agent Orchestrator"]
            Planner["Planner/Router\n(Intent Classification)"]
            Memory["Memory Manager\n(Short-term + Long-term)"]
            Skills["Skill Registry\n(Dynamic Loading)"]
        end
        
        subgraph Agents["Specialized Agents (Optional)"]
            Distiller["Issue Distiller\n(Classification, Extraction)"]
            Researcher["KB Researcher\n(Search, Similar Tickets)"]
            Responder["Draft Responder\n(Generation, Citations)"]
            Auditor["Quality Auditor\n(Validation, Gap Detection)"]
            Executor["Action Executor\n(Tool Calling, Approval)"]
        end
    end

    subgraph Tools["Tool Layer"]
        ToolRegistry["Tool Registry\n(Discovery, Validation, Permissions)"]
        OdooTools["Odoo Tools\n(get_ticket, assign, log_note,\n  update_status, escalate)"]
        KBSTools["KB Tools\n(search, similar_tickets,\n  create_entry, update_entry)"]
        InfraTools["Infra Tools\n(monitoring, logs, deploy)"]
        Approval["Approval Service\n(Human-in-the-loop)"]
        Audit["Audit Logger\n(Immutable, Queryable)"]
    end

    subgraph Knowledge["Knowledge Layer"]
        VectorDB["Vector Database\n(pgvector/Neon)\nHNSW + Hybrid Search"]
        GraphDB["Knowledge Graph\n(Optional: Entities, Relations)"]
        Sheets["Google Sheets\n(Editor Interface)"]
        Docs["Technical Docs\n(Confluence, Notion, etc.)"]
    end

    subgraph LLM["LLM Infrastructure"]
        LiteLLM["LiteLLM Proxy\n(Model Routing, Fallback,\nCost Tracking, Caching)"]
        Models["Model Pool\n- nim-ultra (reasoning)\n- nim-super-vl (vision)\n- nim-kimi (coding)\n- nim-minimax (speed)\n- Local Ollama (fallback)"]
    end

    subgraph Observability["Observability"]
        Metrics["Prometheus Metrics"]
        Traces["Distributed Traces\n(OpenTelemetry)"]
        Logs["Structured Logs\n(JSON, Correlation IDs)"]
        Alerts["Alerting\n(PagerDuty, Slack)"]
    end

    %% Connections
    Interfaces --> APIGateway
    APIGateway --> Auth --> RateLimit --> Gateway
    Gateway --> Orchestration
    Orchestration --> Agents
    Orchestration --> Tools
    Agents --> Tools
    Tools --> Knowledge
    Tools --> LLM
    Tools --> Odoo["Odoo Helpdesk"]
    Orchestration --> Memory
    Memory --> VectorDB
    Everything --> Observability
```

### 4.2 Tool Calling Architecture

```mermaid
sequenceDiagram
    participant User
    participant Gateway
    participant Orchestrator
    participant ToolRegistry
    participant Approval
    participant OdooTools
    participant Audit
    participant Odoo

    User->>Gateway: POST /tickets/123/process
    Gateway->>Orchestrator: ProcessTicketCommand(ticket_id=123)
    
    Orchestrator->>ToolRegistry: discover_tools(category="odoo")
    ToolRegistry-->>Orchestrator: [get_ticket, search_kb, assign_ticket, ...]
    
    Orchestrator->>OdooTools: get_ticket(ticket_id=123)
    OdooTools->>Odoo: JSON-RPC call
    Odoo-->>OdooTools: Ticket data
    OdooTools-->>Orchestrator: Ticket object
    
    Orchestrator->>ToolRegistry: discover_tools(category="kb")
    Orchestrator->>KBSTools: search_kb(query="...")
    KBSTools->>VectorDB: pgvector search
    VectorDB-->>KBSTools: Matches
    KBSTools-->>Orchestrator: KBMatch[]
    
    Orchestrator->>LLM: Generate response with tools
    LLM-->>Orchestrator: ToolCall(assign_ticket, {user_id: 456, team_id: 789})
    
    Orchestrator->>ToolRegistry: validate(assign_ticket, params)
    ToolRegistry->>Approval: requires_approval? → YES
    Approval->>User: Notification (Slack/Email/Odoo)
    User->>Approval: Approve/Reject
    Approval-->>Orchestrator: Approved
    
    Orchestrator->>OdooTools: assign_ticket(ticket_id=123, user_id=456, team_id=789)
    OdooTools->>Odoo: JSON-RPC write
    Odoo-->>OdooTools: Success
    OdooTools-->>Orchestrator: Result
    
    Orchestrator->>Audit: log(action=assign_ticket, ticket=123, user=456, approved_by=User)
    Orchestrator->>User: Response with audit trail
```

### 4.3 Skills Architecture

```mermaid
flowchart TB
    subgraph SkillsFS["Skills Directory Structure"]
        Root["skills/"]
        Root --> Triage["triage/SKILL.md"]
        Root --> SAPB1["sap-b1-troubleshooting/SKILL.md"]
        Root --> HANA["hana-troubleshooting/SKILL.md"]
        Root --> Linux["linux-troubleshooting/SKILL.md"]
        Root --> Windows["windows-troubleshooting/SKILL.md"]
        Root --> Network["network-troubleshooting/SKILL.md"]
        Root --> KBResearch["kb-research/SKILL.md"]
        Root --> Escalation["incident-escalation/SKILL.md"]
        Root --> Quality["resolution-quality/SKILL.md"]
    end

    subgraph SkillFormat["SKILL.md Structure"]
        SF1["---\nname: sap-b1-troubleshooting\nversion: 1.0\ntrigger:\n  - category: sap_b1\n  - tags: [sap, b1, sbo]\n---"]
        SF2["# SAP Business One Troubleshooting Skill\n\n## Workflow\n1. Identify B1 version & patch level\n2. Determine database platform (HANA/SQL)\n3. Extract affected module (FI, SD, MM, CRM)\n4. Check relevant logs (B1Server, DI-API, SLD)\n5. Apply documented troubleshooting steps\n6. Escalate if unresolved after N steps\n\n## Tools Required\n- search_kb\n- get_b1_logs\n- check_b1_version\n\n## Constraints\n- Never modify production DB directly\n- Require approval for service restart\n- Max 3 automated attempts before human"]
    end

    subgraph Loading["Dynamic Skill Loading"]
        Discovery["SkillDiscovery\n- Scan skills/ directory\n- Parse SKILL.md frontmatter\n- Build trigger index"]
        Selection["SkillSelector\n- Match ticket to skills\n- Rank by relevance\n- Load top-K skills"]
        Injection["ContextInjection\n- Prepend skill instructions\n- To LLM system prompt\n- Include tool constraints"]
    end

    SkillsFS --> Discovery --> Selection --> Injection
    Injection --> LLM["LLM with Skill Context"]
```

### 4.4 Memory Architecture

```mermaid
flowchart TB
    subgraph MemoryTypes["Memory Types"]
        STM["Short-Term Memory\n- Current conversation\n- Active ticket context\n- Recent tool results\n- TTL: Session"]
        LTM["Long-Term Memory\n- User preferences\n- Ticket history\n- Resolution patterns\n- Environment facts\n- TTL: Years"]
        Episodic["Episodic Memory\n- Past incidents\n- Resolution trajectories\n- Failed attempts\n- TTL: Configurable"]
        Semantic["Semantic Memory\n- Domain knowledge\n- FAQ cache\n- Best practices\n- TTL: Permanent"]
    end

    subgraph Storage["Storage Backends"]
        Redis["Redis\n- STM: Fast, TTL\n- Session cache"]
        Postgres["PostgreSQL\n- LTM: Structured\n- User prefs, ticket links"]
        VectorDB["Vector DB\n- Episodic/Semantic\n- Embeddings for recall"]
        GraphDB["Graph DB (Optional)\n- Entity relationships\n- Causal chains"]
    end

    subgraph Access["Access Control"]
        Tenant["Tenant Isolation\n- Row-level security\n- Namespace prefixing"]
        Retention["Retention Policy\n- GDPR compliance\n- Auto-expiry"]
        Privacy["PII Protection\n- Encryption at rest\n- Tokenization"]
    end

    STM --> Redis
    LTM --> Postgres
    Episodic --> VectorDB
    Semantic --> VectorDB
    Semantic --> GraphDB
    
    STM --> Tenant
    LTM --> Tenant
    Episodic --> Tenant
    Semantic --> Tenant
    
    All --> Retention
    All --> Privacy
```

---

## 5. Phased Implementation Plan

### Phase 1: Audit & Stabilize (Weeks 1-2) ✅ **COMPLETE - This Assessment**

**Deliverables:**
- [x] Repository exploration complete
- [x] Current architecture documented
- [x] Technical debt cataloged
- [x] Security risks identified
- [x] Gap analysis vs target vision

**Immediate Fixes (Do First):**
1. Fix similarity threshold inconsistency (0.75 vs 0.30)
2. Consolidate KB scripts: keep `kb_create.py`, archive `csv_to_kb.py` + `import_kb.py`
3. Remove `add_kb_entries.py` (hard-coded test data)
4. Add API authentication middleware
5. Add rate limiting to all endpoints
6. Fix embedding dimension mismatch (768 vs 1024 in test data)

### Phase 2: Improve RAG & Ticket Intelligence (Weeks 3-5)

**Goals:** Better retrieval, classification, evidence tracing

| Task | Description | Files to Create/Modify |
|------|-------------|------------------------|
| 2.1 | Hybrid search (vector + keyword/BM25) | `app/kb/search.py` + new `hybrid_search.py` |
| 2.2 | Re-ranking with cross-encoder | `app/kb/rerank.py` (new) |
| 2.3 | Similar historical ticket search | `app/kb/similar_tickets.py` (new) |
| 2.4 | Structured citation format in responses | `app/agent/responder.py` |
| 2.5 | Ticket classification (category, priority, missing info) | `app/agent/classifier.py` (new) |
| 2.6 | Information extraction (system, component, env) | `app/agent/extractor.py` (new) |
| 2.7 | Response quality evaluator (LLM-as-judge) | `app/agent/evaluator.py` (new) |
| 2.8 | "Insufficient knowledge" detection | `app/agent/gap_detector.py` (new) |

**Architecture Decision:** Keep single handler but make pipeline steps pluggable:
```python
# New: Pluggable pipeline steps
class PipelineStep(ABC):
    @abstractmethod
    async def execute(self, context: TicketContext) -> StepResult: ...

class ClassificationStep(PipelineStep): ...
class KBSearchStep(PipelineStep): ...
class ResponseGenerationStep(PipelineStep): ...
class QualityCheckStep(PipelineStep): ...
class ActionExecutionStep(PipelineStep): ...
```

### Phase 3: Tool Calling Framework (Weeks 6-9) 🔴 **CRITICAL PATH**

**Goals:** Structured tool registry, validation, permissions, approval, audit

| Task | Description | Files to Create/Modify |
|------|-------------|------------------------|
| 3.1 | Tool definition schema (JSON Schema + metadata) | `app/tools/schema.py` (new) |
| 3.2 | Tool registry with discovery | `app/tools/registry.py` (new) |
| 3.3 | Tool executor with validation | `app/tools/executor.py` (new) |
| 3.4 | Permission system (RBAC, tool-level) | `app/tools/permissions.py` (new) |
| 3.5 | Human approval service | `app/tools/approval.py` (new) |
| 3.6 | Audit logger (immutable, queryable) | `app/tools/audit.py` (new) |
| 3.7 | Migrate Odoo operations to tools | `app/tools/odoo_tools.py` (new) |
| 3.8 | Migrate KB operations to tools | `app/tools/kb_tools.py` (new) |
| 3.9 | LLM tool calling integration | `app/agent/tool_calling.py` (new) |

**Tool Schema Example:**
```python
# app/tools/schema.py
class ToolDefinition(BaseModel):
    name: str
    description: str
    category: Literal["odoo", "kb", "infra", "custom"]
    parameters: JsonSchema  # JSON Schema for validation
    returns: JsonSchema
    permissions: List[str]  # Required permissions
    requires_approval: bool
    idempotent: bool
    side_effects: List[str]  # e.g., ["writes_odoo", "sends_notification"]

# Example: assign_ticket tool
ASSIGN_TICKET_TOOL = ToolDefinition(
    name="assign_ticket",
    description="Assign a helpdesk ticket to a user and/or team",
    category="odoo",
    parameters={
        "type": "object",
        "properties": {
            "ticket_id": {"type": "integer"},
            "user_id": {"type": "integer", "description": "Odoo user ID"},
            "team_id": {"type": "integer", "description": "Odoo team ID"},
        },
        "required": ["ticket_id"],
    },
    permissions=["odoo:ticket:write", "odoo:ticket:assign"],
    requires_approval=True,
    idempotent=True,
    side_effects=["modifies_odoo_ticket", "sends_notification"],
)
```

### Phase 4: Skills & Workflows (Weeks 10-13)

**Goals:** Reusable skills, dynamic loading, separation of concerns

| Task | Description | Files to Create/Modify |
|------|-------------|------------------------|
| 4.1 | Skill specification (SKILL.md format) | `skills/SPEC.md` (new) |
| 4.2 | Skill discovery & loading | `app/skills/loader.py` (new) |
| 4.3 | Skill selector (ticket → skills) | `app/skills/selector.py` (new) |
| 4.4 | Skill context injection | `app/skills/injector.py` (new) |
| 4.5 | Core skills: triage, kb-research, escalation, quality | `skills/*/SKILL.md` (new) |
| 4.6 | Domain skills: SAP B1, HANA, Linux, Windows, Network | `skills/*/SKILL.md` (new) |
| 4.7 | Workflow engine (DAG of steps) | `app/workflows/engine.py` (new) |
| 4.8 | Predefined workflows | `app/workflows/definitions.py` (new) |

### Phase 5: Memory & Multi-Agent (Weeks 14-18)

**Goals:** Conversation context, long-term memory, agent specialization

| Task | Description | Files to Create/Modify |
|------|-------------|------------------------|
| 5.1 | Memory interface & implementations | `app/memory/` (new package) |
| 5.2 | Short-term (Redis) + Long-term (Postgres/Vector) | `app/memory/stores.py` |
| 5.3 | Conversation context manager | `app/memory/conversation.py` |
| 5.4 | User/tenant isolation | `app/memory/isolation.py` |
| 5.5 | Memory retention & privacy | `app/memory/retention.py` |
| 5.6 | Multi-agent orchestrator (if needed) | `app/agents/orchestrator.py` |
| 5.7 | Specialized agents (Distiller, Researcher, etc.) | `app/agents/*.py` |
| 5.8 | Agent communication protocol | `app/agents/protocol.py` |
| 5.9 | Evaluation framework | `app/eval/` (new) |

**Decision Point:** Evaluate if multi-agent adds value over modular orchestrator + skills. Start with **modular orchestrator**; add agents only if workflow complexity demands it.

### Phase 6: External Integration (Weeks 19-24)

**Goals:** AG-UI, MCP, OpenBot/OpenClaw compatibility

| Task | Description | Files to Create/Modify |
|------|-------------|------------------------|
| 6.1 | AG-UI protocol implementation | `app/integrations/agui/` (new) |
| 6.2 | MCP server implementation | `app/integrations/mcp/` (new) |
| 6.3 | OpenBot backend adapter | `app/integrations/openbot/` (new) |
| 6.4 | Multi-channel support (Web, Slack, Teams) | `app/channels/` (new) |
| 6.5 | Session management | `app/sessions/` (new) |
| 6.6 | Load testing & optimization | - |

---

## 6. Component Retention Decision

| Component | Status | Action | Rationale |
|-----------|--------|--------|-----------|
| `app/config.py` | ✅ Keep | Enhance with Pydantic v2, secret management | Solid foundation |
| `app/database.py` | ✅ Keep | Add migrations (Alembic), connection pooling | Good SQLAlchemy + pgvector usage |
| `app/odoo_client.py` | ✅ Keep | Wrap as tools, add request/response logging | Clean JSON-RPC client |
| `app/starlette_app.py` | 🔄 Refactor | Migrate to FastAPI for OpenAPI, dependencies | Starlette was pragmatic; FastAPI better for growth |
| `app/agent/handler.py` | 🔄 Refactor | Decompose into pluggable pipeline steps | Monolithic - blocks all future phases |
| `app/agent/responder.py` | 🔄 Refactor | Make template-based, add citation support | Good HTML generation, needs structure |
| `app/agent/router.py` | 🔄 Replace | Move to skills + tool-based assignment | Hard-coded business logic |
| `app/agent/drift.py` | 🔄 Enhance | Add LLM comparison, KB update workflow | Heuristic only, placeholder LLM |
| `app/agent/poller.py` | ✅ Keep | Add webhook support, better error handling | Functional polling mechanism |
| `app/kb/search.py` | 🔄 Enhance | Add hybrid search, re-ranking, filters | Good abstraction, needs quality improvements |
| `app/kb/embeddings.py` | ✅ Keep | Support multiple providers via LiteLLM | Clean Ollama integration |
| `app/kb/models.py` | ✅ Keep | Add Pydantic models for API schemas | Good dataclasses |
| `app/kb/sheets_sync.py` | ✅ Keep | Add bidirectional conflict resolution | Functional sync |
| `scripts/kb_create.py` | ✅ Keep | Primary KB creation entry point | Unified, multi-provider, resume support |
| `scripts/csv_to_kb.py` | 🗑️ Archive | Superseded by `kb_create.py` | Duplicate functionality |
| `scripts/import_kb.py` | 🗑️ Archive | Superseded by `kb_create.py` | Duplicate functionality |
| `scripts/kb_llm.py` | ✅ Keep | Multi-provider LLM client | Excellent abstraction |
| `add_kb_entries.py` | 🗑️ Remove | Hard-coded test data | Not production code |
| `tests/` | ✅ Keep | Expand significantly | Good start, needs integration tests |
| `docker/` | ✅ Keep | Update for new services (Redis, etc.) | Functional compose files |
| `.github/workflows/ci.yml` | 🔄 Enhance | Add security scan, integration tests | Basic CI only |

---

## 7. Technology Recommendations

### 7.1 Core Framework
| Layer | Current | Recommended | Reason |
|-------|---------|-------------|--------|
| Web Framework | Starlette | **FastAPI** | OpenAPI, dependency injection, validation, ecosystem |
| Config | Custom class | **Pydantic Settings v2** | Type safety, validation, env parsing |
| Database | SQLAlchemy sync | **SQLAlchemy 2.0 async + asyncpg** | Better concurrency, modern API |
| Migrations | None | **Alembic** | Schema versioning |
| Vector DB | pgvector/Qdrant | **pgvector on Neon (prod)** | Managed, scalable, PostgreSQL-native |
| Cache | None | **Redis** | Session, STM, rate limiting |

### 7.2 LLM Infrastructure
| Component | Recommendation |
|-----------|----------------|
| Proxy | **LiteLLM** - Model routing, fallback, cost tracking, caching |
| Primary Models | NVIDIA Build: `nim-ultra` (reasoning), `nim-super-vl` (vision), `nim-kimi-k3.1-pro` (coding), `nim-minimax-m3.1-flash` (speed) |
| Local Fallback | **Ollama** - `gpt-oss:20b` (quality), `llama3.1:8b` (speed), `bge-m3:latest` (embeddings) |
| Embeddings | **bge-m3:latest** (1024-dim, multilingual, strong retrieval) |

### 7.3 Security & Observability
| Area | Recommendation |
|------|----------------|
| Auth | **JWT + API Keys** with scopes, **OAuth2/OIDC** for user-facing |
| RBAC | **Casbin** or custom policy engine |
| Secrets | **HashiCorp Vault** or **AWS Secrets Manager** / **GCP Secret Manager** |
| Rate Limiting | **slowapi** (FastAPI integration) |
| Logging | **structlog** + **OpenTelemetry** |
| Metrics | **Prometheus** + **Grafana** |
| Tracing | **OpenTelemetry** → **Jaeger**/Tempo |
| Audit | **Immutable append-only log** (PostgreSQL + pg_audit or separate) |

### 7.4 Testing & Quality
| Area | Recommendation |
|------|----------------|
| Unit Tests | **pytest** + **pytest-asyncio** (already configured) |
| Integration Tests | **testcontainers** for PostgreSQL, Qdrant, Ollama mock |
| Contract Tests | **pact** for tool schemas |
| Load Testing | **locust** |
| Security Scan | **bandit**, **semgrep**, **trivy** (container) |
| Type Checking | **mypy** (already configured) |
| Linting | **ruff** (already configured) |

---

## 8. Security Hardening Checklist (Immediate)

### Critical (Do Before Phase 2)
- [ ] Add authentication middleware to all API endpoints
- [ ] Implement rate limiting (per IP, per API key)
- [ ] Sanitize ticket content before embedding/prompt injection
- [ ] Escape all user-controlled content in HTML generation
- [ ] Move secrets out of .env to secret manager
- [ ] Add request/response audit logging
- [ ] Implement CORS properly (not `allow_origins=["*"]`)
- [ ] Add input validation on all endpoints (Pydantic models)

### High (Phase 2-3)
- [ ] Tool-level permission checks
- [ ] Human approval for write operations
- [ ] Tenant isolation (row-level security)
- [ ] PII detection & redaction before LLM calls
- [ ] Prompt injection detection (heuristic + LLM-based)
- [ ] Encryption at rest for sensitive fields
- [ ] API key rotation & expiration

### Medium (Phase 4+)
- [ ] SOC2 compliance preparation
- [ ] Data retention & deletion policies
- [ ] Penetration testing
- [ ] Supply chain security (dependabot, SBOM)

---

## 9. Unnecessary Complexity to Avoid

| Anti-Pattern | Current Risk | Mitigation |
|--------------|--------------|------------|
| **Premature multi-agent** | Vision proposes 4 agents; current complexity doesn't justify | Start with modular orchestrator + skills; add agents only when workflow branching demands it |
| **Custom orchestration framework** | Temptation to build LangGraph-like system | Use **LangGraph** or **simple DAG executor** if needed; don't reinvent |
| **Over-engineered skill system** | Complex plugin architecture | Start with **Markdown SKILL.md + simple loader**; evolve to classes only if needed |
| **Vector DB abstraction overkill** | Qdrant + pgvector strategy pattern | **Standardize on pgvector/Neon**; remove Qdrant unless proven needed |
| **Multiple KB scripts** | 3 scripts for KB creation | **Consolidate to `kb_create.py` only** |
| **Synchronous everywhere** | Blocking I/O in poller, handler | **Async for I/O-bound operations** (Odoo, Ollama, DB); keep sync only for CPU-bound |
| **Hard-coded SAP categories** | Router has 9 fixed categories | **Move to configurable skills**; support arbitrary categorization |

---

## 10. Next Steps & Approval Request

### Immediate Actions (This Week)
1. **Review this assessment** - Confirm architecture direction
2. **Prioritize Phase 1 fixes** - Security hardening, script consolidation
3. **Decide on FastAPI migration** - Required for Phases 2-3 tool calling
4. **Choose vector DB strategy** - pgvector/Neon vs Qdrant (recommend pgvector)
5. **Set up LiteLLM proxy** - For model routing in Phase 2+

### Decisions Needed from You

| Decision | Options | Recommendation |
|----------|---------|----------------|
| **Web Framework** | Stay Starlette vs Migrate to FastAPI | **Migrate to FastAPI** (Phases 2-3 need DI, validation, OpenAPI) |
| **Vector DB** | Keep Qdrant + pgvector vs Standardize on pgvector/Neon | **Standardize on pgvector/Neon** (simpler, managed, PostgreSQL-native) |
| **Multi-Agent** | Build 4 specialized agents vs Modular orchestrator + skills | **Modular orchestrator + skills first**; agents only if proven needed |
| **Skill Format** | Markdown SKILL.md vs Python classes | **Start with Markdown**; Python only for executable skill logic |
| **Memory** | Build custom vs Use existing (LangChain, MemGPT, etc.) | **Build thin wrapper** over Redis/PostgreSQL/pgvector; avoid heavy frameworks |
| **LLM Provider** | NVIDIA Build only vs Multi-provider (LiteLLM) | **LiteLLM with NVIDIA Build primary** + Ollama fallback |

### Approval Requested

> **Do you approve proceeding with:**
> 1. Phase 1 immediate fixes (security, consolidation, config fixes)?
> 2. FastAPI migration as part of Phase 2?
> 3. Standardizing on pgvector/Neon (removing Qdrant)?
> 4. Modular orchestrator + skills approach (not premature multi-agent)?
> 5. LiteLLM proxy setup for model routing?

Once approved, I'll create a detailed implementation plan for Phase 1-2 with specific file changes, test cases, and acceptance criteria.

---

## Appendix: File Inventory

### Core Application (`app/`)
```
app/
├── __init__.py              # Version only
├── config.py                # Settings (KEEP, enhance)
├── database.py              # SQLAlchemy + pgvector (KEEP, add Alembic)
├── odoo_client.py           # JSON-RPC client (KEEP, wrap as tools)
├── starlette_app.py         # Starlette API (REFACTOR to FastAPI)
├── schemas.py               # Pydantic v1 models (MIGRATE to v2)
├── pydantic_patch.py        # Compatibility patch (REMOVE after v2)
├── agent/
│   ├── __init__.py
│   ├── handler.py           # Monolithic pipeline (REFACTOR to pluggable steps)
│   ├── responder.py         # HTML generation (ENHANCE with citations)
│   ├── router.py            # Hard-coded routing (REPLACE with skills)
│   ├── drift.py             # Heuristic drift (ENHANCE with LLM + workflow)
│   └── poller.py            # Background polling (KEEP, improve)
├── kb/
│   ├── __init__.py
│   ├── search.py            # Vector search (ENHANCE: hybrid, rerank)
│   ├── embeddings.py        # Ollama embeddings (KEEP, add LiteLLM)
│   ├── models.py            # Dataclasses (KEEP, add Pydantic)
│   └── sheets_sync.py       # Google Sheets sync (KEEP)
```

### Scripts (`scripts/`)
```
scripts/
├── kb_create.py             # Unified KB creation (KEEP as primary)
├── kb_llm.py                # Multi-provider LLM client (KEEP)
├── csv_to_kb.py             # Legacy - ARCHIVE
├── import_kb.py             # Legacy - ARCHIVE
├── delete_kb.py             # Utility - KEEP
├── fetch_tickets.py         # Utility - KEEP
```

### Jobs (`jobs/`)
```
jobs/
├── __init__.py
├── kb_sync.py               # CLI entry (KEEP)
├── drift_check.py           # CLI entry (KEEP)
```

### Tests (`tests/`)
```
tests/
├── __init__.py
├── test_kb_search.py        # Unit tests (EXPAND)
├── test_odoo_client.py      # Unit tests (EXPAND)
└── test_agent_flow.py       # Integration tests (EXPAND significantly)
```

### Infrastructure
```
docker/
├── docker-compose.yml       # Local dev (UPDATE for new services)
├── docker-compose.ollama.yml
├── docker-compose.app.yml
├── Dockerfile               # UPDATE for FastAPI
├── Dockerfile.jobs
└── init-pgvector.sql        # Schema + HNSW index

.github/workflows/ci.yml     # ENHANCE with security, integration tests
```

---

*End of Architectural Assessment*