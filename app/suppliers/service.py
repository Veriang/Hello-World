from dataclasses import asdict
from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.models import Approval, Product, SupplierAssessment
from app.permissions import Gate
from app.suppliers.risk import SupplierEvidence, assess


class SupplierRiskError(Exception):
    pass


def _jsonable(e: SupplierEvidence) -> dict:
    d = asdict(e)
    if d.get("latest_review_date"):
        d["latest_review_date"] = d["latest_review_date"].isoformat()
    return d


def record_assessment(db: Session, product: Product, evidence: SupplierEvidence, actor: str,
                      today: date | None = None) -> SupplierAssessment:
    res = assess(evidence, today or datetime.now(UTC).date())
    a = SupplierAssessment(product_id=product.id, assessed_by=actor, supplier_name=evidence.supplier_name,
                           evidence=_jsonable(evidence), outcome=res.outcome, points=res.points, result=res.as_dict())
    db.add(a)
    db.flush()
    audit.record(db, actor, "supplier.assessed", res.outcome, product_id=product.id, assessment_id=a.id,
                 points=res.points, missing=res.missing)
    db.commit()
    return a


def latest(db: Session, product_id: int) -> SupplierAssessment | None:
    return db.scalar(select(SupplierAssessment).where(SupplierAssessment.product_id == product_id)
                     .order_by(SupplierAssessment.id.desc()).limit(1))


def request_exception(db: Session, assessment_id: int, actor: str, justification: str) -> Approval:
    a = db.get(SupplierAssessment, assessment_id)
    if a is None or a.outcome == "acceptable":
        raise SupplierRiskError("no exception needed or assessment not found")
    if len(justification.strip()) < 30:
        raise SupplierRiskError("explain why the risk is acceptable (30+ chars)")
    r = Gate(db).check(actor, "supplier.risk_exception", {"assessment_id": a.id},
                       reason=f"Supplier assessment is {a.outcome} ({a.points} risk points). {justification}",
                       expected_benefit="Allows organic testing of this product",
                       downside_risk="Higher chance of quality complaints, refunds and chargebacks; "
                                     "complaint early-warning rules still apply")
    a.exception_approval_id = r.approval_id
    db.commit()
    return db.get(Approval, r.approval_id)


def launch_blocker(db: Session, product_id: int) -> str | None:
    """None if the supplier side allows an organic test to start."""
    a = latest(db, product_id)
    if a is None:
        return "no supplier risk assessment recorded (products are never inspected physically)"
    if a.outcome == "acceptable":
        return None
    if a.exception_approval_id:
        appr = db.get(Approval, a.exception_approval_id)
        if appr and appr.status == "approved":
            return None
        return f"supplier assessment is {a.outcome}; owner exception #{a.exception_approval_id} is {appr.status if appr else 'missing'}"
    detail = "; missing: " + ", ".join(a.result.get("missing", [])) if a.outcome == "insufficient" else ""
    return f"supplier assessment is {a.outcome} ({a.points} risk points){detail} - owner exception required"
