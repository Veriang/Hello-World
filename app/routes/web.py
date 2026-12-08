from datetime import UTC, datetime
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
from app.testing.rules import RULES, RULES_VERSION, UNCONFIRMED
from app.services import CriterionIn, ProductIn, create_and_score, dec

router = APIRouter()
templates = Jinja2Templates(directory=Path(__file__).resolve().parents[1] / "templates")
templates.env.filters["usd"] = lambda c: f"${(c or 0) / 100:,.2f}"
owner = [Depends(require_owner)]

NAV = [("/", "Overview"), ("/products", "Research"), ("/suppliers", "Suppliers"), ("/store", "Store"),
       ("/marketing", "Marketing"), ("/orders", "Orders"), ("/support", "Support"),
       ("/finance", "Finance"), ("/activity", "AI Activity"), ("/approvals", "Approvals"),
       ("/settings", "Settings")]
NOT_BUILT = {"store": ("Store (Shopify)", 3),
             "marketing": ("Marketing", 4), "orders": ("Orders", 5), "support": ("Customer service", 5)}


def render(request: Request, name: str, **ctx):
    db = ctx.pop("db", None)
    if name == "product.html" and db is not None and "organic_tests" not in ctx:
        from app.customers import complaints as _cx
        from app.models import OrganicTest as _OT
        from app.suppliers import service as _sup
        pid_ = ctx["p"].id
        ctx["organic_tests"] = db.scalars(select(_OT).where(_OT.product_id == pid_)
                                          .order_by(_OT.id.desc())).all()
        ctx["assessment"] = _sup.latest(db, pid_)
        ctx["launch_blocker"] = _sup.launch_blocker(db, pid_)
        ctx["exception"] = (db.get(Approval, ctx["assessment"].exception_approval_id)
                            if ctx["assessment"] and ctx["assessment"].exception_approval_id else None)
        ctx["sales"] = db.get(_cx.SalesState, pid_)
        ctx["cx"] = _cx.summary(db, pid_)
        ctx["cx_categories"] = _cx.ALL_CATEGORIES
        ctx["cx_by_cat"] = _cx.by_category(db, pid_)
        ctx["flags"] = _cx.open_flags(db, pid_)
        ctx["complaint_log"] = _cx.complaint_log(db, pid_)
        from app.suppliers import evidence as _ev
        ctx["ev_items"], ctx["ev_sources"] = _ev.ITEMS, _ev.SOURCE_TYPES
        ctx["ev_scopes"], ctx["ev_statuses"] = _ev.SCOPES, _ev.STATUSES
        ctx["findings"] = _sup.findings(db, pid_)
        ctx["roles"], ctx["policy_days"] = tuple(_ev.FULFILLMENT_ROLES), _ev.POLICY_CURRENT_DAYS
        ctx["uncertainty"] = _sup.uncertainty_text(ctx["assessment"]) if ctx["assessment"] else ""
        from datetime import UTC as _UTC, datetime as _dt
        ctx["ev_flags"] = _ev.evidence_flags(ctx["findings"], _dt.now(_UTC).date())
        ctx["ev_disclaimer"] = _ev.DISCLAIMER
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
    from app.activation import is_active
    from app.models import Notification
    notes = db.scalars(select(Notification).where(Notification.acknowledged.is_(False))
                       .order_by(Notification.id.desc()).limit(50)).all()
    return render(request, "overview.html", db=db, brief=CEOAgent(db).daily_brief(),
                  ads_used=ledger.ads_test_total_cents(db), rules=RULES, notifications=notes,
                  active=is_active(db))


@router.post("/notifications/{nid}/ack", dependencies=owner)
def notification_ack(nid: int, db: Session = Depends(get_db)):
    from app.models import Notification
    n = db.get(Notification, nid)
    if n:
        n.acknowledged = True
        db.commit()
    return RedirectResponse("/", status_code=303)


@router.get("/products", response_class=HTMLResponse, dependencies=owner)
def products(request: Request, db: Session = Depends(get_db)):
    rows = db.scalars(select(Product).order_by(Product.id.desc())).all()
    rows = sorted(rows, key=lambda p: (p.scores[0].total if p.scores else -1), reverse=True)
    from app.research.candidates import top_candidates
    return render(request, "products.html", db=db, products=rows, criteria=JUDGEMENT_CRITERIA,
                  weights=WEIGHTS, error=None, top=top_candidates(db))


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
    return render(request, "product.html", db=db, p=p, s=p.scores[0] if p.scores else None, error=None)


@router.get("/approvals", response_class=HTMLResponse, dependencies=owner)
def approvals(request: Request, db: Session = Depends(get_db)):
    rows = db.scalars(select(Approval).order_by(Approval.id.desc()).limit(200)).all()
    return render(request, "approvals.html", db=db, rows=rows, fin=ledger.summary(db), error=None,
                  evidence=_approval_evidence(db, rows))


def _approval_evidence(db: Session, rows) -> dict:
    """Supplier approvals show every source link, quote and flag (owner 2026-12-08)."""
    from app.models import SupplierAssessment
    from app.suppliers import evidence as ev
    from app.suppliers import service as sup
    out = {}
    today = datetime.now(UTC).date()
    for a in rows:
        if a.action != "supplier.risk_exception" or a.status != "pending":
            continue
        asm = db.get(SupplierAssessment, (a.payload or {}).get("assessment_id"))
        if asm is None:
            continue
        fs = sup.findings(db, asm.product_id)
        out[a.id] = {"product_id": asm.product_id, "findings": fs, "flags": ev.evidence_flags(fs, today),
                     "labels": {k: i.label for k, i in ev.ITEMS.items()}, "disclaimer": ev.DISCLAIMER}
    return out


@router.post("/approvals/{aid}", dependencies=owner)
def approvals_decide(aid: int, request: Request, decision: str = Form(...), note: str = Form(""),
                     category: str = Form("other"), db: Session = Depends(get_db)):
    try:
        permissions.decide(db, aid, decision == "approve", note, category)
    except permissions.PermissionError_ as e:
        rows = db.scalars(select(Approval).order_by(Approval.id.desc()).limit(200)).all()
        return render(request, "approvals.html", db=db, rows=rows, fin=ledger.summary(db), error=str(e),
                      evidence=_approval_evidence(db, rows))
    return RedirectResponse("/approvals", status_code=303)


@router.get("/finance", response_class=HTMLResponse, dependencies=owner)
def finance(request: Request, db: Session = Depends(get_db)):
    from app import content_budget
    from app.models import ContentUsage
    entries = db.scalars(select(LedgerEntry).order_by(LedgerEntry.id.desc()).limit(200)).all()
    # approved one-off purchases waiting to be executed by the owner (money not yet moved)
    open_buys = db.scalars(select(Approval).join(LedgerEntry, LedgerEntry.approval_id == Approval.id)
                           .where(Approval.status == "approved", LedgerEntry.status == "committed",
                                  Approval.action != "ads.launch")).all()
    usage = db.scalars(select(ContentUsage).order_by(ContentUsage.id.desc()).limit(50)).all()
    from app.ai import budget as ai_budget
    from app.models import AIUsage
    ai_calls = db.scalars(select(AIUsage).order_by(AIUsage.id.desc()).limit(30)).all()
    return render(request, "finance.html", db=db, fin=ledger.summary(db), entries=entries,
                  cb=content_budget.summary(db), open_buys=open_buys, usage=usage, error=request.query_params.get("error"),
                  ai=ai_budget.used_micros(db), ai_calls=ai_calls, ai_prices=ai_budget.PRICES,
                  ai_prices_as_of=ai_budget.PRICES_AS_OF)


@router.post("/finance/approval/{aid}/{op}", dependencies=owner)
def finance_purchase(aid: int, op: str, note: str = Form(""), db: Session = Depends(get_db)):
    """The owner (not the system) makes the purchase, then marks it done here, or cancels it."""
    appr = db.get(Approval, aid)
    if appr is None or appr.status != "approved" or appr.action == "ads.launch":
        return RedirectResponse("/finance", status_code=303)
    from app import audit
    if op == "purchased":
        ledger.confirm_commitment(db, appr)
        appr.status, appr.executed_at = "executed", datetime.now(UTC)
        audit.record(db, "owner", "purchase.confirmed", "recorded", approval_id=aid, note=note)
        db.commit()
    elif op == "cancel":
        ledger.release_commitment(db, appr, note or "cancelled by owner")
    return RedirectResponse("/finance", status_code=303)


@router.get("/activity", response_class=HTMLResponse, dependencies=owner)
def activity(request: Request, db: Session = Depends(get_db)):
    logs = db.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(200)).all()
    runs = db.scalars(select(AgentRun).order_by(AgentRun.id.desc()).limit(50)).all()
    return render(request, "activity.html", db=db, logs=logs, runs=runs)


def _ai_limit_cents() -> int:
    from app.ai.budget import limit_micros
    return limit_micros() // 10_000


@router.get("/settings", response_class=HTMLResponse, dependencies=owner)
def settings_page(request: Request, db: Session = Depends(get_db)):
    from app.activation import REVIEW_ITEMS, REVIEW_VERSION, is_active
    from app.models import SettingKV
    s = get_settings()
    act = db.get(SettingKV, "system_active")
    return render(request, "settings.html", db=db, integrations=s.integration_status(),
                  active=is_active(db), review_items=REVIEW_ITEMS, review_version=REVIEW_VERSION, activation=act.value if act else {},
                  error=request.query_params.get("error"),
                  actions=sorted(permissions.ACTIONS.items(), key=lambda kv: (kv[1], kv[0])),
                  cap=ledger.budget_cap_cents(db), ai_limit=_ai_limit_cents(),
                  rules=RULES.__dict__, rules_version=RULES_VERSION, unconfirmed=UNCONFIRMED,
                  console=_ai_console(db), console_methods=_ai_console_methods())


def _ai_console(db):
    from app.ai.budget import console_limit
    return console_limit(db)


def _ai_console_methods():
    from app.ai.budget import CONSOLE_METHODS
    return CONSOLE_METHODS


@router.post("/settings/ai-console", dependencies=owner)
def settings_ai_console(method: str = Form(""), note: str = Form(""), db: Session = Depends(get_db)):
    from urllib.parse import quote

    from app.ai.budget import AIRequestRefused, confirm_console_limit
    try:
        confirm_console_limit(db, method, note)
    except AIRequestRefused as e:
        return RedirectResponse("/settings?error=" + quote(str(e)), status_code=303)
    return RedirectResponse("/settings", status_code=303)


@router.post("/settings/activation", dependencies=owner)
async def settings_activation(request: Request, db: Session = Depends(get_db)):
    from urllib.parse import quote

    from app.activation import set_active
    f = await request.form()
    try:
        set_active(db, f.get("active") == "1", f.getlist("reviewed"), f.get("note", ""))
    except ValueError as e:
        return RedirectResponse("/settings?error=" + quote(str(e)), status_code=303)
    return RedirectResponse("/settings", status_code=303)


@router.get("/suppliers", response_class=HTMLResponse, dependencies=owner)
def suppliers_page(request: Request, db: Session = Depends(get_db)):
    from app.models import SupplierAssessment
    from app.suppliers import calibration
    rows = db.scalars(select(SupplierAssessment).order_by(SupplierAssessment.id.desc()).limit(200)).all()
    latest = {}
    for a in rows:
        latest.setdefault(a.product_id, a)
    names = {p.id: p.name for p in db.scalars(select(Product).where(Product.id.in_(list(latest) or [0])))}
    return render(request, "suppliers.html", db=db, latest=list(latest.values()), names=names,
                  cal=calibration.report(db))


@router.get("/{section}", response_class=HTMLResponse, dependencies=owner)
def not_built(section: str, request: Request, db: Session = Depends(get_db)):
    if section not in NOT_BUILT:
        return RedirectResponse("/", status_code=303)
    title, stage = NOT_BUILT[section]
    return render(request, "not_built.html", db=db, title=title, stage=stage)


# ---------------- Product tests (kill rules) ----------------
from decimal import Decimal  # noqa: E402

from app.finance.unit_economics import UnitInputs  # noqa: E402
from app.models import ProductTest  # noqa: E402
from app.testing import service as tests_svc  # noqa: E402
from app.testing.plan import PlanRejected  # noqa: E402


def _unit_from_score(s) -> tuple[UnitInputs, int | None]:
    u = s.inputs["unit"]
    return (UnitInputs(price=Decimal(u["price"]), product_cost=Decimal(u["product_cost"]),
                       shipping_cost=Decimal(u["shipping_cost"]), refund_rate=Decimal(u["refund_rate"])),
            s.inputs.get("ship_days_max"))


@router.post("/products/{pid}/plan-test", dependencies=owner)
def plan_test(pid: int, request: Request, target_cpa: str = Form(""), budget: str = Form(""),
              retest_justification: str = Form(""), db: Session = Depends(get_db)):
    p = db.get(Product, pid)
    if not p or not p.scores:
        return RedirectResponse("/products", status_code=303)
    unit, days = _unit_from_score(p.scores[0])
    try:
        t = tests_svc.create_plan(db, p, unit, days, target_cpa=dec(target_cpa), budget=dec(budget),
                                  retest_justification=retest_justification)
    except PlanRejected as e:
        return render(request, "product.html", db=db, p=p, s=p.scores[0], error="Test refused: " + "; ".join(e.reasons))
    except (tests_svc.TestStateError, permissions.PermissionError_, ValueError) as e:
        return render(request, "product.html", db=db, p=p, s=p.scores[0], error=str(e))
    return RedirectResponse(f"/tests/{t.id}", status_code=303)


@router.get("/tests/{tid}", response_class=HTMLResponse, dependencies=owner)
def test_page(tid: int, request: Request, db: Session = Depends(get_db), error: str | None = None):
    t = db.get(ProductTest, tid)
    if not t:
        return RedirectResponse("/products", status_code=303)
    appr = db.get(Approval, t.approval_id) if t.approval_id else None
    return render(request, "test.html", db=db, t=t, p=t.product, appr=appr, error=error)


@router.post("/tests/{tid}/{op}", dependencies=owner)
def test_op(tid: int, op: str, request: Request, db: Session = Depends(get_db),
            spend: str = Form(""), purchases: str = Form("0"), revenue: str = Form("0"),
            evidence: str = Form("")):
    try:
        if op == "start":
            tests_svc.start(db, tid)
        elif op == "results":
            tests_svc.record_results(db, tid, spend_cents=int(dec(spend) * 100), purchases=int(purchases or 0),
                                     revenue_cents=int(dec(revenue, "0") * 100))
        elif op == "continue":
            tests_svc.owner_continue(db, tid, evidence)
    except (tests_svc.TestStateError, permissions.PermissionError_, ValueError, TypeError) as e:
        return test_page(tid, request, db, error=str(e))
    return RedirectResponse(f"/tests/{tid}", status_code=303)


# ---------------- Organic validation ----------------
from app.models import ContentPost, OrganicTest  # noqa: E402
from app.organic import creative as _cr  # noqa: E402
from app.organic import service as org  # noqa: E402
from app.organic.evaluate import COUNTED  # noqa: E402


@router.post("/products/{pid}/organic", dependencies=owner)
def organic_start(pid: int, request: Request, db: Session = Depends(get_db)):
    p = db.get(Product, pid)
    if not p:
        return RedirectResponse("/products", status_code=303)
    try:
        t = org.start(db, p, actor="owner")
    except org.OrganicError as e:
        return render(request, "product.html", db=db, p=p, s=p.scores[0] if p.scores else None, error=str(e))
    return RedirectResponse(f"/organic/{t.id}", status_code=303)


@router.get("/organic/{tid}", response_class=HTMLResponse, dependencies=owner)
def organic_page(tid: int, request: Request, db: Session = Depends(get_db), error: str | None = None):
    t = db.get(OrganicTest, tid)
    if not t:
        return RedirectResponse("/products", status_code=303)
    posts = org._posts(db, t)
    target = RULES.organic_posts_target + (RULES.organic_extension_posts if t.extended else 0)
    rows = sorted(org.latest_rows(db, t).values(), key=lambda m: (m.platform, m.post_id or 0))
    return render(request, "organic.html", db=db, t=t, p=t.product, posts=posts, tot=org.totals(db, t),
                  rows=rows, original=org.original_posts(db, t), target=target, platforms=org.PLATFORMS,
                  angles=org.ANGLES, media_sources=org.MEDIA_SOURCES, counted=COUNTED, rules=RULES,
                  checklist=org.PAGE_REVIEW_CHECKLIST, perf=org.creative_performance(db, t),
                  ready=_cr.readiness(db, t.id), research=_cr.latest_research(db, t.id),
                  strategy=_cr.latest_strategy(db, t.id), error=error)


@router.post("/organic/{tid}/{op}", dependencies=owner)
async def organic_op(tid: int, op: str, request: Request, db: Session = Depends(get_db)):
    f = await request.form()
    try:
        if op == "post":
            org.add_post(db, tid, hook=f.get("hook", ""), angle=f.get("angle", ""),
                         platforms=f.getlist("platforms"), media_source=f.get("media_source", ""),
                         license_ref=f.get("license_ref", ""), depicts_product=f.get("depicts_product") == "on",
                         ai_label_applied=f.get("ai_label_applied") == "on", url=f.get("url", ""),
                         footage_accuracy_checked=f.get("footage_accuracy_checked") == "on",
                         concept=f.get("concept", ""), hypothesis_key=f.get("hypothesis_key", ""),
                         hypothesis=f.get("hypothesis", ""), target_audience=f.get("target_audience", ""),
                         intended_emotion=f.get("intended_emotion", ""), call_to_action=f.get("call_to_action", ""))
        elif op == "traffic":
            org.resolve_traffic_flag(db, tid, f.get("finding", ""), "owner")
        elif op == "metrics":
            pid = f.get("post_id")
            org.record_metrics(db, tid, f.get("platform", ""), {k: f.get(k) for k in COUNTED},
                               f.get("source_note", ""), post_id=int(pid) if pid else None)
        elif op == "review":
            org.record_page_review(db, tid, f.getlist("checks"), f.get("notes", ""))
        elif op == "evaluate":
            org.evaluate(db, tid, actor="owner")
        elif op == "red":
            org.confirm_red(db, tid, f.get("decision") == "confirm", f.get("note", ""))
    except (org.OrganicError, ValueError) as e:
        return organic_page(tid, request, db, error=str(e))
    return RedirectResponse(f"/organic/{tid}", status_code=303)


# ---------------- Supplier risk & customer risk ----------------
from datetime import date as _date  # noqa: E402

from app.customers import complaints as cx  # noqa: E402
from app.suppliers import service as sup  # noqa: E402


@router.post("/products/{pid}/{op}", dependencies=owner)
async def product_op(pid: int, op: str, request: Request, db: Session = Depends(get_db)):
    p = db.get(Product, pid)
    if not p:
        return RedirectResponse("/products", status_code=303)
    f = await request.form()
    try:
        if op == "finding":
            from app.suppliers.evidence import EvidenceError
            try:
                sup.record_finding(db, p, item=f.get("item", ""), value=f.get("value", ""),
                                   source_url=f.get("source_url", ""), source_type=f.get("source_type", ""),
                                   accessed_on=_date.fromisoformat(f["accessed_on"]) if f.get("accessed_on") else None,
                                   excerpt=f.get("excerpt", ""), scope=f.get("scope", ""), status=f.get("status", ""),
                                   note=f.get("note", ""), supplier_name=f.get("supplier_name", ""), actor="owner")
            except EvidenceError as e:
                raise ValueError(str(e)) from None
        elif op == "assess":
            sup.assess_from_findings(db, p, "owner")
        elif op == "spotcheck":
            sup.spot_check(db, int(f.get("finding_id") or 0), f.get("result") == "passed", f.get("note", ""), "owner")
        elif op == "flag":
            cx.resolve_flag(db, int(f.get("flag_id") or 0), f.get("finding", ""), "owner")
        elif op == "supplier-exception":
            a = sup.latest(db, pid)
            if a is None:
                raise ValueError("record a supplier assessment first")
            sup.request_exception(db, a.id, "owner", f.get("justification", ""))
        elif op == "order":
            from app.models import Order
            d = f.get("delivered_at")
            db.add(Order(product_id=pid, external_id=f.get("external_id", "").strip(), is_test=f.get("is_test") == "on",
                         amount_cents=int(dec(f.get("amount"), "0") * 100),
                         delivered_at=datetime.fromisoformat(d).replace(tzinfo=UTC) if d else None))
            db.commit()
            cx.evaluate(db, pid)
            db.commit()
        elif op == "complaint":
            from app.models import Order
            ext = (f.get("order_external_id") or "").strip()
            oid = db.scalar(select(Order.id).where(Order.external_id == ext)) if ext else None
            if ext and oid is None:
                raise ValueError(f"unknown order {ext}")
            cx.record_complaint(db, pid, f.get("category", ""), f.get("description", ""), "owner", order_id=oid,
                                source_ref=f.get("source_ref", ""))
        elif op == "refund":
            cx.record_refund(db, pid, int(dec(f.get("amount")) * 100), f.get("reason", ""))
        elif op == "chargeback":
            cx.record_chargeback(db, pid, int(dec(f.get("amount")) * 100), f.get("reason", ""))
        elif op == "resume":
            cx.resume_sales(db, pid, f.get("note", ""), "owner")
        else:
            return RedirectResponse(f"/products/{pid}", status_code=303)
    except (sup.SupplierRiskError, cx.ComplaintError, _cr.CreativeError, permissions.PermissionError_, ValueError, TypeError) as e:
        db.rollback()
        return render(request, "product.html", db=db, p=p, s=p.scores[0] if p.scores else None, error=str(e))
    return RedirectResponse(f"/products/{pid}", status_code=303)
