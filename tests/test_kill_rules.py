"""Every owner rule from 2026-12-06 has at least one test here."""
import inspect
from decimal import Decimal as D

import pytest

from app import ledger
from app.finance.unit_economics import UnitInputs
from app.models import Product
from app.permissions import BudgetExceeded, Gate, decide
from app.testing import service
from app.testing.plan import (PlanRejected, ScaleEvidence, TestPlan, build_plan, evaluate,
                              scale_blockers)

MONEY = dict(reason="r", expected_benefit="b", downside_risk="d")
# price 39.99, landed 12 -> contribution before ads 24.53 (61%), break-even CPA 24.53,
# target CPA 17.17 (70%), 1.5x target = 25.76 -> no-purchase stop at $25.76 (< $30)
GOOD = UnitInputs(price=D("39.99"), product_cost=D("7"), shipping_cost=D("5"))


def plan():
    return build_plan(GOOD, 7)


# ---------- 5. Mandatory test planning ----------
def test_plan_has_every_mandatory_figure():
    p = plan()
    assert p.selling_price == "39.99" and p.landed_cost == "12.00" and p.payment_fees == "1.46"
    assert p.break_even_cpa == "24.53" and p.target_cpa == "17.17"
    assert p.break_even_roas == "1.63" and p.max_test_budget == "50.00"
    assert len(p.stop_conditions) >= 4 and p.rules_version


# ---------- 2. Product kill rules ----------
@pytest.mark.parametrize("unit,days,why", [
    (UnitInputs(price=D("40"), product_cost=D("20"), shipping_cost=D("8")), 7, "before ads"),
    (UnitInputs(price=D("19.99"), product_cost=D("4"), shipping_cost=D("3")), 7, "break-even CPA"),
    (GOOD, None, "unknown"),
    (GOOD, 20, "shipping up to"),
])
def test_product_kill_rules_block_planning(unit, days, why):
    with pytest.raises(PlanRejected) as e:
        build_plan(unit, days)
    assert any(why in r for r in e.value.reasons)


def test_budget_over_50_and_target_above_break_even_rejected():
    with pytest.raises(PlanRejected):
        build_plan(GOOD, 7, budget=D("50.01"))
    with pytest.raises(PlanRejected):
        build_plan(GOOD, 7, target_cpa=D("30"))


# ---------- 1. Advertising kill rules ----------
def test_no_purchase_stop_uses_stricter_of_30_and_1_5x_target():
    assert evaluate(plan(), D("25"), 0).action == "continue"
    assert evaluate(plan(), D("25.76"), 0).action == "kill"


def test_no_purchase_stop_at_30_when_target_is_high():
    p = build_plan(UnitInputs(price=D("59.99"), product_cost=D("8"), shipping_cost=D("5")), 7)
    assert D(p.target_cpa) * D("1.5") > 30
    assert evaluate(p, D("29.99"), 0).action == "continue"
    assert evaluate(p, D("30"), 0).action == "kill"


def test_cpa_above_break_even_after_1_5x_target_kills():
    assert evaluate(plan(), D("26"), 1).action == "kill"        # CPA 26 > 24.53
    assert evaluate(plan(), D("24"), 1).action == "continue"    # below 1.5x target: too early to judge
    assert evaluate(plan(), D("26"), 2).action == "continue"    # CPA 13


def test_hard_cap_inconclusive_needs_approval():
    d = evaluate(plan(), D("50"), 3)
    assert d.action == "stop_inconclusive" and "approval" in d.reasons[0]


def test_hard_cap_with_5_profitable_orders_goes_to_scale_review_not_scaling():
    assert evaluate(plan(), D("50"), 5).action == "stop_scale_review"


def test_clicks_and_engagement_cannot_influence_decisions():
    params = set(inspect.signature(evaluate).parameters)
    assert not params & {"clicks", "ctr", "engagement", "likes", "add_to_carts", "impressions"}


def test_owner_continuation_extends_only_to_budget_cap():
    assert evaluate(plan(), D("35"), 0, continuation_approved=True).action == "continue"
    assert evaluate(plan(), D("50"), 0, continuation_approved=True).action == "kill"


# ---------- 3. Scaling rules ----------
def test_scale_blockers():
    ok = ScaleEvidence(5, D("20"), True, D("0.02"), D("0"), 3)
    assert scale_blockers(ok) == []
    bad = ScaleEvidence(4, D("0"), False, D("0.10"), D("0.10"), 1)
    assert len(scale_blockers(bad)) == 6


# ---------- 4. Capital protection ----------
def test_emergency_reserve_protected(db):
    with pytest.raises(BudgetExceeded, match="reserve"):
        Gate(db).check("agent:x", "spend.money", {"i": 1}, amount_cents=40001, **MONEY)
    Gate(db).check("agent:x", "spend.money", {"i": 1}, amount_cents=40000, **MONEY)


def test_refunds_may_use_the_reserve(db):
    r = Gate(db).check("agent:x", "refund.issue", {"order": 1}, amount_cents=45000, **MONEY)
    assert r.status == "pending_approval"


def test_total_experimental_ads_capped_at_150(db):
    g = Gate(db)
    for i in range(3):
        g.check("agent:x", "ads.launch", {"t": i}, amount_cents=5000, **MONEY)
    with pytest.raises(BudgetExceeded, match="experimental ad budget"):
        g.check("agent:x", "ads.launch", {"t": 4}, amount_cents=100, **MONEY)


def test_rejected_ad_requests_free_the_ad_budget(db):
    g = Gate(db)
    ids = [g.check("agent:x", "ads.launch", {"t": i}, amount_cents=5000, **MONEY).approval_id for i in range(3)]
    decide(db, ids[0], False)
    g.check("agent:x", "ads.launch", {"t": 9}, amount_cents=5000, **MONEY)


# ---------- Full lifecycle in the database ----------
def _product(db, name="Test product", confidence=0.8, simulated=False):
    from app.models import ProductScore
    p = Product(name=name, category="home", is_simulated=simulated)
    db.add(p)
    db.flush()
    db.add(ProductScore(product_id=p.id, scoring_version="v1", total=70, confidence=confidence,
                        breakdown={}, knockouts=[], inputs={}))
    if not simulated:   # paid tests require a GREEN organic result
        from datetime import UTC, datetime
        from app.models import OrganicTest
        db.add(OrganicTest(product_id=p.id, rules_version="x", ends_at=datetime.now(UTC), status="green"))
    db.commit()
    db.refresh(p)
    return p


def test_paid_test_requires_green_organic(db):
    from app.models import OrganicTest
    p = _product(db, "c")
    db.query(OrganicTest).filter_by(product_id=p.id).update({"status": "yellow"})
    db.commit()
    with pytest.raises(service.TestStateError, match="GREEN"):
        service.create_plan(db, p, GOOD, 7)


def test_no_real_money_on_simulated_or_unevidenced_products(db):
    with pytest.raises(service.TestStateError, match="simulated"):
        service.create_plan(db, _product(db, "a", simulated=True), GOOD, 7)
    with pytest.raises(service.TestStateError, match="confidence"):
        service.create_plan(db, _product(db, "b", confidence=0.3), GOOD, 7)


def test_lifecycle_kill_settles_real_spend_and_rejects_product(db):
    p = _product(db)
    t = service.create_plan(db, p, GOOD, 7)
    assert t.verdict == "pending_approval" and p.status == "testing"
    with pytest.raises(Exception):
        service.start(db, t.id)                          # not approved yet
    decide(db, t.approval_id, True)
    assert ledger.summary(db)["committed"] == 5000
    service.start(db, t.id)
    service.record_results(db, t.id, spend_cents=1500, purchases=0, revenue_cents=0)
    assert t.verdict == "running"
    service.record_results(db, t.id, spend_cents=2600, purchases=0, revenue_cents=0)
    assert t.verdict == "killed" and p.status == "rejected"
    s = ledger.summary(db)
    assert s["spent"] == 2600 and s["committed"] == 0 and s["available"] == 50000 - 2600
    assert ledger.ads_test_total_cents(db) == 2600     # unused $24 returns to the ad budget


def test_results_are_cumulative(db):
    p = _product(db)
    t = service.create_plan(db, p, GOOD, 7)
    decide(db, t.approval_id, True)
    service.start(db, t.id)
    service.record_results(db, t.id, spend_cents=1000, purchases=1, revenue_cents=3999)
    with pytest.raises(service.TestStateError):
        service.record_results(db, t.id, spend_cents=900, purchases=1, revenue_cents=3999)


def test_plan_cannot_be_edited_after_approval(db):
    p = _product(db)
    t = service.create_plan(db, p, GOOD, 7)
    decide(db, t.approval_id, True)
    service.start(db, t.id)
    tampered = dict(t.plan, break_even_cpa="99.00")
    t.plan = tampered
    db.commit()
    with pytest.raises(service.TestStateError, match="modified"):
        service.record_results(db, t.id, spend_cents=2600, purchases=1, revenue_cents=3999)


def test_retest_requires_justification(db):
    p = _product(db)
    t = service.create_plan(db, p, GOOD, 7)
    decide(db, t.approval_id, True)
    service.start(db, t.id)
    service.record_results(db, t.id, spend_cents=2600, purchases=0, revenue_cents=0)
    with pytest.raises(service.TestStateError, match="justification"):
        service.create_plan(db, p, GOOD, 7)
    service.create_plan(db, p, GOOD, 7, retest_justification="New supplier with US warehouse, 4-day "
                                                               "delivery and new video creative")


def test_owner_continuation_flow(db):
    p = _product(db)
    t = service.create_plan(db, p, GOOD, 7)
    decide(db, t.approval_id, True)
    service.start(db, t.id)
    service.record_results(db, t.id, spend_cents=2600, purchases=0, revenue_cents=0)
    with pytest.raises(service.TestStateError, match="evidence"):
        service.owner_continue(db, t.id, "lots of clicks")
    service.owner_continue(db, t.id, "12 checkouts initiated with shipping info entered; payment page issue fixed")
    assert t.verdict == "running" and ledger.summary(db)["committed"] == 5000
    service.record_results(db, t.id, spend_cents=5000, purchases=0, revenue_cents=0)
    assert t.verdict == "killed"
    with pytest.raises(service.TestStateError):
        service.owner_continue(db, t.id, "x" * 50)    # only once
    assert ledger.summary(db)["spent"] == 5000
