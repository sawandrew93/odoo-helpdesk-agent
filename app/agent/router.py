# app/agent/router.py
# Ticket assignment routing with primary/backup/holiday standby support
from dataclasses import dataclass
from typing import Optional
from datetime import date

from app.config import settings
from app.kb.models import KBMatch
from app.odoo_client import OdooClient


@dataclass
class AssigneeConfig:
    """Assignee configuration with primary, backup, and holiday standby."""
    team: str
    primary: str          # Login/email of primary assignee
    backup: Optional[str] = None      # Backup (sick/annual leave)
    holiday: Optional[str] = None     # Holiday standby
    remarks: Optional[str] = None


# Routing rules mapped to SAP S/4 modules
# Format: category -> AssigneeConfig
ROUTING_RULES: dict[str, AssigneeConfig] = {
    "procurement": AssigneeConfig(
        team="SAP S/4 Hana",
        primary="Louis",
        backup="Peter",
        holiday="Rashid",
    ),
    "supply_chain": AssigneeConfig(
        team="SAP S/4 Hana",
        primary="Louis",
        backup="Peter",
        holiday="Rashid",
    ),
    "sales": AssigneeConfig(
        team="SAP S/4 Hana",
        primary="Kenny",
        backup="Kairo",
        holiday="Zul",
    ),
    "project": AssigneeConfig(
        team="SAP S/4 Hana",
        primary="Kenny",
        backup=None,
        holiday="Zul",
    ),
    "finance_fi_co": AssigneeConfig(
        team="SAP S/4 Hana",
        primary="Zay",
        backup="Clara",
        holiday="Sridhar",
    ),
    "group_reporting": AssigneeConfig(
        team="SAP S/4 Hana",
        primary="Zay",
        backup="Clara",
        holiday=None,  # No handover project in SG yet
        remarks="No handover project in SG yet",
    ),
    "manufacturing": AssigneeConfig(
        team="SAP S/4 Hana",
        primary="Triss",
        backup="Max",
        holiday="Zul",
    ),
    "sac_technical_integration": AssigneeConfig(
        team="SAP S/4 Hana",
        primary="Smith",
        backup="Lucas/Annie",
        holiday="Check 2026 calendar",
        remarks="To refer to 2026 calendar for standby person",
    ),
}


def route_ticket(
    ticket: dict,
    matches: list[KBMatch],
) -> dict:
    """
    Determine assignee based on KB match assignment or ticket tags.
    Priority:
    1. KB match entry's assigned_team/assigned_user (from KB entry)
    2. KB match category → ROUTING_RULES
    3. Ticket tags → ROUTING_RULES
    4. Default from .env

    Returns dict with routing info including primary/backup/holiday.
    """
    # 1. Try KB match's assigned_team/assigned_user (from KB entry)
    if matches:
        entry = matches[0].entry
        if entry.assigned_team or entry.assigned_user:
            return {
                "team": entry.assigned_team or settings.default_assignee_team,
                "user": entry.assigned_user or settings.default_assignee_user,
                "backup": None,
                "holiday": None,
            }

    # 2. Try KB match category → ROUTING_RULES
    if matches:
        category = matches[0].entry.category
        if category and category in ROUTING_RULES:
            config = ROUTING_RULES[category]
            return {
                "team": config.team,
                "user": config.primary,
                "backup": config.backup,
                "holiday": config.holiday,
                "remarks": config.remarks,
            }

    # 3. Try ticket tags (Odoo helpdesk.tag)
    tags = ticket.get("tag_ids", [])
    tag_names = [tag[1].lower() for tag in tags if isinstance(tag, (list, tuple))]
    for tag in tag_names:
        if tag in ROUTING_RULES:
            config = ROUTING_RULES[tag]
            return {
                "team": config.team,
                "user": config.primary,
                "backup": config.backup,
                "holiday": config.holiday,
                "remarks": config.remarks,
            }

    # 4. Default
    return {
        "team": settings.default_assignee_team,
        "user": settings.default_assignee_user,
        "backup": None,
        "holiday": None,
    }


def is_user_on_leave(odoo: OdooClient, user_login: str, check_date: date = None) -> bool:
    """
    Check if a user is on approved leave for a given date.

    Requires Odoo HR/Leave module (hr.leave) and employee linked to user.
    """
    if check_date is None:
        check_date = date.today()

    try:
        # Find employee linked to user
        user_result = odoo._call("res.users", "search_read",
            domain=[["login", "=", user_login]],
            fields=["id", "employee_id"],
            limit=1
        )
        if not user_result:
            return False

        employee = user_result[0].get("employee_id")
        if not employee:
            return False
        employee_id = employee[0] if isinstance(employee, (list, tuple)) else employee

        # Check hr.leave for approved leaves covering check_date
        leave_result = odoo._call("hr.leave", "search_read",
            domain=[
                ["employee_id", "=", employee_id],
                ["state", "=", "validate"],  # Approved leaves
                ["date_from", "<=", f"{check_date} 23:59:59"],
                ["date_to", ">=", f"{check_date} 00:00:00"],
            ],
            fields=["id"],
            limit=1
        )
        return len(leave_result) > 0
    except Exception as e:
        # If HR module not available or error, assume not on leave
        return False


def is_holiday_standby_needed(odoo: OdooClient, check_date: date = None) -> bool:
    """
    Check if holiday standby is needed.
    Currently checks if any user in routing is on leave.
    Could be extended to check public holidays calendar.
    """
    if check_date is None:
        check_date = date.today()

    # Check all primary assignees in routing rules
    all_users = set()
    for config in ROUTING_RULES.values():
        all_users.add(config.primary)
        if config.backup:
            all_users.add(config.backup)
        if config.holiday:
            all_users.add(config.holiday)

    for user_login in all_users:
        if is_user_on_leave(odoo, user_login, check_date):
            return True
    return False


def resolve_assignee_ids(
    odoo: OdooClient,
    routing: dict,
    check_leave: bool = True,
    check_date: date = None
) -> tuple[Optional[int], Optional[int], dict]:
    """
    Resolve team/user names to Odoo IDs with leave-aware fallback.

    Logic:
    1. Try primary assignee
    2. If primary on leave (and check_leave=True), try backup
    3. If backup on leave or no backup, try holiday standby
    4. Fallback to primary if all unavailable

    Returns: (team_id, user_id, assignment_info)
    """
    if check_date is None:
        check_date = date.today()

    team_id = None
    user_id = None
    assigned_user = None
    assignment_source = "primary"

    # Resolve team
    if routing.get("team"):
        team_id = odoo.get_team_id(routing["team"])

    # Determine which user to assign
    primary = routing.get("user")
    backup = routing.get("backup")
    holiday = routing.get("holiday")

    candidates = []
    if primary:
        candidates.append(("primary", primary))
    if backup:
        candidates.append(("backup", backup))
    if holiday:
        candidates.append(("holiday", holiday))

    for source, login in candidates:
        if check_leave and is_user_on_leave(odoo, login, check_date):
            continue  # Skip, try next candidate
        assigned_user = login
        assignment_source = source
        break

    # Fallback to primary if all candidates on leave
    if not assigned_user and primary:
        assigned_user = primary
        assignment_source = "primary (fallback - all on leave)"

    if assigned_user:
        user_id = odoo.get_user_id(assigned_user)

    assignment_info = {
        "source": assignment_source,
        "assigned_user": assigned_user,
        "team": routing.get("team"),
        "remarks": routing.get("remarks"),
    }

    return team_id, user_id, assignment_info