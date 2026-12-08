"""Ongoing quality monitoring (owner rules 2026-12-07). SIMULATED orders/complaints only."""
from datetime import UTC, datetime, timedelta

import pytest

from app import ledger
from app.customers import complaints as cx
from app.models import Approval, InvestigationFlag, LedgerEntry, Notification, Order, Product
from app.permissions import Gate, decide

T0 = datetime(2027, 1, 1, tzinfo=UTC)


def _setup(db, delivered=40):
    p = Product(name="Packing cubes", category="Travel accessories")
    db.add(p)
    db.flush()
    orders = []
    for i in range(delivered):
        o = Order(product_id=p.id, external_id=f"#{p.id}-{1000 + i}", delivered_at=T0 + timedelta(hours=i),
                  amount_cents=3999)
        db.add(o)
        orders.append(o)
    db.commit()
    return p, orders


def q(db, p, o, cat="damage", desc=None):
    return cx.record_complaint(db, p.id, cat, desc or f"customer reports a {cat} problem", "agent:customer_service",
                               o.id if o else None, source_ref="ticket SIM-1 (SIMULATED)")


# ---------- safety ----------
def test_any_safety_complaint_pauses_immediately_and_escalates(db):
    p, o = _setup(db, delivered=0)
    q(db, p, None, "safety")
    assert not cx.can_sell(db, p.id)
    assert db.query(Notification).one().level == "critical"


def test_safety_overrides_a_quality_pause(db):
    p, o = _setup(db)
    q(db, p, o[0]), q(db, p, o[1]), q(db, p, o[2], "safety")
    assert cx.sales_state(db, p.id).severity == "safety"


# ---------- 2 in any rolling 20 ----------
def test_one_quality_complaint_does_not_pause(db):
    p, o = _setup(db)
    q(db, p, o[0])
    assert cx.can_sell(db, p.id)


def test_two_different_orders_within_20_pause_even_after_the_first_10(db):
    p, o = _setup(db)
    q(db, p, o[25], "poor_materials")
    q(db, p, o[39], "not_as_described")              # positions 25 and 39: inside one window of 20
    assert not cx.can_sell(db, p.id)
    st = cx.sales_state(db, p.id)
    assert st.severity == "quality" and "within 20" in st.reason
    assert db.query(Notification).one().level == "warning"


def test_two_complaints_further_apart_than_20_orders_do_not_pause(db):
    p, o = _setup(db)
    q(db, p, o[0]), q(db, p, o[20])
    assert cx.can_sell(db, p.id)


def test_two_complaints_on_the_same_order_count_once_for_the_20_rule(db):
    p, o = _setup(db)
    q(db, p, o[2], "damage"), q(db, p, o[2], "defect")
    assert cx.can_sell(db, p.id)


# ---------- 3 in any rolling 30 ----------
def test_three_complaints_within_30_pause(db):
    p, o = _setup(db)
    # same order twice (counts once for the 20 rule) + another order 25 later: only the 30 rule fires
    q(db, p, o[5], "damage"), q(db, p, o[5], "defect"), q(db, p, o[30], "damage")
    assert not cx.can_sell(db, p.id)
    assert "within 30" in cx.sales_state(db, p.id).reason


def test_quality_complaints_without_an_order_are_counted_conservatively(db):
    p, o = _setup(db)
    q(db, p, o[39]), q(db, p, None, "defect")        # unlinked = newest position
    assert not cx.can_sell(db, p.id)


def test_window_never_resets(db):
    p, o = _setup(db, delivered=200)
    q(db, p, o[180]), q(db, p, o[195])
    assert not cx.can_sell(db, p.id)


def test_shipping_delays_are_tracked_but_never_pause(db):
    p, o = _setup(db)
    for i in range(5):
        q(db, p, o[i], "shipping_delay")
    assert cx.can_sell(db, p.id) and cx.summary(db, p.id)["other_complaints"] == 5


def test_quality_categories_tracked_separately(db):
    p, o = _setup(db)
    for c in ("damage", "defect", "poor_materials", "not_as_described", "other_quality"):
        q(db, p, o[0], c)
    by = cx.by_category(db, p.id)
    assert all(by[c] == 1 for c in ("damage", "defect", "poor_materials", "not_as_described", "other_quality"))


# ---------- owner decides; nothing automatic ----------
def test_no_automatic_resume_only_owner_with_reason(db):
    p, o = _setup(db)
    q(db, p, o[0]), q(db, p, o[1])
    with pytest.raises(cx.ComplaintError, match="only the owner"):
        cx.resume_sales(db, p.id, "the supplier promised better packaging", actor="agent:ceo")
    with pytest.raises(cx.ComplaintError):
        cx.resume_sales(db, p.id, "ok")
    cx.resume_sales(db, p.id, "Supplier switched to boxed packaging, photos verified")
    assert cx.can_sell(db, p.id)
    q(db, p, o[30])                                  # far from the reviewed ones: no new window
    assert cx.can_sell(db, p.id)
    q(db, p, o[35])                                  # new pair within 20: pause again
    assert not cx.can_sell(db, p.id)


def test_reviewed_complaints_plus_one_new_nearby_pause_again(db):
    p, o = _setup(db)
    q(db, p, o[0]), q(db, p, o[1])
    cx.resume_sales(db, p.id, "Reviewed: packaging changed, risk accepted for now")
    q(db, p, o[3])                                   # new complaint inside the same 20-window
    assert not cx.can_sell(db, p.id)


def test_resume_through_approval_queue(db):
    p, _ = _setup(db, delivered=0)
    q(db, p, None, "safety")
    r = Gate(db).check("agent:ceo", "store.resume_sales", {"product_id": p.id},
                       reason="Customer misused the product; no defect found after investigation")
    assert not r.allowed and cx.sales_state(db, p.id).paused
    decide(db, r.approval_id, True, "agreed")
    assert cx.can_sell(db, p.id)


def test_pausing_causes_no_spending_or_supplier_change(db):
    p, o = _setup(db)
    before = ledger.summary(db)
    q(db, p, o[0]), q(db, p, o[1])
    assert ledger.summary(db) == before and db.query(Approval).count() == 0


# ---------- trends: flag for investigation, never pause ----------
def test_refunds_increase_flags_for_investigation_without_pausing(db):
    p, o = _setup(db)
    cx.record_refund(db, p.id, 3999, "changed mind", o[0].id)        # baseline: 1 in first 20
    cx.record_refund(db, p.id, 3999, "broken", o[25].id)
    assert db.query(InvestigationFlag).count() == 0                  # 1 recent: not yet
    cx.record_refund(db, p.id, 3999, "broken", o[30].id)
    cx.record_refund(db, p.id, 3999, "broken", o[33].id)             # 3 recent (15%) vs 5% earlier
    f = db.query(InvestigationFlag).one()
    assert f.metric == "refunds" and cx.can_sell(db, p.id)
    assert db.query(Notification).filter(Notification.title.like("Investigate refunds%")).count() == 1


def test_stable_rate_is_not_flagged(db):
    p, o = _setup(db, delivered=40)
    for i in (2, 8, 22, 28):                                         # 2 per 20 before and after
        cx.record_refund(db, p.id, 3999, "x", o[i].id)
    assert db.query(InvestigationFlag).count() == 0


def test_flag_resolution_and_no_repeat_without_new_events(db):
    p, o = _setup(db, delivered=10)
    cx.record_chargeback(db, p.id, 3999, "not received", o[1].id)
    cx.record_chargeback(db, p.id, 3999, "not received", o[2].id)
    f = db.query(InvestigationFlag).one()
    with pytest.raises(cx.ComplaintError):
        cx.resolve_flag(db, f.id, "short")
    cx.resolve_flag(db, f.id, "Carrier lost a batch; filed claims with CJ")
    cx.check_trends(db, p.id)
    assert db.query(InvestigationFlag).count() == 1
    cx.record_chargeback(db, p.id, 3999, "not received", o[3].id)
    assert db.query(InvestigationFlag).count() == 2


def test_not_as_described_trend_flagged(db):
    p, o = _setup(db, delivered=10)
    q(db, p, o[0], "not_as_described")
    q(db, p, o[0], "not_as_described")
    assert db.query(InvestigationFlag).filter_by(metric="not_as_described").count() == 1


def test_refunds_chargebacks_and_complaints_are_separate(db):
    p, o = _setup(db)
    cx.record_refund(db, p.id, 3999, "damaged", o[0].id)
    cx.record_chargeback(db, p.id, 3999, "item not received", o[1].id)
    s = cx.summary(db, p.id)
    assert s["refunds"] == 1 and s["chargebacks"] == 1 and s["quality_complaints"] == 0
    assert {e.kind for e in db.query(LedgerEntry)} == {"refund", "chargeback"}
    assert ledger.summary(db)["refunds_and_chargebacks"] == 7998


def test_unknown_category_and_foreign_order_rejected(db):
    p, o = _setup(db)
    other = Product(name="other")
    db.add(other)
    db.commit()
    with pytest.raises(cx.ComplaintError):
        cx.record_complaint(db, p.id, "meh", "x", "owner")
    with pytest.raises(cx.ComplaintError):
        cx.record_complaint(db, other.id, "damage", "x", "owner", o[0].id)


# ---------- counting rules (owner 2026-12-08) ----------
def test_owner_example_three_distinct_problems_on_one_order_count_as_three(db):
    p, o = _setup(db)
    q(db, p, o[3], "damage", "box crushed, lid cracked")
    q(db, p, o[3], "poor_materials", "plastic feels thin and bends")
    assert cx.can_sell(db, p.id)                      # one order: the 2-in-20 rule needs 2 different orders
    q(db, p, o[3], "appearance_mismatch", "colour is grey, listing shows white")
    st = cx.sales_state(db, p.id)
    assert not cx.can_sell(db, p.id) and "3 distinct quality complaints within 30" in st.reason


def test_duplicate_reports_of_the_same_problem_count_once(db):
    p, o = _setup(db)
    q(db, p, o[3], "damage", "box crushed, lid cracked")
    q(db, p, o[3], "damage", "customer wrote again: lid is cracked")
    q(db, p, o[3], "damage", "third email about the cracked lid")
    q(db, p, o[3], "poor_materials", "plastic feels thin and bends")
    assert cx.can_sell(db, p.id)                      # 2 distinct problems, not 4
    log = cx.complaint_log(db, p.id)
    assert len(log) == 4 and sum(r["duplicate"] for r in log) == 2   # originals all kept for review


def test_one_complaint_cannot_be_split_into_several_categories(db):
    p, o = _setup(db)
    q(db, p, o[3], "damage", "Arrived broken and cheap looking")
    with pytest.raises(cx.ComplaintError, match="cannot be split"):
        q(db, p, o[3], "poor_materials", "arrived broken and cheap-looking")
    with pytest.raises(cx.ComplaintError, match="cannot be split"):
        q(db, p, o[3], "appearance_mismatch", "ARRIVED BROKEN AND CHEAP LOOKING!")
    assert len(cx.complaint_log(db, p.id)) == 1


def test_unlinked_complaints_each_count_once(db):
    p, o = _setup(db)
    q(db, p, None, "damage", "email: arrived damaged, no order number")
    q(db, p, None, "damage", "another customer: arrived damaged")
    assert not cx.can_sell(db, p.id)                  # two separate unlinked = two orders (conservative)


def test_complaint_needs_description_and_original_reference(db):
    p, o = _setup(db)
    with pytest.raises(cx.ComplaintError, match="10\\+ chars"):
        cx.record_complaint(db, p.id, "damage", "broken", "owner", o[0].id, source_ref="ticket 9")
    with pytest.raises(cx.ComplaintError, match="original complaint"):
        cx.record_complaint(db, p.id, "damage", "arrived broken in two", "owner", o[0].id, source_ref="")
    c = cx.record_complaint(db, p.id, "damage", "arrived broken in two", "owner", o[0].id,
                            source_ref="email 2027-01-02 with photo")
    assert c.source_ref == "email 2027-01-02 with photo"
