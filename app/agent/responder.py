# app/agent/responder.py
# Generate HTML-formatted log note content based on KB matches
from typing import List

from app.config import settings
from app.kb.models import KBMatch
from app.odoo_client import OdooTicket


def _escape_html(text: str) -> str:
    """Escape HTML special characters to prevent broken rendering/XSS."""
    if not text:
        return ""
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&#39;")
    )


def _filter_internal_language(text: str) -> str:
    """Filter out internal team names and internal-only language from customer-facing text."""
    if not text:
        return text
    import re
    # Replace internal team references with generic terms
    internal_patterns = [
        (r'\bPMG IN Team\b', 'Support Team'),
        (r'\bAP Team\b', 'Support Team'),
        (r'\bFinance Team\b', 'Support Team'),
        (r'\bTechnical Team\b', 'Support Team'),
        (r'\bCustomer Care\b', 'Support Team'),
        (r'\bIN Team\b', 'Support Team'),
        (r'\bRPA Team\b', 'Support Team'),
        (r'\bSAP S/4 Hana Public Cloud - SG\b', 'Support Team'),
        (r'\bSAP S/4 Hana Public Cloud\b', 'SAP Support'),
    ]
    for pattern, replacement in internal_patterns:
        text = re.sub(pattern, replacement, text, flags=re.IGNORECASE)
    return text


def _format_solution_steps(solution: str) -> str:
    """Format solution as numbered HTML list."""
    if not solution:
        return ""
    # Handle both list and string formats
    if isinstance(solution, list):
        steps = solution
    else:
        # Split by newlines or numbered patterns
        steps = [s.strip() for s in solution.split("\n") if s.strip()]

    html = "<ol>"
    for step in steps:
        # Clean up any existing numbering
        clean_step = step.lstrip("0123456789.- ")
        html += f"<li>{_escape_html(clean_step)}</li>"
    html += "</ol>"
    return html


def generate_log_note(ticket: OdooTicket, matches: List[KBMatch]) -> str:
    """
    Generate clean, classic HTML-formatted log note body for the ticket.
    No icons, no background colors, no AI prefix in visible content.
    An invisible HTML comment marker is included for drift detection.

    Similarity tiers:
    - 0.80+: Very similar (show full solution)
    - 0.60-0.79: Somewhat similar (show with caution)
    - 0.40-0.59: Weakly similar (show but flag as low confidence)
    - < 0.40: No similar ticket found
    """
    if not matches:
        return _generate_no_match_note(ticket)

    # Use best match
    best = matches[0]
    entry = best.entry
    score = best.score

    # Determine similarity tier
    if score >= 0.80:
        similarity_label = "Very similar ticket found"
        confidence_color = ""
    elif score >= 0.60:
        similarity_label = "Somewhat similar ticket found"
        confidence_color = ""
    elif score >= 0.40:
        similarity_label = "Weakly similar ticket found"
        confidence_color = ""
    else:
        return _generate_no_match_note(ticket)

    # Prepare root_cause text (handle both string and list formats)
    root_cause_text = entry.root_cause if isinstance(entry.root_cause, str) else ("\n".join(entry.root_cause) if entry.root_cause else "Not specified")

    html_parts = [
        '<div style="font-family: Arial, sans-serif; line-height: 1.6;">',
        # Invisible marker for drift detection (not rendered in Odoo)
        '<!-- AI_AGENT_NOTE -->',
        f'<p style="font-size: 18px;"><strong>{similarity_label} (match: {score:.0%}).</strong></p>',
        '<hr>',
        # KB Entry Reference
        f'<h3>KB Entry: {_escape_html(entry.id)} - {_escape_html(entry.title)}</h3>',
        # Root Cause
        f'<h4>Root Cause</h4>',
        f'<p>{_escape_html(root_cause_text)}</p>',
        # Suggested Solution
        f'<h4>Suggested Resolution Steps</h4>',
        f'{_format_solution_steps(entry.solution)}',
    ]

    # Add caution note for lower confidence matches
    if score < 0.80:
        html_parts.append(
            f'<p style="font-size: 12px; color: #6c757d;"><em>Note: This match has '
            f'low confidence ({score:.0%}). Please review carefully before applying.</em></p>'
        )

    # Other possible matches
    if len(matches) > 1:
        html_parts.append('<h4>Other Possible Matches</h4>')
        html_parts.append('<ul>')
        for m in matches[1:]:
            html_parts.append(
                f'<li><strong>{_escape_html(m.entry.id)}</strong>: '
                f'{_escape_html(m.entry.title)} (match: {m.score:.0%})</li>'
            )
        html_parts.append('</ul>')

    # Internal Review Notes
    html_parts.append('<hr>')
    html_parts.append('<h4>Internal Review Notes</h4>')
    html_parts.append(f'<p><strong>KB Match Confidence:</strong> {score:.0%}</p>')
    html_parts.append(f'<p><strong>Suggested Team:</strong> {_escape_html(best.entry.assigned_team or "N/A")}</p>')
    html_parts.append(f'<p><strong>Suggested Assignee:</strong> {_escape_html(best.entry.assigned_user or "N/A")}</p>')
    html_parts.append(f'<p><strong>Risk Level:</strong> {_escape_html(best.entry.risk_level or "Medium")}</p>')
    if best.entry.compliance_notes:
        html_parts.append(f'<p><strong>Compliance:</strong> {_escape_html(best.entry.compliance_notes)}</p>')
    html_parts.append(f'<p><strong>Prerequisites:</strong> {_escape_html(best.entry.prerequisites or "Standard access")}</p>')

    # Customer Draft Response
    html_parts.append('<hr>')
    html_parts.append('<h4>Customer Draft Response</h4>')
    html_parts.append('<p>Based on the matched KB articles, here\'s a suggested response to the customer:</p>')
    html_parts.append('<blockquote>')
    html_parts.append(_generate_customer_draft(entry))
    html_parts.append('</blockquote>')

    # Footer
    html_parts.append('<hr>')
    html_parts.append(
        f'<p style="font-size: 12px;"><em>Auto-generated. Please review and adapt as needed.</em></p>'
    )
    html_parts.append(
        f'<p style="font-size: 11px;">KB Entry: {_escape_html(entry.id)} | '
        f'Match: {score:.0%}</p>'
    )
    html_parts.append('</div>')

    return settings.agent_log_prefix + "\n".join(html_parts)


def generate_draft_note(ticket: OdooTicket) -> str:
    """Generate a 'no match found' draft note for a ticket with no KB match."""
    prefix = settings.agent_log_prefix
    html_parts = [
        '<div style="font-family: Arial, sans-serif; line-height: 1.6;">',
        '<!-- AI_AGENT_NOTE -->',
        f'<p><strong>{prefix}No similar ticket found in knowledge base for ticket {ticket.name}.</strong></p>',
        '<hr>',
        '<h4>Internal Notes</h4>',
        f'<p><strong>Ticket:</strong> {_escape_html(ticket.name)}</p>',
        '<p><strong>Status:</strong> No KB match found</p>',
        '<p><strong>Suggested Action:</strong> Create new KB entry from resolution</p>',
        '<hr>',
        f'<p style="font-size: 12px;"><em>{prefix}Auto-generated. Please review and adapt as needed.</em></p>',
        '</div>',
    ]

    return "\n".join(html_parts)


def _generate_no_match_note(ticket: OdooTicket) -> str:
    """Generate 'no match' note with minimal, clean formatting."""
    html_parts = [
        '<div style="font-family: Arial, sans-serif; line-height: 1.6;">',
        '<!-- AI_AGENT_NOTE -->',
        '<p><strong>No similar ticket found in knowledge base.</strong></p>',
        '<hr>',
        '<h4>Internal Notes</h4>',
        '<p><strong>Status:</strong> No KB match found</p>',
        '<p><strong>Suggested Action:</strong> Create new KB entry from resolution</p>',
        '<hr>',
        '<p style="font-size: 12px;"><em>Auto-generated. Please review and adapt as needed.</em></p>',
        '</div>',
    ]

    return "\n".join(html_parts)


def _generate_customer_draft(entry: KBMatch) -> str:
    """Generate customer-facing draft response."""
    solution_html = _format_solution_steps(entry.solution)
    # Filter out internal language from customer-facing content
    solution_html = _filter_internal_language(solution_html)
    if not solution_html.strip():
        solution_html = "<p>No specific steps available. Our support team will review your case and provide guidance.</p>"

    return f"""Thank you for contacting support. Based on similar cases we've resolved, here's what we recommend:

{solution_html}

If this resolves your issue, please let us know. If you need further assistance, please reply to this ticket and we'll be happy to help further.

Best regards,
Support Team"""
