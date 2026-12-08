"""Owner spot-checks, evidence flags and the best-3 candidates view (owner launch plan 2026-12-08).
All supplier/product data here is SIMULATED test data."""
from datetime import UTC, datetime

import pytest

from app.customers.complaints import can_sell
from app.models import OrganicTest, Product, ProductScore, SupplierFinding, SupplierOffer, Supplier
from app.research.candidates import top_candidates
from app.suppliers import evidence as ev
from app.suppliers import service as sup
from app.suppliers.service import SupplierRiskError
from tests.conftest import add_findings, approve_supplier


def _product(db, name="Organizer", total=70.0, knockouts=()):
    p = Product(name=name, category="Home organization", suggested_price_cents=3999, is_simulated=True)
    db.add(p)
    db.flush()
    db.add(ProductScore(product_id=p.id, scoring_version="v1", total=total, confidence=0.5, knockouts=list(knockouts),
                        breakdown={"competition": {"score": 7, "evidence": "listed by 120 stores on CJ",
                                                   "source": "cj_api"}},
                        inputs={"unit_economics": {"gross_margin_pct": "55.0", "contribution_before_ads": "18.20",
                                                   "break_even_cpa": "18.20"}}))
    db.commit()
    return p


def _finding(db, p, item):
    return db.query(SupplierFinding).filter_by(product_id=p.id, item=item).order_by(SupplierFinding.id.desc()).first()


def test_failed_spot_check_invalidates_and_makes_supplier_insufficient(db):
    p = _product(db)
    assert approve_supplier(db, p).outcome == "acceptable"
    f = _finding(db, p, "product_order_count")
    a = sup.spot_check(db, f.id, passed=False, note="listing shows 85 orders, not 850")
    assert a.outcome == "insufficient"
    assert f.status == "invalidated" and f.spot_check == "failed"
    assert any("spot-check failed" in m for m in a.result["missing"])
    assert sup.launch_blocker(db, p.id)


def test_spot_check_failure_needs_a_reason_and_only_the_owner_records_it(db):
    p = _product(db)
    approve_supplier(db, p)
    f = _finding(db, p, "supplier_rating")
    with pytest.raises(SupplierRiskError, match="15\\+"):
        sup.spot_check(db, f.id, passed=False, note="wrong")
    with pytest.raises(SupplierRiskError, match="only the owner"):
        sup.spot_check(db, f.id, passed=True, note="", actor="agent:research")


def test_failure_pauses_a_product_that_is_being_tested(db):
    p = _product(db)
    approve_supplier(db, p)
    db.add(OrganicTest(product_id=p.id, rules_version="x", ends_at=datetime.now(UTC), status="running"))
    db.commit()
    assert can_sell(db, p.id)
    sup.spot_check(db, _finding(db, p, "supplier_rating").id, passed=False, note="profile shows 3.9, not 4.8")
    assert not can_sell(db, p.id)


def test_failure_on_a_product_not_yet_selling_does_not_pause(db):
    p = _product(db)
    approve_supplier(db, p)
    sup.spot_check(db, _finding(db, p, "supplier_rating").id, passed=False, note="profile shows 3.9, not 4.8")
    assert can_sell(db, p.id)


def test_first_product_needs_owner_spot_checks(db):
    p = _product(db)
    add_findings(db, p)
    sup.assess_from_findings(db, p, "test")
    assert "spot-check" in (sup.launch_blocker(db, p.id) or "")
    for f in db.query(SupplierFinding).filter_by(product_id=p.id).limit(3):
        sup.spot_check(db, f.id, passed=True, note="")
    assert not sup.launch_blocker(db, p.id)


def test_flags_catch_inconsistent_evidence(db):
    p = _product(db)
    add_findings(db, p, {"product_order_count": ("9,000", "9,000 orders of this item"), "reviews_analyzed": ("500", "read 500 recent reviews")})
    flags = ev.evidence_flags(sup.findings(db, p.id), datetime.now(UTC).date())
    assert any("exceed the supplier's store-wide total" in f for f in flags)
    assert any("reviews analysed but only" in f for f in flags)
    assert "do NOT prove" in ev.DISCLAIMER


def test_top_candidates_rank_acceptable_and_fast_first_and_skip_knockouts(db):
    s = Supplier(name="Test supplier", platform="cj")
    db.add(s)
    db.flush()
    fast, slow, dead = _product(db, "fast", 60), _product(db, "slow", 80), _product(db, "dead", 90, ["margin"])
    unvetted = _product(db, "unvetted", 95)
    for p, days in ((fast, 5), (slow, 12), (dead, 5), (unvetted, 4)):
        db.add(SupplierOffer(product_id=p.id, supplier_id=s.id, unit_cost_cents=900, shipping_to_us_cents=450,
                             ship_days_min=2, ship_days_max=days, ships_from="US", source_url="cj:pid=x"))
    db.commit()
    approve_supplier(db, fast)
    approve_supplier(db, slow)
    top = top_candidates(db)
    assert [c["product"].name for c in top] == ["fast", "slow", "unvetted"]
    c = top[0]
    assert c["cost_cents"] == 900 and c["shipping_cents"] == 450 and c["fast"]
    assert c["break_even_cpa"] == "18.20" and "120 stores" in c["competition"]
    assert top[2]["supplier_outcome"] == "not assessed"


# ---------- dashboard ----------
def test_products_page_shows_best_three(owner_client, db):
    p = _product(db, "Drawer divider")
    approve_supplier(db, p)
    page = owner_client.get("/products").text
    assert "Best 3 candidates" in page and "Drawer divider" in page and "$18.20" in page


def test_approval_screen_shows_sources_quotes_and_flags(owner_client, db):
    p = _product(db)
    add_findings(db, p, drop=("product_order_count",))
    a = sup.assess_from_findings(db, p, "test")
    sup.request_exception(db, a.id, "owner", "small test order first, refunds covered by reserve")
    page = owner_client.get("/approvals").text
    assert "Store rating 4.8 out of 5" in page and "https://" in page and "do NOT prove" in page


def test_console_limit_form(owner_client, db):
    from app.ai.budget import console_limit
    owner_client.post("/settings/ai-console", data={"method": "nonsense", "note": "x"})
    assert console_limit(db) is None
    owner_client.post("/settings/ai-console", data={"method": "prepaid_credits", "note": "loaded $20, reload off"})
    assert console_limit(db) is not None
    assert "Claude API second limit" in owner_client.get("/settings").text
