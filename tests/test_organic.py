"""Owner organic-validation rules (2026-12-06, revised)."""
from datetime import UTC, datetime, timedelta

import pytest

from app.models import Approval, Notification, Product, ProductScore
from app.organic import service as org
from app.organic.evaluate import Totals, decide, diagnose, verified_organic_purchases
from app.permissions import decide as owner_decide
from tests.conftest import hyp, ready_creative

END = datetime(2027, 1, 15, tzinfo=UTC)
AFTER = END + timedelta(days=1)


def tot(visits=0, **kw):
    """visits = genuine visitors (no exclusions) unless exclusions given."""
    return Totals(raw_sessions=visits + kw.pop("excl", 0), bot_sessions=kw.pop("bots", 0), **kw)


def dec(t, posts=28, extended=False, review=True, now=AFTER):
    return decide(t, posts, now=now, ends_at=END, extended=extended, page_review_passed=review)


# ---------- traffic quality ----------
def test_only_genuine_visitors_count():
    t = Totals(raw_sessions=400, bot_sessions=60, duplicate_sessions=50, internal_sessions=10)
    assert t.page_visits == 280 and round(t.excluded_share, 2) == 0.30


def test_suspicious_traffic_alone_is_not_a_rejection():
    # 40% excluded but no open investigation: genuine visitors are judged on their own merits
    t = Totals(raw_sessions=500, bot_sessions=200, add_to_carts=1)
    dx = diagnose(t, page_review_passed=True)
    assert dx.category != "traffic_under_investigation"
    assert any("suspicious" in f.lower() or "excluded" in f.lower() for f in dx.findings)


def test_open_traffic_investigation_blocks_red():
    t = Totals(raw_sessions=500, bot_sessions=200)
    r = decide(t, 42, now=AFTER, ends_at=END, extended=True, page_review_passed=True, traffic_flag_open=True)
    assert r.status == "parked" and r.diagnosis.category == "traffic_under_investigation"
    assert r.diagnosis.primary_issue == "traffic"


# ---------- GREEN ----------
def test_green_one_purchase_any_time():
    assert dec(tot(20, checkouts=1, purchases=1), now=END - timedelta(days=9)).status == "green"


def test_green_five_checkouts():
    assert dec(tot(100, checkouts=5)).status == "green"


# ---------- YELLOW = in progress ----------
def test_yellow_while_in_period():
    assert dec(tot(10), now=END - timedelta(days=1)).status == "yellow"


# ---------- extension is never automatic ----------
def test_day14_not_green_goes_to_owner_extension_review_even_if_product_looks_bad():
    r = dec(tot(400))
    assert r.status == "extension_review" and r.diagnosis.category == "bad_product"


# ---------- the three-way distinction ----------
def test_low_exposure_is_parked_not_red():
    r = dec(tot(120, views=50_000, link_clicks=150), posts=42, extended=True)
    assert r.status == "parked" and r.diagnosis.category == "insufficient_exposure"


def test_views_without_clicks_flagged_as_marketing_problem():
    dx = diagnose(tot(30, views=40_000, link_clicks=40), page_review_passed=True)
    assert any("hooks/CTA" in f for f in dx.findings)


def test_interest_without_conversion_is_marketing_or_store_not_red():
    r = dec(tot(300, add_to_carts=6, checkouts=2), posts=42, extended=True)
    assert r.status == "parked" and r.diagnosis.category == "marketing_or_store"


def test_no_red_without_passed_page_review():
    r = dec(tot(300), posts=42, extended=True, review=False)
    assert r.status == "parked" and r.diagnosis.category == "marketing_or_store"


def test_no_red_if_posting_plan_not_completed():
    assert dec(tot(300), posts=30, extended=True).status == "parked"


def test_bad_product_only_recommends_red():
    r = dec(tot(300, add_to_carts=1), posts=42, extended=True)
    assert r.status == "red_recommended" and r.diagnosis.category == "bad_product"


def test_250_visits_alone_does_not_decide():
    # adequate traffic but meaningful interest -> not RED
    assert dec(tot(250, add_to_carts=3), posts=42, extended=True).status == "parked"


def test_engagement_never_counts_as_intent():
    r = dec(tot(10, views=2_000_000, engagement=90_000, saves=10_000))
    assert r.status != "green"


# ---------- verified purchases ----------
def test_only_genuine_paid_organic_orders_count():
    base = dict(financial_status="paid", fraud_risk="low", source="organic", line_items=("A",))
    t0 = datetime(2027, 1, 3, tzinfo=UTC)
    orders = [
        dict(base, id=1, customer_email="a@x.com", created_at=t0),
        dict(base, id=2, customer_email="A@x.com ", created_at=t0 + timedelta(hours=2)),
        dict(base, id=3, customer_email="b@x.com", created_at=t0, test=True),
        dict(base, id=4, customer_email="c@x.com", created_at=t0, cancelled=True),
        dict(base, id=5, customer_email="d@x.com", created_at=t0, fraud_risk="high"),
        dict(base, id=6, customer_email="e@x.com", created_at=t0, source="paid"),
        dict(base, id=7, customer_email="f@x.com", created_at=t0, financial_status="pending"),
        dict(base, id=8, customer_email="a@x.com", created_at=t0 + timedelta(days=3)),
    ]
    n, excluded = verified_organic_purchases(orders)
    assert n == 2 and len(excluded) == 6


# ---------- database lifecycle ----------
REQ = ("supplier_reliability", "refund_risk")


def _product(db, name="Organizer", knockouts=(), evidence=REQ, supplier=True):
    from tests.conftest import approve_supplier
    p = Product(name=name, category="Home organization")
    db.add(p)
    db.flush()
    ev = {k: {"score": 7, "evidence": "supplier data", "source": "manual"} for k in evidence}
    db.add(ProductScore(product_id=p.id, scoring_version="v1", total=70, confidence=0.3, breakdown=ev,
                        knockouts=list(knockouts), inputs={}))
    db.commit()
    db.refresh(p)
    if supplier:
        approve_supplier(db, p)
    return p


def _start(db, p, **kw):
    t = org.start(db, p, **kw)
    ready_creative(db, t.id)
    return t


POST = dict(media_source="supplier_footage", license_ref="CJ product media, reseller use permitted",
            footage_accuracy_checked=True)


def test_cannot_start_on_product_failing_economics(db):
    with pytest.raises(org.OrganicError, match="kill rules"):
        org.start(db, _product(db, knockouts=["break-even CPA $9 < $15"]))


def test_only_one_active_product(db):
    org.start(db, _product(db, "a"))
    with pytest.raises(org.OrganicError, match="active organic"):
        org.start(db, _product(db, "b"))


def test_content_provenance_rules(db):
    t = _start(db, _product(db))
    with pytest.raises(org.OrganicError, match="licence"):
        org.add_post(db, t.id, hook="Fix your sink", **hyp("pipes"), platforms=["tiktok"],
                     media_source="licensed_stock", license_ref="")
    with pytest.raises(org.OrganicError, match="may not depict the product"):
        org.add_post(db, t.id, hook="Fix your sink", **hyp("demo"), platforms=["tiktok"],
                     media_source="ai_generated", license_ref="AI tool, commercial terms", ai_label_applied=True)
    with pytest.raises(org.OrganicError, match="label"):
        org.add_post(db, t.id, hook="Fix your sink", **hyp("frustration"), platforms=["tiktok"], depicts_product=False,
                     media_source="ai_generated", license_ref="AI tool, commercial terms")
    p = org.add_post(db, t.id, hook="Fix your sink", **hyp("frustration"), platforms=["tiktok"], depicts_product=False,
                     media_source="ai_generated", license_ref="AI tool, commercial terms", ai_label_applied=True)
    assert p.creative_code == f"o{t.id}-c{p.id}"


def test_repeated_hook_is_not_original(db):
    t = _start(db, _product(db))
    org.add_post(db, t.id, hook="Your sink cabinet is a disaster", **hyp("pipes"), platforms=["tiktok"], **POST)
    org.add_post(db, t.id, hook="your sink  cabinet is a DISASTER", **hyp("pipes"), platforms=["instagram"], **POST)
    org.add_post(db, t.id, hook="Your sink cabinet is a disaster", **hyp("objection"), platforms=["youtube"], **POST)
    assert org.original_posts(db, t) == 2


def test_tracking_url_per_creative(db):
    t = _start(db, _product(db))
    p = org.add_post(db, t.id, hook="Fix your sink", **hyp("demo"), platforms=["tiktok"], **POST)
    u = org.tracking_url("https://shop.example/products/x", "tiktok", t, p)
    assert "utm_source=tiktok" in u and "utm_medium=organic" in u and f"utm_content={p.creative_code}" in u
    assert "utm_content=bio" in org.tracking_url("https://shop.example/products/x?v=1", "instagram", t)
    with pytest.raises(org.OrganicError):
        org.tracking_url("http://shop.example/x", "tiktok", t)


def test_metrics_per_creative_and_platform(db):
    t = _start(db, _product(db))
    p = org.add_post(db, t.id, hook="Fix your sink", **hyp("demo"), platforms=["tiktok", "instagram"], **POST)
    org.record_metrics(db, t.id, "tiktok", {"views": 1000, "link_clicks": 50, "raw_sessions": 45, "bot_sessions": 5},
                       "Shopify UTM", post_id=p.id)
    org.record_metrics(db, t.id, "instagram", {"views": 500, "raw_sessions": 10}, "Shopify UTM", post_id=p.id)
    org.record_metrics(db, t.id, "tiktok", {"raw_sessions": 20}, "Shopify UTM (bio link)")
    tt = org.totals(db, t)
    assert tt.page_visits == 70 and tt.views == 1500
    with pytest.raises(org.OrganicError, match="cumulative"):
        org.record_metrics(db, t.id, "tiktok", {"views": 10}, "x", post_id=p.id)
    with pytest.raises(org.OrganicError, match="excluded"):
        org.record_metrics(db, t.id, "youtube", {"raw_sessions": 5, "bot_sessions": 9}, "x")


def test_extension_needs_owner_approval_then_red_needs_owner_confirmation(db):
    p = _product(db)
    t = _start(db, p)
    for i in range(42):
        org.add_post(db, t.id, hook=f"Hook number {i}", **hyp("demo"), platforms=["tiktok"], **POST)
    org.record_metrics(db, t.id, "tiktok", {"views": 9000, "link_clicks": 120, "raw_sessions": 100}, "Shopify")
    org.evaluate(db, t.id, now=datetime.now(UTC) + timedelta(days=15))
    assert t.status == "extension_review"
    appr = db.get(Approval, t.extension_approval_id)
    assert appr.action == "organic.extend" and appr.status == "pending"
    org.evaluate(db, t.id, now=datetime.now(UTC) + timedelta(days=40))
    assert t.status == "extension_review"                     # nothing happens without the owner
    owner_decide(db, appr.id, True)
    assert t.status == "yellow" and t.extended
    org.record_metrics(db, t.id, "tiktok", {"views": 30000, "link_clicks": 400, "raw_sessions": 320,
                                            "add_to_carts": 1}, "Shopify")
    org.record_page_review(db, t.id, list(org.PAGE_REVIEW_CHECKLIST), "reviewed on phone")
    org.evaluate(db, t.id, now=datetime.now(UTC) + timedelta(days=30))
    assert t.status == "red_recommended" and p.status == "testing"
    with pytest.raises(org.OrganicError, match="note"):
        org.confirm_red(db, t.id, True, "")
    org.confirm_red(db, t.id, True, "Agree: 320 real visitors, page fine, no intent")
    assert t.status == "red" and p.status == "rejected"


def test_declined_extension_parks_with_history_kept(db):
    p = _product(db)
    t = _start(db, p)
    org.record_metrics(db, t.id, "tiktok", {"views": 900, "raw_sessions": 50}, "Shopify")
    org.evaluate(db, t.id, now=datetime.now(UTC) + timedelta(days=15))
    owner_decide(db, t.extension_approval_id, False)
    assert t.status == "parked" and p.status == "parked"
    assert org.totals(db, t).page_visits == 50                   # history kept
    with pytest.raises(org.OrganicError, match="owner"):
        org.start(db, p, actor="agent:ceo")                      # AI can't re-test parked products
    org.start(db, p, actor="owner")


def test_green_does_not_request_or_spend_anything(db):
    p = _product(db)
    t = _start(db, p)
    org.record_metrics(db, t.id, "tiktok", {"raw_sessions": 80, "checkouts": 1, "purchases": 1}, "Shopify")
    org.evaluate(db, t.id)
    assert t.status == "green" and p.status == "shortlisted"
    assert db.query(Approval).count() == 0


def test_supplier_assessment_required_because_products_are_never_inspected(db):
    with pytest.raises(org.OrganicError, match="no supplier risk assessment"):
        org.start(db, _product(db, supplier=False))


def test_supplier_footage_must_be_checked_for_accuracy(db):
    t = _start(db, _product(db))
    with pytest.raises(org.OrganicError, match="accurately represents"):
        org.add_post(db, t.id, hook="Fix your sink", **hyp("demo"), platforms=["tiktok"],
                     media_source="supplier_footage", license_ref="CJ media")
    p = org.add_post(db, t.id, hook="Fix your sink", **hyp("demo"), platforms=["tiktok"], concept="tiny-apartment story",
                     **POST)
    assert p.footage_accuracy_checked and p.concept == "tiny-apartment story"


def test_traffic_over_30_percent_flags_and_notifies_but_resolves(db):
    t = _start(db, _product(db))
    org.record_metrics(db, t.id, "tiktok", {"raw_sessions": 100, "bot_sessions": 40}, "Shopify")
    db.refresh(t)
    assert t.traffic_flag_open
    assert db.query(Notification).filter(Notification.title.like("%traffic%")).count() == 1
    with pytest.raises(Exception):
        org.resolve_traffic_flag(db, t.id, "short", "owner")
    org.resolve_traffic_flag(db, t.id, "Bot spike from one referrer, excluded from counts", "owner")
    db.refresh(t)
    assert not t.traffic_flag_open and "referrer" in t.traffic_flag_note
    # same level after investigation: stays resolved; clearly worse: flagged again
    org.record_metrics(db, t.id, "tiktok", {"raw_sessions": 110, "bot_sessions": 44}, "Shopify")
    db.refresh(t)
    assert not t.traffic_flag_open
    org.record_metrics(db, t.id, "tiktok", {"raw_sessions": 120, "bot_sessions": 60}, "Shopify")
    db.refresh(t)
    assert t.traffic_flag_open


def test_parked_diagnosis_names_primary_issue(db):
    dx = diagnose(tot(300, add_to_carts=6, checkouts=2), page_review_passed=True)
    assert dx.primary_issue == "store_conversion" and dx.next_step
    dx = diagnose(tot(40, views=40_000, link_clicks=40), page_review_passed=True)
    assert dx.primary_issue == "creative"
