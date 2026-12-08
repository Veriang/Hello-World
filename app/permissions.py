"""Backend permission gate. Every agent action goes through `Gate.check`.

Design rules:
* The action -> level map lives in code, not in the database, so no agent or API
  call can change its own permissions (Level 3: "change its own permission restrictions").
* Unknown actions are denied (fail closed).
* Level 2 approvals are single-use and bound to the exact payload + amount approved.
* Money is re-checked against the budget at execution time, not only at approval time.
"""
import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import IntEnum
from types import MappingProxyType

from sqlalchemy.orm import Session

from app import audit, ledger
from app.models import Approval


class Level(IntEnum):
    AUTOMATIC = 1
    APPROVAL_REQUIRED = 2
    PROHIBITED = 3


ACTIONS = MappingProxyType({
    # Level 1 — automatic
    "research.products": Level.AUTOMATIC,
    "research.suppliers": Level.AUTOMATIC,
    "research.competitors": Level.AUTOMATIC,
    "research.trends": Level.AUTOMATIC,
    "finance.calculate": Level.AUTOMATIC,
    "report.generate": Level.AUTOMATIC,
    "content.draft": Level.AUTOMATIC,
    "marketing.concept": Level.AUTOMATIC,
    "inventory.monitor": Level.AUTOMATIC,
    "orders.monitor": Level.AUTOMATIC,
    "issue.flag": Level.AUTOMATIC,
    "store.pause_sales": Level.AUTOMATIC,      # protective: reduces customer risk, never spends
    "recommendation.create": Level.AUTOMATIC,
    # Claude API calls: automatic ONLY inside the enforced monthly limit (app/ai/budget.py reserves each call's
    # maximum cost first and refuses anything over the limit, the capital or the reserve)
    "ai.api_call": Level.AUTOMATIC,
    # Level 2 — owner approval required
    "store.publish_product": Level.APPROVAL_REQUIRED,
    "store.change_price": Level.APPROVAL_REQUIRED,
    "store.change_policy": Level.APPROVAL_REQUIRED,
    "ads.launch": Level.APPROVAL_REQUIRED,
    "spend.money": Level.APPROVAL_REQUIRED,
    "supplier.order_sample": Level.APPROVAL_REQUIRED,
    "supplier.place_order": Level.APPROVAL_REQUIRED,
    "refund.issue": Level.APPROVAL_REQUIRED,
    "customer.commitment": Level.APPROVAL_REQUIRED,
    "account.register": Level.APPROVAL_REQUIRED,
    "organic.extend": Level.APPROVAL_REQUIRED,
    "supplier.risk_exception": Level.APPROVAL_REQUIRED,
    "content.purchase": Level.APPROVAL_REQUIRED,
    "store.resume_sales": Level.APPROVAL_REQUIRED,
    # Level 3 — prohibited, no approval can unlock these
    "budget.exceed": Level.PROHIBITED,
    "payment.unauthorized": Level.PROHIBITED,
    "reviews.fabricate": Level.PROHIBITED,
    "sales.fabricate": Level.PROHIBITED,
    "claims.misleading": Level.PROHIBITED,
    "payment.circumvent_restrictions": Level.PROHIBITED,
    "terms.violate": Level.PROHIBITED,
    "credentials.expose": Level.PROHIBITED,
    "permissions.modify": Level.PROHIBITED,
})

# Spend that accrues over time (ads): the reservation stays 'committed' after launch and is
# settled to the real amount when the test ends.
ACCRUING_ACTIONS = frozenset({"ads.launch"})
# Refunds are what the emergency reserve exists for; everything else must leave it untouched.
RESERVE_EXEMPT = frozenset({"refund.issue"})

# Level 2 actions that move money must carry an amount and justification.
MONEY_ACTIONS = frozenset({"spend.money", "ads.launch", "supplier.order_sample",
                           "supplier.place_order", "refund.issue", "account.register", "content.purchase"})


class PermissionError_(Exception):
    pass


class ProhibitedAction(PermissionError_):
    pass


class UnknownAction(PermissionError_):
    pass


class ApprovalInvalid(PermissionError_):
    pass


class BudgetExceeded(PermissionError_):
    pass


@dataclass
class GateResult:
    allowed: bool
    status: str                 # allowed|pending_approval
    approval_id: int | None = None


def payload_hash(action: str, payload: dict, amount_cents: int) -> str:
    blob = json.dumps({"a": action, "p": payload, "m": amount_cents}, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()


def level_of(action: str) -> Level:
    if action not in ACTIONS:
        raise UnknownAction(action)
    return ACTIONS[action]


class Gate:
    def __init__(self, db: Session):
        self.db = db

    def check(self, actor: str, action: str, payload: dict | None = None, *,
              amount_cents: int = 0, approval_id: int | None = None,
              reason: str = "", expected_benefit: str = "", downside_risk: str = "") -> GateResult:
        payload = payload or {}
        try:
            level = level_of(action)
        except UnknownAction:
            audit.record(self.db, actor, action, "denied", why="unknown action")
            self.db.commit()
            raise

        if level is Level.PROHIBITED:
            audit.record(self.db, actor, action, "prohibited", payload=payload)
            self.db.commit()
            raise ProhibitedAction(action)

        if level is Level.AUTOMATIC:
            audit.record(self.db, actor, action, "allowed", payload=payload)
            self.db.commit()
            return GateResult(True, "allowed")

        # Level 2
        if amount_cents < 0:
            raise ValueError("amount_cents must be >= 0")
        h = payload_hash(action, payload, amount_cents)

        if approval_id is None:
            if action in MONEY_ACTIONS and not (reason and expected_benefit and downside_risk):
                audit.record(self.db, actor, action, "denied", why="missing financial justification")
                self.db.commit()
                raise ApprovalInvalid("money actions need reason, expected_benefit and downside_risk")
            problem = capital_problem(self.db, action, amount_cents, include_pending=True)
            if problem:
                audit.record(self.db, actor, action, "denied", why=problem, amount_cents=amount_cents)
                self.db.commit()
                raise BudgetExceeded(problem)
            appr = Approval(requested_by=actor, action=action, payload=payload, payload_hash=h,
                            amount_cents=amount_cents, reason=reason,
                            expected_benefit=expected_benefit, downside_risk=downside_risk)
            self.db.add(appr)
            self.db.flush()
            audit.record(self.db, actor, action, "pending_approval", approval_id=appr.id,
                         amount_cents=amount_cents)
            self.db.commit()
            return GateResult(False, "pending_approval", appr.id)

        # Executing against an existing approval
        appr = self.db.get(Approval, approval_id)
        problem = None
        if appr is None:
            problem = "approval not found"
        elif appr.status != "approved":
            problem = f"approval status is {appr.status}"
        elif appr.action != action or appr.payload_hash != h:
            problem = "action/payload/amount differ from what was approved"
        if problem:
            audit.record(self.db, actor, action, "denied", why=problem, approval_id=approval_id)
            self.db.commit()
            raise ApprovalInvalid(problem)

        if amount_cents and action not in ACCRUING_ACTIONS:
            # Approval reserved the money as 'committed'; convert it to confirmed spend.
            ledger.confirm_commitment(self.db, appr)
        appr.status = "executed"
        appr.executed_at = datetime.now(UTC)
        audit.record(self.db, actor, action, "allowed", approval_id=appr.id, amount_cents=amount_cents)
        self.db.commit()
        return GateResult(True, "allowed", appr.id)


def capital_problem(db: Session, action: str, amount_cents: int, *, include_pending: bool) -> str | None:
    """Owner capital-protection rules. Returns why the amount is not allowed, or None."""
    from sqlalchemy import func, select
    from app.testing.rules import RULES
    if amount_cents <= 0:
        return None
    available = ledger.available_cents(db)
    if amount_cents > available:
        return f"${amount_cents/100:.2f} exceeds available capital ${available/100:.2f}"
    if action not in RESERVE_EXEMPT and available - amount_cents < RULES.emergency_reserve_cents:
        return (f"would leave ${(available-amount_cents)/100:.2f}, below the protected emergency "
                f"reserve ${RULES.emergency_reserve_cents/100:.2f}")
    if action == "content.purchase":
        used = ledger.category_total_cents(db, "content")
        if include_pending:
            used += int(db.scalar(select(func.coalesce(func.sum(Approval.amount_cents), 0)).where(
                Approval.action == "content.purchase", Approval.status == "pending")))
        if used + amount_cents > RULES.content_budget_cap_cents:
            return (f"content budget: ${used/100:.2f} already used/reserved + ${amount_cents/100:.2f} > "
                    f"${RULES.content_budget_cap_cents/100:.2f} maximum")
    if action == "ads.launch":
        used = ledger.ads_test_total_cents(db)
        if include_pending:
            used += int(db.scalar(select(func.coalesce(func.sum(Approval.amount_cents), 0)).where(
                Approval.action == "ads.launch", Approval.status == "pending")))
        if used + amount_cents > RULES.max_total_experimental_ads_cents:
            return (f"experimental ad budget: ${used/100:.2f} already used/reserved + "
                    f"${amount_cents/100:.2f} > ${RULES.max_total_experimental_ads_cents/100:.2f} cap")
    return None


# ---- Owner decisions (only callable from authenticated owner routes) ----

def decide(db: Session, approval_id: int, approve: bool, note: str = "", category: str = "other") -> Approval:
    appr = db.get(Approval, approval_id)
    if appr is None:
        raise ApprovalInvalid("not found")
    if appr.status != "pending":
        raise ApprovalInvalid(f"already {appr.status}")
    if approve and appr.amount_cents:
        problem = capital_problem(db, appr.action, appr.amount_cents, include_pending=False)
        if problem:
            audit.record(db, "owner", appr.action, "denied", why=problem, approval_id=appr.id)
            db.commit()
            raise BudgetExceeded(problem)
        forced = {"ads.launch": "ads_test", "content.purchase": "content"}.get(appr.action)
        ledger.commit_for_approval(db, appr, forced or category)
    appr.status = "approved" if approve else "rejected"
    appr.decided_at = datetime.now(UTC)
    appr.decided_by = "owner"
    appr.decision_note = note
    _run_decision_hook(db, appr, approve)
    audit.record(db, "owner", f"approval.{appr.status}", "recorded", approval_id=appr.id,
                 approved_action=appr.action, amount_cents=appr.amount_cents, note=note)
    db.commit()
    return appr


def _run_decision_hook(db: Session, appr: Approval, approved: bool) -> None:
    """Some approvals apply their effect as soon as the owner decides (no money involved)."""
    if appr.action == "organic.extend":
        from app.organic.service import on_extension_decision
        on_extension_decision(db, appr, approved)
    elif appr.action == "store.resume_sales" and approved:
        from app.customers.complaints import resume_sales
        resume_sales(db, appr.payload["product_id"], appr.reason or appr.decision_note or "approved by owner",
                     actor="owner")
