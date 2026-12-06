"""CEO / orchestrator. Stage 1: deterministic daily brief from the database.
Stage 6 adds Claude-written reasoning on top of these same facts (facts first, prose second)."""
from sqlalchemy import select

from app import ledger
from app.agents.base import Agent, register
from app.models import AgentRun, Approval, Product, ProductScore


@register
class CEOAgent(Agent):
    name = "ceo"
    allowed_actions = frozenset({"report.generate", "recommendation.create", "issue.flag"})

    def daily_brief(self) -> dict:
        self.act("report.generate", {"report": "daily_brief"})
        with self.run("daily brief") as r:
            fin = ledger.summary(self.db)
            pending = self.db.scalars(select(Approval).where(Approval.status == "pending")).all()
            latest: dict[int, ProductScore] = {}
            for s in self.db.scalars(select(ProductScore).order_by(ProductScore.id.desc())):
                latest.setdefault(s.product_id, s)
            ranked = sorted(latest.values(), key=lambda s: s.total, reverse=True)
            top = []
            for s in ranked[:10]:
                p = self.db.get(Product, s.product_id)
                top.append({"product_id": p.id, "name": p.name, "score": s.total,
                            "confidence": s.confidence, "label": s.inputs.get("label"),
                            "simulated": p.is_simulated})
            errors = self.db.scalars(select(AgentRun).where(AgentRun.status == "error")
                                     .order_by(AgentRun.id.desc()).limit(5)).all()
            issues = []
            if fin["available"] < fin["budget_cap"] * 0.2:
                issues.append("Available capital below 20% of budget cap.")
            if any(t["simulated"] for t in top):
                issues.append("Shortlist contains SIMULATED products - not real opportunities.")
            if top and all(t["confidence"] < 0.6 for t in top):
                issues.append("No product has enough evidence to recommend a test yet.")
            brief = {"finance": fin, "pending_approvals": len(pending), "top_products": top,
                     "recent_errors": [f"{e.agent}: {e.error}" for e in errors], "issues": issues}
            r.result = {"top": len(top), "issues": len(issues)}
            return brief
