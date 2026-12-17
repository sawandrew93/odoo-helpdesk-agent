# app/agent/responder.py
# Generate HTML-formatted log note content based on KB matches
from typing import List

from app.kb.models import KBMatch
from app.odoo_client import OdooTicket


def _safe_description(ticket: OdooTicket) -> str:
    """Get description as string, handling Odoo's False for empty."""
    desc = ticket.description
    if isinstance(desc, bool) or desc is None:
        return ""
    return str(desc)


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
    """
    if not matches:
        return _generate_no_match_note(ticket)

    # Use best match
    best = matches[0]
    entry = best.entry

    html_parts = [
        '<div style="font-family: Arial, sans-serif; line-height: 1.6;">',
        # Invisible marker for drift detection (not rendered in Odoo)
        '<!-- AI_AGENT_NOTE -->',
        f'<p><strong>Found similar issue in knowledge base (match: {best.score:.0%}).</strong></p>',
        '<hr>',
        # KB Entry Reference
        f'<h3>KB Entry: {_escape_html(entry.id)} - {_escape_html(entry.title)}</h3>',
        f'<p><strong>Category:</strong> {_escape_html(entry.category or "N/A")}</p>',
        f'<p><strong>Tags:</strong> {_escape_html(", ".join(entry.tags) if entry.tags else "N/A")}</p>',
        # Root Cause
        f'<h4>Root Cause</h4>',
        f'<p>{_escape_html(entry.root_cause or "Not specified")}</p>',
        # Suggested Solution
        f'<h4>Suggested Resolution Steps</h4>',
        f'{_format_solution_steps(entry.solution)}',
    ]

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
    html_parts.append(f'<p><strong>KB Match Confidence:</strong> {best.score:.0%}</p>')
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
        f'Match: {best.score:.0%} | Category: {_escape_html(entry.category or "N/A")}</p>'
    )
    html_parts.append('</div>')

    return "\n".join(html_parts)


def _generate_no_match_note(ticket: OdooTicket) -> str:
    """Generate 'no match' draft note with clean HTML formatting."""
    safe_desc = _safe_description(ticket)

    return f"""
<div style="font-family: Arial, sans-serif; line-height: 1.6;">
<!-- AI_AGENT_NOTE -->
<p><strong>No similar ticket found in knowledge base.</strong></p>
<hr>
<p><strong>Ticket:</strong> {_escape_html(ticket.name)}</p>
<p><strong>Description:</strong> {_escape_html(safe_desc[:500])}{"..." if len(safe_desc) > 500 else ""}</p>
<hr>
<h4>Internal Notes</h4>
<p><strong>Status:</strong> No KB match found</p>
<p><strong>Suggested Action:</strong> Create new KB entry from resolution</p>
<hr>
<p style="font-size: 12px;"><em>Auto-generated. Please review and adapt as needed.</em></p>
</div>
"""


def _generate_customer_draft(entry: KBMatch) -> str:
    """Generate customer-facing draft response."""
    return f"""Thank you for contacting support. Based on similar cases we've resolved, here's what we recommend:

{_format_solution_steps(entry.solution)}

If this resolves your issue, please let us know. If you need further assistance, please reply to this ticket and we'll be happy to help further.

Best regards,
Support Team"""
