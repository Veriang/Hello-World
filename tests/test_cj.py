"""CJ client safety + research workflow. All HTTP is MOCKED (httpx.MockTransport) - SIMULATED data only."""
import json
from datetime import date

import httpx
import pytest

from app.integrations import cj
from app.integrations.cj import CJClient, CJError, CJForbidden
from app.models import AuditLog, Product, SupplierAssessment, SupplierOffer
from app.research import cj_research

FAKE_KEY = "CJUserNum@api@fake0000secret"
FAKE_TOKEN = "fake-access-token-1234567890"


def ok(data):
    return httpx.Response(200, json={"code": 200, "result": True, "success": True, "message": "Success", "data": data})


class FakeCJ:
    """Minimal fake of the documented responses. Records every request."""

    def __init__(self, products=None, price="6.50", ship="4.20", aging="2-5", comments=None):
        self.requests: list[httpx.Request] = []
        self.products = products if products is not None else [
            {"id": "P1", "nameEn": "Under sink organizer", "sellPrice": "6.50", "listedNum": 40,
             "supplierName": "CJ Seller A", "createAt": 1_700_000_000_000, "bigImage": "img"}]
        self.price, self.ship, self.aging = price, ship, aging
        self.comments = comments if comments is not None else [
            {"comment": "Great, sturdy", "commentDate": "2026-11-20T10:00:00", "score": "5"}] * 18 + [
            {"comment": "Arrived broken", "commentDate": "2026-11-01T10:00:00", "score": "1"},
            {"comment": "flimsy plastic", "commentDate": "2026-10-01T10:00:00", "score": "2"}]

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.requests.append(req)
        path = req.url.path.removeprefix("/api2.0/v1")
        if path == "/authentication/getAccessToken":
            return ok({"accessToken": FAKE_TOKEN})
        if path == "/product/listV2":
            return ok({"content": [{"productList": self.products}]})
        if path == "/product/variant/query":
            return ok([{"vid": "V1", "variantSellPrice": self.price}])
        if path == "/logistic/freightCalculate":
            return ok([{"logisticName": "USPS", "logisticPrice": self.ship, "logisticAging": self.aging}])
        if path == "/product/productComments":
            return ok({"total": len(self.comments), "list": self.comments})
        return httpx.Response(404, json={"code": 404})


def client(fake=None, **kw):
    fake = fake or FakeCJ()
    return CJClient(api_key=FAKE_KEY, transport=httpx.MockTransport(fake), sleep=lambda s: None, **kw), fake


# ---------- safety ----------
def test_requires_credentials_from_environment(monkeypatch):
    from app.config import Settings
    monkeypatch.delenv("CJ_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("CJ_API_KEY", raising=False)
    monkeypatch.setattr("app.config.get_settings", lambda: Settings(_env_file=None))
    with pytest.raises(CJError, match=r"\.env"):
        cj.client_from_env()


def test_reads_key_from_dotenv_settings(monkeypatch):
    from app.config import Settings
    monkeypatch.delenv("CJ_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("CJ_API_KEY", raising=False)
    monkeypatch.setattr("app.config.get_settings", lambda: Settings(_env_file=None, cj_api_key="SIMULATED-KEY"))
    assert "SIMULATED-KEY" not in repr(cj.client_from_env())


@pytest.mark.parametrize("method,path", [("POST", "/shopping/order/createOrderV2"), ("POST", "/shopping/pay/payBalance"),
                                         ("POST", "/product/addToMyProduct"), ("GET", "/shopping/order/list"),
                                         ("POST", "/product/listV2")])
def test_anything_but_read_only_endpoints_is_refused_before_any_request(method, path):
    c, fake = client()
    with pytest.raises(CJForbidden):
        c._call(method, path, json={})
    assert fake.requests == []


def test_no_order_or_payment_methods_exist():
    names = [n for n in dir(CJClient) if not n.startswith("__")]
    assert not [n for n in names if any(w in n.lower() for w in ("order", "pay", "buy", "purchase", "cart"))]
    assert all(m in ("GET", "POST") and not any(w in p for w in ("order", "pay", "shopping")) for m, p in cj.READ_ONLY)


def test_credentials_never_in_repr_or_errors():
    def boom(req):
        return httpx.Response(200, json={"code": 1600001, "result": False, "message": f"bad key {FAKE_KEY}"})
    c = CJClient(api_key=FAKE_KEY, transport=httpx.MockTransport(boom), sleep=lambda s: None)
    assert FAKE_KEY not in repr(c) and FAKE_KEY not in str(vars(c))
    with pytest.raises(CJError) as e:
        c.search("x")
    # the API may echo things back; our error text is truncated but redaction happens at audit time
    from app.audit import redact
    assert FAKE_KEY not in redact(str(e.value))


def test_token_sent_only_as_header_and_key_only_to_auth_endpoint():
    c, fake = client()
    c.search("closet organizer")
    auth, search = fake.requests
    assert json.loads(auth.content) == {"apiKey": FAKE_KEY}
    assert search.headers["CJ-Access-Token"] == FAKE_TOKEN
    assert FAKE_KEY not in str(search.url) and FAKE_TOKEN not in str(search.url)


def test_rate_limit_errors_are_reported():
    c = CJClient(access_token=FAKE_TOKEN, transport=httpx.MockTransport(lambda r: httpx.Response(429)),
                 sleep=lambda s: None)
    with pytest.raises(CJError, match="rate limit"):
        c.search("x")


def test_throttle_one_per_second_and_daily_budget(monkeypatch):
    slept = []
    t = [100.0]
    c = CJClient(access_token=FAKE_TOKEN, transport=httpx.MockTransport(FakeCJ()), sleep=slept.append,
                 clock=lambda: t[0])
    c.search("a")
    c.search("b")
    assert slept and slept[-1] == pytest.approx(cj.MIN_INTERVAL_S)
    monkeypatch.setattr(cj, "DAILY_LIMIT", 3)
    c.search("c")
    with pytest.raises(CJError, match="daily"):
        c.search("d")


# ---------- research workflow ----------
KW = {"Home organization": ["under sink organizer"]}


def test_research_saves_candidate_with_partial_supplier_assessment(db):
    c, fake = client()
    rep = cj_research.run(db, c, actor="owner", keywords=KW, today=date(2026, 12, 7))
    assert len(rep.saved) == 1, rep.as_dict()
    p = db.query(Product).one()
    assert p.data_source == "cj_api" and p.external_ref == "cj:P1" and not p.is_simulated
    assert p.suggested_price_cents == 3499            # lowest grid price that passes the kill rules
    off = db.query(SupplierOffer).one()
    assert (off.unit_cost_cents, off.shipping_to_us_cents, off.ship_days_max, off.ships_from) == (650, 420, 5, "US")
    a = db.query(SupplierAssessment).one()
    # CJ API has no rating / order history / policies / response rate -> must be researched before launch
    assert a.outcome == "insufficient"
    missing = " | ".join(a.result["missing"])
    assert all(x in missing for x in ("supplier rating", "total order history", "refund policy"))
    # every API fact is stored as a sourced finding; the keyword-based negative count is only INFERRED
    from app.models import SupplierFinding
    f = {x.item: x for x in db.query(SupplierFinding)}
    assert f["product_review_count"].status == "verified" and f["product_review_count"].value == "20"
    assert f["product_review_count"].source_url.startswith("https://developers.cjdropshipping.com/")
    assert f["product_listed_since"].status == "verified" and f["product_listed_since"].accessed_on
    assert f["negative_quality_reviews"].status == "inferred" and "Arrived broken" in f["negative_quality_reviews"].excerpt
    assert a.evidence["negative_quality_reviews"] is None          # inferred never counts
    assert a.evidence["reviews_analyzed"] == 20
    assert db.query(AuditLog).filter_by(action="research.cj_run").count() == 1


def test_research_never_calls_anything_outside_the_allowlist(db):
    c, fake = client()
    cj_research.run(db, c, actor="owner", keywords=KW)
    called = {(r.method, r.url.path.removeprefix("/api2.0/v1")) for r in fake.requests}
    assert called <= cj.READ_ONLY


def test_research_rejects_products_failing_kill_rules(db):
    c, _ = client(FakeCJ(price="30.00", ship="12.00"))
    rep = cj_research.run(db, c, actor="owner", keywords=KW)
    assert not rep.saved and rep.rejected


def test_research_rejects_slow_shipping(db):
    c, _ = client(FakeCJ(aging="12-20"))
    rep = cj_research.run(db, c, actor="owner", keywords=KW)
    assert not rep.saved


def test_research_skips_expensive_items_without_spending_api_calls(db):
    c, fake = client(FakeCJ(products=[{"id": "P9", "nameEn": "Big rack", "sellPrice": "48.00"}]))
    rep = cj_research.run(db, c, actor="owner", keywords=KW)
    assert not rep.saved and len(fake.requests) == 2          # auth + search only


def test_research_does_not_duplicate_products(db):
    c, _ = client()
    cj_research.run(db, c, actor="owner", keywords=KW)
    rep = cj_research.run(db, c, actor="owner", keywords=KW)
    assert db.query(Product).count() == 1 and rep.rejected["already researched"] == 1


def test_research_respects_per_run_call_budget(db):
    c, fake = client()
    rep = cj_research.run(db, c, actor="owner", keywords={"Home organization": ["a", "b", "c"]}, max_calls=3)
    assert len(fake.requests) <= 4 and "budget" in " ".join(rep.errors)


def test_research_records_no_credentials(db):
    c, _ = client()
    cj_research.run(db, c, actor="owner", keywords=KW)
    dump = " ".join(str(r.detail) for r in db.query(AuditLog))
    dump += " ".join(str(a.evidence) for a in db.query(SupplierAssessment))
    assert FAKE_KEY not in dump and FAKE_TOKEN not in dump


def test_unattended_research_requires_activation(db):
    from app.activation import NotActive
    c, fake = client()
    with pytest.raises(NotActive):
        cj_research.run(db, c, keywords=KW)          # default actor = agent:product_research
    assert fake.requests == []
    from tests.conftest import activate
    activate(db)
    assert cj_research.run(db, c, keywords=KW).saved
