# app/tools/executor.py
# Tool execution engine with validation, permissions, and audit logging
import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Callable
from enum import Enum

from app.config import settings
from app.tools.schema import (
    ToolDefinition,
    ToolCategory,
    ToolPermission,
    get_tool,
    TOOL_REGISTRY,
)
from app.database import get_sync_session, AuditLog
from app.security import sanitize_input

logger = logging.getLogger(__name__)


class ExecutionStatus(str, Enum):
    SUCCESS = "success"
    FAILED = "failed"
    PENDING_APPROVAL = "pending_approval"
    REJECTED = "rejected"
    VALIDATION_ERROR = "validation_error"
    PERMISSION_DENIED = "permission_denied"


@dataclass
class ToolCall:
    """A tool call request."""
    id: str
    tool_name: str
    parameters: Dict[str, Any]
    requested_by: str  # user ID or system identifier
    requested_at: datetime = field(default_factory=datetime.utcnow)
    correlation_id: Optional[str] = None


@dataclass
class ToolResult:
    """Result of tool execution."""
    call_id: str
    tool_name: str
    status: ExecutionStatus
    result: Any = None
    error: Optional[str] = None
    executed_at: datetime = field(default_factory=datetime.utcnow)
    execution_time_ms: int = 0
    approved_by: Optional[str] = None
    approved_at: Optional[datetime] = None


class ValidationError(Exception):
    """Raised when tool parameters fail validation."""
    pass


class PermissionDeniedError(Exception):
    """Raised when user lacks permission for tool."""
    pass


class ApprovalRequiredError(Exception):
    """Raised when tool requires approval but none given."""
    def __init__(self, tool_name: str, approval_id: str):
        self.tool_name = tool_name
        self.approval_id = approval_id
        super().__init__(f"Tool {tool_name} requires approval (approval_id: {approval_id})")


# Tool implementation functions
def _impl_get_ticket(ticket_id: int) -> Dict[str, Any]:
    from app.odoo_client import OdooClient
    odoo = OdooClient.from_env()
    try:
        ticket = odoo.get_ticket(ticket_id)
        return {
            "id": ticket.id,
            "name": ticket.name,
            "description": ticket.description,
            "partner_id": ticket.partner_id,
            "team_id": ticket.team_id,
            "user_id": ticket.user_id,
            "stage_id": ticket.stage_id,
            "priority": ticket.priority,
            "tag_ids": ticket.tag_ids,
            "create_date": ticket.create_date,
            "write_date": ticket.write_date,
            "message_ids": ticket.message_ids,
        }
    finally:
        odoo.close()


def _impl_search_kb(query: str, top_k: int = 3, threshold: float = 0.30) -> List[Dict[str, Any]]:
    from app.kb.search import search_kb
    from app.security import sanitize_input
    safe_query = sanitize_input(query, max_length=1000)
    matches = search_kb(safe_query, top_k=top_k, threshold=threshold)
    return [m.to_dict() for m in matches]


def _impl_add_log_note(ticket_id: int, body: str, author_id: Optional[int] = None) -> Dict[str, Any]:
    from app.odoo_client import OdooClient
    odoo = OdooClient.from_env()
    try:
        message_id = odoo.add_log_note(ticket_id, body, author_id=author_id)
        return {"message_id": message_id}
    finally:
        odoo.close()


def _impl_assign_ticket(ticket_id: int, user_id: Optional[int] = None, team_id: Optional[int] = None) -> Dict[str, Any]:
    from app.odoo_client import OdooClient
    if not user_id and not team_id:
        raise ValidationError("Either user_id or team_id must be provided")
    odoo = OdooClient.from_env()
    try:
        success = odoo.assign_ticket(ticket_id, user_id=user_id, team_id=team_id)
        return {"success": success}
    finally:
        odoo.close()


def _impl_update_ticket_status(ticket_id: int, stage_id: int) -> Dict[str, Any]:
    from app.odoo_client import OdooClient
    odoo = OdooClient.from_env()
    try:
        odoo._call("helpdesk.ticket", "write", ids=[ticket_id], vals={"stage_id": stage_id})
        return {"success": True}
    finally:
        odoo.close()


def _impl_update_ticket_priority(ticket_id: int, priority: str) -> Dict[str, Any]:
    from app.odoo_client import OdooClient
    valid_priorities = {"1", "2", "3", "4"}
    if priority not in valid_priorities:
        raise ValidationError(f"Invalid priority: {priority}. Must be one of {valid_priorities}")
    odoo = OdooClient.from_env()
    try:
        odoo._call("helpdesk.ticket", "write", ids=[ticket_id], vals={"priority": priority})
        return {"success": True}
    finally:
        odoo.close()


def _impl_create_ticket_activity(
    ticket_id: int,
    activity_type_id: int,
    summary: str,
    date_deadline: str,
    user_id: Optional[int] = None
) -> Dict[str, Any]:
    from app.odoo_client import OdooClient
    odoo = OdooClient.from_env()
    try:
        vals = {
            "res_model": "helpdesk.ticket",
            "res_id": ticket_id,
            "activity_type_id": activity_type_id,
            "summary": summary,
            "date_deadline": date_deadline,
        }
        if user_id:
            vals["user_id"] = user_id
        result = odoo._call("mail.activity", "create", vals=vals)
        return {"activity_id": result}
    finally:
        odoo.close()


def _impl_escalate_ticket(
    ticket_id: int,
    reason: str,
    new_team_id: Optional[int] = None,
    new_priority: Optional[str] = None
) -> Dict[str, Any]:
    from app.odoo_client import OdooClient
    odoo = OdooClient.from_env()
    try:
        vals = {}
        if new_team_id:
            vals["team_id"] = new_team_id
        if new_priority:
            vals["priority"] = new_priority
        if vals:
            odoo._call("helpdesk.ticket", "write", ids=[ticket_id], vals=vals)
        # Add escalation note
        odoo.add_log_note(ticket_id, f"<strong>Escalated:</strong> {reason}", author_id=None)
        return {"success": True}
    finally:
        odoo.close()


def _impl_get_user_id(login: str) -> Dict[str, Any]:
    from app.odoo_client import OdooClient
    odoo = OdooClient.from_env()
    try:
        user_id = odoo.get_user_id(login)
        return {"user_id": user_id}
    finally:
        odoo.close()


def _impl_get_team_id(name: str) -> Dict[str, Any]:
    from app.odoo_client import OdooClient
    odoo = OdooClient.from_env()
    try:
        team_id = odoo.get_team_id(name)
        return {"team_id": team_id}
    finally:
        odoo.close()


def _impl_search_similar_tickets(query: str, limit: int = 5) -> List[Dict[str, Any]]:
    from app.odoo_client import OdooClient
    from app.security import sanitize_input
    safe_query = sanitize_input(query, max_length=1000)
    odoo = OdooClient.from_env()
    try:
        from datetime import datetime, timedelta
        since = datetime.utcnow() - timedelta(days=365)
        since_str = since.strftime("%Y-%m-%d %H:%M:%S")
        domain = [
            ["name", "ilike", safe_query],
            ["create_date", ">=", since_str],
        ]
        tickets = odoo.search_tickets(domain, limit=limit)
        return tickets
    finally:
        odoo.close()


def _impl_create_kb_entry(
    title: str,
    problem: str,
    solution: str,
    root_cause: Optional[str] = None,
    category: Optional[str] = None,
    tags: Optional[List[str]] = None,
    assigned_team: Optional[str] = None,
    assigned_user: Optional[str] = None,
) -> Dict[str, Any]:
    from app.database import KBEntry as DBKBEntry, get_sync_session
    from app.kb.embeddings import embed_text
    from app.kb.models import KBEntry

    entry_id = f"ticket-{uuid.uuid4().hex[:8]}"
    full_text = f"{title} {problem} {solution} {root_cause or ''}"
    embedding = embed_text(full_text)

    with get_sync_session() as session:
        entry = DBKBEntry(
            id=entry_id,
            title=title,
            problem=problem,
            solution=solution,
            category=category,
            tags=tags or [],
            assigned_team=assigned_team,
            assigned_user=assigned_user,
            status="active",
            embedding=embedding,
        )
        session.add(entry)
        session.commit()
    return {"entry_id": entry_id, "success": True}


def _impl_update_kb_entry(
    entry_id: str,
    title: Optional[str] = None,
    problem: Optional[str] = None,
    solution: Optional[str] = None,
    root_cause: Optional[str] = None,
    category: Optional[str] = None,
    tags: Optional[List[str]] = None,
    status: Optional[str] = None,
) -> Dict[str, Any]:
    from app.database import KBEntry as DBKBEntry, get_sync_session
    from app.kb.embeddings import embed_text

    with get_sync_session() as session:
        from sqlalchemy import select
        entry = session.execute(select(DBKBEntry).where(DBKBEntry.id == entry_id)).scalar_one_or_none()
        if not entry:
            return {"success": False, "error": "Entry not found"}

        if title is not None:
            entry.title = title
        if problem is not None:
            entry.problem = problem
        if solution is not None:
            entry.solution = solution
        if root_cause is not None:
            entry.root_cause = root_cause
        if category is not None:
            entry.category = category
        if tags is not None:
            entry.tags = tags
        if status is not None:
            entry.status = status

        # Recompute embedding if content changed
        if any(v is not None for v in [title, problem, solution, root_cause]):
            full_text = f"{entry.title} {entry.problem} {entry.solution} {entry.root_cause or ''}"
            entry.embedding = embed_text(full_text)

        session.commit()
    return {"success": True}


# Tool implementation mapping
TOOL_IMPLEMENTATIONS: Dict[str, Callable] = {
    "get_ticket": _impl_get_ticket,
    "search_kb": _impl_search_kb,
    "add_log_note": _impl_add_log_note,
    "assign_ticket": _impl_assign_ticket,
    "update_ticket_status": _impl_update_ticket_status,
    "update_ticket_priority": _impl_update_ticket_priority,
    "create_ticket_activity": _impl_create_ticket_activity,
    "escalate_ticket": _impl_escalate_ticket,
    "get_user_id": _impl_get_user_id,
    "get_team_id": _impl_get_team_id,
    "search_similar_tickets": _impl_search_similar_tickets,
    "create_kb_entry": _impl_create_kb_entry,
    "update_kb_entry": _impl_update_kb_entry,
}


@dataclass
class ToolExecutor:
    """Main tool execution engine."""

    def validate_parameters(self, tool: ToolDefinition, parameters: Dict[str, Any]) -> Dict[str, Any]:
        """Validate and sanitize parameters against tool schema."""
        validated = {}

        # Check required parameters
        for param in tool.parameters:
            if param.required and param.name not in parameters:
                raise ValidationError(f"Missing required parameter: {param.name}")

            if param.name in parameters:
                value = parameters[param.name]

                # Type validation
                if param.type == "string" and not isinstance(value, str):
                    raise ValidationError(f"Parameter {param.name} must be a string")
                elif param.type == "integer" and not isinstance(value, int):
                    raise ValidationError(f"Parameter {param.name} must be an integer")
                elif param.type == "number" and not isinstance(value, (int, float)):
                    raise ValidationError(f"Parameter {param.name} must be a number")
                elif param.type == "boolean" and not isinstance(value, bool):
                    raise ValidationError(f"Parameter {param.name} must be a boolean")
                elif param.type == "array" and not isinstance(value, list):
                    raise ValidationError(f"Parameter {param.name} must be an array")

                # Enum validation
                if param.enum and value not in param.enum:
                    raise ValidationError(f"Parameter {param.name} must be one of {param.enum}")

                # Sanitize string inputs
                if param.type == "string" and isinstance(value, str):
                    value = sanitize_input(value, max_length=10000)

                validated[param.name] = value

        # Apply defaults for optional parameters
        for param in tool.parameters:
            if param.name not in validated and param.default is not None:
                validated[param.name] = param.default

        return validated

    def check_permissions(self, tool: ToolDefinition, user_permissions: List[ToolPermission]) -> bool:
        """Check if user has required permissions."""
        for perm in tool.permissions:
            if perm not in user_permissions:
                return False
        return True

    def requires_approval(self, tool: ToolDefinition) -> bool:
        """Check if tool requires approval."""
        return tool.requires_approval

    def execute(
        self,
        tool_name: str,
        parameters: Dict[str, Any],
        requested_by: str,
        user_permissions: List[ToolPermission] = None,
        approval_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
    ) -> ToolResult:
        """Execute a tool with full validation, permissions, and audit."""
        call_id = str(uuid.uuid4())[:8]
        start_time = datetime.utcnow()

        # Get tool definition
        tool = get_tool(tool_name)
        if not tool:
            return ToolResult(
                call_id=call_id,
                tool_name=tool_name,
                status=ExecutionStatus.FAILED,
                error=f"Unknown tool: {tool_name}",
            )

        # Default permissions if not provided
        if user_permissions is None:
            user_permissions = [ToolPermission.READ]

        # Check permissions
        if not self.check_permissions(tool, user_permissions):
            self._audit_log(call_id, tool_name, parameters, requested_by, ExecutionStatus.PERMISSION_DENIED,
                          error="Insufficient permissions")
            return ToolResult(
                call_id=call_id,
                tool_name=tool_name,
                status=ExecutionStatus.PERMISSION_DENIED,
                error="Insufficient permissions for this tool",
            )

        # Validate parameters
        try:
            validated_params = self.validate_parameters(tool, parameters)
        except ValidationError as e:
            self._audit_log(call_id, tool_name, parameters, requested_by, ExecutionStatus.VALIDATION_ERROR,
                          error=str(e))
            return ToolResult(
                call_id=call_id,
                tool_name=tool_name,
                status=ExecutionStatus.VALIDATION_ERROR,
                error=str(e),
            )

        # Check approval
        if tool.requires_approval and not approval_id:
            approval_id = self._create_approval_request(call_id, tool_name, validated_params, requested_by)
            self._audit_log(call_id, tool_name, validated_params, requested_by,
                          ExecutionStatus.PENDING_APPROVAL, approval_id=approval_id)
            raise ApprovalRequiredError(tool_name, approval_id)

        # Execute tool
        try:
            impl = TOOL_IMPLEMENTATIONS.get(tool_name)
            if not impl:
                raise RuntimeError(f"No implementation for tool: {tool_name}")

            result = impl(**validated_params)

            execution_time = int((datetime.utcnow() - start_time).total_seconds() * 1000)

            self._audit_log(call_id, tool_name, validated_params, requested_by,
                          ExecutionStatus.SUCCESS, result=result, execution_time_ms=execution_time)

            return ToolResult(
                call_id=call_id,
                tool_name=tool_name,
                status=ExecutionStatus.SUCCESS,
                result=result,
                execution_time_ms=execution_time,
            )

        except Exception as e:
            execution_time = int((datetime.utcnow() - start_time).total_seconds() * 1000)
            logger.exception(f"Tool {tool_name} execution failed")

            self._audit_log(call_id, tool_name, validated_params, requested_by,
                          ExecutionStatus.FAILED, error=str(e), execution_time_ms=execution_time)

            return ToolResult(
                call_id=call_id,
                tool_name=tool_name,
                status=ExecutionStatus.FAILED,
                error=str(e),
                execution_time_ms=execution_time,
            )

    def _audit_log(
        self,
        call_id: str,
        tool_name: str,
        parameters: Dict[str, Any],
        requested_by: str,
        status: ExecutionStatus,
        result: Any = None,
        error: Optional[str] = None,
        approval_id: Optional[str] = None,
        execution_time_ms: int = 0,
    ):
        """Log tool execution to audit trail."""
        try:
            with get_sync_session() as session:
                from app.database import AuditLog
                audit = AuditLog(
                    call_id=call_id,
                    tool_name=tool_name,
                    parameters=json.dumps(parameters),
                    requested_by=requested_by,
                    status=status.value,
                    result=json.dumps(result, default=str) if result else None,
                    error=error,
                    approval_id=approval_id,
                    execution_time_ms=execution_time_ms,
                )
                session.add(audit)
                session.commit()
        except Exception as e:
            logger.error(f"Failed to write audit log: {e}")

    def _create_approval_request(
        self,
        call_id: str,
        tool_name: str,
        parameters: Dict[str, Any],
        requested_by: str,
    ) -> str:
        """Create an approval request for a tool requiring approval."""
        approval_id = f"appr_{uuid.uuid4().hex[:12]}"
        try:
            with get_sync_session() as session:
                from app.database import ApprovalRequest
                approval = ApprovalRequest(
                    approval_id=approval_id,
                    call_id=call_id,
                    tool_name=tool_name,
                    parameters=json.dumps(parameters),
                    requested_by=requested_by,
                    status="pending",
                )
                session.add(approval)
                session.commit()
        except Exception as e:
            logger.error(f"Failed to create approval request: {e}")
        return approval_id


# Global executor instance
_executor: Optional[ToolExecutor] = None


def get_executor() -> ToolExecutor:
    """Get global tool executor."""
    global _executor
    if _executor is None:
        _executor = ToolExecutor()
    return _executor