"""Owner organic-validation rules, 2026-12-06."""
from datetime import UTC, datetime, timedelta

import pytest

from app.models import Product, ProductScore
from app.organic import service as org
from app.organic.evaluate import Totals, decide, verified_organic_purchases

NOW = datetime(2027, 1, 20, tzinfo=UTC)
END = datetime(2027, 1, 15, tzinfo=UTC)   # period already over
LATER = datetime(2027, 2, 1, tzinfo=UTC)  # period still running


def d(t, posts=28, extended=False, now=NOW):
    return decide(t, posts, now=now, ends_at=END if now == NOW else LATER, extended=extended)


# ---- GREEN ----
def test_green_on_one_purchase_even_mid_period():
    assert d(Totals(page_visits=20, checkouts=1, purchases=1), now=datetime(2027, 1, 5, tzinfo=UTC)).status == "green"


def test_green_on_five_checkouts():
    assert d(Totals(page_visits=100, checkouts=5)).status == "green"


# ---- views/likes never decide ----
def test_huge_views_and_engagement_without_buying_is_not_green():
    r = d(Totals(views=2_000_000, engagement=90_000, saves=10_000, page_visits=400, add_to_carts=1))
    assert r.status == "red"


# ---- YELLOW ----
def test_yellow_when_traffic_too_low():
    r = d(Totals(views=3000, page_visits=60))
    assert r.status == "yellow" and "traffic too low" in r.reasons[0]


def test_yellow_when_meaningful_interest_despite_adequate_traffic():
    assert d(Totals(page_visits=400, add_to_carts=4, checkouts=2)).status == "yellow"


def test_yellow_when_posting_plan_not_followed():
    r = d(Totals(page_visits=400), posts=12)
    assert r.status == "yellow" and any("12/28" in x for x in r.reasons)


# ---- RED ----
def test_red_adequate_traffic_no_interest():
    assert d(Totals(page_visits=300, add_to_carts=1, checkouts=1)).status == "red"


def test_red_after_extension_with_adequate_traffic():
    assert d(Totals(page_visits=300, add_to_carts=6, checkouts=3), posts=42, extended=True).status == "red"


def test_parked_not_red_when_reach_still_too_low_after_extension():
    assert d(Totals(page_visits=90), posts=42, extended=True).status == "parked"


def test_continue_before_period_ends():
    assert d(Totals(page_visits=10), now=datetime(2027, 1, 5, tzinfo=UTC)).status == "continue"


# ---- verified purchases ----
def test_only_genuine_paid_organic_orders_count():
    base = dict(financial_status="paid", fraud_risk="low", source="organic", line_items=("A",))
    t0 = datetime(2027, 1, 3, tzinfo=UTC)
    orders = [
        dict(base, id=1, customer_email="a@x.com", created_at=t0),
        dict(base, id=2, customer_email="A@x.com ", created_at=t0 + timedelta(hours=2)),   # duplicate
        dict(base, id=3, customer_email="b@x.com", created_at=t0, test=True),
        dict(base, id=4, customer_email="c@x.com", created_at=t0, cancelled=True),
        dict(base, id=5, customer_email="d@x.com", created_at=t0, fraud_risk="high"),
        dict(base, id=6, customer_email="e@x.com", created_at=t0, source="paid"),
        dict(base, id=7, customer_email="f@x.com", created_at=t0, financial_status="pending"),
        dict(base, id=8, customer_email="a@x.com", created_at=t0 + timedelta(days=3)),     # real repeat buyer
    ]
    n, excluded = verified_organic_purchases(orders)
    assert n == 2 and len(excluded) == 6


# ---- database lifecycle ----
def _product(db, knockouts=()):
    p = Product(name="Organizer", category="home organization")
    db.add(p)
    db.flush()
    db.add(ProductScore(product_id=p.id, scoring_version="v1", total=70, confidence=0.3, breakdown={},
                        knockouts=list(knockouts), inputs={}))
    db.commit()
    db.refresh(p)
    return p


def test_cannot_start_organic_on_product_failing_economics(db):
    with pytest.raises(org.OrganicError, match="kill rules"):
        org.start(db, _product(db, knockouts=["break-even CPA $9 < $15"]))


def test_repeated_hook_is_not_counted_as_original(db):
    t = org.start(db, _product(db))
    org.add_post(db, t.id, hook="Your sink cabinet is a disaster", angle="problem", platforms=["tiktok"])
    org.add_post(db, t.id, hook="your sink  cabinet is a DISASTER", angle="problem", platforms=["instagram"])
    org.add_post(db, t.id, hook="Your sink cabinet is a disaster", angle="before_after", platforms=["youtube"])
    assert org.original_posts(db, t) == 2


def test_metrics_cumulative_per_platform_and_summed(db):
    t = org.start(db, _product(db))
    org.record_metrics(db, t.id, "tiktok", {"views": 1000, "page_visits": 40}, "Shopify UTM organic")
    org.record_metrics(db, t.id, "instagram", {"views": 500, "page_visits": 10}, "Shopify UTM organic")
    org.record_metrics(db, t.id, "tiktok", {"views": 1500, "page_visits": 55}, "Shopify UTM organic")
    assert org.totals(db, t).page_visits == 65 and org.totals(db, t).views == 2000
    with pytest.raises(org.OrganicError, match="cumulative"):
        org.record_metrics(db, t.id, "tiktok", {"views": 100}, "x")
    with pytest.raises(org.OrganicError, match="where the numbers"):
        org.record_metrics(db, t.id, "youtube", {"views": 1}, " ")


def test_extension_once_with_reason_then_final_decision(db):
    p = _product(db)
    t = org.start(db, p)
    org.record_metrics(db, t.id, "tiktok", {"views": 900, "page_visits": 50}, "Shopify UTM organic")
    org.evaluate(db, t.id, now=datetime.now(UTC) + timedelta(days=15))
    assert t.status == "yellow"
    with pytest.raises(org.OrganicError, match="documented reason"):
        org.extend(db, t.id, "low reach", actor="agent:ceo")
    org.extend(db, t.id, "Only 50 visits; best hook (before/after) found on day 12, needs more posts",
               actor="agent:ceo")
    assert t.status == "running" and t.extended
    org.record_metrics(db, t.id, "tiktok", {"views": 5000, "page_visits": 300}, "Shopify UTM organic")
    org.evaluate(db, t.id, now=datetime.now(UTC) + timedelta(days=30))
    assert t.status == "red" and p.status == "rejected"
    with pytest.raises(org.OrganicError):
        org.extend(db, t.id, "x" * 40, actor="owner")          # never indefinite
    with pytest.raises(org.OrganicError, match="rejected"):
        org.start(db, p)                                       # RED stays rejected


def test_green_unlocks_paid_plan_but_does_not_launch_anything(db):
    from app.models import Approval
    p = _product(db)
    t = org.start(db, p)
    org.record_metrics(db, t.id, "tiktok", {"page_visits": 80, "checkouts": 1, "purchases": 1}, "Shopify")
    org.evaluate(db, t.id)
    assert t.status == "green" and p.status == "shortlisted"
    assert db.query(Approval).count() == 0                      # nothing requested automatically
