# app/agent/responder.py
# Generate HTML-formatted log note content based on KB matches
from typing import List

from app.config import settings
from app.kb.models import KBMatch
from app.odoo_client import OdooTicket


def _safe_description(ticket: OdooTicket) -> str:
    """Get description as string, handling Odoo's False for empty."""
    desc = ticket.description
    if isinstance(desc, bool) or desc is None:
        return ""
    return str(desc)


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
        html += f"<li>{clean_step}</li>"
    html += "</ol>"
    return html


def generate_log_note(ticket: OdooTicket, matches: List[KBMatch]) -> str:
    """
    Generate HTML-formatted log note body for the ticket.
    Includes AI prefix for drift detection identification.
    """
    prefix = settings.agent_log_prefix

    if not matches:
        return _generate_no_match_note(ticket)

    # Use best match
    best = matches[0]
    entry = best.entry

    html_parts = [
        f'<div style="font-family: Arial, sans-serif; line-height: 1.6;">',
        f'<p><strong>{prefix}Found similar issue in knowledge base (match: {best.score:.0%}).</strong></p>',
        f'<hr style="border: 1px solid #e0e0e0; margin: 15px 0;">',
        
        # KB Entry Reference
        f'<div style="background-color: #f8f9fa; padding: 15px; border-radius: 5px; margin-bottom: 15px;">',
        f'  <h3 style="margin: 0 0 10px 0; color: #2c3e50;">📚 KB Entry: {entry.id} - {entry.title}</h3>',
        f'  <p style="margin: 5px 0;"><strong>Category:</strong> {entry.category}</p>',
        f'  <p style="margin: 5px 0;"><strong>Tags:</strong> {", ".join(entry.tags) if entry.tags else "N/A"}</p>',
        f'</div>',
        
        # Root Cause
        f'<div style="background-color: #fff3cd; border-left: 4px solid #ffc107; padding: 15px; margin-bottom: 15px;">',
        f'  <h4 style="margin: 0 0 10px 0; color: #856404;">🔍 Root Cause</h4>',
        f'  <p style="margin: 0;">{entry.root_cause or "Not specified"}</p>',
        f'</div>',
        
        # Suggested Solution
        f'<div style="background-color: #d4edda; border-left: 4px solid #28a745; padding: 15px; margin-bottom: 15px;">',
        f'  <h4 style="margin: 0 0 10px 0; color: #155724;">✅ Suggested Resolution Steps</h4>',
        f'  {_format_solution_steps(entry.solution)}',
        f'</div>',
    ]

    # Other possible matches
    if len(matches) > 1:
        html_parts.append('<div style="margin-top: 20px;">')
        html_parts.append('<h4 style="color: #495057;">📋 Other Possible Matches</h4>')
        html_parts.append('<ul style="padding-left: 20px;">')
        for m in matches[1:]:
            html_parts.append(f'<li><strong>{m.entry.id}</strong>: {m.entry.title} (match: {m.score:.0%})</li>')
        html_parts.append('</ul>')
        html_parts.append('</div>')

    # Internal Notes Section (for internal users only)
    html_parts.append('<hr style="border: 1px dashed #dee2e6; margin: 20px 0;">')
    html_parts.append('<div style="background-color: #f8f9fa; padding: 15px; border-radius: 5px;">')
    html_parts.append('<h4 style="margin: 0 0 10px 0; color: #6c757d;">🔒 Internal Review Notes</h4>')
    html_parts.append(f'<p style="margin: 5px 0;"><strong>KB Match Confidence:</strong> {best.score:.0%}</p>')
    html_parts.append(f'<p style="margin: 5px 0;"><strong>Suggested Team:</strong> {best.entry.assigned_team or "N/A"}</p>')
    html_parts.append(f'<p style="margin: 5px 0;"><strong>Suggested Assignee:</strong> {best.entry.assigned_user or "N/A"}</p>')
    html_parts.append(f'<p style="margin: 5px 0;"><strong>Risk Level:</strong> {best.entry.risk_level or "Medium"}</p>')
    if best.entry.compliance_notes:
        html_parts.append(f'<p style="margin: 5px 0;"><strong>Compliance:</strong> {best.entry.compliance_notes}</p>')
    html_parts.append(f'<p style="margin: 5px 0;"><strong>Prerequisites:</strong> {best.entry.prerequisites or "Standard access"}</p>')
    html_parts.append('</div>')

    # Customer Draft Response
    html_parts.append('<hr style="border: 1px dashed #dee2e6; margin: 20px 0;">')
    html_parts.append('<div style="background-color: #e7f3ff; border-left: 4px solid #007bff; padding: 15px; border-radius: 5px;">')
    html_parts.append('<h4 style="margin: 0 0 10px 0; color: #004085;">💬 Customer Draft Response</h4>')
    html_parts.append('<p style="margin: 0;">Based on the matched KB articles, here\'s a suggested response to the customer:</p>')
    html_parts.append('<blockquote style="margin: 10px 0; padding: 10px 15px; background: white; border-radius: 4px;">')
    html_parts.append(_generate_customer_draft(entry))
    html_parts.append('</blockquote>')
    html_parts.append('</div>')

    # Footer
    html_parts.append('<hr style="border: 1px solid #e0e0e0; margin: 15px 0;">')
    html_parts.append(f'<p style="margin: 0; font-size: 12px; color: #6c757d;"><em>Auto-generated by AI Agent. Please review and adapt as needed.</em></p>')
    html_parts.append(f'<p style="margin: 5px 0 0 0; font-size: 11px; color: #adb5bd;">KB Entry: {entry.id} | Match: {best.score:.0%} | Category: {entry.category}</p>')
    html_parts.append('</div>')

    return "\n".join(html_parts)


def _generate_no_match_note(ticket: OdooTicket) -> str:
    """Generate 'no match' draft note with HTML formatting."""
    prefix = settings.agent_log_prefix
    safe_desc = _safe_description(ticket)

    return f"""
<div style="font-family: Arial, sans-serif; line-height: 1.6;">
    <p><strong>{prefix}No similar ticket found in knowledge base.</strong></p>
    <hr style="border: 1px solid #e0e0e0; margin: 15px 0;">
    <p><strong>Ticket:</strong> {ticket.name}</p>
    <p><strong>Description:</strong> {safe_desc[:500]}{"..." if len(safe_desc) > 500 else ""}</p>
    <hr style="border: 1px solid #e0e0e0; margin: 15px 0;">
    <div style="background-color: #f8f9fa; padding: 15px; border-radius: 5px;">
        <h4 style="margin: 0 0 10px 0; color: #6c757d;">🔒 Internal Notes</h4>
        <p style="margin: 5px 0;"><strong>Status:</strong> No KB match found</p>
        <p style="margin: 5px 0;"><strong>Suggested Action:</strong> Create new KB entry from resolution</p>
    </div>
    <hr style="border: 1px solid #e0e0e0; margin: 15px 0;">
    <p style="margin: 0; font-size: 12px; color: #6c757d;"><em>Auto-generated by AI Agent. Please review and adapt as needed.</em></p>
</div>
"""


def _generate_customer_draft(entry: KBMatch) -> str:
    """Generate customer-facing draft response."""
    return f"""Thank you for contacting support. Based on similar cases we've resolved, here's what we recommend:

{_format_solution_steps(entry.solution)}

If this resolves your issue, please let us know. If you need further assistance, please reply to this ticket and we'll be happy to help further.

Best regards,
Support Team"""


def _format_solution_steps(solution: str) -> str:
    """Format solution as numbered HTML list."""
    if not solution:
        return "<p>No specific steps available.</p>"
    
    if isinstance(solution, list):
        steps = solution
    else:
        steps = [s.strip() for s in solution.split("\n") if s.strip()]
    
    html = "<ol>"
    for step in steps:
        clean_step = step.lstrip("0123456789.- ")
        html += f"<li>{clean_step}</li>"
    html += "</ol>"
    return html