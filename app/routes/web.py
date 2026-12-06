from pathlib import Path

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import ledger, permissions
from app.agents.ceo import CEOAgent
from app.auth import clear_failures, note_failure, rate_limited, require_owner, verify_password
from app.config import get_settings
from app.db import get_db
from app.models import AgentRun, Approval, AuditLog, LedgerEntry, Product
from app.research.scoring import JUDGEMENT_CRITERIA, WEIGHTS
from app.services import CriterionIn, ProductIn, create_and_score, dec

router = APIRouter()
templates = Jinja2Templates(directory=Path(__file__).resolve().parents[1] / "templates")
templates.env.filters["usd"] = lambda c: f"${(c or 0) / 100:,.2f}"
owner = [Depends(require_owner)]

NAV = [("/", "Overview"), ("/products", "Research"), ("/suppliers", "Suppliers"), ("/store", "Store"),
       ("/marketing", "Marketing"), ("/orders", "Orders"), ("/support", "Support"),
       ("/finance", "Finance"), ("/activity", "AI Activity"), ("/approvals", "Approvals"),
       ("/settings", "Settings")]
NOT_BUILT = {"suppliers": ("Supplier comparison", 2), "store": ("Store (Shopify)", 3),
             "marketing": ("Marketing", 4), "orders": ("Orders", 5), "support": ("Customer service", 5)}


def render(request: Request, name: str, **ctx):
    db = ctx.pop("db", None)
    pending = 0
    if db is not None:
        pending = len(db.scalars(select(Approval.id).where(Approval.status == "pending")).all())
    return templates.TemplateResponse(request, name, {"nav": NAV, "path": request.url.path,
                                                      "pending": pending, **ctx})


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    configured = bool(get_settings().owner_password_hash)
    return templates.TemplateResponse(request, "login.html", {"configured": configured, "error": None})


@router.post("/login")
def login(request: Request, password: str = Form(...)):
    ip = request.client.host if request.client else "?"
    if rate_limited(ip):
        return templates.TemplateResponse(request, "login.html",
                                          {"configured": True, "error": "Too many attempts. Wait 15 minutes."},
                                          status_code=429)
    if verify_password(password, get_settings().owner_password_hash):
        request.session.clear()
        request.session["owner"] = True
        clear_failures(ip)
        return RedirectResponse("/", status_code=303)
    note_failure(ip)
    return templates.TemplateResponse(request, "login.html",
                                      {"configured": True, "error": "Wrong password."}, status_code=401)


@router.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)


@router.get("/", response_class=HTMLResponse, dependencies=owner)
def overview(request: Request, db: Session = Depends(get_db)):
    return render(request, "overview.html", db=db, brief=CEOAgent(db).daily_brief())


@router.get("/products", response_class=HTMLResponse, dependencies=owner)
def products(request: Request, db: Session = Depends(get_db)):
    rows = db.scalars(select(Product).order_by(Product.id.desc())).all()
    rows = sorted(rows, key=lambda p: (p.scores[0].total if p.scores else -1), reverse=True)
    return render(request, "products.html", db=db, products=rows, criteria=JUDGEMENT_CRITERIA,
                  weights=WEIGHTS, error=None)


@router.post("/products", dependencies=owner)
async def products_add(request: Request, db: Session = Depends(get_db)):
    f = await request.form()
    try:
        crit = {}
        for k in JUDGEMENT_CRITERIA:
            ev = (f.get(f"ev_{k}") or "").strip()
            if ev:
                crit[k] = CriterionIn(score=float(f.get(f"sc_{k}") or 0), evidence=ev)
        data = ProductIn(
            name=f.get("name", ""), category=f.get("category", ""), description=f.get("description", ""),
            is_simulated=f.get("is_simulated") == "on", price=dec(f.get("price")),
            product_cost=dec(f.get("product_cost")), shipping_cost=dec(f.get("shipping_cost")),
            refund_rate=dec(f.get("refund_rate"), "0.05"), cpa=dec(f.get("cpa")),
            ship_days_max=int(f["ship_days_max"]) if f.get("ship_days_max") else None,
            criteria=crit, flags=[x for x in f.getlist("flags") if x])
    except (ValueError, ValidationError, TypeError) as e:
        rows = db.scalars(select(Product).order_by(Product.id.desc())).all()
        return render(request, "products.html", db=db, products=rows, criteria=JUDGEMENT_CRITERIA,
                      weights=WEIGHTS, error=str(e))
    p, _ = create_and_score(db, data)
    return RedirectResponse(f"/products/{p.id}", status_code=303)


@router.get("/products/{pid}", response_class=HTMLResponse, dependencies=owner)
def product_detail(pid: int, request: Request, db: Session = Depends(get_db)):
    p = db.get(Product, pid)
    if not p:
        return RedirectResponse("/products", status_code=303)
    return render(request, "product.html", db=db, p=p, s=p.scores[0] if p.scores else None)


@router.get("/approvals", response_class=HTMLResponse, dependencies=owner)
def approvals(request: Request, db: Session = Depends(get_db)):
    rows = db.scalars(select(Approval).order_by(Approval.id.desc()).limit(200)).all()
    return render(request, "approvals.html", db=db, rows=rows, fin=ledger.summary(db), error=None)


@router.post("/approvals/{aid}", dependencies=owner)
def approvals_decide(aid: int, request: Request, decision: str = Form(...), note: str = Form(""),
                     category: str = Form("other"), db: Session = Depends(get_db)):
    try:
        permissions.decide(db, aid, decision == "approve", note, category)
    except permissions.PermissionError_ as e:
        rows = db.scalars(select(Approval).order_by(Approval.id.desc()).limit(200)).all()
        return render(request, "approvals.html", db=db, rows=rows, fin=ledger.summary(db), error=str(e))
    return RedirectResponse("/approvals", status_code=303)


@router.get("/finance", response_class=HTMLResponse, dependencies=owner)
def finance(request: Request, db: Session = Depends(get_db)):
    entries = db.scalars(select(LedgerEntry).order_by(LedgerEntry.id.desc()).limit(200)).all()
    return render(request, "finance.html", db=db, fin=ledger.summary(db), entries=entries)


@router.get("/activity", response_class=HTMLResponse, dependencies=owner)
def activity(request: Request, db: Session = Depends(get_db)):
    logs = db.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(200)).all()
    runs = db.scalars(select(AgentRun).order_by(AgentRun.id.desc()).limit(50)).all()
    return render(request, "activity.html", db=db, logs=logs, runs=runs)


@router.get("/settings", response_class=HTMLResponse, dependencies=owner)
def settings_page(request: Request, db: Session = Depends(get_db)):
    s = get_settings()
    return render(request, "settings.html", db=db, integrations=s.integration_status(),
                  actions=sorted(permissions.ACTIONS.items(), key=lambda kv: (kv[1], kv[0])),
                  cap=ledger.budget_cap_cents(db), ai_limit=s.ai_monthly_limit_cents)


@router.get("/{section}", response_class=HTMLResponse, dependencies=owner)
def not_built(section: str, request: Request, db: Session = Depends(get_db)):
    if section not in NOT_BUILT:
        return RedirectResponse("/", status_code=303)
    title, stage = NOT_BUILT[section]
    return render(request, "not_built.html", db=db, title=title, stage=stage)
