# app/tools/__init__.py
# Tool calling framework package
from app.tools.schema import (
    ToolDefinition,
    ToolParameter,
    ToolCategory,
    ToolPermission,
    get_tool,
    get_tools_by_category,
    get_tools_by_permission,
    get_all_tool_schemas,
    get_openai_functions,
    TOOL_REGISTRY,
    ALL_TOOLS,
)

from app.tools.executor import (
    ToolExecutor,
    ToolCall,
    ToolResult,
    ExecutionStatus,
    ValidationError,
    PermissionDeniedError,
    ApprovalRequiredError,
    get_executor,
    TOOL_IMPLEMENTATIONS,
)

from app.tools.permissions import (
    Role,
    ToolPermission,
    ToolCategory,
    PermissionPolicy,
    UserContext,
    create_system_context,
    create_user_context,
    DEFAULT_POLICIES,
    ROLE_PERMISSIONS,
)

from app.tools.approval import (
    ApprovalService,
    ApprovalRequestData,
    ApprovalStatus,
    get_approval_service,
    create_approval_for_tool,
)

__all__ = [
    # Schema
    "ToolDefinition",
    "ToolParameter",
    "ToolCategory",
    "ToolPermission",
    "get_tool",
    "get_tools_by_category",
    "get_tools_by_permission",
    "get_all_tool_schemas",
    "get_openai_functions",
    "TOOL_REGISTRY",
    "ALL_TOOLS",
    # Executor
    "ToolExecutor",
    "ToolCall",
    "ToolResult",
    "ExecutionStatus",
    "ValidationError",
    "PermissionDeniedError",
    "ApprovalRequiredError",
    "get_executor",
    "TOOL_IMPLEMENTATIONS",
    # Permissions
    "Role",
    "PermissionPolicy",
    "UserContext",
    "create_system_context",
    "create_user_context",
    "DEFAULT_POLICIES",
    "ROLE_PERMISSIONS",
    # Approval
    "ApprovalService",
    "ApprovalRequestData",
    "ApprovalStatus",
    "get_approval_service",
    "create_approval_for_tool",
]