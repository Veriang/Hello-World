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
    # blocked until the supplier is assessed (never inspected physically)
    assert "no supplier risk assessment" in owner_client.post(f"/products/{pid}/organic").text
    from datetime import UTC, datetime

    from tests.conftest import URL, good_findings, hyp, ready_creative
    today = datetime.now(UTC).date()
    bad = owner_client.post(f"/products/{pid}/finding", data={
        "item": "supplier_rating", "value": "4.8", "status": "verified", "scope": "supplier",
        "source_type": "ai_summary", "source_url": URL, "accessed_on": today.isoformat(),
        "excerpt": "AI says the rating is 4.8"}).text
    assert "never primary evidence" in bad
    for item, (value, excerpt, scope, stype) in good_findings(today).items():
        owner_client.post(f"/products/{pid}/finding", data={
            "item": item, "value": value, "status": "verified", "scope": scope, "source_type": stype,
            "source_url": URL, "accessed_on": today.isoformat(), "excerpt": excerpt, "supplier_name": "CJ seller"})
    page = owner_client.post(f"/products/{pid}/assess").text
    assert "ACCEPTABLE" in page and "provisional" in page and "uncertainty" in page, page[:2000]
    assert "Store rating 4.8" in page                                  # exact evidence shown
    # first product: the owner must spot-check evidence before approving it
    assert "first product: spot-check" in owner_client.post(f"/products/{pid}/organic").text
    from app.models import SupplierFinding
    for fid in [f.id for f in db.query(SupplierFinding).filter_by(product_id=pid).limit(3)]:
        owner_client.post(f"/products/{pid}/spotcheck", data={"finding_id": fid, "result": "passed",
                                                              "note": "opened the page, matches"})
    r = owner_client.post(f"/products/{pid}/organic", follow_redirects=False)
    assert r.status_code == 303
    url = r.headers["location"]
    assert "No videos can be logged yet" in owner_client.get(url).text
    ready_creative(db, int(url.rsplit("/", 1)[1]))
    owner_client.post(url + "/post", data={"hook": "Your junk drawer, fixed in 10 seconds",
                                           "media_source": "supplier_footage", "license_ref": "CJ media permission",
                                           "depicts_product": "on", "footage_accuracy_checked": "on",
                                           "platforms": ["tiktok", "instagram", "youtube"], **hyp("demo")})
    page = owner_client.get(url).text
    assert "1/28" in page, page[:3000]
    owner_client.post(url + "/metrics", data={"platform": "tiktok", "views": "1200", "link_clicks": "45",
                                              "raw_sessions": "50", "bot_sessions": "5", "checkouts": "1",
                                              "purchases": "1", "source_note": "Shopify UTM"})
    owner_client.post(url + "/evaluate")
    page = owner_client.get(url).text
    assert "GREEN" in page and "3.75%" in page and ">45<" in page


def test_activation_panel_requires_all_reviews(owner_client, db):
    from app.activation import REVIEW_ITEMS, is_active
    assert "NOT ACTIVE" in owner_client.get("/settings").text
    assert "System not activated" in owner_client.get("/").text
    page = owner_client.post("/settings/activation", data={"active": "1", "reviewed": list(REVIEW_ITEMS[:2])}).text
    assert "review these before activating" in page and not is_active(db)
    owner_client.post("/settings/activation", data={"active": "1", "reviewed": list(REVIEW_ITEMS), "note": "ok"})
    assert is_active(db) and "ACTIVE" in owner_client.get("/settings").text


def test_complaint_pause_alert_and_owner_resume_via_dashboard(owner_client, db):
    from app.models import Product
    p = Product(name="Toiletry bag", category="Travel accessories")
    db.add(p)
    db.commit()
    for i in (1, 2):
        owner_client.post(f"/products/{p.id}/order", data={"external_id": f"#{i}", "amount": "39.99",
                                                            "delivered_at": f"2027-01-0{i}"})
        owner_client.post(f"/products/{p.id}/complaint", data={"category": "damage", "order_external_id": f"#{i}",
                                                                "description": "torn seam on arrival",
                                                                "source_ref": f"email SIM-{i} with photo"})
    page = owner_client.get(f"/products/{p.id}").text
    assert "NEW SALES PAUSED" in page
    assert "Original complaints (2)" in page and "email SIM-2 with photo" in page
    assert "Quality complaints" in owner_client.get("/").text
    assert "20+ chars" in owner_client.post(f"/products/{p.id}/resume", data={"note": "fine"}).text
    owner_client.post(f"/products/{p.id}/resume", data={"note": "Supplier replaced stitching; verified photos"})
    assert "NEW SALES PAUSED" not in owner_client.get(f"/products/{p.id}").text


def test_finance_shows_content_budget_and_owner_marks_purchase(owner_client, db):
    from app.models import Approval
    from app.permissions import Gate, decide
    r = Gate(db).check("agent:content", "content.purchase", {"tool": "video"}, amount_cents=2500,
                       reason="credits", expected_benefit="videos", downside_risk="waste")
    decide(db, r.approval_id, True, "ok")
    page = owner_client.get("/finance").text
    assert "AI content budget" in page and "Mark bought" in page and "$75.00 left" in page
    owner_client.post(f"/finance/approval/{r.approval_id}/purchased", data={"note": "receipt 123"})
    assert db.get(Approval, r.approval_id).status == "executed"
    assert "Mark bought" not in owner_client.get("/finance").text


def test_suppliers_page_shows_provisional_calibration(owner_client):
    page = owner_client.get("/suppliers").text
    assert "provisional" in page and "tightening" in page
