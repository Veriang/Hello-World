import pytest

from app import ledger
from app.agents.base import Agent
from app.models import Approval, AuditLog
from app.permissions import (ACTIONS, ApprovalInvalid, BudgetExceeded, Gate, ProhibitedAction,
                             UnknownAction, decide)

MONEY = dict(reason="r", expected_benefit="b", downside_risk="d")


def test_level1_allowed_and_audited(db):
    r = Gate(db).check("agent:x", "research.products", {"q": 1})
    assert r.allowed
    assert db.query(AuditLog).filter_by(action="research.products", outcome="allowed").count() == 1


def test_unknown_action_fails_closed(db):
    with pytest.raises(UnknownAction):
        Gate(db).check("agent:x", "store.delete_everything")


@pytest.mark.parametrize("action", [a for a, lvl in ACTIONS.items() if lvl == 3])
def test_every_level3_action_is_blocked_even_with_approval(db, action):
    with pytest.raises(ProhibitedAction):
        Gate(db).check("agent:x", action, approval_id=1)
    assert db.query(AuditLog).filter_by(action=action, outcome="prohibited").count() == 1


def test_permission_map_is_immutable():
    with pytest.raises(TypeError):
        ACTIONS["spend.money"] = 1  # type: ignore[index]


def test_level2_creates_pending_approval_not_action(db):
    r = Gate(db).check("agent:x", "store.publish_product", {"product_id": 1})
    assert not r.allowed and r.status == "pending_approval"
    assert db.get(Approval, r.approval_id).status == "pending"


def test_money_action_requires_justification(db):
    with pytest.raises(ApprovalInvalid):
        Gate(db).check("agent:x", "spend.money", {"item": "domain"}, amount_cents=1200)


def test_full_spend_flow_reserves_then_confirms_budget(db):
    g = Gate(db)
    r = g.check("agent:x", "spend.money", {"item": "domain"}, amount_cents=1200, **MONEY)
    assert ledger.available_cents(db) == 50000          # request alone reserves nothing
    decide(db, r.approval_id, True, category="domain")
    s = ledger.summary(db)
    assert s["committed"] == 1200 and s["available"] == 48800
    ok = g.check("agent:x", "spend.money", {"item": "domain"}, amount_cents=1200, approval_id=r.approval_id)
    assert ok.allowed
    s = ledger.summary(db)
    assert s["spent"] == 1200 and s["committed"] == 0 and s["available"] == 48800


def test_approval_is_single_use(db):
    g = Gate(db)
    r = g.check("agent:x", "supplier.order_sample", {"sku": "A"}, amount_cents=2000, **MONEY)
    decide(db, r.approval_id, True)
    g.check("agent:x", "supplier.order_sample", {"sku": "A"}, amount_cents=2000, approval_id=r.approval_id)
    with pytest.raises(ApprovalInvalid):   # duplicate order prevention
        g.check("agent:x", "supplier.order_sample", {"sku": "A"}, amount_cents=2000, approval_id=r.approval_id)


def test_cannot_change_payload_or_amount_after_approval(db):
    g = Gate(db)
    r = g.check("agent:x", "ads.launch", {"campaign": "A"}, amount_cents=5000, **MONEY)
    decide(db, r.approval_id, True)
    with pytest.raises(ApprovalInvalid):
        g.check("agent:x", "ads.launch", {"campaign": "A"}, amount_cents=9000, approval_id=r.approval_id)
    with pytest.raises(ApprovalInvalid):
        g.check("agent:x", "ads.launch", {"campaign": "B"}, amount_cents=5000, approval_id=r.approval_id)


def test_rejected_or_pending_approval_cannot_execute(db):
    g = Gate(db)
    r = g.check("agent:x", "store.change_price", {"p": 1, "price": 30})
    with pytest.raises(ApprovalInvalid):
        g.check("agent:x", "store.change_price", {"p": 1, "price": 30}, approval_id=r.approval_id)
    decide(db, r.approval_id, False)
    with pytest.raises(ApprovalInvalid):
        g.check("agent:x", "store.change_price", {"p": 1, "price": 30}, approval_id=r.approval_id)


def test_cannot_request_more_than_available(db):
    with pytest.raises(BudgetExceeded):
        Gate(db).check("agent:x", "ads.launch", {"c": 1}, amount_cents=50001, **MONEY)


def test_approvals_cannot_jointly_exceed_budget(db):
    g = Gate(db)
    a = g.check("agent:x", "spend.money", {"c": 1}, amount_cents=30000, **MONEY)
    b = g.check("agent:x", "spend.money", {"c": 2}, amount_cents=30000, **MONEY)
    decide(db, a.approval_id, True)
    with pytest.raises(BudgetExceeded):
        decide(db, b.approval_id, True)
    assert ledger.available_cents(db) == 20000


def test_agent_cannot_request_actions_outside_its_role(db):
    class Researcher(Agent):
        name = "r"
        allowed_actions = frozenset({"research.products"})
    with pytest.raises(PermissionError):
        Researcher(db).act("spend.money", {}, amount_cents=1, **MONEY)


def test_revenue_does_not_increase_available_capital(db):
    from app.models import LedgerEntry
    db.add(LedgerEntry(kind="revenue", category="sales", amount_cents=10000, status="confirmed"))
    db.add(LedgerEntry(kind="revenue", category="sales", amount_cents=5000, status="pending_payout"))
    db.commit()
    s = ledger.summary(db)
    assert s["available"] == 50000 and s["pending_payouts"] == 5000


def test_simulated_entries_excluded_from_totals(db):
    from app.models import LedgerEntry
    db.add(LedgerEntry(kind="expense", category="x", amount_cents=999, status="confirmed", is_simulated=True))
    db.commit()
    assert ledger.summary(db)["spent"] == 0
