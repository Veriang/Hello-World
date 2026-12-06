"""Product opportunity score, 0-100.

Principles
* Profitability is CALCULATED from unit economics, never guessed by an AI.
* Every judgement criterion must cite evidence. A criterion with no evidence is scored
  pessimistically (UNKNOWN_SCORE) and lowers `confidence`. No evidence -> no 'winner'.
* Hard knockouts cap the score regardless of how attractive the rest looks.
* Weights are versioned; outcomes of real tests are compared to scores to retune them.
"""
from dataclasses import dataclass, field
from decimal import Decimal

from app.finance.unit_economics import UnitInputs, compute
from app.testing.plan import product_kill_reasons
from app.testing.rules import RULES

SCORING_VERSION = "v1"
UNKNOWN_SCORE = 3.0          # 0-10 scale; pessimistic default when no evidence
KNOCKOUT_CAP = 25.0

# Weight per criterion (sum = 100). Higher sub-score is always better
# (e.g. competition=10 means LOW competition).
WEIGHTS: dict[str, float] = {
    "unit_economics": 22,    # computed
    "demand": 12,
    "growth": 8,
    "shipping_speed": 10,    # computed from supplier offer
    "supplier_reliability": 8,
    "competition": 8,
    "ad_ease": 7,            # can it sell in a 15s video?
    "problem_solving": 7,
    "refund_risk": 7,        # 10 = low refund risk
    "differentiation": 6,
    "seasonality": 5,        # 10 = evergreen
}
assert abs(sum(WEIGHTS.values()) - 100) < 1e-9

JUDGEMENT_CRITERIA = [k for k in WEIGHTS if k not in ("unit_economics", "shipping_speed")]

PROHIBITED_CATEGORY_KEYWORDS = (
    "supplement", "medical", "medication", "drug", "vape", "weapon", "knife", "pepper spray",
    "cbd", "baby food", "infant formula", "cosmetic injection", "contact lens", "replica",
    "counterfeit", "brand dupe", "lithium battery pack", "hoverboard", "laser pointer",
)

# Owner's product kill rules are the single source of truth (app/testing/rules.py)
MAX_SHIP_DAYS = RULES.max_ship_days


@dataclass
class Evidence:
    score: float                 # 0-10
    evidence: str                # what supports this (URL, metric, observation)
    source: str = "manual"       # where it came from; 'simulated' must be labeled


@dataclass
class ScoreInput:
    name: str
    category: str
    unit: UnitInputs
    ship_days_max: int | None
    criteria: dict[str, Evidence] = field(default_factory=dict)
    flags: list[str] = field(default_factory=list)   # e.g. ["trademark_risk", "fragile"]


@dataclass
class ScoreResult:
    total: float
    confidence: float           # 0-1: share of judgement weight backed by evidence
    breakdown: dict
    knockouts: list[str]
    unit_economics: dict
    version: str = SCORING_VERSION

    @property
    def label(self) -> str:
        if self.knockouts:
            return "rejected"
        if self.confidence < 0.6:
            return "insufficient evidence"
        if self.total >= 75:
            return "strong candidate - validate"
        if self.total >= 60:
            return "possible - needs more research"
        return "weak"


def _unit_score(margin_pct: Decimal | None, be_roas: Decimal | None) -> float:
    """10 at >=35% contribution after ads; 0 at <=0%. Fallback to break-even ROAS if no CPA."""
    if margin_pct is not None:
        return max(0.0, min(10.0, float(margin_pct) / 35 * 10))
    if be_roas is None:
        return 0.0
    # Break-even ROAS of 1.5 is excellent, 4+ is very hard to hit with cold traffic
    return max(0.0, min(10.0, (4.0 - float(be_roas)) / 2.5 * 10))


def _ship_score(days: int | None) -> float:
    if days is None:
        return UNKNOWN_SCORE
    if days <= 5:
        return 10.0
    if days <= 8:
        return 8.0
    if days <= 12:
        return 5.0
    if days <= MAX_SHIP_DAYS:
        return 3.0
    return 0.0


def score(inp: ScoreInput) -> ScoreResult:
    ue = compute(inp.unit)
    knockouts: list[str] = []

    cat = f"{inp.category} {inp.name}".lower()
    for kw in PROHIBITED_CATEGORY_KEYWORDS:
        if kw in cat:
            knockouts.append(f"prohibited/high-risk category: '{kw}'")
    for f in inp.flags:
        if f in ("trademark_risk", "counterfeit_risk", "safety_cert_missing", "misleading_claims"):
            knockouts.append(f"flag: {f}")
    if ue.break_even_roas is None:
        knockouts.append("negative contribution before ads - loses money on every order")
    # Unknown shipping is scored pessimistically here; it only blocks test planning.
    knockouts += [k for k in product_kill_reasons(inp.unit, inp.ship_days_max)
                  if not k.startswith("shipping time unknown")]
    if ue.contribution_after_ads is not None and ue.contribution_after_ads <= 0:
        knockouts.append(f"loses ${-ue.contribution_after_ads} per order at the assumed CPA ${ue.cpa}")

    breakdown: dict[str, dict] = {
        "unit_economics": {"score": round(_unit_score(ue.contribution_margin_pct, ue.break_even_roas), 1),
                           "evidence": "calculated", "source": "calculated"},
        "shipping_speed": {"score": _ship_score(inp.ship_days_max),
                           "evidence": f"max {inp.ship_days_max} days" if inp.ship_days_max else "unknown",
                           "source": "supplier" if inp.ship_days_max else "none"},
    }
    backed = 0.0
    judgement_weight = sum(WEIGHTS[k] for k in JUDGEMENT_CRITERIA)
    for k in JUDGEMENT_CRITERIA:
        ev = inp.criteria.get(k)
        if ev and ev.evidence.strip():
            s = max(0.0, min(10.0, float(ev.score)))
            breakdown[k] = {"score": s, "evidence": ev.evidence, "source": ev.source}
            if ev.source != "simulated":
                backed += WEIGHTS[k]
        else:
            breakdown[k] = {"score": UNKNOWN_SCORE, "evidence": "NO EVIDENCE", "source": "none"}

    total = sum(WEIGHTS[k] * breakdown[k]["score"] / 10 for k in WEIGHTS)
    if knockouts:
        total = min(total, KNOCKOUT_CAP)
    for k in breakdown:
        breakdown[k]["weight"] = WEIGHTS[k]

    return ScoreResult(total=round(total, 1), confidence=round(backed / judgement_weight, 2),
                       breakdown=breakdown, knockouts=knockouts, unit_economics=ue.as_dict())


def latest_score(db, product_id: int):
    """Latest persisted score, read from the DB (never from a possibly stale relationship list)."""
    from sqlalchemy import select
    from app.models import ProductScore
    return db.scalar(select(ProductScore).where(ProductScore.product_id == product_id)
                     .order_by(ProductScore.id.desc()).limit(1))
