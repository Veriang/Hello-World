"""Mechanical product research on CJ (no AI cost, read-only API).

For each focus-category keyword: search US-warehouse products -> cheap pre-filter on cost ->
variant + US->US freight quote -> lowest price in the $34.99-59.99 band that passes the owner's
product kill rules -> reviews -> save candidate, offer, score and a (partial) supplier assessment.

What the CJ API does NOT provide (so the supplier assessment stays "insufficient" until researched):
supplier rating, total order history, response rate, fulfillment history, refund/return/dispute policies.
Negative-review detection is keyword based (EN/ES) and must be verified.
"""
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.agents.research import ProductResearchAgent
from app.finance.unit_economics import UnitInputs
from app.integrations.cj import CJClient, CJError
from app.models import Product, Supplier, SupplierOffer
from app.research.scoring import Evidence
from app.integrations.cj import BASE
from app.suppliers.service import assess_from_findings, record_finding
from app.testing.plan import product_kill_reasons
from app.testing.rules import FOCUS_CATEGORIES, RULES

D = Decimal
PRICE_GRID = [D("34.99"), D("39.99"), D("44.99"), D("49.99"), D("54.99"), D("59.99")]
MAX_SUPPLIER_COST = D("35")     # above this nothing in the band can pass a $15 break-even CPA

FOCUS_KEYWORDS: dict[str, list[str]] = {
    "Home organization": ["under sink organizer", "closet organizer", "drawer organizer", "cable management box",
                          "pantry organizer", "shoe rack organizer"],
    "Cleaning tools": ["cleaning brush", "shower squeegee", "pet hair remover", "grout brush", "lint remover",
                       "window cleaning tool"],
    "Travel accessories": ["packing cubes", "travel organizer", "toiletry bag", "luggage organizer",
                           "travel shoe bag", "compression bag"],
}
assert set(FOCUS_KEYWORDS) == set(FOCUS_CATEGORIES)

NEGATIVE = re.compile(
    r"\b(broke|broken|damaged?|defect(ive)?|flimsy|cheap(ly)? made|poor quality|bad quality|not as described|"
    r"not as pictured|doesn'?t work|stopped working|fell apart|smaller than|roto|rota|dañad[oa]|defectuos[oa]|"
    r"mala calidad|no funciona|no es como|fr[aá]gil)\b", re.I)


@dataclass
class RunReport:
    started: str
    calls: int = 0
    searched: int = 0
    saved: list[dict] = field(default_factory=list)
    rejected: Counter = field(default_factory=Counter)
    errors: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"started": self.started, "api_calls": self.calls, "products_seen": self.searched,
                "saved_candidates": self.saved, "rejected_reasons": dict(self.rejected), "errors": self.errors}


def _max_days(aging: str) -> int | None:
    nums = [int(x) for x in re.findall(r"\d+", aging or "")]
    return max(nums) if nums else None


def _choose_price(cost: D, ship: D, days: int | None) -> tuple[D | None, list[str]]:
    last = []
    for price in PRICE_GRID:
        reasons = product_kill_reasons(UnitInputs(price=price, product_cost=cost, shipping_cost=ship), days)
        if not reasons:
            return price, []
        last = reasons
    return None, last


def _reviews_evidence(raw: dict, today: date) -> dict:
    items = raw.get("list") or []
    dates = []
    for it in items:
        try:
            dates.append(datetime.fromisoformat(str(it.get("commentDate"))).date())
        except ValueError:
            pass
    neg = [it for it in items if NEGATIVE.search(str(it.get("comment", "")))]
    scores = [float(it["score"]) for it in items if str(it.get("score", "")).replace(".", "", 1).isdigit()]
    return {"total": int(raw.get("total") or 0), "analyzed": len(items), "negative": len(neg),
            "latest": max(dates) if dates else None,
            "avg_score": round(sum(scores) / len(scores), 2) if scores else None,
            "negative_examples": [str(it.get("comment", ""))[:160] for it in neg[:5]]}


def _record_findings(db: Session, prod: Product, p: dict, pid: str, rv: dict | None, today: date) -> None:
    """Only what the CJ API actually returned, quoted. Supplier rating, order history, policies, response rate
    and fulfillment history are NOT in the API and are left for sourced research (assessment: INSUFFICIENT)."""
    sup = str(p.get("supplierName") or "")
    base = dict(source_type="cj_api", accessed_on=today, scope="product", supplier_name=sup,
                actor="agent:supplier_research", today=today, commit=False)
    created = p.get("createAt")
    if isinstance(created, (int, float)):
        d = datetime.fromtimestamp(created / 1000, UTC).date().isoformat()
        record_finding(db, prod, item="product_listed_since", value=d, status="verified",
                       source_url=f"{BASE}/product/listV2?keyWord=&pid={pid}",
                       excerpt=f"listV2 product {pid}: createAt={created} ({d})",
                       note="CJ listing creation date: listing age only - never proof of sales volume", **base)
    record_finding(db, prod, item="product_order_count", status="unavailable",
                   note="the read-only CJ API endpoints used here return no order count for this product; it must "
                        "be documented from the product listing or the supplier (never estimated from listing age)",
                   **base)
    if rv is None:
        return
    url = f"{BASE}/product/productComments?pid={pid}"
    record_finding(db, prod, item="product_review_count", value=str(rv["total"]), status="verified", source_url=url,
                   excerpt=f"productComments pid={pid}: total={rv['total']}", **base)
    if rv["latest"]:
        record_finding(db, prod, item="latest_review_date", value=rv["latest"].isoformat(), status="verified",
                       source_url=url, excerpt=f"newest commentDate in returned page: {rv['latest'].isoformat()}",
                       **base)
    if rv["analyzed"]:
        record_finding(db, prod, item="reviews_analyzed", value=str(rv["analyzed"]), status="verified",
                       source_url=url, excerpt=f"productComments returned {rv['analyzed']} reviews (first page)",
                       **base)
        quotes = " | ".join(rv["negative_examples"]) or "no review matched the quality keywords"
        record_finding(db, prod, item="negative_quality_reviews", value=str(rv["negative"]), status="inferred",
                       source_url=url, excerpt=f"{rv['negative']} keyword matches: {quotes}"[:2000],
                       note="keyword match (EN/ES) only - a person or agent must read each review and record a "
                            "verified count", **base)


def run(db: Session, client: CJClient, *, actor: str = "agent:product_research", max_calls: int = 200,
        keywords: dict[str, list[str]] | None = None, today: date | None = None) -> RunReport:
    if actor != "owner":                 # unattended runs only after the owner activates the system
        from app.activation import require_active
        require_active(db)
    today = today or datetime.now(UTC).date()
    rep = RunReport(started=datetime.now(UTC).isoformat())
    agent = ProductResearchAgent(db)
    agent.act("research.products", {"source": "cj_api", "max_calls": max_calls})
    supplier = db.scalar(select(Supplier).where(Supplier.platform == "cj")) or Supplier(
        name="CJdropshipping", platform="cj", has_us_warehouse=True)
    db.add(supplier)
    db.flush()

    def budget_left(needed: int = 1) -> bool:
        return client.calls_today + needed <= max_calls

    for category, words in (keywords or FOCUS_KEYWORDS).items():
        for kw in words:
            if not budget_left():
                rep.errors.append("per-run API call budget reached")
                break
            try:
                products = client.search(kw)
            except CJError as e:
                rep.errors.append(str(e))
                continue
            for p in products:
                if not budget_left(3):          # variants + freight + reviews
                    break
                rep.searched += 1
                pid = str(p.get("id"))
                ref = f"cj:{pid}"
                if db.scalar(select(Product.id).where(Product.external_ref == ref)):
                    rep.rejected["already researched"] += 1
                    continue
                try:
                    list_cost = D(str(p.get("nowPrice") or p.get("sellPrice") or "0").split("-")[0])
                except ArithmeticError:
                    rep.rejected["unparseable price"] += 1
                    continue
                if list_cost <= 0 or list_cost > MAX_SUPPLIER_COST:
                    rep.rejected["supplier cost outside workable range"] += 1
                    continue
                try:
                    variants = [v for v in client.variants(pid) if v.get("vid")]
                    if not variants:
                        rep.rejected["no variant with US stock"] += 1
                        continue
                    v = min(variants, key=lambda v: D(str(v.get("variantSellPrice") or list_cost)))
                    cost = D(str(v.get("variantSellPrice") or list_cost))
                    quotes = client.freight(str(v["vid"]))
                except CJError as e:
                    rep.errors.append(f"{pid}: {e}")
                    continue
                quotes = [q for q in quotes if q.get("logisticPrice") is not None]
                if not quotes:
                    rep.rejected["no US->US shipping quote"] += 1
                    continue
                fast = [q for q in quotes if (_max_days(q.get("logisticAging")) or 99) <= 7]
                q = min(fast or quotes, key=lambda q: D(str(q["logisticPrice"])))
                ship, days = D(str(q["logisticPrice"])), _max_days(q.get("logisticAging"))
                price, reasons = _choose_price(cost, ship, days)
                if price is None:
                    rep.rejected["fails kill rules at every price $34.99-59.99"] += 1
                    continue
                try:
                    rv = _reviews_evidence(client.reviews(pid), today)
                except CJError as e:
                    rep.errors.append(f"{pid} reviews: {e}")
                    rv = None
                created = p.get("createAt")
                months = round((datetime.now(UTC).timestamp() * 1000 - created) / (30.4 * 86400_000), 1) \
                    if isinstance(created, (int, float)) else None
                prod = Product(name=str(p.get("nameEn", ""))[:200], category=category, data_source="cj_api",
                               external_ref=ref, suggested_price_cents=int(price * 100),
                               description=str(p.get("description") or "")[:2000],
                               notes=f"keyword '{kw}'; listed by {p.get('listedNum')} stores; image {p.get('bigImage')}")
                db.add(prod)
                db.flush()
                db.add(SupplierOffer(product_id=prod.id, supplier_id=supplier.id, unit_cost_cents=int(cost * 100),
                                     shipping_to_us_cents=int(ship * 100), ship_days_min=0, ship_days_max=days or 0,
                                     ships_from="US", tracking=True, source_url=f"cj:pid={pid};vid={v['vid']}"))
                listed = int(p.get("listedNum") or 0)
                crit = {"competition": Evidence(10 if listed < 50 else 7 if listed < 200 else 4 if listed < 1000 else 2,
                                                f"listed by {listed} stores on CJ", "cj_api")}
                if rv and rv["analyzed"] >= 10:
                    share = rv["negative"] / rv["analyzed"]
                    crit["refund_risk"] = Evidence(max(0.0, 10 - share * 100),
                                                   f"{rv['negative']}/{rv['analyzed']} reviews mention quality "
                                                   f"problems (keyword match, verify)", "cj_api")
                agent.score_product(prod, unit=UnitInputs(price=price, product_cost=cost, shipping_cost=ship),
                                    ship_days_max=days, criteria=crit)
                _record_findings(db, prod, p, pid, rv, today)
                assess_from_findings(db, prod, "agent:supplier_research", today)
                rep.saved.append({"product_id": prod.id, "name": prod.name, "category": category, "price": str(price),
                                  "cost": str(cost), "shipping": str(ship), "ship_days": days,
                                  "reviews": rv["total"] if rv else None})
    rep.calls = client.calls_today
    audit.record(db, actor, "research.cj_run", "done", saved=len(rep.saved), seen=rep.searched,
                 calls=rep.calls, errors=len(rep.errors))
    db.commit()
    return rep
