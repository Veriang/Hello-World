import os

os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["SECRET_KEY"] = "test-secret-key-not-for-production"
os.environ["AUTO_MIGRATE"] = "false"
os.environ["BUDGET_CAP_CENTS"] = "50000"

import pytest  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.auth import hash_password  # noqa: E402

PW = "correct horse battery staple"
os.environ["OWNER_PASSWORD_HASH"] = hash_password(PW)

from app import db as dbmod  # noqa: E402
from app.db import Base  # noqa: E402


@pytest.fixture
def db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    S = sessionmaker(bind=eng, expire_on_commit=False)
    s = S()
    yield s
    s.close()


@pytest.fixture
def client(db):
    from app import auth
    auth._failures.clear()
    from fastapi.testclient import TestClient
    from app.main import create_app
    app = create_app()
    app.dependency_overrides[dbmod.get_db] = lambda: db
    with TestClient(app) as c:
        yield c


@pytest.fixture
def owner_client(client):
    r = client.post("/login", data={"password": PW}, follow_redirects=False)
    assert r.status_code == 303
    return client


GOOD_SUPPLIER = dict(supplier_name="Test supplier", rating=4.8, total_orders=2500, refund_policy="30-day refund",
                     return_policy="30-day returns", dispute_policy="platform dispute", product_orders=850,
                     listing_age_months=12,
                     product_reviews_count=120, reviews_analyzed=50, negative_quality_reviews=1,
                     response_rate_pct=95, on_time_fulfillment_pct=96, sources=["test fixture (SIMULATED)"])

URL = "https://example.test/supplier-page"   # SIMULATED source for tests only


def good_findings(today):
    from datetime import timedelta
    return {
        "supplier_rating": ("4.8", "Store rating 4.8 out of 5", "supplier", "cj_supplier_profile"),
        "supplier_total_orders": ("2,500", "2,500 orders completed", "supplier", "cj_supplier_profile"),
        "product_order_count": ("850", "850 orders of this item", "product", "cj_product_listing"),
        "refund_policy": ("Full refund if damaged", "This seller refunds in full if the item arrives damaged",
                          "supplier", "cj_supplier_profile"),
        "return_policy": ("30-day returns", "This seller accepts returns within 30 days", "supplier",
                          "cj_supplier_profile"),
        "dispute_policy": ("Disputes via platform", "Disputes with this seller are handled within 7 days",
                           "supplier", "cj_supplier_profile"),
        "product_listed_since": ((today - timedelta(days=365)).isoformat(), "Listed since last year on this page",
                                 "product", "cj_product_listing"),
        "product_review_count": ("120", "120 reviews", "product", "product_reviews"),
        "latest_review_date": ((today - timedelta(days=5)).isoformat(), "newest review five days ago", "product",
                               "product_reviews"),
        "reviews_analyzed": ("50", "read 50 most recent reviews", "product", "product_reviews"),
        "negative_quality_reviews": ("1", "1 review: 'zip broke after a week'", "product", "product_reviews"),
        "response_rate_pct": ("95", "Response rate 95%", "supplier", "cj_supplier_profile"),
        "on_time_fulfillment_pct": ("96", "On-time shipping 96%", "supplier", "cj_supplier_profile"),
    }


def add_findings(db, product, overrides=None, drop=(), today=None):
    """SIMULATED sourced findings for tests.
    overrides: item -> (value, excerpt[, scope, source_type, status, url, accessed_on, note])."""
    from datetime import UTC, datetime

    from app.suppliers.service import record_finding
    today = today or datetime.now(UTC).date()
    data = good_findings(today)
    for k, v in (overrides or {}).items():
        data[k] = tuple(v) + data[k][len(v):] if k in data else v
    for item, v in data.items():
        if item in drop:
            continue
        value, excerpt, scope, stype = v[:4]
        status = v[4] if len(v) > 4 else "verified"
        url = v[5] if len(v) > 5 else URL
        accessed = v[6] if len(v) > 6 else today
        note = v[7] if len(v) > 7 else "test fixture - SIMULATED data"
        record_finding(db, product, item=item, value=value, source_url=url, source_type=stype, accessed_on=accessed,
                       excerpt=excerpt, scope=scope, status=status, note=note,
                       supplier_name="Test supplier", actor="test", today=today)


def approve_supplier(db, product, overrides=None, drop=()):
    """Record sourced findings + an assessment (SIMULATED test data)."""
    from app.models import SupplierFinding
    from app.suppliers.service import assess_from_findings
    add_findings(db, product, overrides, drop)
    # SIMULATED owner spot-check (the first-product rule needs 3 confirmed findings)
    for f in db.query(SupplierFinding).filter_by(product_id=product.id).limit(3):
        f.spot_check = "passed"
    db.commit()
    return assess_from_findings(db, product, "test")


def research_items():
    """A valid creative research brief (SIMULATED test data)."""
    d = "2026-12-01"
    it = []
    for i, kind in enumerate(("same_product_video", "similar_product_video", "hook_pattern")):
        it.append({"section": "competitor_content", "kind": kind, "source_url": f"https://video.test/{i}",
                   "accessed_on": d, "source_type": "competitor_video", "platform": "tiktok",
                   "collection_method": "manual_permitted", "product_or_category": "under-sink organizer",
                   "observation": f"Competitor video {i} opens on a messy cabinet, 40k views",
                   "their_hook": "Stop living with a messy sink cabinet" if i == 0 else ""})
    for kind in ("negative_review", "pre_purchase_question", "purchase_hesitation"):
        it.append({"section": "customer_language", "kind": kind, "source_url": "https://reviews.test/x",
                   "accessed_on": d, "source_type": "product_reviews", "platform": "retailer site",
                   "collection_method": "manual_permitted", "product_or_category": "under-sink organizer",
                   "observation": f"Customers say: {kind} about fitting around pipes", "quote": "will it fit my pipes?"})
    for kind in ("problem_solved", "unexpected_use", "functional_demo"):
        it.append({"section": "use_cases", "kind": kind, "source_url": "https://listing.test/p", "accessed_on": d,
                   "source_type": "cj_product_listing", "observation": f"Listing shows {kind} with adjustable shelves"})
    for kind, der in (("competitor_gap", [0, 1]), ("differentiator", [6, 7]), ("objection", [4])):
        it.append({"section": "positioning", "kind": kind, "derived_from": der,
                   "observation": f"Analysis: {kind} - nobody shows it fitting around pipes"})
    return it


HYPS = {
    "pipes": ("problem_solution", "Showing it fit around pipes answers the top pre-purchase question"),
    "frustration": ("common_frustration", "Renters hate wasted cabinet space and will relate to the chaos"),
    "demo": ("educational_demo", "A 10-second install demo removes doubt about difficulty"),
    "objection": ("objection_handling", "Addressing 'will it fit' directly lowers hesitation at the cart"),
}


def strategy_hypotheses():
    return [{"key": k, "angle": a, "hook_idea": f"hook for {k}", "hypothesis": h, "audience": "renters 25-40",
             "emotion": "relief", "cta": "tap the link", "evidence": [4, 9]} for k, (a, h) in HYPS.items()]


DISCLOSURES = [{"source": "competitor_comment",
                "reason": "no official API access or licensed tool yet; comments not collected (SIMULATED)"}]


def ready_creative(db, test_id):
    from app.organic import creative
    creative.submit_research(db, test_id, research_items(), "test", DISCLOSURES)
    creative.submit_strategy(db, test_id, strategy_hypotheses(), "test")


def hyp(key="pipes"):
    """Post kwargs for a video testing strategy hypothesis `key`."""
    angle, h = HYPS[key]
    return dict(angle=angle, hypothesis_key=key, hypothesis=h, target_audience="renters 25-40",
                intended_emotion="relief", call_to_action="tap the link to see sizes")


def activate(db):
    from app.activation import REVIEW_ITEMS, set_active
    set_active(db, True, list(REVIEW_ITEMS), "test")
