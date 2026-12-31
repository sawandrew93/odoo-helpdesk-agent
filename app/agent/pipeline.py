# app/agent/pipeline.py
# Pluggable pipeline steps for ticket processing
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Optional
from enum import Enum

from app.config import settings
from app.database import ProcessedTicket, get_sync_session
from app.kb.models import KBMatch
from app.odoo_client import OdooClient, OdooTicket
from app.agent.responder import generate_log_note, generate_draft_note
from app.agent.router import route_ticket, resolve_assignee_ids
from app.agent.classifier import classify_ticket, ClassificationResult
from app.agent.evaluator import evaluate_response, EvaluationResult, should_escalate
from app.agent.tool_calling import ToolCallingAgent, create_system_context
from app.skills import get_skill_loader, get_skill_injector
from app.security import sanitize_ticket_content

logger = logging.getLogger(__name__)

# Initialize skill system
_skill_loader = get_skill_loader()
_skill_injector = get_skill_injector()


class StepStatus(Enum):
    SUCCESS = "success"
    SKIPPED = "skipped"
    FAILED = "failed"


@dataclass
class StepResult:
    """Result of a pipeline step execution."""
    step_name: str
    status: StepStatus
    data: dict = field(default_factory=dict)
    error: Optional[str] = None


@dataclass
class TicketContext:
    """Context passed through pipeline steps."""
    ticket_id: int
    ticket: Optional[OdooTicket] = None
    kb_matches: list[KBMatch] = field(default_factory=list)
    log_note: Optional[str] = None
    log_note_added: bool = False
    routing: dict = field(default_factory=dict)
    assignment: tuple = (None, None, {})
    assigned: bool = False
    processed_ticket: Optional[ProcessedTicket] = None
    errors: list[str] = field(default_factory=list)
    metadata: dict = field(default_factory=dict)
    classification: Optional[ClassificationResult] = None
    evaluation: Optional[EvaluationResult] = None
    skill_context: dict = field(default_factory=dict)  # Active skills and their guidance
    available_tools: list[str] = field(default_factory=list)  # Tools from active skills


class PipelineStep(ABC):
    """Base class for pipeline steps."""

    def __init__(self, name: str):
        self.name = name

    @abstractmethod
    def execute(self, context: TicketContext, odoo: OdooClient) -> StepResult:
        """Execute the pipeline step."""
        pass

    def can_execute(self, context: TicketContext) -> bool:
        """Check if step should execute (for conditional steps)."""
        return True


class IdempotencyCheckStep(PipelineStep):
    """Check if ticket was already processed."""

    def __init__(self):
        super().__init__("idempotency_check")

    def execute(self, context: TicketContext, odoo: OdooClient) -> StepResult:
        with get_sync_session() as session:
            from sqlalchemy import select
            existing = session.execute(
                select(ProcessedTicket).where(ProcessedTicket.ticket_id == context.ticket_id)
            )
            if existing.scalar_one_or_none():
                return StepResult(
                    self.name,
                    StepStatus.SKIPPED,
                    {"reason": "already processed"}
                )
        return StepResult(self.name, StepStatus.SUCCESS)


class FetchTicketStep(PipelineStep):
    """Fetch full ticket details from Odoo and load relevant skills."""

    def __init__(self):
        super().__init__("fetch_ticket")

    def execute(self, context: TicketContext, odoo: OdooClient) -> StepResult:
        try:
            ticket = odoo.get_ticket(context.ticket_id)
            context.ticket = ticket

            # Load relevant skills based on ticket context
            skill_context = {
                "category": ticket.tag_ids[0][1].lower() if ticket.tag_ids else None,
                "tags": [tag[1].lower() for tag in ticket.tag_ids] if ticket.tag_ids else [],
                "system": "sap" if any("sap" in tag[1].lower() for tag in ticket.tag_ids) else None,
                "issue_type": "connectivity" if any("network" in tag[1].lower() or "connect" in tag[1].lower() for tag in ticket.tag_ids) else None,
            }
            context.skill_context = _skill_injector.build_skill_prompt(skill_context)
            context.available_tools = _skill_injector.build_tool_filter(skill_context)

            return StepResult(
                self.name,
                StepStatus.SUCCESS,
                {"ticket_name": ticket.name, "skills_loaded": len(context.available_tools) > 0}
            )
        except Exception as e:
            return StepResult(self.name, StepStatus.FAILED, error=str(e))


class KBSearchStep(PipelineStep):
    """Search knowledge base for similar issues."""

    def __init__(self):
        super().__init__("kb_search")

    def execute(self, context: TicketContext, odoo: OdooClient) -> StepResult:
        if not context.ticket:
            return StepResult(self.name, StepStatus.FAILED, error="No ticket in context")

        try:
            safe_name, safe_description = sanitize_ticket_content(
                context.ticket.name, context.ticket.description
            )
            query_text = f"{safe_name}\n{safe_description}"
            matches = __import__('app.kb.search', fromlist=['search_kb']).search_kb(query_text)
            context.kb_matches = matches
            return StepResult(
                self.name,
                StepStatus.SUCCESS,
                {"matches_found": len(matches)}
            )
        except Exception as e:
            return StepResult(self.name, StepStatus.FAILED, error=str(e))


class GenerateLogNoteStep(PipelineStep):
    """Generate HTML log note based on KB matches."""

    def __init__(self):
        super().__init__("generate_log_note")

    def execute(self, context: TicketContext, odoo: OdooClient) -> StepResult:
        if not context.ticket:
            return StepResult(self.name, StepStatus.FAILED, error="No ticket in context")

        try:
            if context.kb_matches:
                log_note = generate_log_note(context.ticket, context.kb_matches)
            else:
                log_note = generate_draft_note(context.ticket)
            context.log_note = log_note
            return StepResult(
                self.name,
                StepStatus.SUCCESS,
                {"has_matches": len(context.kb_matches) > 0}
            )
        except Exception as e:
            return StepResult(self.name, StepStatus.FAILED, error=str(e))


class PostLogNoteStep(PipelineStep):
    """Post log note to Odoo ticket."""

    def __init__(self):
        super().__init__("post_log_note")

    def execute(self, context: TicketContext, odoo: OdooClient) -> StepResult:
        if not context.ticket or not context.log_note:
            return StepResult(self.name, StepStatus.FAILED, error="Missing ticket or log note")

        try:
            author_id = None
            if settings.odoo_api_user_login:
                author_id = odoo.get_user_id(settings.odoo_api_user_login)

            odoo.add_log_note(context.ticket_id, context.log_note, author_id=author_id)
            context.log_note_added = True
            return StepResult(
                self.name,
                StepStatus.SUCCESS,
                {"author_id": author_id}
            )
        except Exception as e:
            return StepResult(self.name, StepStatus.FAILED, error=str(e))


class RouteTicketStep(PipelineStep):
    """Determine routing (team/user) based on KB matches or ticket tags."""

    def __init__(self):
        super().__init__("route_ticket")

    def execute(self, context: TicketContext, odoo: OdooClient) -> StepResult:
        if not context.ticket:
            return StepResult(self.name, StepStatus.FAILED, error="No ticket in context")

        try:
            routing = route_ticket(
                {"tag_ids": context.ticket.tag_ids, "team_id": context.ticket.team_id, "user_id": context.ticket.user_id},
                context.kb_matches,
            )
            context.routing = routing
            return StepResult(
                self.name,
                StepStatus.SUCCESS,
                {"team": routing.get("team"), "user": routing.get("user")}
            )
        except Exception as e:
            return StepResult(self.name, StepStatus.FAILED, error=str(e))


class AssignTicketStep(PipelineStep):
    """Assign ticket to team/user with leave-aware fallback."""

    def __init__(self):
        super().__init__("assign_ticket")

    def can_execute(self, context: TicketContext) -> bool:
        return bool(context.routing.get("team") or context.routing.get("user"))

    def execute(self, context: TicketContext, odoo: OdooClient) -> StepResult:
        if not context.routing:
            return StepResult(self.name, StepStatus.SKIPPED, {"reason": "no routing"})

        try:
            team_id, user_id, assignment_info = resolve_assignee_ids(odoo, context.routing)
            context.assignment = (team_id, user_id, assignment_info)

            if team_id or user_id:
                odoo.assign_ticket(context.ticket_id, user_id=user_id, team_id=team_id)
                context.assigned = True
                return StepResult(
                    self.name,
                    StepStatus.SUCCESS,
                    {"team_id": team_id, "user_id": user_id, "source": assignment_info.get("source")}
                )
            return StepResult(self.name, StepStatus.SKIPPED, {"reason": "no assignee resolved"})
        except Exception as e:
            return StepResult(self.name, StepStatus.FAILED, error=str(e))


class TrackProcessedStep(PipelineStep):
    """Track processed ticket in database for idempotency."""

    def __init__(self):
        super().__init__("track_processed")

    def execute(self, context: TicketContext, odoo: OdooClient) -> StepResult:
        if not context.ticket:
            return StepResult(self.name, StepStatus.FAILED, error="No ticket in context")

        try:
            with get_sync_session() as session:
                pt = ProcessedTicket(
                    ticket_id=context.ticket_id,
                    odoo_ticket_key=context.ticket.name,
                    kb_matches=[m.to_dict() for m in context.kb_matches],
                    log_note_added=context.log_note_added,
                    assigned_to=f"team:{context.assignment[0]},user:{context.assignment[1]} (source: {context.assignment[2].get('source')})" if context.assigned else None,
                )
                session.add(pt)
                session.commit()
                context.processed_ticket = pt
            return StepResult(self.name, StepStatus.SUCCESS)
        except Exception as e:
            return StepResult(self.name, StepStatus.FAILED, error=str(e))


class SkillGuidedStep(PipelineStep):
    """Execute skill-guided tool calling for complex troubleshooting."""

    def __init__(self):
        super().__init__("skill_guided_tools")
        self.agent = ToolCallingAgent(user_context=create_system_context())

    def can_execute(self, context: TicketContext) -> bool:
        return bool(context.available_tools and context.ticket)

    def execute(self, context: TicketContext, odoo: OdooClient) -> StepResult:
        if not context.ticket or not context.available_tools:
            return StepResult(self.name, StepStatus.SKIPPED, {"reason": "no tools available"})

        try:
            # Build context for skill-guided tool calling
            ticket = context.ticket
            kb_context = ""
            if context.kb_matches:
                kb_context = "\n".join([
                    f"- {m.entry.title} (score: {m.score:.0%}): {m.entry.solution[:200]}"
                    for m in context.kb_matches[:3]
                ])

            prompt = f"""Analyze this ticket and decide what tools to call:

Ticket: {ticket.name}
Description: {ticket.description}
KB Matches:
{kb_context or "No KB matches found"}

Available tools: {', '.join(context.available_tools)}

Skill Guidance:
{context.skill_context}

Decide which tools to call and with what parameters. Return tool_calls JSON."""

            # Parse tool calls from LLM (in real implementation, this would call the LLM)
            # For now, we'll use the existing pipeline steps
            return StepResult(self.name, StepStatus.SKIPPED, {"reason": "LLM integration pending"})

        except Exception as e:
            return StepResult(self.name, StepStatus.FAILED, error=str(e))


class ClassifyTicketStep(PipelineStep):
    """Classify ticket (category, priority, missing info)."""

    def __init__(self, use_llm: bool = False):
        super().__init__("classify_ticket")
        self.use_llm = use_llm

    def execute(self, context: TicketContext, odoo: OdooClient) -> StepResult:
        if not context.ticket:
            return StepResult(self.name, StepStatus.FAILED, error="No ticket in context")

        try:
            classification = classify_ticket(context.ticket, use_llm=self.use_llm)
            context.classification = classification
            context.metadata["classification"] = {
                "category": classification.category.value,
                "priority": classification.priority.value,
                "confidence": classification.confidence,
                "missing_info": classification.missing_info,
            }
            return StepResult(
                self.name,
                StepStatus.SUCCESS,
                {
                    "category": classification.category.value,
                    "priority": classification.priority.value,
                    "confidence": classification.confidence,
                }
            )
        except Exception as e:
            return StepResult(self.name, StepStatus.FAILED, error=str(e))


class EvaluateResponseStep(PipelineStep):
    """Evaluate response quality using LLM-as-judge or heuristic."""

    def __init__(self, use_llm: bool = False):
        super().__init__("evaluate_response")
        self.use_llm = use_llm

    def can_execute(self, context: TicketContext) -> bool:
        return bool(context.log_note)

    def execute(self, context: TicketContext, odoo: OdooClient) -> StepResult:
        if not context.ticket or not context.log_note:
            return StepResult(self.name, StepStatus.SKIPPED, {"reason": "no log note to evaluate"})

        try:
            evaluation = evaluate_response(
                context.ticket,
                context.log_note,
                context.kb_matches,
                use_llm=self.use_llm
            )
            context.evaluation = evaluation
            context.metadata["evaluation"] = {
                "overall_score": evaluation.overall_score,
                "passed": evaluation.passed,
                "issues": evaluation.issues,
            }

            # Log quality summary
            if not evaluation.passed:
                logger.warning(f"Quality check failed for ticket {context.ticket_id}: {evaluation.overall_score:.0%}")

            return StepResult(
                self.name,
                StepStatus.SUCCESS,
                {
                    "overall_score": evaluation.overall_score,
                    "passed": evaluation.passed,
                }
            )
        except Exception as e:
            return StepResult(self.name, StepStatus.FAILED, error=str(e))


# Default pipeline - ordered list of steps
DEFAULT_PIPELINE_STEPS = [
    IdempotencyCheckStep(),
    FetchTicketStep(),  # Also loads skills
    KBSearchStep(),
    ClassifyTicketStep(use_llm=False),
    GenerateLogNoteStep(),
    EvaluateResponseStep(use_llm=False),
    PostLogNoteStep(),
    RouteTicketStep(),
    AssignTicketStep(),
    TrackProcessedStep(),
    SkillGuidedStep(),  # Skill-guided tool calling (runs last for additional actions)
]


class TicketPipeline:
    """Orchestrates ticket processing through pipeline steps."""

    def __init__(self, steps: list[PipelineStep] = None):
        self.steps = steps or DEFAULT_PIPELINE_STEPS

    def run(self, ticket_id: int) -> dict:
        """Run the full pipeline for a ticket."""
        context = TicketContext(ticket_id=ticket_id)
        odoo = OdooClient.from_env()

        results = []
        overall_success = True

        try:
            for step in self.steps:
                if not step.can_execute(context):
                    result = StepResult(step.name, StepStatus.SKIPPED, {"reason": "condition not met"})
                else:
                    result = step.execute(context, odoo)

                results.append(result)

                if result.status == StepStatus.FAILED:
                    overall_success = False
                    context.errors.append(f"{step.name}: {result.error}")
                    # Continue to track what happened, but could break here if preferred

            return {
                "ticket_id": ticket_id,
                "success": overall_success,
                "kb_matches": len(context.kb_matches),
                "log_note_added": context.log_note_added,
                "assigned": context.assigned,
                "errors": context.errors,
                "step_results": [
                    {
                        "step": r.step_name,
                        "status": r.status.value,
                        "data": r.data,
                        "error": r.error
                    }
                    for r in results
                ]
            }

        finally:
            odoo.close()


# Backward compatibility function
def process_ticket(ticket_id: int) -> Any:
    """Backward compatible process_ticket function."""
    from app.agent.handler import ProcessingResult
    pipeline = TicketPipeline()
    result = pipeline.run(ticket_id)

    return ProcessingResult(
        ticket_id=result["ticket_id"],
        success=result["success"],
        kb_matches=result["kb_matches"],
        log_note_added=result["log_note_added"],
        assigned=result["assigned"],
        error="; ".join(result["errors"]) if result["errors"] else None
    )