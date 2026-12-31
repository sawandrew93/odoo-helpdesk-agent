# app/tools/permissions.py
# Permission system for tool access control
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set
from enum import Enum

from app.tools.schema import ToolPermission, ToolCategory


class Role(str, Enum):
    """System roles with predefined permissions."""
    ADMIN = "admin"
    SUPPORT_AGENT = "support_agent"
    SENIOR_SUPPORT = "senior_support"
    TEAM_LEAD = "team_lead"
    VIEWER = "viewer"
    SYSTEM = "system"


# Role to permissions mapping
ROLE_PERMISSIONS: Dict[Role, Set[ToolPermission]] = {
    Role.ADMIN: {ToolPermission.READ, ToolPermission.WRITE, ToolPermission.ADMIN},
    Role.SENIOR_SUPPORT: {ToolPermission.READ, ToolPermission.WRITE},
    Role.SUPPORT_AGENT: {ToolPermission.READ, ToolPermission.WRITE},
    Role.TEAM_LEAD: {ToolPermission.READ, ToolPermission.WRITE},
    Role.VIEWER: {ToolPermission.READ},
    Role.SYSTEM: {ToolPermission.READ, ToolPermission.WRITE, ToolPermission.ADMIN},
}

# Category-based permission defaults
CATEGORY_PERMISSIONS: Dict[ToolCategory, Set[ToolPermission]] = {
    ToolCategory.ODOO: {ToolPermission.READ, ToolPermission.WRITE},
    ToolCategory.KB: {ToolPermission.READ, ToolPermission.WRITE},
    ToolCategory.INFRA: {ToolPermission.ADMIN},
    ToolCategory.CUSTOM: {ToolPermission.READ},
}


@dataclass
class PermissionPolicy:
    """Policy for evaluating tool access."""
    role: Role
    additional_permissions: Set[ToolPermission] = field(default_factory=set)
    denied_permissions: Set[ToolPermission] = field(default_factory=set)
    allowed_categories: Set[ToolCategory] = field(default_factory=lambda: set(ToolCategory))
    allowed_tools: Set[str] = field(default_factory=set)  # Specific tool names
    denied_tools: Set[str] = field(default_factory=set)

    def has_permission(self, permission: ToolPermission) -> bool:
        """Check if policy grants a specific permission."""
        if permission in self.denied_permissions:
            return False

        # Check role base permissions
        role_perms = ROLE_PERMISSIONS.get(self.role, set())
        if permission in role_perms:
            return True

        # Check additional permissions
        if permission in self.additional_permissions:
            return True

        return False

    def can_access_category(self, category: ToolCategory) -> bool:
        """Check if policy allows access to a tool category."""
        if category not in self.allowed_categories:
            return False

        # Check if any permission for this category is granted
        cat_perms = CATEGORY_PERMISSIONS.get(category, set())
        return any(self.has_permission(p) for p in cat_perms)

    def can_access_tool(self, tool_name: str, tool_permissions: List[ToolPermission], tool_category: ToolCategory) -> bool:
        """Check if policy allows access to a specific tool."""
        # Check explicit tool allow/deny
        if tool_name in self.denied_tools:
            return False
        if tool_name in self.allowed_tools:
            return True

        # Check category access
        if not self.can_access_category(tool_category):
            return False

        # Check all required permissions
        for perm in tool_permissions:
            if not self.has_permission(perm):
                return False

        return True


# Default policies per role
DEFAULT_POLICIES: Dict[Role, PermissionPolicy] = {
    Role.ADMIN: PermissionPolicy(
        role=Role.ADMIN,
        allowed_categories={ToolCategory.ODOO, ToolCategory.KB, ToolCategory.INFRA, ToolCategory.CUSTOM},
    ),
    Role.SENIOR_SUPPORT: PermissionPolicy(
        role=Role.SENIOR_SUPPORT,
        allowed_categories={ToolCategory.ODOO, ToolCategory.KB},
        denied_tools={"escalate_ticket"},  # Senior can't escalate
    ),
    Role.SUPPORT_AGENT: PermissionPolicy(
        role=Role.SUPPORT_AGENT,
        allowed_categories={ToolCategory.ODOO, ToolCategory.KB},
        denied_tools={"escalate_ticket", "update_ticket_status", "update_ticket_priority", "create_ticket_activity"},
    ),
    Role.TEAM_LEAD: PermissionPolicy(
        role=Role.TEAM_LEAD,
        allowed_categories={ToolCategory.ODOO, ToolCategory.KB},
    ),
    Role.VIEWER: PermissionPolicy(
        role=Role.VIEWER,
        allowed_categories={ToolCategory.KB},  # Can only search KB
        additional_permissions={ToolPermission.READ},
    ),
    Role.SYSTEM: PermissionPolicy(
        role=Role.SYSTEM,
        allowed_categories={ToolCategory.ODOO, ToolCategory.KB, ToolCategory.INFRA, ToolCategory.CUSTOM},
    ),
}


@dataclass
class UserContext:
    """User context for permission evaluation."""
    user_id: str
    username: str
    role: Role
    team: Optional[str] = None
    custom_policy: Optional[PermissionPolicy] = None

    def get_policy(self) -> PermissionPolicy:
        """Get effective permission policy."""
        if self.custom_policy:
            return self.custom_policy
        return DEFAULT_POLICIES.get(self.role, DEFAULT_POLICIES[Role.VIEWER])

    def can_use_tool(self, tool_name: str, tool_permissions: List[ToolPermission], tool_category: ToolCategory) -> bool:
        """Check if user can use a tool."""
        return self.get_policy().can_access_tool(tool_name, tool_permissions, tool_category)

    def get_permissions(self) -> List[ToolPermission]:
        """Get all permissions for this user."""
        policy = self.get_policy()
        perms = set()
        for perm in ToolPermission:
            if policy.has_permission(perm):
                perms.add(perm)
        return list(perms)


# Predefined user contexts
def create_system_context() -> UserContext:
    """Create context for system/background jobs."""
    return UserContext(
        user_id="system",
        username="system",
        role=Role.SYSTEM,
    )


def create_user_context(user_id: str, username: str, role: Role, team: str = None) -> UserContext:
    """Create context for a regular user."""
    return UserContext(
        user_id=user_id,
        username=username,
        role=role,
        team=team,
    )