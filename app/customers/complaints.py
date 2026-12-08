"""Customer-risk early warning (owner rules 2026-12-07).

* Any safety complaint -> pause immediately + critical escalation.
* 2 quality complaints from different orders within ANY rolling 20 delivered orders -> pause + notify.
* 3 distinct quality complaints within ANY rolling 30 delivered orders -> pause + notify, even when some come
  from the same order (damaged + poor materials + appearance mismatch on one order = 3).
  (windows slide over all delivered orders; they never reset after the first orders)

Counting (owner 2026-12-08): a complaint is one (order, category) problem. Duplicate reports of the same
problem on the same order count once. One problem cannot be split into several categories: a second category
on the same order with the same description is refused - each category must describe a distinct problem.
Unlinked complaints (no order) each count once. Every original complaint is kept with its source reference
for owner review.
* Significant increase in refunds, chargebacks or not-as-described complaints -> investigation flag (no pause).
* Pausing is automatic (protective). Resuming, supplier changes and any spending are the owner's decision.
* Refunds, chargebacks and complaints are recorded separately.
"""
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import audit
from app.models import (Chargeback, Complaint, InvestigationFlag, LedgerEntry, Notification, Order, Product,
                        Refund, SalesState)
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


def pause(db: Session, product: Product, severity: str, reason: str) -> None:
    _pause(db, product, severity, reason)


def _pause(db: Session, product: Product, severity: str, reason: str) -> None:
    st = sales_state(db, product.id)
    already = st.paused
    Gate(db).check("agent:customer_service", "store.pause_sales", {"product_id": product.id, "reason": reason})
    if not already or severity == "safety":
        st.severity = severity          # safety always overrides a quality pause
    st.paused, st.paused_at, st.resumed_at = True, datetime.now(UTC), None
    st.reason = reason if not already else st.reason + " | " + reason
    level = "critical" if severity == "safety" else "warning"
    title = {"safety": f"SAFETY complaint: sales of '{product.name}' paused",
             "supplier": f"Supplier evidence failed a spot-check: sales of '{product.name}' paused"}.get(
        severity, f"Quality complaints: sales of '{product.name}' paused")
    notify(db, level, title, reason + " — sales stay paused until you decide. No refunds, supplier changes or "
                                     "spending happen automatically.", f"/products/{product.id}")
    audit.record(db, "agent:customer_service", "sales.paused", severity, product_id=product.id, reason=reason)


def delivered_sequence(db: Session, product_id: int) -> list[int]:
    """All real (non-test) delivered orders, oldest first. Monitoring windows slide over ALL of them."""
    return list(db.scalars(select(Order.id).where(Order.product_id == product_id, Order.is_test.is_(False),
                                                  Order.delivered_at.is_not(None))
                           .order_by(Order.delivered_at, Order.id)))


def first_delivered_order_ids(db: Session, product_id: int, n: int) -> list[int]:
    return delivered_sequence(db, product_id)[:n]


def _quality_positions(seq: list[int], complaints: list) -> list[tuple[int, object]]:
    """(position in delivered sequence, complaint). Quality complaints not linked to a delivered order are
    placed in the newest position (conservative: they always fall inside the latest window)."""
    pos = {oid: i for i, oid in enumerate(seq)}
    out = []
    for c in complaints:
        if c.category in QUALITY_COMPLAINTS:
            out.append((pos.get(c.order_id, len(seq)), c))
    return sorted(out, key=lambda x: (x[0], x[1].id))


def _problem_key(c) -> tuple:
    """One distinct problem = (order, category); duplicates of it count once."""
    return (c.order_id if c.order_id is not None else f"unlinked-{c.id}", c.category)


def quality_triggers(seq: list[int], complaints: list, ack_id: int = 0) -> list[str]:
    """Rolling-window rules. A window only triggers if it contains at least one complaint the owner has not
    already reviewed (ack_id), so a resume is not immediately undone by the same complaints."""
    items = _quality_positions(seq, complaints)
    out = []
    n_short, k_short = RULES.quality_window_short_orders, RULES.quality_window_short_min_orders
    n_long, k_long = RULES.quality_window_long_orders, RULES.quality_window_long_min_complaints
    for i, (p0, _) in enumerate(items):
        short = [c for p, c in items[i:] if p < p0 + n_short]
        orders = {c.order_id if c.order_id is not None else f"unlinked-{c.id}" for c in short}
        if len(orders) >= k_short and any(c.id > ack_id for c in short):
            out.append(f"{len(orders)} different orders with quality complaints within {n_short} consecutive "
                       f"delivered orders")
            break
    for i, (p0, _) in enumerate(items):
        long = [c for p, c in items[i:] if p < p0 + n_long]
        problems = {_problem_key(c) for c in long}
        if len(problems) >= k_long and any(c.id > ack_id for c in long):
            out.append(f"{len(problems)} distinct quality complaints within {n_long} consecutive delivered orders")
            break
    return out


def evaluate(db: Session, product_id: int) -> str | None:
    """Returns 'safety' / 'quality' if a pause was triggered now, else None. Also checks trends."""
    p = db.get(Product, product_id)
    complaints = db.scalars(select(Complaint).where(Complaint.product_id == product_id)
                            .order_by(Complaint.id)).all()
    st = sales_state(db, product_id)
    ack = st.ack_complaint_id or 0
    check_trends(db, product_id)
    if any(c.category in SAFETY_COMPLAINTS and c.id > ack for c in complaints):
        if not (st.paused and st.severity == "safety"):
            _pause(db, p, "safety", "safety complaint received")
            return "safety"
        return None
    if st.paused:
        return None
    hits = quality_triggers(delivered_sequence(db, product_id), complaints, ack)
    if hits:
        _pause(db, p, "quality", "; ".join(hits))
        return "quality"
    return None


# ---------- trends: flag for investigation, never pause ----------
TREND_METRICS = ("refunds", "chargebacks", "not_as_described")


def _trend_counts(db: Session, product_id: int, seq: list[int]) -> dict[str, dict]:
    n = RULES.trend_recent_orders
    recent_ids, base_ids = set(seq[-n:]), set(seq[:-n])
    start = db.scalar(select(Order.delivered_at).where(Order.id == seq[-n:][0])) if seq else None
    events = {
        "refunds": db.scalars(select(Refund).where(Refund.product_id == product_id)).all(),
        "chargebacks": db.scalars(select(Chargeback).where(Chargeback.product_id == product_id)).all(),
        "not_as_described": db.scalars(select(Complaint).where(Complaint.product_id == product_id,
                                                               Complaint.category == "not_as_described")).all(),
    }
    out = {}
    for m, evs in events.items():
        recent = base = 0
        for e in evs:
            if e.order_id in recent_ids:
                recent += 1
            elif e.order_id in base_ids:
                base += 1
            elif start is None or _aware(e.at) >= _aware(start):
                recent += 1                      # unlinked: by date, conservative
            else:
                base += 1
        out[m] = {"recent": recent, "recent_orders": len(recent_ids), "baseline": base,
                  "baseline_orders": len(base_ids), "total": len(evs)}
    return out


def _aware(dt):
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def check_trends(db: Session, product_id: int) -> list[InvestigationFlag]:
    seq = delivered_sequence(db, product_id)
    if not seq:
        return []
    opened = []
    for m, c in _trend_counts(db, product_id, seq).items():
        if c["recent"] < RULES.trend_min_events:
            continue
        if c["baseline_orders"] >= RULES.trend_min_baseline_orders:
            base_rate = c["baseline"] / c["baseline_orders"]
            recent_rate = c["recent"] / max(c["recent_orders"], 1)
            if recent_rate < RULES.trend_multiplier * base_rate:
                continue
        flags = db.scalars(select(InvestigationFlag).where(InvestigationFlag.product_id == product_id,
                                                           InvestigationFlag.metric == m)).all()
        if any(f.resolved_at is None for f in flags):
            continue                                       # already under investigation
        if flags and c["total"] <= max(f.events_at_open for f in flags):
            continue                                       # nothing new since the last investigation
        f = InvestigationFlag(product_id=product_id, metric=m, detail=c, events_at_open=c["total"])
        db.add(f)
        db.flush()
        notify(db, "warning", f"Investigate {m.replace('_', ' ')} on product #{product_id}",
               f"{c['recent']} in the latest {c['recent_orders']} delivered orders "
               f"(earlier: {c['baseline']} in {c['baseline_orders']}). Flag only: sales continue unless a pause "
               "rule triggers. Record what you find.", f"/products/{product_id}")
        audit.record(db, "agent:customer_service", "trend.flagged", m, product_id=product_id, **c)
        opened.append(f)
    return opened


def resolve_flag(db: Session, flag_id: int, finding: str, actor: str = "owner") -> InvestigationFlag:
    f = db.get(InvestigationFlag, flag_id)
    if f is None or f.resolved_at is not None:
        raise ComplaintError("no open investigation")
    if len(finding.strip()) < 20:
        raise ComplaintError("record what the investigation found (20+ chars)")
    f.resolved_at, f.finding = datetime.now(UTC), finding.strip()
    audit.record(db, actor, "trend.investigated", f.metric, product_id=f.product_id, finding=finding)
    db.commit()
    return f


def _same_text(a: str, b: str) -> bool:
    import re
    n = lambda s: " ".join(re.sub(r"[^a-z0-9 ]", " ", s.lower()).split())  # noqa: E731
    return n(a) == n(b)


def record_complaint(db: Session, product_id: int, category: str, description: str, actor: str,
                     order_id: int | None = None, source_ref: str = "") -> Complaint:
    """Record the customer's complaint as received. `source_ref` points at the original (ticket / email /
    photo) so the owner can review it; `description` states this category's problem in the customer's terms."""
    if category not in ALL_CATEGORIES:
        raise ComplaintError(f"category must be one of {ALL_CATEGORIES}")
    description, source_ref = (description or "").strip(), (source_ref or "").strip()
    if len(description) < 10:
        raise ComplaintError("describe the problem as the customer reported it (10+ chars)")
    if len(source_ref) < 3:
        raise ComplaintError("reference the original complaint and its evidence (ticket / email id, photo link)")
    if order_id is not None:
        o = db.get(Order, order_id)
        if o is None or o.product_id != product_id:
            raise ComplaintError("order does not belong to this product")
        for prev in db.scalars(select(Complaint).where(Complaint.product_id == product_id,
                                                       Complaint.order_id == order_id)):
            if prev.category != category and _same_text(prev.description, description):
                raise ComplaintError(
                    f"this order already has a '{prev.category}' complaint with the same description: one problem "
                    "cannot be split into several categories. Record another category only for a distinct "
                    "problem, described separately")
    c = Complaint(product_id=product_id, order_id=order_id, category=category, description=description,
                  source_ref=source_ref, recorded_by=actor)
    db.add(c)
    db.flush()
    dup = order_id is not None and db.scalar(select(func.count(Complaint.id)).where(
        Complaint.product_id == product_id, Complaint.order_id == order_id, Complaint.category == category,
        Complaint.id != c.id)) > 0
    audit.record(db, actor, "complaint.recorded", category, product_id=product_id, order_id=order_id,
                 complaint_id=c.id, duplicate_of_existing_problem=bool(dup))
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
    db.flush()
    check_trends(db, product_id)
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
    db.flush()
    check_trends(db, product_id)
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
    st.ack_complaint_id = db.scalar(select(func.max(Complaint.id)).where(Complaint.product_id == product_id)) or 0
    st.paused, st.resumed_at, st.resume_note = False, datetime.now(UTC), note
    audit.record(db, "owner", "sales.resumed", "recorded", product_id=product_id, note=note)
    db.commit()
    return st


def summary(db: Session, product_id: int) -> dict:
    complaints = db.scalars(select(Complaint).where(Complaint.product_id == product_id)).all()
    by_cat = {c: 0 for c in ALL_CATEGORIES}
    for c in complaints:
        by_cat[c.category] = by_cat.get(c.category, 0) + 1
    return {
        "delivered_orders": len(delivered_sequence(db, product_id)),
        "quality_complaints": sum(by_cat[c] for c in QUALITY_COMPLAINTS),
        "safety_complaints": sum(by_cat[c] for c in SAFETY_COMPLAINTS),
        "other_complaints": sum(by_cat[c] for c in OTHER_COMPLAINTS),
        "refunds": len(db.scalars(select(Refund.id).where(Refund.product_id == product_id)).all()),
        "chargebacks": len(db.scalars(select(Chargeback.id).where(Chargeback.product_id == product_id)).all()),
    }


def by_category(db: Session, product_id: int) -> dict[str, int]:
    """Damage, defects, poor materials, misleading descriptions, etc. tracked separately."""
    out = {c: 0 for c in ALL_CATEGORIES}
    for c in db.scalars(select(Complaint.category).where(Complaint.product_id == product_id)):
        out[c] = out.get(c, 0) + 1
    return out


def complaint_log(db: Session, product_id: int) -> list[dict]:
    """Every original complaint, newest first, with whether it counts as a new distinct problem."""
    rows = db.scalars(select(Complaint).where(Complaint.product_id == product_id).order_by(Complaint.id)).all()
    seen, out = set(), []
    for c in rows:
        key = _problem_key(c)
        out.append({"c": c, "duplicate": key in seen and c.category in QUALITY_COMPLAINTS})
        seen.add(key)
    return list(reversed(out))


def open_flags(db: Session, product_id: int) -> list[InvestigationFlag]:
    return list(db.scalars(select(InvestigationFlag).where(InvestigationFlag.product_id == product_id)
                           .order_by(InvestigationFlag.id.desc())))
