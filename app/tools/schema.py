# app/tools/schema.py
# Tool definition schemas and registry
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Literal
from enum import Enum
import json


class ToolCategory(str, Enum):
    ODOO = "odoo"
    KB = "kb"
    INFRA = "infra"
    CUSTOM = "custom"


class ToolPermission(str, Enum):
    READ = "read"
    WRITE = "write"
    ADMIN = "admin"


@dataclass
class ToolParameter:
    """Single parameter definition for a tool."""
    name: str
    type: str  # JSON Schema type: string, integer, number, boolean, array, object
    description: str
    required: bool = False
    enum: Optional[List[str]] = None
    default: Any = None


@dataclass
class ToolDefinition:
    """Complete tool definition with metadata."""
    name: str
    description: str
    category: ToolCategory
    parameters: List[ToolParameter]
    returns: Dict[str, Any]  # JSON Schema for return value
    permissions: List[ToolPermission] = field(default_factory=list)
    requires_approval: bool = False
    idempotent: bool = False
    side_effects: List[str] = field(default_factory=list)  # e.g., ["modifies_odoo", "sends_email"]
    version: str = "1.0"
    tags: List[str] = field(default_factory=list)

    def to_json_schema(self) -> Dict[str, Any]:
        """Convert to JSON Schema for LLM function calling."""
        properties = {}
        required = []
        for param in self.parameters:
            prop = {
                "type": param.type,
                "description": param.description
            }
            if param.enum:
                prop["enum"] = param.enum
            if param.default is not None:
                prop["default"] = param.default
            properties[param.name] = prop
            if param.required:
                required.append(param.name)

        return {
            "name": self.name,
            "description": self.description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required
            }
        }

    def to_openai_function(self) -> Dict[str, Any]:
        """Format for OpenAI function calling API."""
        return {
            "type": "function",
            "function": self.to_json_schema()
        }


# ==================== Tool Definitions ====================

# --- Odoo Tools ---

GET_TICKET_TOOL = ToolDefinition(
    name="get_ticket",
    description="Retrieve complete ticket details from Odoo including description, messages, tags, team, assignee",
    category=ToolCategory.ODOO,
    parameters=[
        ToolParameter("ticket_id", "integer", "Odoo ticket ID", required=True),
    ],
    returns={
        "type": "object",
        "properties": {
            "id": {"type": "integer"},
            "name": {"type": "string"},
            "description": {"type": "string"},
            "partner_id": {"type": "array", "items": {"type": "integer"}},
            "team_id": {"type": "array", "items": {"type": "integer"}},
            "user_id": {"type": "array", "items": {"type": "integer"}},
            "stage_id": {"type": "array", "items": {"type": "integer"}},
            "priority": {"type": "string"},
            "tag_ids": {"type": "array", "items": {"type": "array"}},
            "create_date": {"type": "string"},
            "write_date": {"type": "string"},
            "message_ids": {"type": "array"}
        }
    },
    permissions=[ToolPermission.READ],
    idempotent=True,
)

SEARCH_KB_TOOL = ToolDefinition(
    name="search_kb",
    description="Search knowledge base for similar issues using semantic similarity",
    category=ToolCategory.KB,
    parameters=[
        ToolParameter("query", "string", "Search query text", required=True),
        ToolParameter("top_k", "integer", "Number of results to return", required=False, default=3),
        ToolParameter("threshold", "number", "Minimum similarity score (0.0-1.0)", required=False, default=0.30),
    ],
    returns={
        "type": "array",
        "items": {
            "type": "object",
            "properties": {
                "entry": {"type": "object"},
                "score": {"type": "number"}
            }
        }
    },
    permissions=[ToolPermission.READ],
    idempotent=True,
)

ADD_LOG_NOTE_TOOL = ToolDefinition(
    name="add_log_note",
    description="Add an internal log note (comment) to an Odoo ticket with HTML support",
    category=ToolCategory.ODOO,
    parameters=[
        ToolParameter("ticket_id", "integer", "Odoo ticket ID", required=True),
        ToolParameter("body", "string", "HTML content of the log note", required=True),
        ToolParameter("author_id", "integer", "Optional author user ID", required=False),
    ],
    returns={
        "type": "object",
        "properties": {
            "message_id": {"type": "integer"}
        }
    },
    permissions=[ToolPermission.WRITE],
    requires_approval=True,
    side_effects=["modifies_odoo_ticket", "sends_notification"],
)

ASSIGN_TICKET_TOOL = ToolDefinition(
    name="assign_ticket",
    description="Assign a helpdesk ticket to a user and/or team",
    category=ToolCategory.ODOO,
    parameters=[
        ToolParameter("ticket_id", "integer", "Odoo ticket ID", required=True),
        ToolParameter("user_id", "integer", "Odoo user ID to assign", required=False),
        ToolParameter("team_id", "integer", "Odoo helpdesk team ID to assign", required=False),
    ],
    returns={
        "type": "object",
        "properties": {
            "success": {"type": "boolean"}
        }
    },
    permissions=[ToolPermission.WRITE],
    requires_approval=True,
    side_effects=["modifies_odoo_ticket", "sends_notification"],
)

UPDATE_TICKET_STATUS_TOOL = ToolDefinition(
    name="update_ticket_status",
    description="Update ticket stage/status in Odoo",
    category=ToolCategory.ODOO,
    parameters=[
        ToolParameter("ticket_id", "integer", "Odoo ticket ID", required=True),
        ToolParameter("stage_id", "integer", "Odoo stage ID", required=True),
    ],
    returns={
        "type": "object",
        "properties": {
            "success": {"type": "boolean"}
        }
    },
    permissions=[ToolPermission.WRITE],
    requires_approval=True,
    side_effects=["modifies_odoo_ticket"],
)

UPDATE_TICKET_PRIORITY_TOOL = ToolDefinition(
    name="update_ticket_priority",
    description="Update ticket priority in Odoo",
    category=ToolCategory.ODOO,
    parameters=[
        ToolParameter("ticket_id", "integer", "Odoo ticket ID", required=True),
        ToolParameter("priority", "string", "Priority level (1=Critical, 2=High, 3=Medium, 4=Low)", required=True),
    ],
    returns={
        "type": "object",
        "properties": {
            "success": {"type": "boolean"}
        }
    },
    permissions=[ToolPermission.WRITE],
    requires_approval=True,
    side_effects=["modifies_odoo_ticket"],
)

CREATE_TICKET_ACTIVITY_TOOL = ToolDefinition(
    name="create_ticket_activity",
    description="Create a follow-up activity for a ticket",
    category=ToolCategory.ODOO,
    parameters=[
        ToolParameter("ticket_id", "integer", "Odoo ticket ID", required=True),
        ToolParameter("activity_type_id", "integer", "Odoo activity type ID", required=True),
        ToolParameter("summary", "string", "Activity summary", required=True),
        ToolParameter("date_deadline", "string", "Deadline date (YYYY-MM-DD)", required=True),
        ToolParameter("user_id", "integer", "Assigned user ID", required=False),
    ],
    returns={
        "type": "object",
        "properties": {
            "activity_id": {"type": "integer"}
        }
    },
    permissions=[ToolPermission.WRITE],
    requires_approval=True,
    side_effects=["creates_odoo_activity", "sends_notification"],
)

ESCALATE_TICKET_TOOL = ToolDefinition(
    name="escalate_ticket",
    description="Escalate a ticket to a higher priority or different team",
    category=ToolCategory.ODOO,
    parameters=[
        ToolParameter("ticket_id", "integer", "Odoo ticket ID", required=True),
        ToolParameter("reason", "string", "Escalation reason", required=True),
        ToolParameter("new_team_id", "integer", "New team ID (optional)", required=False),
        ToolParameter("new_priority", "string", "New priority (optional)", required=False),
    ],
    returns={
        "type": "object",
        "properties": {
            "success": {"type": "boolean"}
        }
    },
    permissions=[ToolPermission.WRITE, ToolPermission.ADMIN],
    requires_approval=True,
    side_effects=["modifies_odoo_ticket", "sends_notification", "creates_audit_trail"],
)

GET_USER_ID_TOOL = ToolDefinition(
    name="get_user_id",
    description="Get Odoo user ID by login email",
    category=ToolCategory.ODOO,
    parameters=[
        ToolParameter("login", "string", "User login email", required=True),
    ],
    returns={
        "type": "object",
        "properties": {
            "user_id": {"type": ["integer", "null"]}
        }
    },
    permissions=[ToolPermission.READ],
    idempotent=True,
)

GET_TEAM_ID_TOOL = ToolDefinition(
    name="get_team_id",
    description="Get Odoo helpdesk team ID by name",
    category=ToolCategory.ODOO,
    parameters=[
        ToolParameter("name", "string", "Team name", required=True),
    ],
    returns={
        "type": "object",
        "properties": {
            "team_id": {"type": ["integer", "null"]}
        }
    },
    permissions=[ToolPermission.READ],
    idempotent=True,
)

# --- KB Tools ---

CREATE_KB_ENTRY_TOOL = ToolDefinition(
    name="create_kb_entry",
    description="Create a new knowledge base entry from a resolved ticket",
    category=ToolCategory.KB,
    parameters=[
        ToolParameter("title", "string", "Concise problem summary", required=True),
        ToolParameter("problem", "string", "Problem description", required=True),
        ToolParameter("solution", "string", "Solution steps", required=True),
        ToolParameter("root_cause", "string", "Root cause analysis", required=False),
        ToolParameter("category", "string", "Category/module", required=False),
        ToolParameter("tags", "array", "Tags as array of strings", required=False),
        ToolParameter("assigned_team", "string", "Team name", required=False),
        ToolParameter("assigned_user", "string", "User email/name", required=False),
    ],
    returns={
        "type": "object",
        "properties": {
            "entry_id": {"type": "string"},
            "success": {"type": "boolean"}
        }
    },
    permissions=[ToolPermission.WRITE],
    requires_approval=False,
    side_effects=["creates_kb_entry"],
)

UPDATE_KB_ENTRY_TOOL = ToolDefinition(
    name="update_kb_entry",
    description="Update an existing knowledge base entry",
    category=ToolCategory.KB,
    parameters=[
        ToolParameter("entry_id", "string", "KB entry ID", required=True),
        ToolParameter("title", "string", "Concise problem summary", required=False),
        ToolParameter("problem", "string", "Problem description", required=False),
        ToolParameter("solution", "string", "Solution steps", required=False),
        ToolParameter("root_cause", "string", "Root cause analysis", required=False),
        ToolParameter("category", "string", "Category/module", required=False),
        ToolParameter("tags", "array", "Tags as array of strings", required=False),
        ToolParameter("status", "string", "Status (active/draft)", required=False),
    ],
    returns={
        "type": "object",
        "properties": {
            "success": {"type": "boolean"}
        }
    },
    permissions=[ToolPermission.WRITE],
    requires_approval=False,
    side_effects=["modifies_kb_entry"],
)

SEARCH_SIMILAR_TICKETS_TOOL = ToolDefinition(
    name="search_similar_tickets",
    description="Search for similar historical tickets in Odoo",
    category=ToolCategory.ODOO,
    parameters=[
        ToolParameter("query", "string", "Search query", required=True),
        ToolParameter("limit", "integer", "Max results", required=False, default=5),
    ],
    returns={
        "type": "array",
        "items": {"type": "object"}
    },
    permissions=[ToolPermission.READ],
    idempotent=True,
)

# --- Tool Registry ---

ALL_TOOLS = [
    # Odoo tools
    GET_TICKET_TOOL,
    SEARCH_KB_TOOL,
    ADD_LOG_NOTE_TOOL,
    ASSIGN_TICKET_TOOL,
    UPDATE_TICKET_STATUS_TOOL,
    UPDATE_TICKET_PRIORITY_TOOL,
    CREATE_TICKET_ACTIVITY_TOOL,
    ESCALATE_TICKET_TOOL,
    GET_USER_ID_TOOL,
    GET_TEAM_ID_TOOL,
    SEARCH_SIMILAR_TICKETS_TOOL,
    # KB tools
    CREATE_KB_ENTRY_TOOL,
    UPDATE_KB_ENTRY_TOOL,
]

TOOL_REGISTRY: Dict[str, ToolDefinition] = {tool.name: tool for tool in ALL_TOOLS}


def get_tool(name: str) -> Optional[ToolDefinition]:
    """Get tool definition by name."""
    return TOOL_REGISTRY.get(name)


def get_tools_by_category(category: ToolCategory) -> List[ToolDefinition]:
    """Get all tools in a category."""
    return [tool for tool in ALL_TOOLS if tool.category == category]


def get_tools_by_permission(permission: ToolPermission) -> List[ToolDefinition]:
    """Get all tools requiring a specific permission."""
    return [tool for tool in ALL_TOOLS if permission in tool.permissions]


def get_all_tool_schemas() -> List[Dict[str, Any]]:
    """Get all tool schemas for LLM function calling."""
    return [tool.to_json_schema() for tool in ALL_TOOLS]


def get_openai_functions() -> List[Dict[str, Any]]:
    """Get all tools formatted for OpenAI function calling."""
    return [tool.to_openai_function() for tool in ALL_TOOLS]