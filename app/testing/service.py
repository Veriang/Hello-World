"""Product test lifecycle backed by the database.

plan -> (owner approves ad budget) -> start -> record results (auto kill check) -> end
"""
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit, ledger
from app.finance.unit_economics import UnitInputs
from app.models import Approval, Product, ProductTest
from app.permissions import Gate
from app.testing.plan import PlanRejected, TestPlan, build_plan, evaluate
from app.testing.rules import RULES

OPEN = ("planned", "pending_approval", "approved", "running")
ENDED = ("killed", "inconclusive", "scale_review", "rejected")


class TestStateError(Exception):
    pass


def _plan_obj(t: ProductTest) -> TestPlan:
    p = TestPlan(**t.plan)
    if p.hash() != t.plan_hash:
        raise TestStateError("stored test plan was modified after approval - refusing to evaluate")
    return p


def create_plan(db: Session, product: Product, unit: UnitInputs, ship_days_max: int | None, *,
                actor: str = "owner", target_cpa: Decimal | None = None, budget: Decimal | None = None,
                retest_justification: str = "") -> ProductTest:
    if product.is_simulated:
        raise TestStateError("simulated products can never be tested with real money")
    from app.research.scoring import latest_score
    latest = latest_score(db, product.id)
    if latest is None:
        raise TestStateError("product has not been scored")
    if latest.knockouts:
        raise TestStateError("product failed scoring knockouts: " + "; ".join(latest.knockouts))
    if latest.confidence < RULES.min_evidence_confidence_to_test:
        raise TestStateError(f"evidence confidence {latest.confidence:.0%} < "
                             f"{RULES.min_evidence_confidence_to_test:.0%} required before spending money")
    from app.organic.service import is_green
    if not is_green(db, product.id):
        raise TestStateError("organic validation must be GREEN before a paid test can be planned")
    tests = db.scalars(select(ProductTest).where(ProductTest.product_id == product.id)).all()
    if any(t.verdict in OPEN for t in tests):
        raise TestStateError("this product already has an open test")
    if any(t.verdict in ("killed", "inconclusive") for t in tests) and len(retest_justification.strip()) < 30:
        raise TestStateError("product was already tested; a re-test needs a written justification "
                             "(30+ chars) of what is materially different - not a rule change")
    try:
        plan = build_plan(unit, ship_days_max, target_cpa=target_cpa, budget=budget)
    except PlanRejected as e:
        audit.record(db, actor, "test.plan_rejected", "recorded", product_id=product.id, reasons=e.reasons)
        if product.status in ("candidate", "shortlisted"):
            product.status = "rejected"
        db.commit()
        raise
    budget_cents = int(Decimal(plan.max_test_budget) * 100)
    t = ProductTest(product_id=product.id, rules_version=plan.rules_version, plan=plan.as_dict(),
                    plan_hash=plan.hash(), max_budget_cents=budget_cents, verdict="planned",
                    retest_justification=retest_justification)
    db.add(t)
    db.flush()
    res = Gate(db).check(
        actor, "ads.launch", {"product_test_id": t.id, "plan_hash": t.plan_hash},
        amount_cents=budget_cents,
        reason=f"Ad test for '{product.name}': max ${plan.max_test_budget}, target CPA ${plan.target_cpa}, "
               f"break-even CPA ${plan.break_even_cpa}",
        expected_benefit="Real purchase data to accept or kill the product under pre-agreed rules",
        downside_risk=f"Lose up to ${plan.max_test_budget}. Stop rules: " + " | ".join(plan.stop_conditions[:3]))
    t.approval_id = res.approval_id
    t.verdict = "pending_approval"
    product.status = "testing"
    db.commit()
    return t


def start(db: Session, test_id: int, actor: str = "owner") -> ProductTest:
    t = db.get(ProductTest, test_id)
    if t is None or t.verdict != "pending_approval":
        raise TestStateError("test is not awaiting launch")
    _plan_obj(t)
    Gate(db).check(actor, "ads.launch", {"product_test_id": t.id, "plan_hash": t.plan_hash},
                   amount_cents=t.max_budget_cents, approval_id=t.approval_id)
    t.verdict = "running"
    t.started_at = datetime.now(UTC)
    db.commit()
    return t


def _end(db: Session, t: ProductTest, verdict: str) -> None:
    t.verdict = verdict
    t.ended_at = datetime.now(UTC)
    ledger.settle_commitment(db, db.get(Approval, t.approval_id), t.ad_spend_cents)
    p = db.get(Product, t.product_id)
    p.status = {"killed": "rejected", "inconclusive": "candidate", "scale_review": "testing"}[verdict]


def record_results(db: Session, test_id: int, *, spend_cents: int, purchases: int, revenue_cents: int,
                   actor: str = "owner") -> ProductTest:
    """Enter cumulative totals (from the ad platform / verified store orders). Runs the kill check."""
    t = db.get(ProductTest, test_id)
    if t is None or t.verdict != "running":
        raise TestStateError("test is not running")
    if spend_cents < t.ad_spend_cents or purchases < t.orders:
        raise TestStateError("results are cumulative and cannot go down")
    plan = _plan_obj(t)
    t.ad_spend_cents, t.orders, t.revenue_cents = spend_cents, purchases, revenue_cents
    d = evaluate(plan, Decimal(spend_cents) / 100, purchases, continuation_approved=t.continuation_approved)
    t.last_decision, t.last_decision_reasons = d.action, d.reasons
    if spend_cents > t.max_budget_cents:
        d.reasons.append(f"OVERSPEND: ${spend_cents/100:.2f} > approved ${t.max_budget_cents/100:.2f}")
    t.contribution_cents = int(purchases * Decimal(plan.contribution_before_ads) * 100) - spend_cents
    audit.record(db, actor, "test.results", d.action, test_id=t.id, spend_cents=spend_cents,
                 purchases=purchases, reasons=d.reasons)
    if d.action == "kill":
        t.failure_reasons = d.reasons
        _end(db, t, "killed")
    elif d.action == "stop_inconclusive":
        _end(db, t, "inconclusive")
    elif d.action == "stop_scale_review":
        _end(db, t, "scale_review")
    db.commit()
    return t


def owner_continue(db: Session, test_id: int, evidence: str) -> ProductTest:
    """Owner-only exception to the $30/no-purchase stop. Never raises the budget cap."""
    t = db.get(ProductTest, test_id)
    if t is None or t.verdict != "killed" or t.orders != 0 or t.ad_spend_cents >= t.max_budget_cents:
        raise TestStateError("continuation is only possible after a no-purchase stop below the budget cap")
    if t.continuation_approved:
        raise TestStateError("continuation was already used once for this test")
    if len(evidence.strip()) < 40:
        raise TestStateError("write the evidence of qualified purchase intent (40+ chars); "
                             "clicks and engagement do not count")
    # Re-open: re-reserve only the unspent remainder of the original approval
    appr = db.get(Approval, t.approval_id)
    from app.models import LedgerEntry
    e = db.scalar(select(LedgerEntry).where(LedgerEntry.approval_id == appr.id))
    remaining = t.max_budget_cents - t.ad_spend_cents
    from app.permissions import capital_problem
    problem = capital_problem(db, "ads.launch", remaining, include_pending=False)
    if problem:
        raise TestStateError(problem)
    e.amount_cents, e.status = t.max_budget_cents, "committed"
    t.continuation_approved, t.continuation_evidence = True, evidence
    t.verdict, t.ended_at = "running", None
    db.get(Product, t.product_id).status = "testing"
    audit.record(db, "owner", "test.continuation_approved", "recorded", test_id=t.id,
                 remaining_cents=remaining, evidence=evidence)
    db.commit()
    return t
