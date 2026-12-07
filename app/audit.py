import re

from sqlalchemy.orm import Session

from app.models import AuditLog

_SECRET_KEY = re.compile(r"(api[_-]?key|token|secret|password|authorization|credential)", re.I)
_SECRET_VAL = re.compile(r"(CJUserNum@api@\S+|cst_[A-Za-z0-9_\-]{10,}|Bearer\s+\S+|sk-[A-Za-z0-9_\-]{10,})")


def redact(value):
    """Remove anything that looks like a credential before it is stored or logged."""
    if isinstance(value, dict):
        return {k: ("[REDACTED]" if _SECRET_KEY.search(str(k)) else redact(v)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]
    if isinstance(value, str):
        return _SECRET_VAL.sub("[REDACTED]", value)
    return value


def record(db: Session, actor: str, action: str, outcome: str, **detail) -> AuditLog:
    entry = AuditLog(actor=actor, action=action, outcome=outcome, detail=redact(detail))
    db.add(entry)
    db.flush()
    return entry
