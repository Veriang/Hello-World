"""Mandatory test planning, kill-rule evaluation and the scaling gate.

The evaluator deliberately has no parameters for clicks, CTR or engagement:
"never increase spend because of clicks or engagement" is enforced by the function signature.
"""
import hashlib
import json
from dataclasses import asdict, dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from app.finance.unit_economics import UnitInputs, compute
from app.testing.rules import RULES, RULES_VERSION, Rules

D = Decimal
CENT = D("0.01")


def _q(x: Decimal) -> Decimal:
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


class PlanRejected(Exception):
    """Product fails the owner's product kill rules; no test may be planned."""
    def __init__(self, reasons: list[str]):
        super().__init__("; ".join(reasons))
        self.reasons = reasons


def product_kill_reasons(unit: UnitInputs, ship_days_max: int | None, r: Rules = RULES) -> list[str]:
    ue = compute(unit)
    out = []
    pre_ads_margin = (ue.contribution_before_ads / ue.revenue * 100) if ue.revenue else D("0")
    if pre_ads_margin < r.min_contribution_margin_pre_ads_pct:
        out.append(f"contribution margin before ads {_q(pre_ads_margin)}% < "
                   f"{r.min_contribution_margin_pre_ads_pct}%")
    if ue.break_even_cpa < r.min_break_even_cpa:
        out.append(f"break-even CPA ${ue.break_even_cpa} < ${r.min_break_even_cpa} "
                   f"(too low to support realistic ad costs)")
    if ship_days_max is None:
        out.append("shipping time unknown - no reliable supplier confirmed")
    elif ship_days_max > r.max_ship_days:
        out.append(f"shipping up to {ship_days_max} days > {r.max_ship_days}")
    return out


@dataclass(frozen=True)
class TestPlan:
    __test__ = False  # not a pytest class
    rules_version: str
    selling_price: str
    landed_cost: str
    payment_fees: str
    expected_refund_loss: str
    contribution_before_ads: str
    contribution_margin_pre_ads_pct: str
    break_even_cpa: str
    target_cpa: str
    break_even_roas: str
    target_roas: str
    max_test_budget: str
    stop_conditions: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return asdict(self)

    def hash(self) -> str:
        return hashlib.sha256(json.dumps(self.as_dict(), sort_keys=True).encode()).hexdigest()


def build_plan(unit: UnitInputs, ship_days_max: int | None, *, target_cpa: Decimal | None = None,
               budget: Decimal | None = None, r: Rules = RULES) -> TestPlan:
    reasons = product_kill_reasons(unit, ship_days_max, r)
    if reasons:
        raise PlanRejected(reasons)
    ue = compute(unit)
    be = ue.break_even_cpa
    tgt = _q(target_cpa if target_cpa is not None else be * r.target_cpa_share_of_break_even)
    if tgt <= 0 or tgt > be:
        raise PlanRejected([f"target CPA ${tgt} must be > 0 and <= break-even CPA ${be}"])
    budget = _q(budget if budget is not None else r.max_test_budget)
    if budget <= 0 or budget > r.max_test_budget:
        raise PlanRejected([f"test budget ${budget} must be > 0 and <= ${r.max_test_budget}"])
    no_purchase_stop = min(r.no_purchase_stop_spend, _q(tgt * r.cpa_check_multiple), budget)
    cpa_check_at = _q(tgt * r.cpa_check_multiple)
    stops = [
        f"STOP if ${no_purchase_stop} spent with 0 purchases",
        f"STOP if spend >= ${cpa_check_at} (1.5x target CPA) and actual CPA > break-even CPA ${be}",
        f"STOP at ${budget} total spend (hard cap). If not clearly profitable with >= "
        f"{r.min_verified_orders_to_scale} orders -> inconclusive, stop and request approval",
        "Clicks, CTR, likes, comments and add-to-carts NEVER justify more spend",
        "These conditions cannot be edited after the test starts",
    ]
    return TestPlan(
        rules_version=RULES_VERSION, selling_price=str(ue.revenue), landed_cost=str(ue.landed_cost),
        payment_fees=str(ue.payment_fees), expected_refund_loss=str(ue.expected_refund_loss),
        contribution_before_ads=str(ue.contribution_before_ads),
        contribution_margin_pre_ads_pct=str(_q(ue.contribution_before_ads / ue.revenue * 100)),
        break_even_cpa=str(be), target_cpa=str(tgt), break_even_roas=str(ue.break_even_roas),
        target_roas=str(_q(ue.revenue / tgt)), max_test_budget=str(budget), stop_conditions=stops)


@dataclass(frozen=True)
class Decision:
    action: str          # continue | kill | stop_inconclusive | stop_scale_review
    reasons: list[str]


def evaluate(plan: TestPlan, spend: Decimal, purchases: int, *,
             continuation_approved: bool = False, r: Rules = RULES) -> Decision:
    """Apply the plan's frozen stop conditions to real results (verified purchases only)."""
    if spend < 0 or purchases < 0:
        raise ValueError("spend and purchases must be >= 0")
    be, tgt, budget = D(plan.break_even_cpa), D(plan.target_cpa), D(plan.max_test_budget)
    no_purchase_stop = min(r.no_purchase_stop_spend, _q(tgt * r.cpa_check_multiple), budget)
    cpa_check_at = _q(tgt * r.cpa_check_multiple)
    cpa = (spend / purchases) if purchases else None

    if purchases == 0 and spend >= no_purchase_stop:
        if spend >= budget or not continuation_approved:
            return Decision("kill", [f"${_q(spend)} spent with 0 purchases (limit ${no_purchase_stop})"])
    if cpa is not None and spend >= cpa_check_at and cpa > be:
        return Decision("kill", [f"CPA ${_q(cpa)} > break-even ${be} after ${_q(spend)} spent"])
    if spend >= budget:
        if purchases >= r.min_verified_orders_to_scale and cpa is not None and cpa <= be:
            return Decision("stop_scale_review", [f"{purchases} orders at CPA ${_q(cpa)} <= break-even ${be}"])
        return Decision("stop_inconclusive", [f"budget ${budget} reached with {purchases} purchase(s); "
                                              "owner approval required before any further spend"])
    return Decision("continue", [f"${_q(spend)} of ${budget} spent, {purchases} purchase(s), within rules"])


@dataclass(frozen=True)
class ScaleEvidence:
    verified_orders: int
    contribution_after_ads: Decimal     # total, real numbers
    fulfillment_reliable: bool          # all orders shipped with tracking within max_ship_days
    refund_rate: Decimal
    complaint_rate: Decimal
    distinct_order_days: int


def scale_blockers(e: ScaleEvidence, r: Rules = RULES) -> list[str]:
    out = []
    if e.verified_orders < r.min_verified_orders_to_scale:
        out.append(f"{e.verified_orders} verified orders < {r.min_verified_orders_to_scale}")
    if e.contribution_after_ads <= 0:
        out.append("contribution after advertising is not positive")
    if not e.fulfillment_reliable:
        out.append("fulfillment not proven reliable")
    if e.refund_rate > r.max_refund_rate_to_scale:
        out.append(f"refund rate {e.refund_rate:.0%} > {r.max_refund_rate_to_scale:.0%}")
    if e.complaint_rate > r.max_complaint_rate_to_scale:
        out.append(f"complaint rate {e.complaint_rate:.0%} > {r.max_complaint_rate_to_scale:.0%}")
    if e.distinct_order_days < r.min_distinct_order_days_to_scale:
        out.append(f"orders on {e.distinct_order_days} distinct day(s) < "
                   f"{r.min_distinct_order_days_to_scale} - not yet shown to be repeatable")
    return out
