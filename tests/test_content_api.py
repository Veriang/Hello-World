import hashlib

import pytest

from app.config import get_settings
from app.models import AuditLog, Product, ProductScore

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
    from app.organic import service as org
    t = org.start(db, p)
    client.headers["Authorization"] = f"Bearer {TOKEN}"
    return client, t


GOOD = {"hook": "Your shower glass, 15 seconds", "angle": "demo", "platforms": ["tiktok", "youtube"],
        "media_source": "supplier_footage", "license_ref": "CJ supplier media permission #123",
        "product_url": "https://shop.example/products/squeegee"}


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
