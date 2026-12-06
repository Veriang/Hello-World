from sqlalchemy.orm import Session

from app.models import AuditLog


def record(db: Session, actor: str, action: str, outcome: str, **detail) -> AuditLog:
    entry = AuditLog(actor=actor, action=action, outcome=outcome, detail=detail)
    db.add(entry)
    db.flush()
    return entry
