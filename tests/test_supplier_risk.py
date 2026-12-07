"""Supplier risk score + owner exception (owner rules 2026-12-07)."""
from datetime import date, timedelta

import pytest

from app.models import Product
from app.permissions import decide
from app.suppliers import service as sup
from app.suppliers.risk import SupplierEvidence, assess
from tests.conftest import GOOD_SUPPLIER

TODAY = date(2026, 12, 7)


def ev(**kw):
    return SupplierEvidence(**{**GOOD_SUPPLIER, "latest_review_date": TODAY - timedelta(days=5), **kw})


def test_good_supplier_is_acceptable():
    r = assess(ev(), TODAY)
    assert r.outcome == "acceptable" and r.points == 0 and not r.missing


@pytest.mark.parametrize("field,label", [("rating", "supplier rating"), ("total_orders", "total order history"),
                                         ("months_selling_this_product", "history selling")])
def test_missing_required_evidence_is_insufficient(field, label):
    r = assess(ev(**{field: None}), TODAY)
    assert r.outcome == "insufficient" and any(label in m for m in r.missing)


def test_missing_policies_and_sources_are_insufficient():
    r = assess(ev(refund_policy="", sources=[]), TODAY)
    assert r.outcome == "insufficient"
    assert "refund policy" in r.missing and "sources for the evidence" in r.missing


def test_where_available_items_can_be_explained_instead_of_blocking():
    r = assess(ev(response_rate_pct=None), TODAY)
    assert r.outcome == "insufficient"
    r = assess(ev(response_rate_pct=None, unavailable={"response_rate_pct": "CJ does not publish it"}), TODAY)
    assert r.outcome == "acceptable" and r.points == 5


@pytest.mark.parametrize("kw", [dict(rating=3.9), dict(reviews_analyzed=50, negative_quality_reviews=6),
                                dict(on_time_fulfillment_pct=80)])
def test_red_flags_are_concerning(kw):
    r = assess(ev(**kw), TODAY)
    assert r.outcome == "concerning" and any(f["red_flag"] for f in r.factors)


def test_many_small_risks_add_up_to_concerning():
    r = assess(ev(rating=4.3, total_orders=50, product_reviews_count=10,
                  latest_review_date=TODAY - timedelta(days=200)), TODAY)
    assert r.points == 10 + 15 + 10 + 10 and r.outcome == "concerning"


def test_every_factor_records_its_evidence():
    assert all(f["evidence"] for f in assess(ev(), TODAY).factors)


def _p(db):
    p = Product(name="x", category="Cleaning tools")
    db.add(p)
    db.commit()
    return p


def test_launch_blocked_until_acceptable_or_owner_exception(db):
    p = _p(db)
    assert "no supplier risk assessment" in sup.launch_blocker(db, p.id)
    a = sup.record_assessment(db, p, ev(rating=None), "agent:supplier_research", TODAY)
    assert "insufficient" in sup.launch_blocker(db, p.id) and "supplier rating" in sup.launch_blocker(db, p.id)
    with pytest.raises(sup.SupplierRiskError):
        sup.request_exception(db, a.id, "owner", "too short")
    appr = sup.request_exception(db, a.id, "owner", "Rating hidden on CJ but 3 years of steady reviews and sales")
    assert appr.status == "pending" and "pending" in sup.launch_blocker(db, p.id)
    decide(db, appr.id, True, "ok, accept the risk")
    assert sup.launch_blocker(db, p.id) is None


def test_rejected_exception_keeps_blocking(db):
    p = _p(db)
    a = sup.record_assessment(db, p, ev(rating=3.5), "owner", TODAY)
    appr = sup.request_exception(db, a.id, "owner", "I want to try anyway because the margin is great")
    decide(db, appr.id, False, "no")
    assert "rejected" in sup.launch_blocker(db, p.id)


def test_a_newer_assessment_replaces_the_old_one(db):
    p = _p(db)
    sup.record_assessment(db, p, ev(rating=None), "owner", TODAY)
    sup.record_assessment(db, p, ev(), "owner", TODAY)
    assert sup.launch_blocker(db, p.id) is None


def test_unknown_review_recency_costs_points():
    assert assess(ev(latest_review_date=None), TODAY).points == 5
