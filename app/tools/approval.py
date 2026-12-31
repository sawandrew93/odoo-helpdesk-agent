# app/tools/approval.py
# Human approval workflow for sensitive tool operations
import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional
from enum import Enum

from app.config import settings
from app.database import get_sync_session, ApprovalRequest
from app.tools.schema import ToolDefinition, get_tool

logger = logging.getLogger(__name__)


class ApprovalStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"
    CANCELLED = "cancelled"


@dataclass
class ApprovalRequestData:
    """Data for an approval request."""
    approval_id: str
    tool_name: str
    parameters: Dict[str, Any]
    requested_by: str
    requested_at: datetime
    status: ApprovalStatus = ApprovalStatus.PENDING
    reviewed_by: Optional[str] = None
    reviewed_at: Optional[datetime] = None
    review_reason: Optional[str] = None
    expires_at: Optional[datetime] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "approval_id": self.approval_id,
            "tool_name": self.tool_name,
            "parameters": self.parameters,
            "requested_by": self.requested_by,
            "requested_at": self.requested_at.isoformat() if self.requested_at else None,
            "status": self.status.value,
            "reviewed_by": self.reviewed_by,
            "reviewed_at": self.reviewed_at.isoformat() if self.reviewed_at else None,
            "review_reason": self.review_reason,
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "metadata": self.metadata,
        }


class ApprovalService:
    """Manages approval workflows for sensitive operations."""

    DEFAULT_EXPIRY_HOURS = 24

    def __init__(self, expiry_hours: int = None):
        self.expiry_hours = expiry_hours or self.DEFAULT_EXPIRY_HOURS

    def create_request(
        self,
        tool_name: str,
        parameters: Dict[str, Any],
        requested_by: str,
        correlation_id: Optional[str] = None,
        metadata: Dict[str, Any] = None,
    ) -> ApprovalRequestData:
        """Create a new approval request."""
        approval_id = f"appr_{uuid.uuid4().hex[:12]}"
        expires_at = datetime.utcnow() + timedelta(hours=self.expiry_hours)

        request = ApprovalRequestData(
            approval_id=approval_id,
            tool_name=tool_name,
            parameters=parameters,
            requested_by=requested_by,
            requested_at=datetime.utcnow(),
            expires_at=expires_at,
            metadata=metadata or {},
        )

        if correlation_id:
            request.metadata["correlation_id"] = correlation_id

        # Save to database
        with get_sync_session() as session:
            db_request = ApprovalRequest(
                approval_id=approval_id,
                tool_name=tool_name,
                parameters=json.dumps(parameters),
                requested_by=requested_by,
                status=ApprovalStatus.PENDING.value,
                expires_at=expires_at,
                request_metadata=json.dumps(request.metadata),
            )
            session.add(db_request)
            session.commit()

        logger.info(f"Created approval request {approval_id} for {tool_name} by {requested_by}")
        return request

    def get_request(self, approval_id: str) -> Optional[ApprovalRequestData]:
        """Get approval request by ID."""
        with get_sync_session() as session:
            db_request = session.query(ApprovalRequest).filter(
                ApprovalRequest.approval_id == approval_id
            ).first()

            if not db_request:
                return None

            return self._db_to_data(db_request)

    def list_requests(
        self,
        status: Optional[ApprovalStatus] = None,
        requested_by: Optional[str] = None,
        limit: int = 50,
    ) -> List[ApprovalRequestData]:
        """List approval requests with filters."""
        with get_sync_session() as session:
            query = session.query(ApprovalRequest)

            if status:
                query = query.filter(ApprovalRequest.status == status.value)
            if requested_by:
                query = query.filter(ApprovalRequest.requested_by == requested_by)

            query = query.order_by(ApprovalRequest.requested_at.desc()).limit(limit)
            results = query.all()

            return [self._db_to_data(r) for r in results]

    def approve(
        self,
        approval_id: str,
        reviewer: str,
        reason: Optional[str] = None,
    ) -> ApprovalRequestData:
        """Approve a pending request."""
        with get_sync_session() as session:
            db_request = session.query(ApprovalRequest).filter(
                ApprovalRequest.approval_id == approval_id
            ).first()

            if not db_request:
                raise ValueError(f"Approval request {approval_id} not found")

            if db_request.status != ApprovalStatus.PENDING.value:
                raise ValueError(f"Request is not pending (current: {db_request.status})")

            # Check expiry
            if db_request.expires_at and db_request.expires_at < datetime.utcnow():
                db_request.status = ApprovalStatus.EXPIRED.value
                session.commit()
                raise ValueError("Approval request has expired")

            db_request.status = ApprovalStatus.APPROVED.value
            db_request.reviewed_by = reviewer
            db_request.reviewed_at = datetime.utcnow()
            db_request.review_reason = reason
            session.commit()

            request = self._db_to_data(db_request)
            logger.info(f"Approved request {approval_id} by {reviewer}")
            return request

    def reject(
        self,
        approval_id: str,
        reviewer: str,
        reason: str,
    ) -> ApprovalRequestData:
        """Reject a pending request."""
        with get_sync_session() as session:
            db_request = session.query(ApprovalRequest).filter(
                ApprovalRequest.approval_id == approval_id
            ).first()

            if not db_request:
                raise ValueError(f"Approval request {approval_id} not found")

            if db_request.status != ApprovalStatus.PENDING.value:
                raise ValueError(f"Request is not pending (current: {db_request.status})")

            db_request.status = ApprovalStatus.REJECTED.value
            db_request.reviewed_by = reviewer
            db_request.reviewed_at = datetime.utcnow()
            db_request.review_reason = reason
            session.commit()

            request = self._db_to_data(db_request)
            logger.info(f"Rejected request {approval_id} by {reviewer}: {reason}")
            return request

    def cancel(self, approval_id: str, cancelled_by: str) -> ApprovalRequestData:
        """Cancel a pending request (by requester)."""
        with get_sync_session() as session:
            db_request = session.query(ApprovalRequest).filter(
                ApprovalRequest.approval_id == approval_id
            ).first()

            if not db_request:
                raise ValueError(f"Approval request {approval_id} not found")

            if db_request.status != ApprovalStatus.PENDING.value:
                raise ValueError(f"Request is not pending (current: {db_request.status})")

            if db_request.requested_by != cancelled_by:
                raise ValueError("Only requester can cancel their own request")

            db_request.status = ApprovalStatus.CANCELLED.value
            session.commit()

            request = self._db_to_data(db_request)
            logger.info(f"Cancelled request {approval_id} by {cancelled_by}")
            return request

    def expire_old_requests(self) -> int:
        """Mark expired requests as expired. Returns count updated."""
        with get_sync_session() as session:
            now = datetime.utcnow()
            expired = session.query(ApprovalRequest).filter(
                ApprovalRequest.status == ApprovalStatus.PENDING.value,
                ApprovalRequest.expires_at < now,
            ).update({ApprovalRequest.status: ApprovalStatus.EXPIRED.value})
            session.commit()
            if expired:
                logger.info(f"Expired {expired} approval requests")
            return expired

    def _db_to_data(self, db_request: ApprovalRequest) -> ApprovalRequestData:
        """Convert DB model to data class."""
        return ApprovalRequestData(
            approval_id=db_request.approval_id,
            tool_name=db_request.tool_name,
            parameters=json.loads(db_request.parameters),
            requested_by=db_request.requested_by,
            requested_at=db_request.requested_at,
            status=ApprovalStatus(db_request.status),
            reviewed_by=db_request.reviewed_by,
            reviewed_at=db_request.reviewed_at,
            review_reason=db_request.review_reason,
            expires_at=db_request.expires_at,
            metadata=json.loads(db_request.request_metadata) if db_request.request_metadata else {},
        )


# Global approval service instance
_approval_service: Optional[ApprovalService] = None


def get_approval_service() -> ApprovalService:
    """Get global approval service instance."""
    global _approval_service
    if _approval_service is None:
        _approval_service = ApprovalService()
    return _approval_service


def create_approval_for_tool(
    tool_name: str,
    parameters: Dict[str, Any],
    requested_by: str,
    correlation_id: Optional[str] = None,
) -> ApprovalRequestData:
    """Convenience function to create approval for a tool."""
    tool = get_tool(tool_name)
    if not tool:
        raise ValueError(f"Unknown tool: {tool_name}")

    if not tool.requires_approval:
        raise ValueError(f"Tool {tool_name} does not require approval")

    service = get_approval_service()
    metadata = {"tool_category": tool.category.value}
    if tool.side_effects:
        metadata["side_effects"] = tool.side_effects

    return service.create_request(
        tool_name=tool_name,
        parameters=parameters,
        requested_by=requested_by,
        correlation_id=correlation_id,
        metadata=metadata,
    )