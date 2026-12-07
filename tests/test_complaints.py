"""Customer-risk early warning (owner rules 2026-12-07)."""
from datetime import UTC, datetime, timedelta

import pytest

from app import ledger
from app.customers import complaints as cx
from app.models import Approval, LedgerEntry, Notification, Order, Product
from app.permissions import Gate, decide


def _setup(db, delivered=12):
    p = Product(name="Packing cubes", category="Travel accessories")
    db.add(p)
    db.flush()
    t0 = datetime(2027, 1, 1, tzinfo=UTC)
    orders = []
    for i in range(delivered):
        o = Order(product_id=p.id, external_id=f"#{1000 + i}", delivered_at=t0 + timedelta(days=i), amount_cents=3999)
        db.add(o)
        orders.append(o)
    db.commit()
    return p, orders


def test_one_quality_complaint_does_not_pause(db):
    p, o = _setup(db)
    cx.record_complaint(db, p.id, "damage", "arrived crushed", "agent:customer_service", o[0].id)
    assert cx.can_sell(db, p.id)


def test_two_quality_complaints_in_first_10_delivered_orders_pause_and_notify(db):
    p, o = _setup(db)
    cx.record_complaint(db, p.id, "poor_materials", "zipper broke", "agent:customer_service", o[1].id)
    cx.record_complaint(db, p.id, "not_as_described", "smaller than pictured", "agent:customer_service", o[4].id)
    assert not cx.can_sell(db, p.id)
    st = cx.sales_state(db, p.id)
    assert st.severity == "quality"
    n = db.query(Notification).one()
    assert n.level == "warning" and "paused" in n.title


def test_two_complaints_on_the_same_order_count_once(db):
    p, o = _setup(db)
    cx.record_complaint(db, p.id, "damage", "a", "agent:customer_service", o[2].id)
    cx.record_complaint(db, p.id, "defect", "b", "agent:customer_service", o[2].id)
    assert cx.can_sell(db, p.id)


def test_complaints_outside_first_10_delivered_orders_do_not_trigger(db):
    p, o = _setup(db)
    cx.record_complaint(db, p.id, "damage", "a", "agent:customer_service", o[10].id)
    cx.record_complaint(db, p.id, "damage", "b", "agent:customer_service", o[11].id)
    assert cx.can_sell(db, p.id)


def test_shipping_delays_are_tracked_but_not_quality(db):
    p, o = _setup(db)
    for i in range(3):
        cx.record_complaint(db, p.id, "shipping_delay", "late", "agent:customer_service", o[i].id)
    assert cx.can_sell(db, p.id) and cx.summary(db, p.id)["other_complaints"] == 3


def test_any_safety_complaint_pauses_immediately_and_escalates(db):
    p, _ = _setup(db, delivered=0)
    cx.record_complaint(db, p.id, "safety", "sharp edge cut a finger", "agent:customer_service")
    assert not cx.can_sell(db, p.id)
    assert db.query(Notification).one().level == "critical"


def test_safety_overrides_a_quality_pause(db):
    p, o = _setup(db)
    cx.record_complaint(db, p.id, "damage", "a", "agent:customer_service", o[0].id)
    cx.record_complaint(db, p.id, "damage", "b", "agent:customer_service", o[1].id)
    cx.record_complaint(db, p.id, "safety", "c", "agent:customer_service", o[2].id)
    assert cx.sales_state(db, p.id).severity == "safety"
    assert db.query(Notification).filter_by(level="critical").count() == 1


def test_no_automatic_resume_only_owner_with_reason(db):
    p, o = _setup(db)
    cx.record_complaint(db, p.id, "damage", "a", "agent:customer_service", o[0].id)
    cx.record_complaint(db, p.id, "damage", "b", "agent:customer_service", o[1].id)
    with pytest.raises(cx.ComplaintError, match="only the owner"):
        cx.resume_sales(db, p.id, "the supplier promised better packaging", actor="agent:ceo")
    with pytest.raises(cx.ComplaintError):
        cx.resume_sales(db, p.id, "ok")
    cx.resume_sales(db, p.id, "Supplier switched to boxed packaging, photos verified")
    assert cx.can_sell(db, p.id)
    # the acknowledged complaints do not re-trigger; a NEW one in the window does
    cx.record_complaint(db, p.id, "defect", "c", "agent:customer_service", o[3].id)
    assert not cx.can_sell(db, p.id)


def test_resume_through_approval_queue(db):
    p, _ = _setup(db, delivered=0)
    cx.record_complaint(db, p.id, "safety", "x", "agent:customer_service")
    r = Gate(db).check("agent:ceo", "store.resume_sales", {"product_id": p.id},
                       reason="Customer misused the product; no defect found after investigation")
    assert not r.allowed and cx.sales_state(db, p.id).paused
    decide(db, r.approval_id, True, "agreed")
    assert cx.can_sell(db, p.id)


def test_pausing_causes_no_spending_or_supplier_change(db):
    p, o = _setup(db)
    before = ledger.summary(db)
    cx.record_complaint(db, p.id, "damage", "a", "agent:customer_service", o[0].id)
    cx.record_complaint(db, p.id, "damage", "b", "agent:customer_service", o[1].id)
    assert ledger.summary(db) == before and db.query(Approval).count() == 0


def test_refunds_chargebacks_and_complaints_are_separate(db):
    p, o = _setup(db)
    cx.record_refund(db, p.id, 3999, "damaged", o[0].id)
    cx.record_chargeback(db, p.id, 3999, "item not received", o[1].id)
    s = cx.summary(db, p.id)
    assert s["refunds"] == 1 and s["chargebacks"] == 1 and s["quality_complaints"] == 0
    kinds = {e.kind for e in db.query(LedgerEntry)}
    assert kinds == {"refund", "chargeback"}
    assert ledger.summary(db)["refunds_and_chargebacks"] == 7998


def test_unknown_category_and_foreign_order_rejected(db):
    p, o = _setup(db)
    q = Product(name="other")
    db.add(q)
    db.commit()
    with pytest.raises(cx.ComplaintError):
        cx.record_complaint(db, p.id, "meh", "x", "owner")
    with pytest.raises(cx.ComplaintError):
        cx.record_complaint(db, q.id, "damage", "x", "owner", o[0].id)
