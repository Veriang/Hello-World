from decimal import Decimal as D

import pytest

from app.finance.unit_economics import UnitInputs, compute, price_for_target


def test_hand_calculated_example():
    # $29.99 price, $6.50 product, $4.20 shipping, 2.9%+0.30, 5% refunds, $12 CPA
    r = compute(UnitInputs(price=D("29.99"), product_cost=D("6.50"), shipping_cost=D("4.20"), cpa=D("12")))
    assert r.landed_cost == D("10.70")
    assert r.gross_profit == D("19.29")
    assert r.payment_fees == D("1.17")           # 29.99*0.029 + 0.30 = 1.1697
    assert r.expected_refund_loss == D("1.50")   # 29.99*0.05 = 1.4995
    # 19.29 - 1.1697 - 1.4995 = 16.6208
    assert r.contribution_before_ads == D("16.62")
    assert r.break_even_cpa == D("16.62")
    assert r.break_even_roas == D("1.80")        # 29.99 / 16.6208 = 1.804
    assert r.contribution_after_ads == D("4.62")
    assert r.profitable is True


def test_cpa_above_break_even_is_unprofitable():
    r = compute(UnitInputs(price=D("20"), product_cost=D("8"), shipping_cost=D("5"), cpa=D("10")))
    assert r.profitable is False
    assert r.contribution_after_ads < 0


def test_negative_contribution_has_no_break_even_roas():
    r = compute(UnitInputs(price=D("10"), product_cost=D("8"), shipping_cost=D("5")))
    assert r.break_even_roas is None


def test_price_for_target_round_trips():
    p = price_for_target(D("6.50"), D("4.20"), D("12"), target_margin=D("0.15"))
    r = compute(UnitInputs(price=p, product_cost=D("6.50"), shipping_cost=D("4.20"), cpa=D("12")))
    assert abs(r.contribution_margin_pct - D("15")) < D("0.1")


def test_rejects_bad_inputs():
    with pytest.raises(ValueError):
        UnitInputs(price=D("-1"), product_cost=D("1"), shipping_cost=D("1"))
    with pytest.raises(ValueError):
        UnitInputs(price=D("10"), product_cost=D("1"), shipping_cost=D("1"), refund_rate=D("1"))
