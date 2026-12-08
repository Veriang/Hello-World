import hashlib

import pytest

from app.config import get_settings
from app.models import AuditLog, Product, ProductScore
from tests.conftest import DISCLOSURES, hyp, research_items, strategy_hypotheses

TOKEN = "cst_test-token"


@pytest.fixture
def api(client, monkeypatch, db):
    monkeypatch.setattr(get_settings(), "content_api_token_hash", hashlib.sha256(TOKEN.encode()).hexdigest())
    p = Product(name="Shower squeegee", category="Cleaning tools")
    db.add(p)
    db.flush()
    ev = {k: {"score": 7, "evidence": "supplier data", "source": "manual"} for k in ("supplier_reliability", "refund_risk")}
    db.add(ProductScore(product_id=p.id, scoring_version="v1", total=70, confidence=0.3, breakdown=ev, knockouts=[], inputs={}))
    db.commit()
    from tests.conftest import activate, approve_supplier
    approve_supplier(db, p)
    activate(db)
    from app.organic import service as org
    t = org.start(db, p)
    from tests.conftest import ready_creative
    ready_creative(db, t.id)
    client.headers["Authorization"] = f"Bearer {TOKEN}"
    return client, t


GOOD = {"hook": "Your shower glass, 15 seconds", "angle": "demo", "platforms": ["tiktok", "youtube"],
        "media_source": "supplier_footage", "license_ref": "CJ supplier media permission #123",
        "product_url": "https://shop.example/products/squeegee", "footage_accuracy_checked": True,
        **hyp("demo")}


def test_rejects_missing_or_wrong_token(client, db, monkeypatch):
    monkeypatch.setattr(get_settings(), "content_api_token_hash", hashlib.sha256(TOKEN.encode()).hexdigest())
    assert client.get("/api/content/active").status_code == 401
    assert client.get("/api/content/active", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert db.query(AuditLog).filter_by(action="content_api.auth", outcome="denied").count() == 2


def test_disabled_when_no_token_configured(client):
    assert client.get("/api/content/active", headers={"Authorization": "Bearer anything"}).status_code == 401


def test_active_lists_test_with_used_hooks_and_rules(api):
    c, t = api
    r = c.get("/api/content/active").json()
    assert r[0]["organic_test_id"] == t.id and r[0]["target"] == 28 and r[0]["rules"]


def test_log_post_returns_tracking_links_and_enforces_rules(api):
    c, t = api
    r = c.post(f"/api/content/organic/{t.id}/posts", json=GOOD)
    assert r.status_code == 201, r.text
    j = r.json()
    assert j["is_original"] and "utm_content=" + j["creative_code"] in j["tracking_links"]["tiktok"]
    bad = dict(GOOD, media_source="ai_generated", ai_label_applied=True)
    r = c.post(f"/api/content/organic/{t.id}/posts", json=bad)
    assert r.status_code == 422 and "may not depict the product" in r.json()["detail"]
    assert c.post(f"/api/content/organic/{t.id}/posts", json=GOOD).json()["is_original"] is False


def test_metrics_and_scope_limits(api):
    c, t = api
    pid = c.post(f"/api/content/organic/{t.id}/posts", json=GOOD).json()["post_id"]
    r = c.post(f"/api/content/organic/{t.id}/metrics", json={"platform": "tiktok", "post_id": pid,
               "source_note": "TikTok + Shopify UTM", "values": {"views": 900, "raw_sessions": 30, "bot_sessions": 4}})
    assert r.status_code == 201 and r.json()["genuine_visits"] == 26
    assert c.post(f"/api/content/organic/{t.id}/metrics", json={"platform": "tiktok", "source_note": "x",
                  "values": {"likes_as_purchases": 1}}).status_code == 422
    # The content token gives no owner powers
    assert c.get("/api/finance/summary").status_code == 401
    assert c.post("/api/approvals/1/decide", json={"approve": True}).status_code == 401


def test_locked_until_owner_activates(api, db):
    c, t = api
    from app.activation import set_active
    set_active(db, False, [])
    assert c.get("/api/content/active").status_code == 423


def test_performance_ranks_by_purchases_not_views(api):
    c, t = api
    a = c.post(f"/api/content/organic/{t.id}/posts", json=GOOD).json()
    b = c.post(f"/api/content/organic/{t.id}/posts", json=dict(GOOD, hook="Nobody cleans glass like this",
                                                                **hyp("frustration"), concept="hotel-maid story")).json()
    c.post(f"/api/content/organic/{t.id}/metrics", json={"platform": "tiktok", "post_id": a["post_id"],
           "values": {"views": 90000, "link_clicks": 200, "raw_sessions": 150}, "source_note": "Shopify"})
    c.post(f"/api/content/organic/{t.id}/metrics", json={"platform": "tiktok", "post_id": b["post_id"],
           "values": {"views": 3000, "link_clicks": 40, "raw_sessions": 30, "checkouts": 1, "purchases": 1},
           "source_note": "Shopify"})
    r = c.get(f"/api/content/organic/{t.id}/performance").json()
    assert r["creatives"][0]["creative_code"] == b["creative_code"] and r["creatives"][0]["concept"] == "hotel-maid story"
    assert r["angles"]["common_frustration"]["purchases"] == 1


def test_usage_reporting_cannot_buy_anything(api, db):
    c, t = api
    from app.models import Approval, Notification
    r = c.post("/api/content/usage", json={"tool": "video-gen", "cost_cents": 300, "videos_generated": 2,
                                           "organic_test_id": t.id})
    assert r.status_code == 201, r.text
    assert db.query(Approval).count() == 0
    # nothing was approved/purchased, so usage is flagged to the owner
    assert db.query(Notification).filter_by(level="critical").count() == 1


def test_research_strategy_review_and_learning_endpoints(client, db, monkeypatch):
    monkeypatch.setattr(get_settings(), "content_api_token_hash", hashlib.sha256(TOKEN.encode()).hexdigest())
    from app.organic import service as org
    from tests.conftest import activate, approve_supplier
    p = Product(name="Drawer organizer", category="Home organization")
    db.add(p)
    db.flush()
    db.add(ProductScore(product_id=p.id, scoring_version="v1", total=70, confidence=0.7, breakdown={}, knockouts=[],
                        inputs={}))
    db.commit()
    approve_supplier(db, p)
    activate(db)
    t = org.start(db, p)
    h = {"Authorization": f"Bearer {TOKEN}"}
    post = dict(GOOD, hook="Pipes in the way?", **hyp("pipes"))
    assert "research brief" in client.post(f"/api/content/organic/{t.id}/posts", json=post, headers=h).json()["detail"]
    assert client.get("/api/content/active", headers=h).json()[0]["creative_readiness"]["ready"] is False
    bad = client.post(f"/api/content/organic/{t.id}/research", json={"items": research_items()[:5]}, headers=h)
    assert bad.status_code == 422
    assert client.post(f"/api/content/organic/{t.id}/research", json={"items": research_items(), "disclosures": DISCLOSURES},
                       headers=h).status_code == 201
    assert client.post(f"/api/content/organic/{t.id}/strategy", json={"hypotheses": strategy_hypotheses()},
                       headers=h).status_code == 201
    assert client.get(f"/api/content/organic/{t.id}/creative", headers=h).json()["readiness"]["ready"]
    pid = client.post(f"/api/content/organic/{t.id}/posts", json=post, headers=h).json()["post_id"]
    r = client.post(f"/api/content/posts/{pid}/review", json={"result": "supported", "note": "looks great to me so far, I like it"},
                    headers=h)
    assert r.status_code == 422 and "inconclusive" in r.json()["detail"]
    lr = client.get("/api/content/learning", headers=h).json()
    assert lr["angle"][0]["value"] == "problem_solution"
    assert "cents" not in str(lr) and "supplier" not in str(lr).lower()
