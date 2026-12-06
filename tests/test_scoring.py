from decimal import Decimal as D

from app.finance.unit_economics import UnitInputs
from app.research.scoring import JUDGEMENT_CRITERIA, KNOCKOUT_CAP, Evidence, ScoreInput, score

GOOD_UNIT = UnitInputs(price=D("34.99"), product_cost=D("6"), shipping_cost=D("4"), cpa=D("12"))


def full_evidence(v=8.0, source="manual"):
    return {k: Evidence(v, f"evidence for {k}", source) for k in JUDGEMENT_CRITERIA}


def test_strong_product_with_evidence():
    r = score(ScoreInput("Cable organizer", "home", GOOD_UNIT, 7, full_evidence()))
    assert r.knockouts == []
    assert r.confidence == 1.0
    assert r.total > 75
    assert r.label == "strong candidate - validate"


def test_no_evidence_means_low_confidence_and_no_recommendation():
    r = score(ScoreInput("Cable organizer", "home", GOOD_UNIT, 7, {}))
    assert r.confidence == 0.0
    assert r.label == "insufficient evidence"


def test_simulated_evidence_does_not_count_as_confidence():
    r = score(ScoreInput("X", "home", GOOD_UNIT, 7, full_evidence(source="simulated")))
    assert r.confidence == 0.0


def test_prohibited_category_knocked_out():
    r = score(ScoreInput("Collagen supplement gummies", "health", GOOD_UNIT, 5, full_evidence(10)))
    assert r.knockouts and r.total <= KNOCKOUT_CAP and r.label == "rejected"


def test_low_break_even_cpa_knocked_out():
    # 35% margin before ads passes, but $7 break-even CPA cannot support real ad costs
    cheap = UnitInputs(price=D("19.99"), product_cost=D("6"), shipping_cost=D("5"), cpa=D("6"))
    r = score(ScoreInput("Gadget", "home", cheap, 7, full_evidence(10)))
    assert any("break-even CPA" in k for k in r.knockouts)


def test_margin_below_25_pct_before_ads_knocked_out():
    thin = UnitInputs(price=D("60"), product_cost=D("30"), shipping_cost=D("12"))
    r = score(ScoreInput("Gadget", "home", thin, 7, full_evidence(10)))
    assert any("before ads" in k for k in r.knockouts)


def test_loss_at_assumed_cpa_knocked_out():
    u = UnitInputs(price=D("34.99"), product_cost=D("6"), shipping_cost=D("4"), cpa=D("25"))
    r = score(ScoreInput("Gadget", "home", u, 7, full_evidence(10)))
    assert any("per order at the assumed CPA" in k for k in r.knockouts)


def test_slow_shipping_knocked_out():
    r = score(ScoreInput("Gadget", "home", GOOD_UNIT, 25, full_evidence(10)))
    assert any("shipping" in k for k in r.knockouts)


def test_trademark_flag_knocked_out():
    r = score(ScoreInput("Gadget", "home", GOOD_UNIT, 5, full_evidence(10), flags=["trademark_risk"]))
    assert r.label == "rejected"
