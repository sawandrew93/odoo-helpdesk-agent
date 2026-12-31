---
name: triage
version: 1.0.0
description: Initial ticket triage - classify, prioritize, identify missing info
trigger:
  - always
priority: 10
tools:
  - search_kb
  - get_ticket
required_permissions:
  - read
---

# Ticket Triage Skill

## Purpose
Perform initial triage on incoming tickets to understand the issue, classify it, assess priority, and identify what information is missing for effective resolution.

## Workflow

### 1. Fetch and Analyze Ticket
- Get full ticket details including description, messages, tags, team, assignee
- Extract key technical information from description and message history

### 2. Classify Category
Map the issue to one of the 9 SAP S/4 modules:
- **procurement**: Purchasing, POs, vendor management, requisitions
- **supply_chain**: Inventory, warehouse, shipping, logistics, goods receipt/issue
- **sales**: Sales orders, pricing, customers, quotations, billing
- **project**: Project management, WBS, timelines, milestones, cProjects
- **finance_fi_co**: General ledger, AP/AR, assets, depreciation, controlling, cost/profit centers
- **group_reporting**: Consolidation, intercompany, currency translation, eliminations
- **manufacturing**: Production, BOM, routing, work orders, MRP, shop floor
- **sac_technical_integration**: SAC planning, analytics, stories, models, data actions
- **general**: Other IT issues, access, infrastructure, general questions

### 3. Assess Priority
- **Critical (1)**: Production down, data loss, security breach, compliance violation, revenue impact
- **High (2)**: Major functionality broken, many users affected, deadline at risk, workaround exists but painful
- **Medium (3)**: Partial functionality issue, workaround exists, single user/team affected
- **Low (4)**: Cosmetic, enhancement request, documentation, minor bug, nice-to-have

### 4. Identify Missing Information
Generate follow-up questions for:
- Exact error message/code (if not provided)
- Steps to reproduce
- System version/release (S/4HANA 2023, ECC 6.0, etc.)
- Transaction code being used (ME21N, FB60, VA01, etc.)
- Screenshots/logs
- Recent changes that might have caused the issue
- Affected module/component (FI, CO, MM, SD, PP, etc.)

### 5. Extract Entities
Automatically identify:
- SAP error codes (e.g., F5001, M8123)
- Transaction codes (ME21N, FB60, VA01, etc.)
- SAP modules (FI, CO, MM, SD, PP, PM, QM, WM, HR, etc.)
- Versions (S/4HANA 2023, HANA 2.0, etc.)
- Database platforms (HANA, Oracle, SQL Server)

## Tool Usage
- `search_kb`: Check if similar issues exist in KB
- `get_ticket`: Fetch full ticket details for analysis

## Output
Returns structured classification with:
- Category + confidence score
- Priority level
- List of missing info with suggested follow-up questions
- Extracted entities (error codes, tcodes, modules, versions)
- Affected system/component if identifiable

## Integration Notes
- Runs as first step in pipeline (priority 10)
- Results stored in pipeline context for downstream steps
- Missing info questions can be surfaced to user via Odoo or API