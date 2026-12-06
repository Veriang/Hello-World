from tests.conftest import PW


def test_dashboard_requires_login(client):
    assert client.get("/", follow_redirects=False).status_code == 303
    assert client.get("/api/finance/summary").status_code == 401
    assert client.get("/api/health").status_code == 200


def test_wrong_password_rejected_and_rate_limited(client):
    for _ in range(5):
        assert client.post("/login", data={"password": "nope"}).status_code == 401
    assert client.post("/login", data={"password": PW}).status_code == 429


def test_pages_render(owner_client):
    for p in ["/", "/products", "/approvals", "/finance", "/activity", "/settings", "/store"]:
        r = owner_client.get(p)
        assert r.status_code == 200, p


def test_settings_never_shows_secrets(owner_client, monkeypatch):
    r = owner_client.get("/settings")
    assert "test-secret-key" not in r.text and "$2b$" not in r.text


def test_add_product_via_api_and_brief(owner_client):
    body = {"name": "Magnetic cable organizer", "category": "home office", "is_simulated": True,
            "price": "24.99", "product_cost": "3.10", "shipping_cost": "3.90", "cpa": "9",
            "ship_days_max": 8, "criteria": {"demand": {"score": 7, "evidence": "example"}}}
    r = owner_client.post("/api/products", json=body)
    assert r.status_code == 201, r.text
    assert r.json()["confidence"] == 0.0           # simulated evidence earns no confidence
    brief = owner_client.get("/api/brief").json()
    assert brief["top_products"][0]["simulated"] is True
    assert any("SIMULATED" in i for i in brief["issues"])
    page = owner_client.get(f"/products/{r.json()['id']}")
    assert "SIMULATED" in page.text


def test_add_product_via_form(owner_client):
    r = owner_client.post("/products", data={"name": "Test item", "price": "30", "product_cost": "5",
                                             "shipping_cost": "4", "ship_days_max": "6",
                                             "ev_demand": "1.2k monthly searches", "sc_demand": "6"},
                          follow_redirects=False)
    assert r.status_code == 303
    assert "Test item" in owner_client.get(r.headers["location"]).text


def test_approve_via_api(owner_client, db):
    from app.permissions import Gate
    r = Gate(db).check("agent:x", "spend.money", {"i": 1}, amount_cents=1000,
                       reason="r", expected_benefit="b", downside_risk="d")
    out = owner_client.post(f"/api/approvals/{r.approval_id}/decide", json={"approve": True})
    assert out.json()["status"] == "approved"
    again = owner_client.post(f"/api/approvals/{r.approval_id}/decide", json={"approve": True})
    assert again.status_code == 409


def test_full_test_flow_through_dashboard(owner_client, db):
    from app.models import ProductTest
    from app.research.scoring import JUDGEMENT_CRITERIA
    ev = {f"ev_{k}": f"observed evidence for {k}" for k in JUDGEMENT_CRITERIA}
    sc = {f"sc_{k}": "7" for k in JUDGEMENT_CRITERIA}
    r = owner_client.post("/products", data={"name": "Flow item", "price": "39.99", "product_cost": "7",
                                             "shipping_cost": "5", "ship_days_max": "7", **ev, **sc},
                          follow_redirects=False)
    pid = int(r.headers["location"].rsplit("/", 1)[1])
    from datetime import UTC, datetime
    from app.models import OrganicTest
    db.add(OrganicTest(product_id=pid, rules_version="x", ends_at=datetime.now(UTC), status="green"))
    db.commit()
    r = owner_client.post(f"/products/{pid}/plan-test", data={}, follow_redirects=False)
    assert r.status_code == 303, r.text
    t = db.query(ProductTest).one()
    page = owner_client.get(f"/tests/{t.id}").text
    assert "Waiting for your approval" in page and "24.53" in page
    owner_client.post(f"/approvals/{t.approval_id}", data={"decision": "approve"})
    owner_client.post(f"/tests/{t.id}/start")
    owner_client.post(f"/tests/{t.id}/results", data={"spend": "26", "purchases": "0", "revenue": "0"})
    page = owner_client.get(f"/tests/{t.id}").text
    assert "killed" in page and "Owner exception" in page
    assert "proposal – confirm" in owner_client.get("/settings").text


def test_rejected_product_cannot_be_tested_via_dashboard(owner_client):
    r = owner_client.post("/products", data={"name": "Cheap item", "price": "15", "product_cost": "4",
                                             "shipping_cost": "3", "ship_days_max": "7"}, follow_redirects=False)
    pid = int(r.headers["location"].rsplit("/", 1)[1])
    page = owner_client.post(f"/products/{pid}/plan-test", data={}).text
    assert "break-even CPA" in page


def test_unevidenced_product_cannot_be_tested_via_dashboard(owner_client):
    r = owner_client.post("/products", data={"name": "No evidence", "price": "39.99", "product_cost": "7",
                                             "shipping_cost": "5", "ship_days_max": "7"}, follow_redirects=False)
    pid = int(r.headers["location"].rsplit("/", 1)[1])
    assert "confidence 0%" in owner_client.post(f"/products/{pid}/plan-test", data={}).text


def test_organic_flow_through_dashboard(owner_client, db):
    r = owner_client.post("/products", data={"name": "Drawer organizer", "category": "Home organization",
                                             "price": "39.99", "product_cost": "7", "shipping_cost": "5",
                                             "ship_days_max": "6",
                                             "ev_supplier_reliability": "CJ supplier 4.8, 2k orders", "sc_supplier_reliability": "7",
                                             "ev_refund_risk": "reviews: 3% damage complaints", "sc_refund_risk": "6"},
                          follow_redirects=False)
    pid = int(r.headers["location"].rsplit("/", 1)[1])
    r = owner_client.post(f"/products/{pid}/organic", follow_redirects=False)
    assert r.status_code == 303
    url = r.headers["location"]
    owner_client.post(url + "/post", data={"hook": "Your junk drawer, fixed in 10 seconds", "angle": "before_after",
                                           "media_source": "supplier_footage", "license_ref": "CJ media permission",
                                           "depicts_product": "on", "platforms": ["tiktok", "instagram", "youtube"]})
    page = owner_client.get(url).text
    assert "1/28" in page, page[:3000]
    owner_client.post(url + "/metrics", data={"platform": "tiktok", "views": "1200", "link_clicks": "45",
                                              "raw_sessions": "50", "bot_sessions": "5", "checkouts": "1",
                                              "purchases": "1", "source_note": "Shopify UTM"})
    owner_client.post(url + "/evaluate")
    page = owner_client.get(url).text
    assert "GREEN" in page and "3.75%" in page and ">45<" in page
