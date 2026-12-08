"""System activation. Until the owner activates, nothing runs autonomously:
the content API and CJ research jobs refuse to work. Owner-driven dashboard use still works."""
from sqlalchemy.orm import Session

from app import audit
from app.models import SettingKV

KEY = "system_active"
# Bump whenever the reviewed rules change: an activation for an older version no longer counts,
# so the owner must review again (the system switches itself OFF, never on).
REVIEW_VERSION = "2026-12-08b"

REVIEW_ITEMS = (
    "supplier scoring and evidence rules",
    "ongoing quality monitoring",
    "supplier research and source verification",
    "initial creative research and hypothesis generation",
    "content access permissions",
    "spending and approval restrictions",
    "traffic-quality and PARKED rules",
    "Claude API spending limit (enforced)",
)


class NotActive(Exception):
    pass


def is_active(db: Session) -> bool:
    row = db.get(SettingKV, KEY)
    return bool(row and row.value.get("active") and row.value.get("version") == REVIEW_VERSION)


def require_active(db: Session) -> None:
    if not is_active(db):
        raise NotActive("system not activated by the owner")


def set_active(db: Session, active: bool, reviewed: list[str], note: str = "") -> None:
    if active:
        missing = [i for i in REVIEW_ITEMS if i not in reviewed]
        if missing:
            raise ValueError("review these before activating: " + ", ".join(missing))
    row = db.get(SettingKV, KEY)
    val = {"active": active, "reviewed": reviewed, "note": note, "version": REVIEW_VERSION}
    if row:
        row.value = val
    else:
        db.add(SettingKV(key=KEY, value=val))
    audit.record(db, "owner", "system.activated" if active else "system.deactivated", "recorded",
                 reviewed=reviewed, note=note, version=REVIEW_VERSION)
    db.commit()
