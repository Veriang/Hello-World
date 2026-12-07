"""Supplier risk score (owner rules 2026-12-07). Replaces physical inspection; reduces risk, guarantees nothing.

Score = risk points (0 = no identified risk; higher = riskier). Every factor records the evidence behind it.
Outcomes:
  acceptable    sufficient evidence, no concerning factor, points <= ACCEPTABLE_MAX
  insufficient  a REQUIRED item is missing -> cannot launch without an owner-approved exception
  concerning    a red-flag factor or points > ACCEPTABLE_MAX -> cannot launch without an owner-approved exception
"Where available" items (product reviews, response rate, fulfillment history) may be marked unavailable
with a note; that adds a small uncertainty penalty instead of blocking.
"""
from dataclasses import dataclass, field
from datetime import date

ACCEPTABLE_MAX = 30          # PROPOSED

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


@dataclass
class RiskResult:
    outcome: str
    points: int
    factors: list[dict]
    missing: list[str]

    def as_dict(self) -> dict:
        return {"outcome": self.outcome, "points": self.points, "factors": self.factors, "missing": self.missing}


def assess(e: SupplierEvidence, today: date) -> RiskResult:
    factors: list[dict] = []
    missing: list[str] = []

    def add(name, pts, evidence, red_flag=False):
        factors.append({"factor": name, "points": pts, "evidence": evidence, "red_flag": red_flag})

    # ---- required ----
    if e.rating is None:
        missing.append("supplier rating")
    elif e.rating < 4.0:
        add("rating", 30, f"{e.rating}/5", red_flag=True)
    elif e.rating < 4.5:
        add("rating", 10, f"{e.rating}/5")
    else:
        add("rating", 0, f"{e.rating}/5")

    if e.total_orders is None:
        missing.append("total order history")
    elif e.total_orders < 100:
        add("order history", 15, f"{e.total_orders} orders")
    elif e.total_orders < 1000:
        add("order history", 5, f"{e.total_orders} orders")
    else:
        add("order history", 0, f"{e.total_orders} orders")

    for label, text in (("refund policy", e.refund_policy), ("return policy", e.return_policy),
                        ("dispute policy", e.dispute_policy)):
        if len(text.strip()) < 10:
            missing.append(label)
        else:
            add(label, 0, text.strip()[:200])

    if e.months_selling_this_product is None:
        missing.append("history selling this specific product")
    elif e.months_selling_this_product < 3:
        add("product history", 10, f"{e.months_selling_this_product} months selling this product")
    else:
        add("product history", 0, f"{e.months_selling_this_product} months selling this product")

    # ---- where available ----
    def unavailable_or_missing(fld, label):
        if fld in e.unavailable:
            add(label, 5, f"not available: {e.unavailable[fld]}")
        else:
            missing.append(f"{label} (or a note on why it is unavailable)")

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
        add("product reviews", pts, f"{e.product_reviews_count} reviews{recency}")

    if e.reviews_analyzed is None or e.negative_quality_reviews is None:
        unavailable_or_missing("negative_quality_reviews", "negative quality reviews")
    elif e.reviews_analyzed > 0:
        share = e.negative_quality_reviews / e.reviews_analyzed
        ev = (f"{e.negative_quality_reviews}/{e.reviews_analyzed} reviews ({share:.0%}) mention "
              + "/".join(NEGATIVE_QUALITY_TOPICS))
        if share > 0.10:
            add("quality complaints", 30, ev, red_flag=True)
        elif share > 0.05:
            add("quality complaints", 15, ev)
        else:
            add("quality complaints", 0, ev)

    if e.response_rate_pct is None:
        unavailable_or_missing("response_rate_pct", "supplier response rate")
    else:
        add("response rate", 10 if e.response_rate_pct < 80 else 0, f"{e.response_rate_pct}%")

    if e.on_time_fulfillment_pct is None:
        unavailable_or_missing("on_time_fulfillment_pct", "fulfillment history")
    elif e.on_time_fulfillment_pct < 85:
        add("fulfillment", 25, f"{e.on_time_fulfillment_pct}% on time", red_flag=True)
    else:
        add("fulfillment", 15 if e.on_time_fulfillment_pct < 90 else 0, f"{e.on_time_fulfillment_pct}% on time")

    if not e.sources:
        missing.append("sources for the evidence")

    points = sum(f["points"] for f in factors)
    if missing:
        outcome = "insufficient"
    elif any(f["red_flag"] for f in factors) or points > ACCEPTABLE_MAX:
        outcome = "concerning"
    else:
        outcome = "acceptable"
    return RiskResult(outcome, points, factors, missing)
