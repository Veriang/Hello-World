"""Learning from real customer outcomes - WITHOUT ever lowering safety requirements automatically.

Compares each product's supplier assessment with what actually happened (quality-complaint and refund rates
on delivered orders). The report only OBSERVES and may SUGGEST TIGHTENING. It never writes thresholds or weights:
those are code constants (app/suppliers/risk.py) that change only through an owner-approved code change.
"""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.customers.complaints import delivered_sequence
from app.models import Complaint, Product, Refund, SupplierAssessment
from app.suppliers.risk import ACCEPTABLE_MAX, VALIDATION_STATUS
from app.testing.rules import QUALITY_COMPLAINTS

MIN_ORDERS_FOR_OUTCOME = 20       # below this, outcomes are listed but not used for suggestions
BAD_QUALITY_RATE = 0.10           # an ACCEPTABLE supplier with >10% quality-complaint orders is a miss


def report(db: Session) -> dict:
    rows = []
    for p in db.scalars(select(Product)):
        a = db.scalar(select(SupplierAssessment).where(SupplierAssessment.product_id == p.id)
                      .order_by(SupplierAssessment.id.desc()).limit(1))
        if a is None:
            continue
        seq = delivered_sequence(db, p.id)
        if not seq:
            continue
        bad_orders = {c.order_id for c in db.scalars(select(Complaint).where(
            Complaint.product_id == p.id, Complaint.category.in_(QUALITY_COMPLAINTS))) if c.order_id in set(seq)}
        refunds = len(db.scalars(select(Refund.id).where(Refund.product_id == p.id)).all())
        rows.append({"product_id": p.id, "product": p.name, "outcome": a.outcome, "points": a.points,
                     "risk_points": a.result.get("risk_points"), "uncertainty_points": a.result.get("uncertainty_points"),
                     "delivered_orders": len(seq), "quality_complaint_rate": round(len(bad_orders) / len(seq), 3),
                     "refund_rate": round(refunds / len(seq), 3),
                     "enough_data": len(seq) >= MIN_ORDERS_FOR_OUTCOME})
    suggestions = []
    for r in rows:
        if r["enough_data"] and r["outcome"] == "acceptable" and r["quality_complaint_rate"] > BAD_QUALITY_RATE:
            suggestions.append(f"{r['product']}: scored ACCEPTABLE ({r['points']} pts) but "
                               f"{r['quality_complaint_rate']:.0%} of delivered orders had quality complaints - "
                               "consider TIGHTENING the weights that missed this (owner code change)")
    return {"threshold": ACCEPTABLE_MAX, "status": VALIDATION_STATUS, "products": rows,
            "suggestions": suggestions,
            "policy": "suggestions can only tighten requirements; nothing is changed automatically"}
