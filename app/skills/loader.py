# app/skills/loader.py
# Dynamic skill discovery and loading from Markdown files
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set
import yaml

logger = logging.getLogger(__name__)


@dataclass
class SkillTrigger:
    """Skill trigger conditions."""
    always: bool = False
    category: Optional[str] = None
    tags: List[str] = field(default_factory=list)
    condition: Optional[str] = None
    manual: bool = False


@dataclass
class SkillMetadata:
    """Parsed skill metadata from SKILL.md frontmatter."""
    name: str
    version: str
    description: str
    trigger: SkillTrigger
    priority: int
    tools: List[str]
    required_permissions: List[str]
    content: str  # Full markdown content


@dataclass
class LoadedSkill:
    """Fully loaded skill with metadata and parsed content."""
    metadata: SkillMetadata
    filepath: Path
    sections: Dict[str, str]  # Parsed markdown sections


class SkillLoader:
    """Discovers and loads skills from the skills directory."""

    def __init__(self, skills_dir: str = "skills"):
        self.skills_dir = Path(skills_dir)
        self._skills: Dict[str, LoadedSkill] = {}
        self._trigger_index: Dict[str, List[str]] = {}  # trigger type -> skill names

    def discover_skills(self) -> Dict[str, LoadedSkill]:
        """Scan skills directory and load all SKILL.md files."""
        self._skills.clear()
        self._trigger_index.clear()

        if not self.skills_dir.exists():
            logger.warning(f"Skills directory not found: {self.skills_dir}")
            return {}

        for skill_dir in self.skills_dir.iterdir():
            if not skill_dir.is_dir():
                continue

            skill_file = skill_dir / "SKILL.md"
            if not skill_file.exists():
                logger.warning(f"No SKILL.md in {skill_dir}")
                continue

            try:
                skill = self._load_skill(skill_file, skill_dir.name)
                self._skills[skill.metadata.name] = skill
                self._index_triggers(skill)
                logger.info(f"Loaded skill: {skill.metadata.name} v{skill.metadata.version}")
            except Exception as e:
                logger.error(f"Failed to load skill from {skill_file}: {e}")

        return self._skills

    def _load_skill(self, filepath: Path, dir_name: str) -> LoadedSkill:
        """Load and parse a single skill file."""
        content = filepath.read_text(encoding="utf-8")

        # Parse frontmatter (YAML between ---)
        frontmatter_match = re.match(r"^---\n(.*?)\n---", content, re.DOTALL)
        if not frontmatter_match:
            raise ValueError("Missing frontmatter (--- ... ---)")

        frontmatter = yaml.safe_load(frontmatter_match.group(1))
        if not frontmatter:
            raise ValueError("Empty frontmatter")

        # Parse trigger - support both list and dict formats
        trigger_raw = frontmatter.get("trigger", {})
        trigger = SkillTrigger(
            always=False,
            category=None,
            tags=[],
            condition=None,
            manual=False,
        )

        if isinstance(trigger_raw, dict):
            trigger.always = trigger_raw.get("always", False)
            trigger.category = trigger_raw.get("category")
            trigger.tags = trigger_raw.get("tags", [])
            trigger.condition = trigger_raw.get("condition")
            trigger.manual = trigger_raw.get("manual", False)
        elif isinstance(trigger_raw, list):
            # List format: [{category: "sap_b1"}, {tags: ["sap", "b1"]}] or ["always", "manual"]
            for item in trigger_raw:
                if isinstance(item, str):
                    if item == "always":
                        trigger.always = True
                    elif item == "manual":
                        trigger.manual = True
                elif isinstance(item, dict):
                    # Each dict item can have category, tags, condition, manual
                    if "always" in item:
                        trigger.always = item["always"]
                    if "manual" in item:
                        trigger.manual = item["manual"]
                    if "category" in item:
                        trigger.category = item["category"]
                    if "condition" in item:
                        trigger.condition = item["condition"]
                    if "tags" in item:
                        trigger.tags = item["tags"] if isinstance(item["tags"], list) else [item["tags"]]

        # Build metadata
        metadata = SkillMetadata(
            name=frontmatter.get("name", dir_name),
            version=frontmatter.get("version", "1.0.0"),
            description=frontmatter.get("description", ""),
            trigger=trigger,
            priority=frontmatter.get("priority", 50),
            tools=frontmatter.get("tools", []) or [],
            required_permissions=frontmatter.get("required_permissions", ["read"]) or ["read"],
            content=content,
        )

        # Parse markdown sections
        sections = self._parse_sections(content[frontmatter_match.end():])

        return LoadedSkill(
            metadata=metadata,
            filepath=filepath,
            sections=sections,
        )

    def _parse_sections(self, content: str) -> Dict[str, str]:
        """Parse markdown content into sections by headers."""
        sections = {}
        current_section = "intro"
        current_content = []

        for line in content.split("\n"):
            header_match = re.match(r"^(#{1,3})\s+(.+)$", line)
            if header_match:
                # Save previous section
                if current_content:
                    sections[current_section] = "\n".join(current_content).strip()
                # Start new section
                current_section = header_match.group(2).lower().replace(" ", "_")
                current_content = []
            else:
                current_content.append(line)

        # Save last section
        if current_content:
            sections[current_section] = "\n".join(current_content).strip()

        return sections

    def _index_triggers(self, skill: LoadedSkill):
        """Build trigger index for fast lookup."""
        trigger = skill.metadata.trigger

        if trigger.always:
            self._trigger_index.setdefault("always", []).append(skill.metadata.name)

        if trigger.category:
            self._trigger_index.setdefault(f"category:{trigger.category}", []).append(skill.metadata.name)

        for tag in trigger.tags:
            self._trigger_index.setdefault(f"tag:{tag}", []).append(skill.metadata.name)

        if trigger.condition:
            self._trigger_index.setdefault("condition", []).append(skill.metadata.name)

        if trigger.manual:
            self._trigger_index.setdefault("manual", []).append(skill.metadata.name)

    def get_skill(self, name: str) -> Optional[LoadedSkill]:
        """Get skill by name."""
        return self._skills.get(name)

    def get_all_skills(self) -> List[LoadedSkill]:
        """Get all loaded skills."""
        return list(self._skills.values())

    def get_skills_for_context(self, context: Dict[str, Any]) -> List[LoadedSkill]:
        """
        Get skills that match the given context.
        Context can include: category, tags, system, issue_type, priority, etc.
        """
        matched = set()

        # Always-run skills
        matched.update(self._trigger_index.get("always", []))

        # Category match
        if context.get("category"):
            matched.update(self._trigger_index.get(f"category:{context['category']}", []))

        # Tag matches
        for tag in context.get("tags", []):
            matched.update(self._trigger_index.get(f"tag:{tag}", []))

        # System match (tag-based)
        if context.get("system"):
            matched.update(self._trigger_index.get(f"tag:{context['system'].lower()}", []))

        # Condition evaluation (simple string matching for now)
        if context.get("issue_type"):
            matched.update(self._trigger_index.get(f"tag:{context['issue_type']}", []))

        # Manual trigger
        if context.get("manual_trigger"):
            matched.update(self._trigger_index.get("manual", []))

        # Load and sort by priority
        skills = [self._skills[name] for name in matched if name in self._skills]
        skills.sort(key=lambda s: s.metadata.priority)

        return skills

    def reload(self) -> Dict[str, LoadedSkill]:
        """Reload all skills from disk."""
        return self.discover_skills()


# Global skill loader instance
_skill_loader: Optional[SkillLoader] = None


def get_skill_loader() -> SkillLoader:
    """Get global skill loader instance."""
    global _skill_loader
    if _skill_loader is None:
        _skill_loader = SkillLoader()
        _skill_loader.discover_skills()
    return _skill_loader


def reload_skills() -> Dict[str, LoadedSkill]:
    """Reload skills from disk."""
    global _skill_loader
    if _skill_loader is None:
        _skill_loader = SkillLoader()
    return _skill_loader.reload()