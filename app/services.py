"""Shared operations used by both the JSON API and the dashboard."""
from decimal import Decimal, InvalidOperation

from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app import audit
from app.agents.research import ProductResearchAgent
from app.finance.unit_economics import UnitInputs
from app.models import Product, ProductScore
from app.research.scoring import JUDGEMENT_CRITERIA, Evidence


class CriterionIn(BaseModel):
    score: float = Field(ge=0, le=10)
    evidence: str = ""
    source: str = "manual"


class ProductIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    category: str = ""
    description: str = ""
    is_simulated: bool = False
    data_source: str = "manual"
    price: Decimal = Field(ge=0)
    product_cost: Decimal = Field(ge=0)
    shipping_cost: Decimal = Field(ge=0)
    refund_rate: Decimal = Field(default=Decimal("0.05"), ge=0, lt=1)
    cpa: Decimal | None = Field(default=None, ge=0)
    ship_days_max: int | None = Field(default=None, ge=0, le=90)
    criteria: dict[str, CriterionIn] = {}
    flags: list[str] = []

    @field_validator("criteria")
    @classmethod
    def known_criteria(cls, v):
        bad = set(v) - set(JUDGEMENT_CRITERIA)
        if bad:
            raise ValueError(f"unknown criteria: {sorted(bad)}")
        return v


def create_and_score(db: Session, data: ProductIn) -> tuple[Product, ProductScore]:
    p = Product(name=data.name, category=data.category, description=data.description,
                is_simulated=data.is_simulated,
                data_source="simulated" if data.is_simulated else data.data_source,
                suggested_price_cents=int(data.price * 100))
    db.add(p)
    db.flush()
    audit.record(db, "owner", "product.created", "recorded", product_id=p.id,
                 simulated=data.is_simulated)
    db.commit()
    src = "simulated" if data.is_simulated else None
    crit = {k: Evidence(c.score, c.evidence, src or c.source) for k, c in data.criteria.items()}
    unit = UnitInputs(price=data.price, product_cost=data.product_cost,
                      shipping_cost=data.shipping_cost, refund_rate=data.refund_rate, cpa=data.cpa)
    s = ProductResearchAgent(db).score_product(p, unit=unit, ship_days_max=data.ship_days_max,
                                               criteria=crit, flags=data.flags)
    return p, s


def dec(v: str | None, default: str | None = None) -> Decimal | None:
    if v is None or str(v).strip() == "":
        return Decimal(default) if default is not None else None
    try:
        return Decimal(str(v).strip())
    except InvalidOperation as e:
        raise ValueError(f"not a number: {v!r}") from e
