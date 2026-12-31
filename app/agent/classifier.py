# app/agent/classifier.py
# Ticket classification, priority assessment, and missing info extraction
import json
import logging
import re
from dataclasses import dataclass, field
from typing import List, Optional, Dict, Any
from enum import Enum

from app.config import settings
from app.odoo_client import OdooTicket
from app.kb.models import KBEntry
from app.kb_llm import KBLLMClient, KBLLMError

logger = logging.getLogger(__name__)


class TicketCategory(str, Enum):
    """Supported ticket categories (SAP S/4 modules)."""
    PROCUREMENT = "procurement"
    SUPPLY_CHAIN = "supply_chain"
    SALES = "sales"
    PROJECT = "project"
    FINANCE_FI_CO = "finance_fi_co"
    GROUP_REPORTING = "group_reporting"
    MANUFACTURING = "manufacturing"
    SAC_TECHNICAL_INTEGRATION = "sac_technical_integration"
    GENERAL = "general"


class Priority(str, Enum):
    LOW = "Low"
    MEDIUM = "Medium"
    HIGH = "High"
    CRITICAL = "Critical"


@dataclass
class ClassificationResult:
    """Result of ticket classification."""
    category: TicketCategory
    confidence: float
    priority: Priority
    missing_info: List[str]
    affected_system: Optional[str] = None
    affected_component: Optional[str] = None
    environment: Optional[str] = None
    extracted_entities: Dict[str, Any] = field(default_factory=dict)


# System prompt for LLM classification
CLASSIFICATION_SYSTEM = """You are an expert IT support ticket classifier. Analyze the ticket and return ONLY valid JSON with the classification.

Categories (choose ONE):
- procurement: Purchasing, POs, vendor management
- supply_chain: Inventory, logistics, shipping, warehouse
- sales: Orders, pricing, customers, quotes
- project: Project management, WBS, timelines
- finance_fi_co: General ledger, AP/AR, assets, controlling
- group_reporting: Consolidation, intercompany, financial reporting
- manufacturing: Production, BOM, routing, work orders
- sac_technical_integration: SAC planning, analytics, integration
- general: Other IT issues, access, infrastructure

Priority guidelines:
- Critical: Production down, data loss, security breach, compliance violation
- High: Major functionality broken, many users affected, deadline at risk
- Medium: Partial functionality issue, workaround exists
- Low: Cosmetic, enhancement, documentation, minor bug

Missing info: What would you need to resolve this? (e.g., error logs, steps to reproduce, system version, screenshots)"""

CLASSIFICATION_TEMPLATE = """Ticket: {ticket_name}
Description: {description}
Tags: {tags}
Team: {team}
Assignee: {assignee}

Classify this ticket and identify missing information. Return EXACTLY this JSON:
{
  "category": "one_of_the_categories_above",
  "confidence": 0.0-1.0,
  "priority": "Low|Medium|High|Critical",
  "missing_info": ["item1", "item2", ...],
  "affected_system": "system_name_or_null",
  "affected_component": "component_name_or_null",
  "environment": "prod|test|dev|unknown",
  "extracted_entities": {
    "error_codes": ["code1", "code2"],
    "transaction_codes": ["tcode1"],
    "modules": ["MM", "FI"],
    "versions": ["S/4HANA 2023"],
    "databases": ["HANA"]
  }
}"""


def _extract_entities(text: str) -> Dict[str, List[str]]:
    """Extract technical entities from text using regex patterns."""
    entities = {
        "error_codes": [],
        "transaction_codes": [],
        "modules": [],
        "versions": [],
        "databases": [],
    }

    # Error codes (e.g., "Error F5001", "Message no. F5001")
    error_pattern = r'\b([A-Z]\d{4})\b'
    entities["error_codes"] = list(set(re.findall(error_pattern, text)))

    # Transaction codes (e.g., "ME21N", "FB60", "VA01")
    tcode_pattern = r'\b([A-Z]{2}\d{2}[A-Z]?)\b'
    tcodes = re.findall(tcode_pattern, text)
    # Filter common false positives
    common = {'PO', 'SO', 'DO', 'GR', 'IR', 'ID', 'OK', 'NA', 'EU', 'US', 'UK', 'AP', 'AR'}
    entities["transaction_codes"] = [t for t in tcodes if t not in common]

    # SAP modules
    modules = ['FI', 'CO', 'MM', 'SD', 'PP', 'PM', 'QM', 'WM', 'PS', 'HR', 'PA', 'PY',
               'TR', 'IM', 'AM', 'AA', 'LE', 'LO', 'IS', 'CRM', 'SRM', 'SCM', 'APO',
               'BW', 'BI', 'BO', 'BPC', 'SAC', 'HANA', 'S4', 'ECC', 'R3']
    text_upper = text.upper()
    entities["modules"] = [m for m in modules if re.search(rf'\b{m}\b', text_upper)]

    # Versions
    version_pattern = r'\b(S/4\s*HANA\s*\d{4}|HANA\s*\d\.\d|ECC\s*6\.\d|SAP\s*\d{4})\b'
    entities["versions"] = list(set(re.findall(version_pattern, text, re.IGNORECASE)))

    # Databases
    db_keywords = ['HANA', 'ORACLE', 'SQL', 'POSTGRES', 'MYSQL', 'SYBASE', 'DB2', 'MAXDB']
    entities["databases"] = [db for db in db_keywords if re.search(rf'\b{db}\b', text_upper)]

    return entities


def classify_ticket_heuristic(ticket: OdooTicket) -> ClassificationResult:
    """
    Classify ticket using heuristic rules (fast, no LLM).
    Used as fallback or for quick initial classification.
    """
    text = f"{ticket.name} {ticket.description}".lower()
    tags = [tag[1].lower() for tag in ticket.tag_ids if isinstance(tag, (list, tuple))]

    # Category detection from keywords
    category_keywords = {
        TicketCategory.PROCUREMENT: ['po', 'purchase order', 'vendor', 'procurement', 'requisition', 'sourcing'],
        TicketCategory.SUPPLY_CHAIN: ['inventory', 'stock', 'warehouse', 'shipping', 'delivery', 'logistics', 'goods receipt', 'goods issue'],
        TicketCategory.SALES: ['sales order', 'customer', 'pricing', 'quotation', 'invoice', 'billing', 'so '],
        TicketCategory.PROJECT: ['project', 'wbs', 'work breakdown', 'timeline', 'milestone', 'cproject'],
        TicketCategory.FINANCE_FI_CO: ['gl ', 'general ledger', 'journal', 'asset', 'depreciation', 'controlling', 'cost center', 'profit center', 'fi-', 'co-'],
        TicketCategory.GROUP_REPORTING: ['consolidation', 'intercompany', 'group reporting', 'currency translation', 'elimination'],
        TicketCategory.MANUFACTURING: ['production', 'bom', 'routing', 'work order', 'mrp', 'planned order', 'shop floor'],
        TicketCategory.SAC_TECHNICAL_INTEGRATION: ['sac', 'analytics cloud', 'planning', 'story', 'model', 'data action'],
    }

    scores = {}
    for cat, keywords in category_keywords.items():
        score = sum(1 for kw in keywords if kw in text)
        # Also check tags
        score += sum(1 for tag in tags for kw in keywords if kw in tag)
        scores[cat] = score

    best_category = max(scores, key=scores.get) if max(scores.values()) > 0 else TicketCategory.GENERAL
    confidence = min(scores[best_category] / 5.0, 0.8) if scores[best_category] > 0 else 0.3

    # Priority from ticket priority field
    priority_map = {'1': Priority.CRITICAL, '2': Priority.HIGH, '3': Priority.MEDIUM, '4': Priority.LOW}
    priority = priority_map.get(ticket.priority, Priority.MEDIUM)

    # Missing info detection
    missing = []
    if not re.search(r'error|exception|fail|msg', text):
        missing.append("Error message or code")
    if not re.search(r'step|reproduc|how to', text):
        missing.append("Steps to reproduce")
    if not re.search(r'version|release|system', text):
        missing.append("System version")
    if not ticket.tag_ids:
        missing.append("Relevant tags/category")

    # Extract entities
    entities = _extract_entities(f"{ticket.name} {ticket.description}")

    return ClassificationResult(
        category=best_category,
        confidence=confidence,
        priority=priority,
        missing_info=missing[:3],
        affected_system=entities.get("modules", [None])[0],
        affected_component=entities.get("transaction_codes", [None])[0],
        environment="unknown",
        extracted_entities=entities,
    )


def classify_ticket_llm(ticket: OdooTicket, llm: KBLLMClient) -> ClassificationResult:
    """
    Classify ticket using LLM for higher accuracy.
    """
    prompt = CLASSIFICATION_TEMPLATE.format(
        ticket_name=ticket.name[:200],
        description=ticket.description[:3000],
        tags=', '.join([tag[1] for tag in ticket.tag_ids if isinstance(tag, (list, tuple))]),
        team=ticket.team_id[1] if ticket.team_id else 'Unknown',
        assignee=ticket.user_id[1] if ticket.user_id else 'Unassigned',
    )

    try:
        result = llm.chat_json(CLASSIFICATION_SYSTEM, prompt, temperature=0.1)

        # Validate and convert
        category_str = result.get("category", "general").lower()
        try:
            category = TicketCategory(category_str)
        except ValueError:
            category = TicketCategory.GENERAL

        priority_str = result.get("priority", "Medium")
        try:
            priority = Priority(priority_str)
        except ValueError:
            priority = Priority.MEDIUM

        return ClassificationResult(
            category=category,
            confidence=float(result.get("confidence", 0.7)),
            priority=priority,
            missing_info=result.get("missing_info", []),
            affected_system=result.get("affected_system"),
            affected_component=result.get("affected_component"),
            environment=result.get("environment"),
            extracted_entities=result.get("extracted_entities", {}),
        )

    except (KBLLMError, json.JSONDecodeError, KeyError, ValueError) as e:
        logger.warning(f"LLM classification failed, falling back to heuristic: {e}")
        return classify_ticket_heuristic(ticket)


def classify_ticket(ticket: OdooTicket, use_llm: bool = False) -> ClassificationResult:
    """
    Main classification function.
    Uses heuristic by default, LLM when requested and available.
    """
    if use_llm:
        try:
            llm = KBLLMClient(provider="ollama", chat_model=settings.kb_llm_model)
            return classify_ticket_llm(ticket, llm)
        except Exception as e:
            logger.warning(f"LLM unavailable, using heuristic: {e}")

    return classify_ticket_heuristic(ticket)


def extract_missing_info(ticket: OdooTicket, classification: ClassificationResult) -> List[str]:
    """
    Generate follow-up questions for missing information.
    """
    questions = []

    for item in classification.missing_info:
        if item == "Error message or code":
            questions.append("What is the exact error message or error code you're seeing?")
        elif item == "Steps to reproduce":
            questions.append("Can you provide the steps to reproduce this issue?")
        elif item == "System version":
            questions.append("What SAP system version/release are you using (e.g., S/4HANA 2023, ECC 6.0)?")
        elif item == "Relevant tags/category":
            questions.append("Which module or functional area is this related to (FI, CO, MM, SD, etc.)?")

    # Add context-specific questions based on category
    if classification.category == TicketCategory.FINANCE_FI_CO:
        if not classification.extracted_entities.get("transaction_codes"):
            questions.append("Which transaction code are you using (e.g., FB60, F-02, FBL3N)?")
    elif classification.category == TicketCategory.PROCUREMENT:
        if not classification.extracted_entities.get("transaction_codes"):
            questions.append("Which transaction code (ME21N, ME51N, ME23N, etc.)?")

    return questions[:5]  # Limit to 5 questions