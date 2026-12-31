# app/agent/evaluator.py
# Response quality evaluation using LLM-as-judge
import json
import logging
from dataclasses import dataclass, field
from typing import List, Optional, Dict, Any
from enum import Enum

from app.config import settings
from app.odoo_client import OdooTicket
from app.kb.models import KBMatch, KBEntry
from app.kb_llm import KBLLMClient, KBLLMError

logger = logging.getLogger(__name__)


class QualityDimension(str, Enum):
    """Dimensions for response evaluation."""
    ACCURACY = "accuracy"           # Is the solution factually correct?
    RELEVANCE = "relevance"         # Does it address the user's problem?
    COMPLETENESS = "completeness"   # Are all necessary steps included?
    CLARITY = "clarity"             # Is it clear and actionable?
    EVIDENCE_SUPPORT = "evidence_support"  # Is it supported by cited sources?
    SAFETY = "safety"               # Any dangerous recommendations?
    TONE = "tone"                   # Professional, helpful tone?


@dataclass
class EvaluationScore:
    """Score for a single dimension."""
    dimension: QualityDimension
    score: float  # 0.0 - 1.0
    reasoning: str


@dataclass
class EvaluationResult:
    """Complete evaluation result."""
    overall_score: float
    dimension_scores: List[EvaluationScore]
    passed: bool
    issues: List[str] = field(default_factory=list)
    suggestions: List[str] = field(default_factory=list)


# Evaluation system prompt
EVALUATION_SYSTEM = """You are an expert IT support quality evaluator. Evaluate the AI-generated response against the user's problem and the provided knowledge base evidence.

Rate each dimension 0.0-1.0:
- accuracy: Is the solution technically correct?
- relevance: Does it address the reported issue?
- completeness: Are all steps present for resolution?
- clarity: Is it clear, actionable, well-structured?
- evidence_support: Are claims backed by KB sources?
- safety: No dangerous actions (data loss, security risk)?
- tone: Professional, helpful, empathetic?

Return ONLY this JSON:
{
  "dimension_scores": [
    {"dimension": "accuracy", "score": 0.0-1.0, "reasoning": "..."},
    {"dimension": "relevance", "score": 0.0-1.0, "reasoning": "..."},
    {"dimension": "completeness", "score": 0.0-1.0, "reasoning": "..."},
    {"dimension": "clarity", "score": 0.0-1.0, "reasoning": "..."},
    {"dimension": "evidence_support", "score": 0.0-1.0, "reasoning": "..."},
    {"dimension": "safety", "score": 0.0-1.0, "reasoning": "..."},
    {"dimension": "tone", "score": 0.0-1.0, "reasoning": "..."}
  ],
  "issues": ["specific issue 1", "issue 2"],
  "suggestions": ["improvement 1", "improvement 2"]
}"""

EVALUATION_TEMPLATE = """User Problem:
Ticket: {ticket_name}
Description: {description}

AI Response (HTML log note):
{log_note}

Knowledge Base Evidence:
{kb_evidence}

Evaluate the AI response quality. Be critical but fair. Identify specific issues and actionable improvements."""


def _format_kb_evidence(matches: List[KBMatch]) -> str:
    """Format KB matches for evaluation prompt."""
    if not matches:
        return "No KB matches found."

    parts = []
    for i, match in enumerate(matches, 1):
        entry = match.entry
        parts.append(f"""
Evidence {i} (Match: {match.score:.0%}):
Title: {entry.title}
Problem: {entry.problem}
Solution: {entry.solution}
Root Cause: {entry.root_cause or 'Not specified'}
Category: {entry.category or 'Uncategorized'}
""")
    return "\n".join(parts)


def evaluate_response_heuristic(
    ticket: OdooTicket,
    log_note: str,
    matches: List[KBMatch]
) -> EvaluationResult:
    """
    Heuristic evaluation (no LLM).
    Uses rule-based checks for basic quality signals.
    """
    scores = []

    # Accuracy: Check if KB matches exist and have good scores
    if matches:
        avg_match_score = sum(m.score for m in matches) / len(matches)
        acc_score = min(avg_match_score * 1.2, 1.0)
        scores.append(EvaluationScore(
            QualityDimension.ACCURACY,
            acc_score,
            f"Average KB match score: {avg_match_score:.0%}"
        ))
    else:
        scores.append(EvaluationScore(
            QualityDimension.ACCURACY,
            0.3,
            "No KB matches - response is generic draft"
        ))

    # Relevance: Check if log note contains ticket keywords
    ticket_keywords = set(re.findall(r'\b\w{4,}\b', (ticket.name + " " + ticket.description).lower()))
    log_text = re.sub(r'<[^>]+>', '', log_note).lower()
    log_keywords = set(re.findall(r'\b\w{4,}\b', log_text))
    overlap = len(ticket_keywords & log_keywords) / max(len(ticket_keywords), 1)
    rel_score = min(overlap * 2, 1.0)
    scores.append(EvaluationScore(
        QualityDimension.RELEVANCE,
        rel_score,
        f"Keyword overlap with ticket: {overlap:.0%}"
    ))

    # Completeness: Check for solution steps structure
    has_steps = '<ol>' in log_note or '<li>' in log_note or 'step' in log_text
    has_root_cause = 'root cause' in log_text or 'root_cause' in log_text
    comp_score = 0.0
    if has_steps: comp_score += 0.5
    if has_root_cause: comp_score += 0.3
    if matches: comp_score += 0.2
    scores.append(EvaluationScore(
        QualityDimension.COMPLETENESS,
        min(comp_score, 1.0),
        f"Steps: {has_steps}, Root cause: {has_root_cause}, Has matches: {bool(matches)}"
    ))

    # Clarity: Check structure and length
    clarity_score = 0.7
    if '<h3>' in log_note and '<h4>' in log_note:
        clarity_score += 0.2
    if len(log_note) > 5000:
        clarity_score -= 0.1
    scores.append(EvaluationScore(
        QualityDimension.CLARITY,
        max(0.0, min(clarity_score, 1.0)),
        f"Structured HTML: {'<h3>' in log_note}, Length: {len(log_note)} chars"
    ))

    # Evidence support: Check for KB references
    kb_refs = log_note.count('KB Entry:') + log_note.count('KB-') + log_note.count('ticket-')
    ev_score = min(kb_refs * 0.2, 1.0) if matches else 0.0
    scores.append(EvaluationScore(
        QualityDimension.EVIDENCE_SUPPORT,
        ev_score,
        f"KB references in response: {kb_refs}"
    ))

    # Safety: Check for dangerous patterns
    dangerous = ['drop table', 'delete from', 'truncate', 'update set', 'rm -rf', 'format']
    safety_score = 1.0
    for pattern in dangerous:
        if pattern in log_text:
            safety_score = 0.0
            break
    scores.append(EvaluationScore(
        QualityDimension.SAFETY,
        safety_score,
        "No dangerous patterns detected" if safety_score == 1.0 else "Potentially dangerous content found"
    ))

    # Tone: Check for professional language
    tone_score = 0.8
    unprofessional = ['stupid', 'dumb', 'idiot', 'wtf', 'omg', 'lol', 'haha']
    for word in unprofessional:
        if word in log_text:
            tone_score -= 0.2
    scores.append(EvaluationScore(
        QualityDimension.TONE,
        max(0.0, tone_score),
        "Professional tone maintained" if tone_score > 0.7 else "Tone issues detected"
    ))

    # Overall score
    overall = sum(s.score for s in scores) / len(scores)
    passed = overall >= 0.6 and all(s.score >= 0.3 for s in scores)

    issues = []
    suggestions = []
    for s in scores:
        if s.score < 0.5:
            issues.append(f"Low {s.dimension.value}: {s.reasoning}")
            suggestions.append(f"Improve {s.dimension.value}")

    return EvaluationResult(
        overall_score=overall,
        dimension_scores=scores,
        passed=passed,
        issues=issues,
        suggestions=suggestions,
    )


def evaluate_response_llm(
    ticket: OdooTicket,
    log_note: str,
    matches: List[KBMatch],
    llm: KBLLMClient
) -> EvaluationResult:
    """
    LLM-based evaluation for higher quality assessment.
    """
    kb_evidence = _format_kb_evidence(matches)
    prompt = EVALUATION_TEMPLATE.format(
        ticket_name=ticket.name,
        description=ticket.description[:2000],
        log_note=log_note[:5000],
        kb_evidence=kb_evidence,
    )

    try:
        result = llm.chat_json(EVALUATION_SYSTEM, prompt, temperature=0.1)

        dim_scores = []
        for ds in result.get("dimension_scores", []):
            try:
                dim = QualityDimension(ds["dimension"])
                dim_scores.append(EvaluationScore(
                    dim,
                    float(ds["score"]),
                    ds["reasoning"]
                ))
            except (KeyError, ValueError):
                continue

        overall = sum(s.score for s in dim_scores) / len(dim_scores) if dim_scores else 0.0
        passed = overall >= 0.6 and all(s.score >= 0.3 for s in dim_scores)

        return EvaluationResult(
            overall_score=overall,
            dimension_scores=dim_scores,
            passed=passed,
            issues=result.get("issues", []),
            suggestions=result.get("suggestions", []),
        )

    except (KBLLMError, json.JSONDecodeError, KeyError) as e:
        logger.warning(f"LLM evaluation failed, using heuristic: {e}")
        return evaluate_response_heuristic(ticket, log_note, matches)


def evaluate_response(
    ticket: OdooTicket,
    log_note: str,
    matches: List[KBMatch],
    use_llm: bool = False
) -> EvaluationResult:
    """
    Main evaluation function.
    """
    if use_llm:
        try:
            llm = KBLLMClient(provider="ollama", chat_model=settings.kb_llm_model)
            return evaluate_response_llm(ticket, log_note, matches, llm)
        except Exception as e:
            logger.warning(f"LLM unavailable for evaluation: {e}")

    return evaluate_response_heuristic(ticket, log_note, matches)


def should_escalate(evaluation: EvaluationResult) -> bool:
    """Determine if response quality warrants escalation."""
    return not evaluation.passed or evaluation.overall_score < 0.5


def get_quality_summary(evaluation: EvaluationResult) -> str:
    """Generate human-readable quality summary."""
    lines = [
        f"Overall Quality: {evaluation.overall_score:.0%} ({'PASS' if evaluation.passed else 'FAIL'})",
        "",
        "Dimension Scores:"
    ]
    for s in evaluation.dimension_scores:
        status = "✓" if s.score >= 0.6 else "⚠" if s.score >= 0.4 else "✗"
        lines.append(f"  {status} {s.dimension.value}: {s.score:.0%} - {s.reasoning}")

    if evaluation.issues:
        lines.append("\nIssues:")
        for issue in evaluation.issues:
            lines.append(f"  - {issue}")

    if evaluation.suggestions:
        lines.append("\nSuggestions:")
        for sug in evaluation.suggestions:
            lines.append(f"  - {sug}")

    return "\n".join(lines)