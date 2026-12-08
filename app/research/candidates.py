"""Best candidates for the owner's decision (owner launch plan 2026-12-08, phase 2).

Shows only what is recorded: actual supplier cost, shipping and delivery time from the latest supplier offer,
the margin maths from the product score, competition evidence (or 'not measured'), and the supplier evidence
outcome with its flags. Ranking: supplier evidence ACCEPTABLE first, then US->US delivery within the preferred
7 days, then score. Nothing here orders, buys or publishes anything.
"""
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Product, SupplierOffer
from app.research.scoring import latest_score
from app.suppliers import evidence as ev
from app.suppliers import service as sup
from app.testing.rules import RULES


def _offer(db: Session, pid: int) -> SupplierOffer | None:
    return db.scalar(select(SupplierOffer).where(SupplierOffer.product_id == pid)
                     .order_by(SupplierOffer.id.desc()).limit(1))


def candidate(db: Session, p: Product) -> dict | None:
    s = latest_score(db, p.id)
    if s is None or s.knockouts or p.status == "rejected":
        return None
    o = _offer(db, p.id)
    ue = (s.inputs or {}).get("unit_economics", {})
    comp = (s.breakdown or {}).get("competition", {})
    a = sup.latest(db, p.id)
    fs = sup.findings(db, p.id)
    days = o.ship_days_max if o else (s.inputs or {}).get("ship_days_max")
    return {
        "product": p, "score": s.total, "confidence": s.confidence, "simulated": bool(p.is_simulated),
        "price_cents": p.suggested_price_cents,
        "cost_cents": o.unit_cost_cents if o else None, "shipping_cents": o.shipping_to_us_cents if o else None,
        "ship_days": days, "ships_from": o.ships_from if o else "", "offer_source": o.source_url if o else "",
        "fast": bool(days and days <= RULES.preferred_ship_days and o and o.ships_from == "US"),
        "gross_margin_pct": ue.get("gross_margin_pct"), "contribution_before_ads": ue.get("contribution_before_ads"),
        "break_even_cpa": ue.get("break_even_cpa"),
        "competition": comp.get("evidence") if comp.get("source") not in (None, "none") else "not measured",
        "supplier_outcome": a.outcome if a else "not assessed", "supplier_points": a.points if a else None,
        "sources": len({f.source_url for f in fs if f.source_url}),
        "flags": ev.evidence_flags(fs, datetime.now(UTC).date()),
        "blocker": sup.launch_blocker(db, p.id),
    }


def top_candidates(db: Session, n: int = 3) -> list[dict]:
    rows = [c for p in db.scalars(select(Product)) if (c := candidate(db, p))]
    rows.sort(key=lambda c: (c["supplier_outcome"] == "acceptable", c["fast"], c["score"]), reverse=True)
    return rows[:n]
