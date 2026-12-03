"""Audit trail helper for administrative actions.

`record_audit` appends one row to `audit_logs`. It is deliberately best-effort
and side-effect-isolated: a logging failure must never break the admin action it
describes, but the caller controls the commit (we only `add` to the session), so
the audit row commits atomically with the action it records.
"""
from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from ..models import AuditLog, User

log = logging.getLogger("fairtax.audit")


def record_audit(
    db: Session,
    *,
    actor: User | None,
    action: str,
    entity_type: str | None = None,
    entity_id: str | None = None,
    detail: dict | None = None,
    ip: str | None = None,
) -> None:
    """Add an audit row to the session (committed by the caller)."""
    try:
        db.add(AuditLog(
            actor_id=getattr(actor, "id", None),
            actor_email=getattr(actor, "email", None),
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            detail=detail,
            ip=ip,
        ))
    except Exception as err:  # noqa: BLE001 - never let auditing break the action
        log.error("audit record failed for action=%s: %s", action, err)
