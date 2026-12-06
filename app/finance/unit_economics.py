"""Per-order unit economics. Pure functions, no I/O, all money in Decimal dollars.

Definitions (from the project spec):
  gross profit       = revenue - product cost - fulfillment (shipping) cost
  contribution       = revenue - all variable costs (product, shipping, payment fees,
                       expected refund losses, advertising cost per order)
  break-even CPA     = contribution before ads   (max you can pay per order and not lose money)
  break-even ROAS    = price / break-even CPA     (ad revenue per $1 ad spend needed to break even)

Refund model (conservative, dropshipping reality): when a refund is issued the product and
shipping cost are usually NOT recovered and processor fees are NOT returned, so the expected
loss per order = refund_rate * price.
"""
from dataclasses import asdict, dataclass
from decimal import ROUND_HALF_UP, Decimal

D = Decimal
CENT = D("0.01")


def _q(x: Decimal) -> Decimal:
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class UnitInputs:
    price: Decimal                      # what the customer pays for the product
    product_cost: Decimal               # supplier unit cost
    shipping_cost: Decimal              # supplier shipping to US customer
    shipping_charged: Decimal = D("0")  # what customer pays for shipping (0 = free shipping)
    payment_pct: Decimal = D("0.029")   # card processing % (verify against your actual plan)
    payment_fixed: Decimal = D("0.30")
    platform_pct: Decimal = D("0")      # extra % fees (e.g. third-party gateway surcharge)
    refund_rate: Decimal = D("0.05")    # expected share of orders refunded
    other_variable: Decimal = D("0")    # packaging inserts, apps billed per order, etc.
    cpa: Decimal | None = None          # expected ad cost per acquisition (order)

    def __post_init__(self):
        for name in ("price", "product_cost", "shipping_cost"):
            if getattr(self, name) < 0:
                raise ValueError(f"{name} must be >= 0")
        if not (D("0") <= self.refund_rate < D("1")):
            raise ValueError("refund_rate must be in [0, 1)")


@dataclass(frozen=True)
class UnitResult:
    revenue: Decimal
    landed_cost: Decimal
    gross_profit: Decimal
    gross_margin_pct: Decimal
    payment_fees: Decimal
    expected_refund_loss: Decimal
    contribution_before_ads: Decimal
    break_even_cpa: Decimal
    break_even_roas: Decimal | None     # None = never profitable at any ad spend
    cpa: Decimal | None
    contribution_after_ads: Decimal | None
    contribution_margin_pct: Decimal | None
    profitable: bool | None             # None = no CPA assumption given

    def as_dict(self) -> dict:
        return {k: (str(v) if isinstance(v, Decimal) else v) for k, v in asdict(self).items()}


def compute(i: UnitInputs) -> UnitResult:
    revenue = i.price + i.shipping_charged
    landed = i.product_cost + i.shipping_cost
    gross = revenue - landed
    fees = revenue * (i.payment_pct + i.platform_pct) + i.payment_fixed
    refund_loss = revenue * i.refund_rate
    contrib_pre = gross - fees - refund_loss - i.other_variable
    be_cpa = contrib_pre
    be_roas = (revenue / be_cpa) if be_cpa > 0 else None

    after = margin = prof = None
    if i.cpa is not None:
        after = contrib_pre - i.cpa
        margin = (after / revenue * 100) if revenue else D("0")
        prof = after > 0

    return UnitResult(
        revenue=_q(revenue), landed_cost=_q(landed), gross_profit=_q(gross),
        gross_margin_pct=_q(gross / revenue * 100) if revenue else D("0"),
        payment_fees=_q(fees), expected_refund_loss=_q(refund_loss),
        contribution_before_ads=_q(contrib_pre), break_even_cpa=_q(be_cpa),
        break_even_roas=_q(be_roas) if be_roas is not None else None,
        cpa=_q(i.cpa) if i.cpa is not None else None,
        contribution_after_ads=_q(after) if after is not None else None,
        contribution_margin_pct=_q(margin) if margin is not None else None,
        profitable=prof,
    )


def price_for_target(product_cost: Decimal, shipping_cost: Decimal, cpa: Decimal,
                     target_margin: Decimal = D("0.15"), payment_pct: Decimal = D("0.029"),
                     payment_fixed: Decimal = D("0.30"), refund_rate: Decimal = D("0.05")) -> Decimal:
    """Minimum price that leaves `target_margin` contribution after ads.
    price*(1 - pct - refund - target) = landed + fixed + cpa
    """
    denom = D("1") - payment_pct - refund_rate - target_margin
    if denom <= 0:
        raise ValueError("target margin + fees + refunds >= 100%; impossible")
    return _q((product_cost + shipping_cost + payment_fixed + cpa) / denom)
