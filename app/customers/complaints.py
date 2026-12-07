"""Customer-risk early warning (owner rules 2026-12-07).

* >= 2 quality complaints within the first 10 delivered orders -> pause new sales + notify owner.
* Any safety complaint -> pause immediately + critical escalation.
* Pausing is automatic (protective). Resuming, supplier changes and any spending are the owner's decision.
* Refunds, chargebacks and complaints are recorded separately.
"""
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.models import Chargeback, Complaint, LedgerEntry, Notification, Order, Product, Refund, SalesState
from app.permissions import Gate
from app.testing.rules import OTHER_COMPLAINTS, QUALITY_COMPLAINTS, RULES, SAFETY_COMPLAINTS

ALL_CATEGORIES = QUALITY_COMPLAINTS + SAFETY_COMPLAINTS + OTHER_COMPLAINTS


class ComplaintError(Exception):
    pass


def notify(db: Session, level: str, title: str, body: str, link: str = "") -> Notification:
    n = Notification(level=level, title=title, body=body, link=link)
    db.add(n)
    return n


def sales_state(db: Session, product_id: int) -> SalesState:
    st = db.get(SalesState, product_id)
    if st is None:
        st = SalesState(product_id=product_id, paused=False)
        db.add(st)
        db.flush()
    return st


def can_sell(db: Session, product_id: int) -> bool:
    st = db.get(SalesState, product_id)
    return not (st and st.paused)


def _pause(db: Session, product: Product, severity: str, reason: str) -> None:
    st = sales_state(db, product.id)
    already = st.paused
    Gate(db).check("agent:customer_service", "store.pause_sales", {"product_id": product.id, "reason": reason})
    if not already or severity == "safety":
        st.severity = severity          # safety always overrides a quality pause
    st.paused, st.paused_at, st.resumed_at = True, datetime.now(UTC), None
    st.reason = reason if not already else st.reason + " | " + reason
    level = "critical" if severity == "safety" else "warning"
    title = (f"SAFETY complaint: sales of '{product.name}' paused" if severity == "safety"
             else f"Quality complaints: sales of '{product.name}' paused")
    notify(db, level, title, reason + " — sales stay paused until you decide. No refunds, supplier changes or "
                                     "spending happen automatically.", f"/products/{product.id}")
    audit.record(db, "agent:customer_service", "sales.paused", severity, product_id=product.id, reason=reason)


def first_delivered_order_ids(db: Session, product_id: int, n: int) -> list[int]:
    return list(db.scalars(select(Order.id).where(Order.product_id == product_id, Order.is_test.is_(False),
                                                  Order.delivered_at.is_not(None))
                           .order_by(Order.delivered_at, Order.id).limit(n)))


def evaluate(db: Session, product_id: int) -> str | None:
    """Returns 'safety' / 'quality' if a pause was triggered now, else None."""
    p = db.get(Product, product_id)
    complaints = db.scalars(select(Complaint).where(Complaint.product_id == product_id)).all()
    st = sales_state(db, product_id)
    safety = sum(c.category in SAFETY_COMPLAINTS for c in complaints)
    if safety > (st.ack_safety or 0):
        if not (st.paused and st.severity == "safety"):
            _pause(db, p, "safety", "safety complaint received")
            return "safety"
        return None
    window = set(first_delivered_order_ids(db, product_id, RULES.complaint_window_delivered_orders))
    bad_orders = {c.order_id for c in complaints if c.category in QUALITY_COMPLAINTS and c.order_id in window}
    if (len(bad_orders) >= RULES.complaint_pause_quality_count and len(bad_orders) > (st.ack_quality_orders or 0)
            and not st.paused):
        _pause(db, p, "quality", f"{len(bad_orders)} orders with quality complaints within the first "
                                 f"{RULES.complaint_window_delivered_orders} delivered orders")
        return "quality"
    return None


def record_complaint(db: Session, product_id: int, category: str, description: str, actor: str,
                     order_id: int | None = None) -> Complaint:
    if category not in ALL_CATEGORIES:
        raise ComplaintError(f"category must be one of {ALL_CATEGORIES}")
    if order_id is not None:
        o = db.get(Order, order_id)
        if o is None or o.product_id != product_id:
            raise ComplaintError("order does not belong to this product")
    c = Complaint(product_id=product_id, order_id=order_id, category=category, description=description,
                  recorded_by=actor)
    db.add(c)
    db.flush()
    audit.record(db, actor, "complaint.recorded", category, product_id=product_id, order_id=order_id)
    evaluate(db, product_id)
    db.commit()
    return c


def record_refund(db: Session, product_id: int, amount_cents: int, reason: str, order_id: int | None = None) -> Refund:
    """A refund that already happened (e.g. synced from the store). Issuing refunds needs approval elsewhere."""
    r = Refund(product_id=product_id, order_id=order_id, amount_cents=amount_cents, reason=reason)
    db.add(r)
    db.add(LedgerEntry(kind="refund", category="refund", amount_cents=amount_cents, status="confirmed",
                       description=f"Refund product #{product_id}: {reason}"))
    audit.record(db, "system", "refund.recorded", "recorded", product_id=product_id, amount_cents=amount_cents)
    db.commit()
    return r


def record_chargeback(db: Session, product_id: int, amount_cents: int, reason: str,
                      order_id: int | None = None) -> Chargeback:
    cb = Chargeback(product_id=product_id, order_id=order_id, amount_cents=amount_cents, reason=reason)
    db.add(cb)
    db.add(LedgerEntry(kind="chargeback", category="chargeback", amount_cents=amount_cents, status="confirmed",
                       description=f"Chargeback product #{product_id}: {reason}"))
    notify(db, "warning", f"Chargeback on product #{product_id}", reason, f"/products/{product_id}")
    audit.record(db, "system", "chargeback.recorded", "recorded", product_id=product_id, amount_cents=amount_cents)
    db.commit()
    return cb


def resume_sales(db: Session, product_id: int, note: str, actor: str = "owner") -> SalesState:
    if actor != "owner":
        raise ComplaintError("only the owner can resume sales")
    st = db.get(SalesState, product_id)
    if st is None or not st.paused:
        raise ComplaintError("sales are not paused")
    if len(note.strip()) < 20:
        raise ComplaintError("explain what changed / why it is safe to resume (20+ chars)")
    complaints = db.scalars(select(Complaint).where(Complaint.product_id == product_id)).all()
    window = set(first_delivered_order_ids(db, product_id, RULES.complaint_window_delivered_orders))
    st.ack_quality_orders = len({c.order_id for c in complaints if c.category in QUALITY_COMPLAINTS
                                 and c.order_id in window})
    st.ack_safety = sum(c.category in SAFETY_COMPLAINTS for c in complaints)
    st.paused, st.resumed_at, st.resume_note = False, datetime.now(UTC), note
    audit.record(db, "owner", "sales.resumed", "recorded", product_id=product_id, note=note)
    db.commit()
    return st


def summary(db: Session, product_id: int) -> dict:
    complaints = db.scalars(select(Complaint).where(Complaint.product_id == product_id)).all()
    delivered = len(first_delivered_order_ids(db, product_id, 10_000))
    return {
        "delivered_orders": delivered,
        "quality_complaints": sum(c.category in QUALITY_COMPLAINTS for c in complaints),
        "safety_complaints": sum(c.category in SAFETY_COMPLAINTS for c in complaints),
        "other_complaints": sum(c.category in OTHER_COMPLAINTS for c in complaints),
        "refunds": len(db.scalars(select(Refund.id).where(Refund.product_id == product_id)).all()),
        "chargebacks": len(db.scalars(select(Chargeback.id).where(Chargeback.product_id == product_id)).all()),
    }
