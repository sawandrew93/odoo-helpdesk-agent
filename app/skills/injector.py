# app/skills/injector.py
# Skill context injection into LLM prompts
import logging
from typing import Any, Dict, List, Optional

from app.skills.loader import get_skill_loader, LoadedSkill

logger = logging.getLogger(__name__)


class SkillInjector:
    """Injects skill context into LLM prompts based on context."""

    def __init__(self):
        self.loader = get_skill_loader()

    def get_active_skills(self, context: Dict[str, Any]) -> List[LoadedSkill]:
        """Get skills relevant to the current context."""
        return self.loader.get_skills_for_context(context)

    def build_skill_prompt(self, context: Dict[str, Any]) -> str:
        """
        Build skill instruction prompt for LLM.
        Returns formatted skill instructions to prepend to system prompt.
        """
        skills = self.get_active_skills(context)
        if not skills:
            return ""

        parts = ["## Active Skills\n"]
        parts.append("The following specialized skills are active for this task. Follow their guidance:\n")

        for skill in skills:
            meta = skill.metadata
            parts.append(f"### {meta.name} (v{meta.version})")
            parts.append(f"**Priority**: {meta.priority} | **Description**: {meta.description}")

            # Add trigger info
            trigger_info = []
            if meta.trigger.always:
                trigger_info.append("always active")
            if meta.trigger.category:
                trigger_info.append(f"category: {meta.trigger.category}")
            if meta.trigger.tags:
                trigger_info.append(f"tags: {', '.join(meta.trigger.tags)}")
            if meta.trigger.condition:
                trigger_info.append(f"condition: {meta.trigger.condition}")
            if meta.trigger.manual:
                trigger_info.append("manual trigger")
            parts.append(f"**Trigger**: {', '.join(trigger_info)}")

            # Add tools
            if meta.tools:
                parts.append(f"**Available Tools**: {', '.join(meta.tools)}")

            # Add required permissions
            if meta.required_permissions:
                parts.append(f"**Required Permissions**: {', '.join(meta.required_permissions)}")

            # Add key sections from skill content
            key_sections = self._extract_key_sections(skill)
            for section_name, section_content in key_sections.items():
                if section_content and len(section_content) > 50:
                    # Truncate very long sections
                    truncated = section_content[:2000] + ("..." if len(section_content) > 2000 else "")
                    parts.append(f"\n#### {section_name.replace('_', ' ').title()}")
                    parts.append(truncated)

            parts.append("---")

        parts.append("\n**Instructions**: Follow the above skills' workflows and guidelines. Use the listed tools when appropriate. Respect the priority order (lower number = higher priority).")
        return "\n".join(parts)

    def _extract_key_sections(self, skill: LoadedSkill) -> Dict[str, str]:
        """Extract the most relevant sections from a skill for injection."""
        # Priority sections that are most useful for LLM context
        priority_sections = [
            "workflow",
            "purpose",
            "scope",
            "diagnostic_procedures",
            "common_issues",
            "common_issues_and_resolutions",
            "troubleshooting_checklists",
            "version_specific_notes",
            "integration_notes",
            "quality_gates",
            "evaluation_process",
            "escalation_procedure",
            "escalation_levels",
            "best_practices",
            "configuration",
            "key_monitoring_views",
            "common_issue_categories",
            "common_issues_and_resolutions",
        ]

        extracted = {}
        for section_name in priority_sections:
            if section_name in skill.sections:
                extracted[section_name] = skill.sections[section_name]

        # If no priority sections found, include all sections (truncated)
        if not extracted:
            for name, content in skill.sections.items():
                if content and len(content) > 20:
                    extracted[name] = content[:1000] + ("..." if len(content) > 1000 else "")

        return extracted

    def build_tool_filter(self, context: Dict[str, Any]) -> List[str]:
        """
        Get list of tool names that are available based on active skills.
        """
        skills = self.get_active_skills(context)
        tools = set()
        for skill in skills:
            tools.update(skill.metadata.tools)
        return sorted(tools)

    def validate_tool_access(self, tool_name: str, context: Dict[str, Any]) -> bool:
        """
        Check if a tool is allowed based on active skills.
        """
        allowed_tools = self.build_tool_filter(context)
        return tool_name in allowed_tools


# Global injector instance
_skill_injector: Optional[SkillInjector] = None


def get_skill_injector() -> SkillInjector:
    """Get global skill injector instance."""
    global _skill_injector
    if _skill_injector is None:
        _skill_injector = SkillInjector()
    return _skill_injector