"""Admin endpoint to query the audit log.

All routes require the caller to be in the 'admin' group.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import func, select

from app.api.deps import get_current_user
from app.core.auth import CurrentUser
from app.db.models import QueryAuditLog
from app.db.session import get_db_session

router = APIRouter(prefix="/audit", tags=["audit"])


# ── schemas ───────────────────────────────────────────────────────────────────

class AuditLogEntry(BaseModel):
    id: str
    created_at: datetime
    user_id: str
    user_email: Optional[str]
    user_groups: str          # raw JSON string  e.g. '["hr"]'
    ip_address: Optional[str]
    question: str
    collection: Optional[str]
    chunks_count: int
    document_sources: str     # raw JSON string  e.g. '["policy.pdf"]'
    permission_denied: bool
    permission_reason: Optional[str]
    llm_mode: Optional[str]
    answer_length: int
    duration_ms: Optional[float]

    class Config:
        from_attributes = True


class AuditLogResponse(BaseModel):
    total: int
    entries: list[AuditLogEntry]


# ── admin guard ───────────────────────────────────────────────────────────────

def require_admin(current_user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    if "admin" not in current_user.groups and "*" not in current_user.groups:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin group required to access audit logs.",
        )
    return current_user


# ── routes ────────────────────────────────────────────────────────────────────

@router.get("/logs", response_model=AuditLogResponse)
def list_audit_logs(
    user_id: Optional[str] = Query(None, description="Filter by Clerk user ID"),
    user_email: Optional[str] = Query(None, description="Filter by email (partial match)"),
    permission_denied: Optional[bool] = Query(None, description="Filter denied queries only"),
    since: Optional[datetime] = Query(None, description="ISO-8601 start timestamp"),
    until: Optional[datetime] = Query(None, description="ISO-8601 end timestamp"),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    _admin: CurrentUser = Depends(require_admin),
) -> AuditLogResponse:
    """Return paginated audit log entries. Admin only."""
    def _apply_filters(q):
        if user_id:
            q = q.where(QueryAuditLog.user_id == user_id)
        if user_email:
            q = q.where(QueryAuditLog.user_email.ilike(f"%{user_email}%"))
        if permission_denied is not None:
            q = q.where(QueryAuditLog.permission_denied == permission_denied)
        if since:
            q = q.where(QueryAuditLog.created_at >= since)
        if until:
            q = q.where(QueryAuditLog.created_at <= until)
        return q

    with get_db_session() as session:
        total = session.scalar(
            _apply_filters(select(func.count()).select_from(QueryAuditLog))
        ) or 0
        rows = list(session.scalars(
            _apply_filters(select(QueryAuditLog))
            .order_by(QueryAuditLog.created_at.desc())
            .offset(offset)
            .limit(limit)
        ))

    return AuditLogResponse(total=total, entries=rows)


@router.get("/logs/{entry_id}", response_model=AuditLogEntry)
def get_audit_entry(
    entry_id: str,
    _admin: CurrentUser = Depends(require_admin),
) -> AuditLogEntry:
    """Fetch a single audit log entry by ID. Admin only."""
    with get_db_session() as session:
        row = session.scalar(
            select(QueryAuditLog).where(QueryAuditLog.id == entry_id)
        )
    if row is None:
        raise HTTPException(status_code=404, detail="Audit entry not found.")
    return row
