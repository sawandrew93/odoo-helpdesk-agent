# app/agent/tool_calling.py
# LLM tool calling integration for the pipeline
import json
import logging
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from app.config import settings
from app.tools import (
    ToolExecutor,
    get_executor,
    ToolPermission,
    create_system_context,
    get_all_tool_schemas,
    get_tool,
    create_approval_for_tool,
)
from app.tools.executor import ApprovalRequiredError
from app.odoo_client import OdooTicket
from app.kb.models import KBMatch

logger = logging.getLogger(__name__)


@dataclass
class ToolCallRequest:
    """A tool call requested by the LLM."""
    tool_name: str
    parameters: Dict[str, Any]
    reasoning: str = ""


@dataclass
class ToolCallResult:
    """Result of a tool call."""
    tool_name: str
    success: bool
    result: Any = None
    error: Optional[str] = None
    approval_id: Optional[str] = None


class ToolCallingAgent:
    """Agent that can call tools based on LLM decisions."""

    def __init__(self, executor: ToolExecutor = None, user_context=None):
        self.executor = executor or get_executor()
        self.user_context = user_context or create_system_context()

    def get_available_tools(self) -> List[Dict[str, Any]]:
        """Get tool schemas for LLM function calling."""
        return get_all_tool_schemas()

    def parse_tool_calls(self, llm_response: str) -> List[ToolCallRequest]:
        """
        Parse tool calls from LLM response.
        Expects JSON format: {"tool_calls": [{"name": "...", "arguments": {...}, "reasoning": "..."}]}
        """
        calls = []

        try:
            # Try to extract JSON from response
            json_match = re.search(r'\{.*"tool_calls".*\}', llm_response, re.DOTALL)
            if json_match:
                data = json.loads(json_match.group())
                for call in data.get("tool_calls", []):
                    calls.append(ToolCallRequest(
                        tool_name=call.get("name", ""),
                        parameters=call.get("arguments", {}),
                        reasoning=call.get("reasoning", ""),
                    ))
        except (json.JSONDecodeError, AttributeError) as e:
            logger.warning(f"Failed to parse tool calls: {e}")

        return calls

    def execute_tool_call(
        self,
        call: ToolCallRequest,
        correlation_id: Optional[str] = None,
    ) -> ToolCallResult:
        """Execute a single tool call with approval handling."""
        try:
            result = self.executor.execute(
                tool_name=call.tool_name,
                parameters=call.parameters,
                requested_by=self.user_context.user_id,
                user_permissions=self.user_context.get_permissions(),
                correlation_id=correlation_id,
            )

            if result.status.value == "pending_approval":
                return ToolCallResult(
                    tool_name=call.tool_name,
                    success=False,
                    error=result.error,
                    approval_id=result.error.split("approval_id: ")[-1].rstrip(")") if result.error else None,
                )

            return ToolCallResult(
                tool_name=call.tool_name,
                success=result.status.value == "success",
                result=result.result,
                error=result.error,
            )

        except ApprovalRequiredError as e:
            return ToolCallResult(
                tool_name=call.tool_name,
                success=False,
                error="Approval required",
                approval_id=e.approval_id,
            )
        except Exception as e:
            logger.exception(f"Tool call failed: {call.tool_name}")
            return ToolCallResult(
                tool_name=call.tool_name,
                success=False,
                error=str(e),
            )

    def execute_tool_calls(
        self,
        calls: List[ToolCallRequest],
        correlation_id: Optional[str] = None,
    ) -> List[ToolCallResult]:
        """Execute multiple tool calls sequentially."""
        results = []
        for call in calls:
            result = self.execute_tool_call(call, correlation_id)
            results.append(result)

            # Stop on failure if needed (configurable)
            if not result.success and result.approval_id is None:
                logger.warning(f"Tool {call.tool_name} failed, stopping chain")
                break

        return results


def build_system_prompt_with_tools() -> str:
    """Build system prompt that includes available tools."""
    tools = get_all_tool_schemas()
    tools_desc = []

    for tool in tools:
        params = tool.get("parameters", {}).get("properties", {})
        param_desc = ", ".join([f"{k}: {v.get('type', 'any')}" for k, v in params.items()])
        required = tool.get("parameters", {}).get("required", [])
        req_str = f" (required: {', '.join(required)})" if required else ""
        tools_desc.append(f"- {tool['name']}: {tool['description']} [{param_desc}{req_str}]")

    return f"""You are an AI support agent with access to the following tools:

{chr(10).join(tools_desc)}

When you need to use a tool, respond with a JSON object containing "tool_calls":
{{
  "tool_calls": [
    {{
      "name": "tool_name",
      "arguments": {{"param1": "value1", "param2": "value2"}},
      "reasoning": "Why you're calling this tool"
    }}
  ]
}}

Only call tools when necessary. Prefer using tools over making assumptions.
Available tools cover: Odoo ticket operations, KB search, assignment, status updates, and KB management.
"""


# Integration with pipeline
class ToolCallingStep:
    """Pipeline step that uses LLM to decide and execute tool calls."""

    def __init__(self, use_llm: bool = False):
        self.use_llm = use_llm
        self.agent = ToolCallingAgent()

    def can_execute(self, context) -> bool:
        """Execute if we have a ticket and LLM mode is enabled."""
        return self.use_llm and hasattr(context, 'ticket') and context.ticket is not None

    def execute(self, context, odoo) -> Any:
        """Execute tool calling based on LLM analysis."""
        from app.agent.pipeline import StepResult, StepStatus

        if not self.can_execute(context):
            return StepResult("tool_calling", StepStatus.SKIPPED, {"reason": "LLM mode disabled or no ticket"})

        try:
            # Build context for LLM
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

Available tools: get_ticket, search_kb, assign_ticket, add_log_note, update_ticket_status, create_ticket_activity, search_similar_tickets, create_kb_entry

Decide which tools to call and with what parameters. Return tool_calls JSON."""

            # In a real implementation, this would call the LLM
            # For now, we'll use the existing pipeline steps
            return StepResult("tool_calling", StepStatus.SKIPPED, {"reason": "LLM integration pending"})

        except Exception as e:
            return StepResult("tool_calling", StepStatus.FAILED, error=str(e))