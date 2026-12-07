"""Supplier risk score, sourced evidence, owner exceptions, calibration (owner rules 2026-12-07).
All supplier data here is SIMULATED test data."""
from datetime import UTC, date, datetime, timedelta

import pytest

from app.models import Complaint, Order, Product
from app.permissions import decide
from app.suppliers import calibration, risk
from app.suppliers import service as sup
from app.suppliers.evidence import EvidenceError
from app.suppliers.risk import SupplierEvidence, assess
from tests.conftest import GOOD_SUPPLIER, URL, add_findings, approve_supplier

TODAY = date(2026, 12, 7)


def ev(**kw):
    return SupplierEvidence(**{**GOOD_SUPPLIER, "latest_review_date": TODAY - timedelta(days=5), **kw})


# ---------- scoring ----------
def test_good_supplier_is_acceptable():
    r = assess(ev(), TODAY)
    assert r.outcome == "acceptable" and r.points == 0 and not r.missing


def test_threshold_is_labelled_provisional():
    d = assess(ev(), TODAY).as_dict()
    assert d["threshold"] == 30 and "provisional" in d["threshold_status"]


@pytest.mark.parametrize("field,label", [("rating", "supplier rating"), ("total_orders", "total order history"),
                                         ("months_selling_this_product", "history selling")])
def test_missing_required_evidence_is_insufficient(field, label):
    r = assess(ev(**{field: None}), TODAY)
    assert r.outcome == "insufficient" and any(label in m for m in r.missing)


def test_where_available_items_can_be_explained_instead_of_blocking():
    assert assess(ev(response_rate_pct=None), TODAY).outcome == "insufficient"
    r = assess(ev(response_rate_pct=None, unavailable={"response_rate_pct": "not published by CJ"}), TODAY)
    assert r.outcome == "acceptable" and r.points == 5 and r.uncertainty_points == 5


@pytest.mark.parametrize("kw", [dict(rating=3.9), dict(reviews_analyzed=50, negative_quality_reviews=6),
                                dict(on_time_fulfillment_pct=80)])
def test_red_flags_are_concerning(kw):
    r = assess(ev(**kw), TODAY)
    assert r.outcome == "concerning" and any(f["red_flag"] for f in r.factors)


def test_owner_example_stays_concerning_and_shows_every_factor():
    # 800 orders, 2 months selling this product, 12 reviews (1 mentions a quality problem)
    r = assess(ev(total_orders=800, months_selling_this_product=2, product_reviews_count=12,
                  reviews_analyzed=12, negative_quality_reviews=1), TODAY)
    assert r.outcome == "concerning"
    assert (r.risk_points, r.uncertainty_points) == (15, 20)
    assert any("SMALL SAMPLE" in f["evidence"] for f in r.factors)
    assert any("15 from risk evidence, 20 from uncertainty" in x for x in r.reasons)
    assert {f["factor"] for f in r.factors} >= {"order history", "product history", "product reviews",
                                                 "quality complaints"}


def test_short_history_weighs_less_than_a_defect_pattern():
    short = assess(ev(months_selling_this_product=1), TODAY)
    defects = assess(ev(reviews_analyzed=50, negative_quality_reviews=6), TODAY)
    assert short.points < defects.points and short.outcome == "acceptable" and defects.outcome == "concerning"


def test_thresholds_are_code_constants_nothing_can_loosen_them():
    import inspect
    src_risk, src_cal = inspect.getsource(risk), inspect.getsource(calibration)
    assert risk.ACCEPTABLE_MAX == 30
    assert "Session" not in src_risk and "SettingKV" not in src_risk          # not read from DB/settings
    assert "risk.ACCEPTABLE_MAX =" not in src_cal and "setattr" not in src_cal and ".add(" not in src_cal


# ---------- sourced findings ----------
def _p(db, name="x"):
    p = Product(name=name, category="Cleaning tools")
    db.add(p)
    db.commit()
    return p


def _f(db, p, **kw):
    base = dict(item="supplier_rating", value="4.8", source_url=URL, source_type="cj_supplier_profile",
                accessed_on=TODAY, excerpt="Store rating 4.8 / 5", scope="supplier", status="verified",
                actor="agent:supplier_research", today=TODAY)
    return sup.record_finding(db, p, **{**base, **kw})


@pytest.mark.parametrize("kw,msg", [
    (dict(source_type="ai_summary"), "never primary evidence"),
    (dict(source_url=""), "source URL"),
    (dict(accessed_on=None), "accessed"),
    (dict(accessed_on=TODAY + timedelta(days=1)), "future"),
    (dict(excerpt="short"), "exact evidence"),
    (dict(value="4.9"), "does not appear"),
    (dict(item="refund_policy", value="CJ refunds", source_type="cj_official_policy", scope="supplier",
          excerpt="CJ refunds damaged items"), "platform-wide"),
    (dict(status="unavailable", note="no"), "where you searched"),
    (dict(status="inferred", note=""), "inference"),
])
def test_finding_provenance_rules(db, kw, msg):
    with pytest.raises(EvidenceError, match=msg):
        _f(db, _p(db), **kw)


def test_general_cj_policy_never_counts_as_the_suppliers_policy(db):
    p = _p(db)
    add_findings(db, p, overrides={"refund_policy": ("CJ refunds damaged items", "CJ will refund items damaged "
                                                     "in transit", "platform_general", "cj_official_policy")})
    a = sup.assess_from_findings(db, p, "agent:supplier_research")
    assert a.outcome == "insufficient"
    assert any("refund policy (CJ general policy" in m for m in a.result["missing"])
    row = next(r for r in a.result["provenance"] if r["key"] == "refund_policy")
    assert row["counts"] is False and row["source_url"] == URL and row["accessed_on"]


def test_inferred_findings_never_satisfy_requirements(db):
    p = _p(db)
    add_findings(db, p, overrides={"supplier_total_orders": ("2500", "about 2500 sales estimated from reviews",
                                                             "supplier", "product_reviews", "inferred")})
    a = sup.assess_from_findings(db, p, "x")
    assert a.outcome == "insufficient" and any("only inferred" in m for m in a.result["missing"])


def test_unverifiable_required_item_marked_unavailable_is_insufficient(db):
    p = _p(db)
    sup.record_finding(db, p, item="dispute_policy", source_type="cj_supplier_profile", accessed_on=TODAY,
                       scope="supplier", status="unavailable", actor="x", today=TODAY,
                       note="searched supplier profile and CJ help centre: no seller-specific dispute terms")
    add_findings(db, p, drop=("dispute_policy",))
    a = sup.assess_from_findings(db, p, "x")
    assert a.outcome == "insufficient" and any("dispute policy (unavailable" in m for m in a.result["missing"])


def test_fully_sourced_findings_are_acceptable_and_every_source_kept(db):
    p = _p(db)
    a = approve_supplier(db, p)
    assert a.outcome == "acceptable"
    assert all(r["source_url"] and r["excerpt"] and r["accessed_on"] for r in a.result["provenance"])
    assert {r["scope"] for r in a.result["provenance"]} == {"product", "supplier"}


def test_latest_finding_per_item_wins(db):
    p = _p(db)
    add_findings(db, p)
    _f(db, p, value="3.6", excerpt="Store rating 3.6 / 5 (updated)", today=datetime.now(UTC).date(),
       accessed_on=datetime.now(UTC).date())
    a = sup.assess_from_findings(db, p, "x")
    assert a.outcome == "concerning" and a.evidence["rating"] == 3.6


# ---------- launch gate & exceptions ----------
def test_launch_blocked_until_acceptable_or_owner_exception(db):
    p = _p(db)
    assert "no supplier risk assessment" in sup.launch_blocker(db, p.id)
    a = approve_supplier(db, p, drop=("supplier_rating",))
    assert "insufficient" in sup.launch_blocker(db, p.id) and "supplier rating" in sup.launch_blocker(db, p.id)
    with pytest.raises(sup.SupplierRiskError):
        sup.request_exception(db, a.id, "owner", "too short")
    appr = sup.request_exception(db, a.id, "owner", "Rating hidden on CJ but 3 years of steady reviews and sales")
    assert appr.status == "pending" and "pending" in sup.launch_blocker(db, p.id)
    decide(db, appr.id, True, "ok, accept the risk")
    assert sup.launch_blocker(db, p.id) is None


def test_rejected_exception_keeps_blocking(db):
    p = _p(db)
    a = approve_supplier(db, p, overrides={"supplier_rating": ("3.5", "Store rating 3.5 / 5")})
    appr = sup.request_exception(db, a.id, "owner", "I want to try anyway because the margin is great")
    decide(db, appr.id, False, "no")
    assert "rejected" in sup.launch_blocker(db, p.id)


# ---------- calibration: learn, but only ever suggest tightening ----------
def test_calibration_flags_acceptable_supplier_with_bad_outcomes_and_changes_nothing(db):
    p = _p(db)
    approve_supplier(db, p)
    t0 = datetime(2027, 1, 1, tzinfo=UTC)
    for i in range(20):
        o = Order(product_id=p.id, external_id=f"c{i}", delivered_at=t0 + timedelta(days=i))
        db.add(o)
        db.flush()
        if i % 6 == 0:
            db.add(Complaint(product_id=p.id, order_id=o.id, category="damage", recorded_by="x"))
    db.commit()
    rep = calibration.report(db)
    assert rep["products"][0]["quality_complaint_rate"] == 0.2 and rep["products"][0]["enough_data"]
    assert rep["suggestions"] and "TIGHTENING" in rep["suggestions"][0]
    assert risk.ACCEPTABLE_MAX == 30 and "nothing is changed automatically" in rep["policy"]
