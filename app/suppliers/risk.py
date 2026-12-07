"""Supplier risk score (owner rules 2026-12-07, revised). Replaces physical inspection; reduces risk,
guarantees nothing.

PROVISIONAL AND UNVALIDATED: the 30-point threshold and every weight below are estimates, not a model
fitted to outcomes. They are shown as such everywhere. They are code constants: nothing in the system
(calibration, agents, API, dashboard) can change them; only an owner-approved code change can, and the
calibration report may only ever suggest TIGHTENING.

Outcomes (owner definitions):
  INSUFFICIENT  required evidence is missing or cannot be verified
  CONCERNING    evidence exists but indicates meaningful risk (a red flag, or total points > 30)
  ACCEPTABLE    evidence meets our minimum standards

Every factor is one of two kinds, shown separately:
  risk         evidence OF a problem (low rating, defect/damage reviews, late fulfillment, slow responses)
  uncertainty  thin evidence (few orders, short product history, few/old reviews, unavailable items).
               Uncertainty is weighted lower: a short history is not the same as a proven defect pattern.
"""
from dataclasses import dataclass, field
from datetime import date

ACCEPTABLE_MAX = 30          # PROVISIONAL, unvalidated
VALIDATION_STATUS = "provisional - not validated against customer outcomes"
SMALL_REVIEW_SAMPLE = 20     # below this, review-based shares are labelled 'small sample'

NEGATIVE_QUALITY_TOPICS = ("damage", "poor materials", "defect", "not as described")


@dataclass
class SupplierEvidence:
    supplier_name: str
    # Required
    rating: float | None = None                    # 0-5
    total_orders: int | None = None
    refund_policy: str = ""
    return_policy: str = ""
    dispute_policy: str = ""
    months_selling_this_product: float | None = None
    # Where available (None + note in `unavailable` = explicitly not available)
    product_reviews_count: int | None = None
    latest_review_date: date | None = None
    reviews_analyzed: int | None = None
    negative_quality_reviews: int | None = None    # mention damage / poor materials / defects / not as described
    response_rate_pct: float | None = None
    on_time_fulfillment_pct: float | None = None
    unavailable: dict[str, str] = field(default_factory=dict)   # field -> why it could not be obtained
    sources: list[str] = field(default_factory=list)            # where each fact came from (URLs, API)
    # item -> why it is missing (e.g. 'only inferred', 'CJ general policy, not this supplier')
    missing_reasons: dict[str, str] = field(default_factory=dict)


@dataclass
class RiskResult:
    outcome: str
    points: int
    factors: list[dict]
    missing: list[str]
    risk_points: int = 0
    uncertainty_points: int = 0
    reasons: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"outcome": self.outcome, "points": self.points, "risk_points": self.risk_points,
                "uncertainty_points": self.uncertainty_points, "threshold": ACCEPTABLE_MAX,
                "threshold_status": VALIDATION_STATUS, "factors": self.factors, "missing": self.missing,
                "reasons": self.reasons}


def assess(e: SupplierEvidence, today: date) -> RiskResult:
    factors: list[dict] = []
    missing: list[str] = []

    def add(name, kind, pts, evidence, red_flag=False):
        factors.append({"factor": name, "kind": kind, "points": pts, "evidence": evidence, "red_flag": red_flag})

    def miss(label, key):
        why = e.missing_reasons.get(key)
        missing.append(f"{label} ({why})" if why else label)

    # ---- required ----
    if e.rating is None:
        miss("supplier rating", "rating")
    elif e.rating < 4.0:
        add("rating", "risk", 30, f"{e.rating}/5", red_flag=True)
    elif e.rating < 4.5:
        add("rating", "risk", 10, f"{e.rating}/5")
    else:
        add("rating", "risk", 0, f"{e.rating}/5")

    if e.total_orders is None:
        miss("total order history", "total_orders")
    elif e.total_orders < 100:
        add("order history", "uncertainty", 10, f"{e.total_orders} orders (thin history)")
    elif e.total_orders < 1000:
        add("order history", "uncertainty", 5, f"{e.total_orders} orders")
    else:
        add("order history", "uncertainty", 0, f"{e.total_orders} orders")

    for key, label, text in (("refund_policy", "refund policy", e.refund_policy),
                             ("return_policy", "return policy", e.return_policy),
                             ("dispute_policy", "dispute policy", e.dispute_policy)):
        if len(text.strip()) < 10:
            miss(label, key)
        else:
            add(label, "risk", 0, text.strip()[:200])

    if e.months_selling_this_product is None:
        miss("history selling this specific product", "months_selling_this_product")
    elif e.months_selling_this_product < 3:
        add("product history", "uncertainty", 5,
            f"{e.months_selling_this_product} months selling this product (short history = more uncertainty)")
    else:
        add("product history", "uncertainty", 0, f"{e.months_selling_this_product} months selling this product")

    # ---- where available ----
    def unavailable_or_missing(fld, label):
        if fld in e.unavailable:
            add(label, "uncertainty", 5, f"not available: {e.unavailable[fld]}")
        else:
            why = e.missing_reasons.get(fld)
            missing.append(f"{label} (or a note on why it is unavailable)" + (f" - {why}" if why else ""))

    if e.product_reviews_count is None:
        unavailable_or_missing("product_reviews_count", "product reviews")
    else:
        pts = 10 if e.product_reviews_count < 20 else 0
        recency = ""
        if e.latest_review_date:
            age = (today - e.latest_review_date).days
            recency = f", latest {age} days ago"
            if age > 90:
                pts += 10
        elif e.product_reviews_count:
            recency, pts = ", latest review date unknown", pts + 5
        add("product reviews", "uncertainty", pts, f"{e.product_reviews_count} reviews{recency}")

    if e.reviews_analyzed is None or e.negative_quality_reviews is None:
        unavailable_or_missing("negative_quality_reviews", "negative quality reviews")
    elif e.reviews_analyzed > 0:
        share = e.negative_quality_reviews / e.reviews_analyzed
        small = " - SMALL SAMPLE, weak evidence" if e.reviews_analyzed < SMALL_REVIEW_SAMPLE else ""
        ev = (f"{e.negative_quality_reviews}/{e.reviews_analyzed} reviews ({share:.0%}) mention "
              + "/".join(NEGATIVE_QUALITY_TOPICS) + small)
        if share > 0.10:
            add("quality complaints", "risk", 30, ev, red_flag=True)
        elif share > 0.05:
            add("quality complaints", "risk", 15, ev)
        else:
            add("quality complaints", "risk", 0, ev)

    if e.response_rate_pct is None:
        unavailable_or_missing("response_rate_pct", "supplier response rate")
    else:
        add("response rate", "risk", 10 if e.response_rate_pct < 80 else 0, f"{e.response_rate_pct}%")

    if e.on_time_fulfillment_pct is None:
        unavailable_or_missing("on_time_fulfillment_pct", "fulfillment history")
    elif e.on_time_fulfillment_pct < 85:
        add("fulfillment", "risk", 25, f"{e.on_time_fulfillment_pct}% on time", red_flag=True)
    else:
        add("fulfillment", "risk", 15 if e.on_time_fulfillment_pct < 90 else 0,
            f"{e.on_time_fulfillment_pct}% on time")

    if not e.sources:
        missing.append("sources for the evidence")

    risk = sum(f["points"] for f in factors if f["kind"] == "risk")
    unc = sum(f["points"] for f in factors if f["kind"] == "uncertainty")
    points = risk + unc
    flags = [f["factor"] for f in factors if f["red_flag"]]
    reasons: list[str] = []
    if missing:
        outcome = "insufficient"
        reasons.append("required evidence missing or not verified: " + "; ".join(missing))
    elif flags or points > ACCEPTABLE_MAX:
        outcome = "concerning"
        if flags:
            reasons.append("red flag: " + ", ".join(flags))
        if points > ACCEPTABLE_MAX:
            reasons.append(f"{points} points > {ACCEPTABLE_MAX} (provisional threshold): "
                           f"{risk} from risk evidence, {unc} from uncertainty")
    else:
        outcome = "acceptable"
        reasons.append(f"all required evidence verified; {points} points <= {ACCEPTABLE_MAX} (provisional)")
    return RiskResult(outcome, points, factors, missing, risk, unc, reasons)
