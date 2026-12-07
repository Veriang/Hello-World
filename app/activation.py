"""System activation. Until the owner activates, nothing runs autonomously:
the content API and CJ research jobs refuse to work. Owner-driven dashboard use still works."""
from sqlalchemy.orm import Session

from app import audit
from app.models import SettingKV

KEY = "system_active"

REVIEW_ITEMS = (
    "supplier approval rules",
    "complaint pause rules",
    "traffic-quality rules",
    "PARKED decision logic",
    "content-generation budget controls",
    "content API access (can / cannot)",
)


class NotActive(Exception):
    pass


def is_active(db: Session) -> bool:
    row = db.get(SettingKV, KEY)
    return bool(row and row.value.get("active"))


def require_active(db: Session) -> None:
    if not is_active(db):
        raise NotActive("system not activated by the owner")


def set_active(db: Session, active: bool, reviewed: list[str], note: str = "") -> None:
    if active:
        missing = [i for i in REVIEW_ITEMS if i not in reviewed]
        if missing:
            raise ValueError("review these before activating: " + ", ".join(missing))
    row = db.get(SettingKV, KEY)
    val = {"active": active, "reviewed": reviewed, "note": note}
    if row:
        row.value = val
    else:
        db.add(SettingKV(key=KEY, value=val))
    audit.record(db, "owner", "system.activated" if active else "system.deactivated", "recorded",
                 reviewed=reviewed, note=note)
    db.commit()
