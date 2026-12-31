---
name: kb-research
version: 1.0.0
description: Search knowledge base and historical tickets for similar issues and solutions
trigger:
  - always
priority: 20
tools:
  - search_kb
  - search_similar_tickets
  - get_ticket
required_permissions:
  - read
---

# Knowledge Base Research Skill

## Purpose
Search the knowledge base and historical tickets to find similar issues, proven solutions, and relevant troubleshooting procedures for the current ticket.

## Workflow

### 1. Multi-Source Search Strategy
Search across multiple sources in parallel:

**Knowledge Base (Vector Search)**
- Use semantic search with ticket name + description as query
- Retrieve top 5 matches with similarity scores
- Include: title, problem, solution, root cause, category, tags

**Historical Tickets (Odoo Search)**
- Search Odoo helpdesk tickets from last 12 months
- Match on keywords from ticket name, description, tags
- Filter by: same category, same customer, same module
- Retrieve: ticket number, resolution, assignee, time to resolve

### 2. Result Filtering & Ranking
- Combine results from all sources
- Rank by:
  1. Similarity score (vector search)
  2. Category match (exact match = boost)
  3. Resolution success (closed tickets with verified solutions)
  4. Recency (more recent = slight boost)
  5. Source authority (KB entries > historical tickets)

### 3. Solution Extraction
For each top match, extract:
- **Verified solution steps** (numbered, actionable)
- **Root cause** (technical/business reason)
- **Prerequisites** (access, permissions, system state)
- **Risk level** (Low/Medium/High)
- **Time to resolve** (from historical data)
- **Assignee/team** who resolved it

### 4. Gap Analysis
Identify what's missing:
- No KB matches for this specific error/scenario
- Solutions exist but for different version/module
- Root cause not documented in KB
- Prerequisites/access requirements not specified

### 5. Historical Pattern Detection
Look for patterns in historical data:
- Recurring issues with same root cause
- Seasonal spikes (month-end, year-end, upgrade periods)
- Specific users/teams generating similar tickets
- Correlation with system changes/upgrades

## Tool Usage
- `search_kb`: Semantic search on curated KB entries (primary)
- `search_similar_tickets`: Search historical Odoo tickets (supplementary)
- `get_ticket`: Fetch full details of promising historical tickets

## Output
Returns structured research results:
```json
{
  "kb_matches": [
    {
      "entry_id": "KB-001",
      "title": "...",
      "similarity": 0.87,
      "solution": ["Step 1", "Step 2"],
      "root_cause": "...",
      "category": "finance_fi_co",
      "resolution_time_hours": 2.5
    }
  ],
  "historical_tickets": [
    {
      "ticket_number": "TK-2024-0456",
      "similarity": 0.72,
      "resolution": "Step 1...\nStep 2...",
      "resolved_by": "john@company.com",
      "time_to_resolve_hours": 4,
      "resolution_verified": true
    }
  ],
  "gaps": ["No KB entry for error F5001 in S/4HANA 2023"],
  "patterns": ["Error F5001 spikes during month-end close"]
}
```

## Integration Notes
- Runs after triage step (priority 20)
- Results feed into solution generation step
- Historical tickets can reveal workarounds not in KB
- Results include confidence scores for downstream evaluation

## Quality Checks
- Minimum 2 KB matches or 3 historical tickets for high confidence
- Flag if no matches found (triggers escalation path)
- Verify solutions reference current system version