from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import ledger, permissions
from app.agents.ceo import CEOAgent
from app.auth import require_owner
from app.db import get_db
from app.finance.unit_economics import UnitInputs, compute
from app.models import Approval, AuditLog, Product
from app.services import ProductIn, create_and_score

router = APIRouter(prefix="/api")
owner = [Depends(require_owner)]


@router.get("/health")
def health():
    return {"ok": True}


@router.get("/finance/summary", dependencies=owner)
def finance_summary(db: Session = Depends(get_db)):
    return ledger.summary(db)


class UEIn(BaseModel):
    price: Decimal
    product_cost: Decimal
    shipping_cost: Decimal
    shipping_charged: Decimal = Decimal("0")
    refund_rate: Decimal = Decimal("0.05")
    cpa: Decimal | None = None


@router.post("/unit-economics", dependencies=owner)
def unit_economics(body: UEIn):
    try:
        return compute(UnitInputs(**body.model_dump())).as_dict()
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@router.get("/products", dependencies=owner)
def list_products(db: Session = Depends(get_db)):
    out = []
    for p in db.scalars(select(Product).order_by(Product.id.desc())):
        s = p.scores[0] if p.scores else None
        out.append({"id": p.id, "name": p.name, "status": p.status, "simulated": p.is_simulated,
                    "score": s.total if s else None, "confidence": s.confidence if s else None})
    return out


@router.post("/products", dependencies=owner, status_code=201)
def add_product(body: ProductIn, db: Session = Depends(get_db)):
    p, s = create_and_score(db, body)
    return {"id": p.id, "status": p.status, "score": s.total, "confidence": s.confidence,
            "knockouts": s.knockouts, "breakdown": s.breakdown, "unit_economics": s.inputs["unit_economics"]}


@router.get("/approvals", dependencies=owner)
def list_approvals(status: str | None = None, db: Session = Depends(get_db)):
    q = select(Approval).order_by(Approval.id.desc())
    if status:
        q = q.where(Approval.status == status)
    return [{"id": a.id, "action": a.action, "status": a.status, "amount_cents": a.amount_cents,
             "requested_by": a.requested_by, "reason": a.reason, "payload": a.payload}
            for a in db.scalars(q)]


class Decision(BaseModel):
    approve: bool
    note: str = ""
    category: str = "other"


@router.post("/approvals/{approval_id}/decide", dependencies=owner)
def decide(approval_id: int, body: Decision, db: Session = Depends(get_db)):
    try:
        a = permissions.decide(db, approval_id, body.approve, body.note, body.category)
    except permissions.PermissionError_ as e:
        raise HTTPException(409, str(e)) from e
    return {"id": a.id, "status": a.status}


@router.get("/audit", dependencies=owner)
def audit_log(limit: int = 100, db: Session = Depends(get_db)):
    rows = db.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(min(limit, 1000)))
    return [{"id": r.id, "at": r.at.isoformat(), "actor": r.actor, "action": r.action,
             "outcome": r.outcome, "detail": r.detail} for r in rows]


@router.get("/brief", dependencies=owner)
def brief(db: Session = Depends(get_db)):
    return CEOAgent(db).daily_brief()
