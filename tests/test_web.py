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
