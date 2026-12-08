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
CJ_URL = "https://cjdropshipping.com/pages/refund-policy"     # SIMULATED official-looking URL for tests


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
                                         ("product_orders", "orders of this specific product")])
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


def test_owner_example_store_orders_are_not_product_orders():
    # "800 orders" was the supplier's store-wide total; nothing documents orders of THIS product
    r = assess(ev(total_orders=800, product_orders=None, listing_age_months=2, product_reviews_count=12,
                  reviews_analyzed=12, negative_quality_reviews=1), TODAY)
    assert r.outcome == "insufficient" and any("orders of this specific product" in m for m in r.missing)


def test_owner_example_with_thin_product_history_shows_every_factor():
    r = assess(ev(total_orders=800, product_orders=40, listing_age_months=2, product_reviews_count=12,
                  reviews_analyzed=12, negative_quality_reviews=1), TODAY)
    assert r.outcome == "concerning"
    assert (r.risk_points, r.uncertainty_points) == (15, 25)
    assert any("SMALL SAMPLE" in f["evidence"] for f in r.factors)
    assert {f["factor"] for f in r.factors} >= {"order history", "product orders", "product reviews",
                                                 "quality complaints", "listing age"}
    assert next(f for f in r.factors if f["factor"] == "listing age")["points"] == 0   # context only


@pytest.mark.parametrize("kw,needle", [(dict(product_orders=29), "29 documented, minimum 30"),
                                       (dict(product_reviews_count=9), "9, minimum 10")])
def test_thin_product_history_is_insufficient_limited_not_concerning(kw, needle):
    r = assess(ev(**kw), TODAY)
    assert r.outcome == "insufficient" and not r.missing and any(needle in x for x in r.limited)
    assert any(x.startswith("LIMITED evidence") for x in r.reasons)


def test_short_history_weighs_less_than_a_defect_pattern():
    short = assess(ev(product_orders=40), TODAY)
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
    (dict(item="refund_policy", value="CJ refunds damaged", source_type="cj_official_policy", scope="supplier",
          source_url="https://cjdropshipping.com/policy", excerpt="CJ refunds damaged items " * 3),
     "not the supplier's"),
    (dict(item="refund_policy", value="CJ refunds damaged", source_type="cj_official_policy",
          scope="platform_general", excerpt="CJ refunds damaged items " * 3), "official https"),
    (dict(status="unavailable", note="no"), "where you searched"),
    (dict(status="inferred", note=""), "inference"),
])
def test_finding_provenance_rules(db, kw, msg):
    with pytest.raises(EvidenceError, match=msg):
        _f(db, _p(db), **kw)


def test_general_cj_policy_never_counts_as_the_suppliers_policy(db):
    p = _p(db)
    add_findings(db, p, overrides={"refund_policy": ("CJ refunds damaged items", "CJ will refund items damaged "
                                                     "in transit after a claim with photos", "platform_general",
                                                     "cj_official_policy", "verified", CJ_URL)})
    a = sup.assess_from_findings(db, p, "agent:supplier_research")
    assert a.outcome == "insufficient"
    assert any("refund policy: CJ general policy" in m for m in a.result["limited"])
    row = next(r for r in a.result["provenance"] if r["key"] == "refund_policy")
    assert row["counts"] is False and row["source_url"] == CJ_URL and row["accessed_on"]


def test_inferred_findings_never_satisfy_requirements(db):
    p = _p(db)
    add_findings(db, p, overrides={"supplier_total_orders": ("2500", "about 2500 sales estimated from reviews",
                                                             "supplier", "product_reviews", "inferred")})
    a = sup.assess_from_findings(db, p, "x")
    assert a.outcome == "insufficient" and any("only inferred" in m for m in a.result["limited"])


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
    rows = [r for r in a.result["provenance"] if r["finding_id"]]
    assert all(r["source_url"] and r["excerpt"] and r["accessed_on"] for r in rows)
    assert {r["scope"] for r in rows} == {"product", "supplier"}
    req = [r for r in a.result["provenance"] if r["required"]]
    assert len(req) == 6 and all(r["level"] == "verified" for r in req)


def test_latest_finding_per_item_wins(db):
    p = _p(db)
    add_findings(db, p)
    _f(db, p, value="3.6", excerpt="Store rating 3.6 / 5 (updated)", today=datetime.now(UTC).date(),
       accessed_on=datetime.now(UTC).date())
    a = sup.assess_from_findings(db, p, "x")
    assert a.outcome == "concerning" and a.evidence["rating"] == 3.6


# ---------- product sales evidence (owner 2026-12-08) ----------
def _levels(a):
    return {r["key"]: r for r in a.result["provenance"]}


@pytest.mark.parametrize("value,excerpt", [("29", "29 orders of this item"), ("12", "Sold 12 of this product")])
def test_fewer_than_30_product_orders_is_limited_evidence(db, value, excerpt):
    p = _p(db)
    a = approve_supplier(db, p, overrides={"product_order_count": (value, excerpt)})
    lv = _levels(a)["product_order_count"]
    assert a.outcome == "insufficient" and lv["level"] == "limited" and "minimum 30" in lv["why"]
    assert any("minimum 30" in x for x in a.result["limited"])


def test_unverifiable_product_orders_are_insufficient_never_estimated_from_listing_age(db):
    p = _p(db)
    sup.record_finding(db, p, item="product_order_count", source_type="cj_product_listing", accessed_on=TODAY,
                       scope="product", status="unavailable", actor="x", today=TODAY,
                       note="listing page shows no sales count; supplier did not answer")
    add_findings(db, p, drop=("product_order_count",))
    a = sup.assess_from_findings(db, p, "x")
    assert a.outcome == "insufficient" and _levels(a)["product_order_count"]["level"] == "none"
    assert _levels(a)["product_listed_since"]["hierarchy"].startswith("4 - listing age")
    assert a.evidence["product_orders"] is None and a.evidence["listing_age_months"] == 12.0


def test_store_wide_orders_can_never_stand_in_for_product_orders(db):
    p = _p(db)
    with pytest.raises(EvidenceError, match="product-specific"):
        _f(db, p, item="product_order_count", value="2500", excerpt="2,500 orders completed", scope="supplier")
    with pytest.raises(EvidenceError, match="store-wide figures"):
        _f(db, p, item="product_order_count", value="2500", excerpt="2,500 orders completed", scope="product")
    a = approve_supplier(db, p, overrides={"product_order_count": ("2,500", "2,500 orders shown on this item",
                                                                   "product", "cj_product_listing")})
    assert a.outcome == "insufficient" and "store-wide" in _levels(a)["product_order_count"]["why"]


def test_reviews_below_10_limited_but_genuinely_unavailable_reviews_only_add_uncertainty(db):
    p = _p(db)
    a = approve_supplier(db, p, overrides={"product_review_count": ("7", "7 reviews on this item")})
    assert a.outcome == "insufficient" and _levels(a)["product_review_count"]["level"] == "limited"
    p2 = _p(db, "y")
    sup.record_finding(db, p2, item="product_review_count", source_type="cj_product_listing", accessed_on=TODAY,
                       scope="product", status="unavailable", actor="x", today=TODAY,
                       note="this listing has reviews disabled; none published anywhere")
    a2 = approve_supplier(db, p2, drop=("product_review_count", "latest_review_date"))
    assert a2.outcome == "acceptable" and a2.result["uncertainty_points"] == 5


# ---------- filling every field is not evidence ----------
@pytest.mark.parametrize("kw,msg", [
    (dict(value="n/a", excerpt="rating: n/a on the page"), "placeholder"),
    (dict(item="refund_policy", value="Full refund policy", excerpt="unknown"), "placeholder"),
    (dict(value="4.8", excerpt="4.8"), "only repeats"),
    (dict(item="refund_policy", value="Full refund if damaged", excerpt="refunds: yes, full"), "policy wording"),
    (dict(item="product_listed_since", value="2099-01-01", excerpt="listed on 2099-01-01",
          scope="product", source_type="cj_product_listing"), "future"),
])
def test_fill_in_guards(db, kw, msg):
    with pytest.raises(EvidenceError, match=msg):
        _f(db, _p(db), **kw)


# ---------- when CJ's official policy counts (owner 2026-12-08) ----------
ROLE = ("cj_seller_fulfiller", "Sold and shipped by CJ: CJ is the seller of this item", "product",
        "cj_product_listing", "verified", "https://cjdropshipping.com/product/sim-123.html")
WHY = "CJ is the verified seller and fulfiller of this exact product, so CJ's refund terms govern its orders"


def _cj_refund(accessed=None):
    return ("CJ refunds damaged items", "CJ will refund items damaged in transit after a claim with photos",
            "product", "cj_official_policy", "verified", CJ_URL, accessed, WHY)


def test_cj_policy_counts_when_cj_verified_as_seller_and_policy_is_current(db):
    p = _p(db)
    today = datetime.now(UTC).date()
    a = approve_supplier(db, p, overrides={"fulfillment_role": ROLE, "refund_policy": _cj_refund(today)})
    lv = _levels(a)
    assert a.outcome == "acceptable" and lv["refund_policy"]["level"] == "verified"
    assert "CJ verified as seller/fulfiller" in lv["refund_policy"]["why"]
    assert lv["refund_policy"]["source_url"] == CJ_URL and lv["refund_policy"]["note"] == WHY


@pytest.mark.parametrize("role,needle", [("third_party_cj_fulfillment", "third-party supplier"),
                                         ("cj_marketplace_intermediary", "marketplace")])
def test_cj_policy_does_not_count_when_cj_is_not_the_seller(db, role, needle):
    p = _p(db)
    today = datetime.now(UTC).date()
    a = approve_supplier(db, p, overrides={"fulfillment_role": (role,) + ROLE[1:], "refund_policy": _cj_refund(today)})
    assert a.outcome == "insufficient" and needle in _levels(a)["refund_policy"]["why"]


def test_cj_policy_without_verified_role_or_stale_does_not_count(db):
    today = datetime.now(UTC).date()
    a = approve_supplier(db, _p(db), overrides={"refund_policy": _cj_refund(today)})
    assert "role for this product is not verified" in _levels(a)["refund_policy"]["why"]
    old = approve_supplier(db, _p(db, "z"), overrides={"fulfillment_role": ROLE,
                                                       "refund_policy": _cj_refund(today - timedelta(days=1))})
    # owner 2026-12-08: 'current' = re-checked during THIS assessment; yesterday's reading does not count
    assert old.outcome == "insufficient" and "not during this assessment" in _levels(old)["refund_policy"]["why"]


def test_cj_role_needs_an_official_source_and_policy_needs_applicability_note(db):
    p = _p(db)
    with pytest.raises(EvidenceError, match="official CJ source"):
        _f(db, p, item="fulfillment_role", value="cj_seller_fulfiller", scope="product",
           source_type="cj_product_listing", excerpt="Sold and shipped by CJ on a reseller blog")
    with pytest.raises(EvidenceError, match="why this CJ policy applies"):
        _f(db, p, item="refund_policy", value="CJ refunds damaged", scope="product", source_type="cj_official_policy",
           source_url=CJ_URL, excerpt="CJ will refund items damaged in transit after a claim", note="applies")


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
    assert "NO EVIDENCE for: supplier rating" in appr.reason and "accepts this uncertainty" in appr.reason
    decide(db, appr.id, True, "ok, accept the risk")
    assert sup.launch_blocker(db, p.id) is None


def test_exception_for_thin_product_history_states_the_uncertainty(db):
    p = _p(db)
    a = approve_supplier(db, p, overrides={"product_order_count": ("14", "14 sold of this item")})
    appr = sup.request_exception(db, a.id, "owner", "New product, strong supplier history; small first batch only")
    assert "LIMITED EVIDENCE" in appr.reason and "14 documented orders" in appr.reason
    assert appr.status == "pending"                     # explicit owner approval still required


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
