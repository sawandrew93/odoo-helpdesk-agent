---
name: incident-escalation
version: 1.0.0
description: Escalate unresolved or critical incidents following defined procedures
trigger:
  - condition: "priority == 'Critical'"
  - condition: "priority == 'High' and no_kb_matches"
  - condition: "attempts >= 3"
  - condition: "sla_breach_risk == true"
  - manual: true
priority: 90
tools:
  - escalate_ticket
  - create_ticket_activity
  - assign_ticket
  - add_log_note
required_permissions:
  - write
  - admin
---

# Incident Escalation Skill

## Purpose
Handle escalation of critical, stuck, or SLA-at-risk tickets following defined escalation procedures with proper documentation and stakeholder notification.

## Escalation Triggers

### Automatic Triggers
- **Critical Priority**: Any ticket classified as Critical (P1)
- **High Priority + No KB Match**: High priority ticket with no KB matches after research
- **Multiple Attempts**: 3+ resolution attempts without success
- **SLA Breach Risk**: Ticket approaching or past SLA threshold
- **Stale Ticket**: No activity for 4+ hours on High/Critical ticket

### Manual Triggers
- Agent requests escalation via UI/API
- Customer requests escalation
- Team lead initiates escalation

## Escalation Levels

### Level 1: Senior Support (Automatic)
- **Trigger**: High priority, first escalation
- **Action**: Reassign to senior support agent
- **Notification**: Slack/email to senior team
- **SLA**: 2 hours response

### Level 2: Team Lead / Specialist (Conditional)
- **Trigger**: Level 1 unable to resolve in 4 hours, or Critical priority
- **Action**: Reassign to team lead or module specialist (FI, CO, MM, etc.)
- **Notification**: Slack/email + phone for Critical
- **SLA**: 1 hour response

### Level 3: Management / Vendor (Critical Only)
- **Trigger**: Critical priority unresolved in 2 hours, or production down
- **Action**: Engage management, vendor support (SAP, infrastructure)
- **Notification**: All channels (Slack, email, phone, PagerDuty)
- **SLA**: 30 minutes response

## Escalation Procedure

### 1. Document Escalation Reason
Create structured escalation log:
```markdown
## Escalation: TK-2024-1234
**Level**: 2 (Team Lead)
**Reason**: High priority, no KB match, 2 attempts failed
**Original Issue**: Error F5001 during FI posting
**Attempts Made**:
1. KB search - no matches for F5001 in S/4HANA 2023
2. Applied workaround from similar error F5002 - failed
**Current Status**: User cannot post FI invoices
**Impact**: Month-end close blocked for 50 users
**Requested Resource**: FI module specialist
```

### 2. Reassign with Context
- Use `assign_ticket` with new assignee
- Include escalation log as internal note
- Set appropriate priority
- Create follow-up activity for new owner

### 3. Stakeholder Notification
- **Internal**: Slack channel #support-escalations, email to team lead
- **Customer**: Update ticket with "Escalated to senior team" status
- **Management**: For Level 3, notify IT Director

### 4. Track Escalation Metrics
Record in ticket metadata:
- Escalation level
- Time to escalate
- Escalation reason
- New assignee
- Resolution time post-escalation

## De-escalation
- When resolved, document resolution
- Update KB if new solution found
- Close escalation activities
- Notify original requester

## Tool Usage
- `escalate_ticket`: Formal escalation with reason and new team/priority
- `create_ticket_activity`: Create follow-up for new owner
- `assign_ticket`: Reassign to appropriate level
- `add_log_note`: Document escalation reason and context

## Integration Notes
- Runs when escalation conditions met (priority 90)
- Can be triggered manually via API
- Results in ticket reassignment and notification
- All actions audit-logged

## SLA Targets by Priority
| Priority | Initial Response | Resolution Target | Escalation Time |
|----------|------------------|-------------------|-----------------|
| Critical | 15 min | 2 hours | Immediate |
| High | 1 hour | 4 hours | 2 hours |
| Medium | 4 hours | 8 hours | 6 hours |
| Low | 8 hours | 24 hours | N/A |