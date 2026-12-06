"""Organic validation: pure decision logic + verified-purchase filtering.

Decision ladder (owner rules 2026-12-06):
  GREEN  >= 1 verified purchase OR >= 5 genuine started checkouts -> may request a paid test plan
  YELLOW period over, not green, and (traffic too low OR meaningful interest) -> one 7-day extension
  RED    period over, not green, adequate traffic, no meaningful interest; or extension over, not green
  PARKED extension over, not green, traffic STILL too low -> not proven bad, but no paid test and
         no further AI extension; owner decides (resolves 'never indefinite' vs 'RED needs adequate traffic')
Views, likes, saves and CTR are tracked and reported but never decide anything.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.testing.rules import RULES, Rules

TRACKED = ("views", "page_visits", "add_to_carts", "checkouts", "purchases", "engagement", "saves")


@dataclass(frozen=True)
class Totals:
    views: int = 0
    page_visits: int = 0          # genuine organic product-page sessions (bots excluded)
    add_to_carts: int = 0
    checkouts: int = 0            # started checkouts from genuine visitors
    purchases: int = 0            # VERIFIED customer purchases only
    engagement: int = 0
    saves: int = 0

    @property
    def ctr(self) -> float:
        return self.page_visits / self.views if self.views else 0.0


@dataclass(frozen=True)
class OrganicDecision:
    status: str      # continue | green | yellow | red | parked
    reasons: list[str]


def decide(t: Totals, original_posts: int, *, now: datetime, ends_at: datetime, extended: bool,
           r: Rules = RULES) -> OrganicDecision:
    if t.purchases >= r.green_min_purchases:
        return OrganicDecision("green", [f"{t.purchases} verified purchase(s)"])
    if t.checkouts >= r.green_min_checkouts:
        return OrganicDecision("green", [f"{t.checkouts} genuine started checkouts"])
    if now < ends_at:
        return OrganicDecision("continue", [f"period runs until {ends_at:%Y-%m-%d}; "
                                            f"{original_posts} original posts so far"])
    adequate = t.page_visits >= r.adequate_traffic_page_visits
    interest = (t.add_to_carts >= r.interest_min_add_to_carts or t.checkouts >= r.interest_min_checkouts)
    facts = (f"{t.page_visits} page visits (adequate = {r.adequate_traffic_page_visits}), "
             f"{t.add_to_carts} add-to-carts, {t.checkouts} checkouts, 0 purchases, {original_posts} original posts")
    posts_needed = r.organic_posts_target + (r.organic_extension_posts if extended else 0)
    under_posted = original_posts < posts_needed
    if extended:
        if not adequate:
            return OrganicDecision("parked", ["extension ended with traffic still too low to judge",
                                              facts] + (["posting target was missed"] if under_posted else []))
        return OrganicDecision("red", ["no green result after the extension", facts])
    if adequate and not interest and not under_posted:
        return OrganicDecision("red", ["adequate traffic without meaningful interest", facts])
    why = []
    if not adequate:
        why.append("traffic too low to make a reliable decision")
    if interest:
        why.append("meaningful interest but not yet green")
    if under_posted:
        why.append(f"only {original_posts}/{posts_needed} original posts published - the test was not run as planned")
    return OrganicDecision("yellow", why + [facts])


def extension_end(ends_at: datetime, r: Rules = RULES) -> datetime:
    return ends_at + timedelta(days=r.organic_extension_days)


# ---------- verified purchases ----------
def verified_organic_purchases(orders: list[dict]) -> tuple[int, list[str]]:
    """Count genuine, paid, organic-attributed orders from store order data.

    Expected keys (map Shopify fields onto these in the adapter):
      id, test, cancelled, financial_status, fraud_risk ('low'|'medium'|'high'),
      customer_email, line_items (tuple of sku), created_at (datetime), source ('organic'|'paid'|'direct'|...)
    Returns (count, list of exclusion reasons) so every exclusion is auditable.
    """
    count, excluded, seen = 0, [], {}
    for o in sorted(orders, key=lambda o: o["created_at"]):
        oid = o.get("id")
        if o.get("test"):
            excluded.append(f"{oid}: test order")
            continue
        if o.get("cancelled"):
            excluded.append(f"{oid}: cancelled")
            continue
        if o.get("financial_status") != "paid":
            excluded.append(f"{oid}: not paid ({o.get('financial_status')})")
            continue
        if o.get("fraud_risk") == "high":
            excluded.append(f"{oid}: high fraud risk")
            continue
        if o.get("source") != "organic":
            excluded.append(f"{oid}: not organic traffic ({o.get('source')})")
            continue
        key = ((o.get("customer_email") or "").strip().lower(), tuple(sorted(o.get("line_items", ()))))
        prev = seen.get(key)
        if prev and (o["created_at"] - prev) <= timedelta(hours=24):
            excluded.append(f"{oid}: duplicate of an order within 24h")
            continue
        seen[key] = o["created_at"]
        count += 1
    return count, excluded
