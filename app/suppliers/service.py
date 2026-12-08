from dataclasses import asdict
from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.models import Approval, Order, OrganicTest, Product, SupplierAssessment, SupplierFinding
from app.permissions import Gate
from app.suppliers import evidence as evmod
from app.suppliers.risk import SupplierEvidence, assess


class SupplierRiskError(Exception):
    pass


def _jsonable(e: SupplierEvidence) -> dict:
    d = asdict(e)
    if d.get("latest_review_date"):
        d["latest_review_date"] = d["latest_review_date"].isoformat()
    return d


def record_finding(db: Session, product: Product, *, item: str, value: str = "", source_url: str = "",
                   source_type: str, accessed_on: date | None, excerpt: str = "", scope: str, status: str,
                   note: str = "", supplier_name: str = "", actor: str, today: date | None = None,
                   commit: bool = True) -> SupplierFinding:
    """Store one sourced finding. Raises evidence.EvidenceError if it breaks a provenance rule."""
    today = today or datetime.now(UTC).date()
    try:
        v = evmod.validate(item=item, value=value, source_url=source_url, source_type=source_type,
                           accessed_on=accessed_on, excerpt=excerpt, scope=scope, status=status, note=note,
                           today=today)
    except evmod.EvidenceError as e:
        audit.record(db, actor, "supplier.finding", "rejected", product_id=product.id, item=item, why=str(e))
        db.commit()
        raise
    f = SupplierFinding(product_id=product.id, recorded_by=actor, supplier_name=supplier_name.strip(), item=item,
                        value=v, source_url=source_url.strip(), source_type=source_type, accessed_on=accessed_on,
                        excerpt=excerpt.strip(), scope=scope, status=status, note=note.strip())
    db.add(f)
    db.flush()
    audit.record(db, actor, "supplier.finding", status, product_id=product.id, item=item, finding_id=f.id,
                 source_url=f.source_url)
    if commit:
        db.commit()
    return f


def findings(db: Session, product_id: int) -> list[SupplierFinding]:
    return list(db.scalars(select(SupplierFinding).where(SupplierFinding.product_id == product_id)
                           .order_by(SupplierFinding.id)))


def assess_from_findings(db: Session, product: Product, actor: str, today: date | None = None) -> SupplierAssessment:
    """The only way to create an assessment: built from sourced findings."""
    today = today or datetime.now(UTC).date()
    ev, table = evmod.build_evidence(findings(db, product.id), today)
    return _store(db, product, ev, actor, today, table)


def _store(db: Session, product: Product, evidence: SupplierEvidence, actor: str, today: date,
           provenance: list[dict]) -> SupplierAssessment:
    res = assess(evidence, today)
    result = res.as_dict()
    result["provenance"] = provenance
    a = SupplierAssessment(product_id=product.id, assessed_by=actor, supplier_name=evidence.supplier_name,
                           evidence=_jsonable(evidence), outcome=res.outcome, points=res.points, result=result)
    db.add(a)
    db.flush()
    audit.record(db, actor, "supplier.assessed", res.outcome, product_id=product.id, assessment_id=a.id,
                 points=res.points, missing=res.missing, limited=res.limited)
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
                       reason=f"Supplier assessment is {a.outcome.upper()} ({a.points} points). "
                              f"{uncertainty_text(a)} Owner justification: {justification}",
                       expected_benefit="Allows organic testing of this product",
                       downside_risk="Higher chance of quality complaints, refunds and chargebacks; "
                                     "complaint early-warning rules still apply")
    a.exception_approval_id = r.approval_id
    db.commit()
    return db.get(Approval, r.approval_id)


def _allows_launch(db: Session, a: SupplierAssessment | None) -> bool:
    if a is None:
        return False
    if a.outcome == "acceptable":
        return True
    appr = db.get(Approval, a.exception_approval_id) if a.exception_approval_id else None
    return bool(appr and appr.status in ("approved", "executed"))


def _being_sold_or_tested(db: Session, product_id: int) -> bool:
    live = db.scalar(select(OrganicTest.id).where(OrganicTest.product_id == product_id,
                                                  OrganicTest.status.not_in(("red", "parked"))).limit(1))
    sold = db.scalar(select(Order.id).where(Order.product_id == product_id, Order.is_test.is_(False)).limit(1))
    return bool(live or sold)


def spot_check(db: Session, finding_id: int, passed: bool, note: str, actor: str = "owner",
               today: date | None = None) -> SupplierAssessment | None:
    """Owner spot-check of one finding (owner 2026-12-08). A failure keeps the original finding for the record,
    marks it INVALIDATED, re-assesses (supplier = INSUFFICIENT until the item is re-documented by a newer
    finding) and pauses sales of the product if it was allowed to sell/test and no longer is."""
    if actor != "owner":
        raise SupplierRiskError("only the owner records spot-checks")
    f = db.get(SupplierFinding, finding_id)
    if f is None:
        raise SupplierRiskError("finding not found")
    note = (note or "").strip()
    if not passed and len(note) < 15:
        raise SupplierRiskError("say what the source actually shows / why it failed (15+ chars)")
    f.spot_check, f.spot_check_note, f.spot_checked_at = ("passed" if passed else "failed"), note, datetime.now(UTC)
    audit.record(db, "owner", "supplier.spot_check", f.spot_check, finding_id=f.id, product_id=f.product_id,
                 item=f.item, note=note)
    if passed:
        db.commit()
        return None
    f.status = "invalidated"
    product = db.get(Product, f.product_id)
    before = latest(db, product.id)
    was_ok = _allows_launch(db, before)
    db.flush()
    a = assess_from_findings(db, product, "owner", today)
    if was_ok and _being_sold_or_tested(db, product.id):
        from app.customers import complaints as cx
        cx.pause(db, product, "supplier",
                 f"spot-check failed on '{evmod.ITEMS[f.item].label}': {note}. Supplier now {a.outcome.upper()}")
        db.commit()
    return a


FIRST_PRODUCT_SPOT_CHECKS = 3     # findings the owner opens and confirms before the first product


def first_product_spot_check_missing(db: Session, product_id: int) -> bool:
    """Owner rule: the owner spot-checks the evidence before approving the FIRST product."""
    started = db.scalar(select(OrganicTest.id).limit(1))
    if started:
        return False
    n = len(db.scalars(select(SupplierFinding.id).where(SupplierFinding.product_id == product_id,
                                                        SupplierFinding.spot_check == "passed")).all())
    return n < FIRST_PRODUCT_SPOT_CHECKS


def uncertainty_text(a: SupplierAssessment) -> str:
    """Plain statement of what is NOT known, shown wherever an exception is requested or decided."""
    r = a.result or {}
    parts = []
    if r.get("missing"):
        parts.append("NO EVIDENCE for: " + "; ".join(r["missing"]) + ".")
    if r.get("limited"):
        parts.append("LIMITED EVIDENCE (real but not enough to establish reliability): "
                     + "; ".join(r["limited"]) + ".")
    flags = [f["factor"] for f in r.get("factors", []) if f.get("red_flag")]
    if flags:
        parts.append("RED FLAGS: " + ", ".join(flags) + ".")
    parts.append("Approving accepts this uncertainty; the score threshold is provisional and unvalidated.")
    return " ".join(parts)


def launch_blocker(db: Session, product_id: int) -> str | None:
    """None if the supplier side allows an organic test to start."""
    a = latest(db, product_id)
    if a is None:
        return "no supplier risk assessment recorded (products are never inspected physically)"
    if first_product_spot_check_missing(db, product_id):
        return ("first product: spot-check the supplier evidence yourself (open the sources, mark at least "
                f"{FIRST_PRODUCT_SPOT_CHECKS} findings 'spot-check passed') before approving it")
    if a.outcome == "acceptable":
        return None
    if a.exception_approval_id:
        appr = db.get(Approval, a.exception_approval_id)
        if appr and appr.status == "approved":
            return None
        return f"supplier assessment is {a.outcome}; owner exception #{a.exception_approval_id} is {appr.status if appr else 'missing'}"
    detail = ("; " + uncertainty_text(a)) if a.outcome == "insufficient" else ""
    return f"supplier assessment is {a.outcome} ({a.points} risk points){detail} - owner exception required"
