"""Organic validation: funnel diagnosis + decision ladder (owner rules 2026-12-06, revised).

Statuses
  yellow            inside the initial 14 days or the approved extension
  extension_review  day 14 reached, not green: system recommends; OWNER approves or declines the extension
  green             >= 1 verified purchase or >= 5 genuine started checkouts -> may PROPOSE a paid test
  red_recommended   after the extension, the funnel diagnosis says "bad product"; OWNER must confirm
  red               owner confirmed the product is bad
  parked            cannot be fairly judged (low exposure, untrusted traffic, or a marketing/store problem);
                    history kept, no ads, no further testing without owner approval

The diagnosis separates three things (owner principle):
  1. bad product                     -> only cause that can lead to RED
  2. good product, bad marketing     -> creative / CTA / product page / price / checkout problem
  3. not enough exposure             -> too few genuine product-page visits
Views, likes, comments, shares and saves are reported but never decide anything.
"""
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from app.testing.rules import RULES, Rules

COUNTED = ("views", "link_clicks", "raw_sessions", "bot_sessions", "duplicate_sessions",
           "internal_sessions", "add_to_carts", "checkouts", "purchases", "engagement", "saves")


@dataclass(frozen=True)
class Totals:
    views: int = 0
    link_clicks: int = 0
    raw_sessions: int = 0           # all product-page sessions attributed to organic links
    bot_sessions: int = 0
    duplicate_sessions: int = 0     # repeat sessions of the same visitor
    internal_sessions: int = 0      # our own / testing visits
    add_to_carts: int = 0           # genuine
    checkouts: int = 0              # genuine started checkouts
    purchases: int = 0              # VERIFIED customer purchases only
    engagement: int = 0
    saves: int = 0

    @property
    def excluded(self) -> int:
        return self.bot_sessions + self.duplicate_sessions + self.internal_sessions

    @property
    def page_visits(self) -> int:
        """Genuine unique visitors."""
        return max(0, self.raw_sessions - self.excluded)

    @property
    def excluded_share(self) -> float:
        return self.excluded / self.raw_sessions if self.raw_sessions else 0.0

    def rate(self, num: str, den: str) -> float:
        d = getattr(self, den)
        return getattr(self, num) / d if d else 0.0


@dataclass(frozen=True)
class Diagnosis:
    category: str           # insufficient_exposure | untrusted_traffic | marketing_or_store | bad_product
    findings: list[str] = field(default_factory=list)
    funnel: dict = field(default_factory=dict)


def has_interest(t: Totals, r: Rules = RULES) -> bool:
    return (t.add_to_carts >= r.interest_min_add_to_carts or t.checkouts >= r.interest_min_checkouts
            or t.purchases >= r.interest_min_purchases)


def diagnose(t: Totals, *, page_review_passed: bool, r: Rules = RULES) -> Diagnosis:
    f = {
        "views": t.views, "link_clicks": t.link_clicks,
        "click_rate_pct": round(t.rate("link_clicks", "views") * 100, 2),
        "genuine_visits": t.page_visits, "excluded_share_pct": round(t.excluded_share * 100, 1),
        "add_to_cart_rate_pct": round(t.add_to_carts / t.page_visits * 100, 2) if t.page_visits else 0.0,
        "checkout_rate_pct": round(t.checkouts / t.page_visits * 100, 2) if t.page_visits else 0.0,
        "add_to_carts": t.add_to_carts, "checkouts": t.checkouts, "purchases": t.purchases,
    }
    out: list[str] = []
    if t.raw_sessions and t.excluded_share > r.max_excluded_traffic_share:
        return Diagnosis("untrusted_traffic", [f"{f['excluded_share_pct']}% of sessions were bots/duplicates/"
                                               f"internal (> {r.max_excluded_traffic_share:.0%}); data not reliable"], f)
    if t.link_clicks and t.page_visits < 0.5 * t.link_clicks:
        out.append(f"only {t.page_visits} genuine visits from {t.link_clicks} link clicks: "
                   "check link/landing speed/tracking")
    if t.page_visits < r.adequate_traffic_page_visits:
        if t.views and f["click_rate_pct"] < 0.5:
            out.append(f"click rate {f['click_rate_pct']}% from {t.views} views: hooks/CTA not driving clicks "
                       "(marketing problem, product not judged)")
        out.append(f"{t.page_visits} genuine visits < {r.adequate_traffic_page_visits} needed to judge the product")
        return Diagnosis("insufficient_exposure", out, f)
    if has_interest(t, r):
        if t.checkouts and not t.purchases:
            out.append("checkouts started but none completed: shipping cost, trust, payment or checkout friction")
        elif t.add_to_carts and not t.checkouts:
            out.append("add-to-carts but no checkouts: price surprise, shipping cost or trust at cart")
        out.append("buyers show interest but do not convert enough: store/offer problem, not proven bad product")
        return Diagnosis("marketing_or_store", out, f)
    if not page_review_passed:
        out.append("product page quality review not passed/recorded: cannot rule out a page problem")
        return Diagnosis("marketing_or_store", out, f)
    out.append(f"{t.page_visits} genuine visitors to a reviewed product page produced "
               f"{t.add_to_carts} add-to-carts, {t.checkouts} checkouts, 0 purchases")
    return Diagnosis("bad_product", out, f)


@dataclass(frozen=True)
class OrganicDecision:
    status: str
    reasons: list[str]
    diagnosis: Diagnosis | None = None


def decide(t: Totals, original_posts: int, *, now: datetime, ends_at: datetime, extended: bool,
           page_review_passed: bool, r: Rules = RULES) -> OrganicDecision:
    if t.purchases >= r.green_min_purchases:
        return OrganicDecision("green", [f"{t.purchases} verified purchase(s)"])
    if t.checkouts >= r.green_min_checkouts:
        return OrganicDecision("green", [f"{t.checkouts} genuine started checkouts"])
    if now < ends_at:
        return OrganicDecision("yellow", [f"testing until {ends_at:%Y-%m-%d}; {original_posts} original posts"])
    dx = diagnose(t, page_review_passed=page_review_passed, r=r)
    posts_needed = r.organic_posts_target + (r.organic_extension_posts if extended else 0)
    notes = list(dx.findings)
    if original_posts < posts_needed:
        notes.append(f"only {original_posts}/{posts_needed} original posts published")
    if not extended:
        return OrganicDecision("extension_review",
                               [f"diagnosis: {dx.category}"] + notes + ["owner decides on the one 7-day extension"], dx)
    if dx.category == "bad_product" and original_posts >= posts_needed:
        return OrganicDecision("red_recommended", ["diagnosis: bad_product"] + notes +
                               ["owner confirmation required before RED"], dx)
    return OrganicDecision("parked", [f"diagnosis: {dx.category}"] + notes, dx)


def extension_end(ends_at: datetime, r: Rules = RULES) -> datetime:
    return ends_at + timedelta(days=r.organic_extension_days)


# ---------- verified purchases ----------
def verified_organic_purchases(orders: list[dict]) -> tuple[int, list[str]]:
    """Count genuine, paid, organic-attributed orders from store order data.

    Expected keys (the Shopify adapter maps onto these): id, test, cancelled, financial_status,
    fraud_risk ('low'|'medium'|'high'), customer_email, line_items (skus), created_at, source.
    Returns (count, exclusion reasons) so every exclusion is auditable.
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
