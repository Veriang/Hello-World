from decimal import Decimal

from app.agents.base import Agent, register
from app.models import Product, ProductScore
from app.research.scoring import Evidence, ScoreInput, score
from app.finance.unit_economics import UnitInputs


@register
class ProductResearchAgent(Agent):
    name = "product_research"
    allowed_actions = frozenset({"research.products", "research.trends", "finance.calculate",
                                 "report.generate", "recommendation.create"})

    def score_product(self, product: Product, *, unit: UnitInputs, ship_days_max: int | None,
                      criteria: dict[str, Evidence], flags: list[str] | None = None) -> ProductScore:
        self.act("research.products", {"product_id": product.id, "task": "score"})
        with self.run(f"score product #{product.id}") as r:
            res = score(ScoreInput(name=product.name, category=product.category, unit=unit,
                                   ship_days_max=ship_days_max, criteria=criteria, flags=flags or []))
            ps = ProductScore(
                product_id=product.id, scoring_version=res.version, total=res.total,
                confidence=res.confidence, breakdown=res.breakdown, knockouts=res.knockouts,
                inputs={"unit": {k: str(v) if isinstance(v, Decimal) else v
                                 for k, v in unit.__dict__.items()},
                        "ship_days_max": ship_days_max, "flags": flags or [],
                        "unit_economics": res.unit_economics, "label": res.label})
            self.db.add(ps)
            if res.knockouts and product.status == "candidate":
                product.status = "rejected"
            self.db.commit()
            r.result = {"score_id": ps.id, "total": res.total, "label": res.label}
            return ps
