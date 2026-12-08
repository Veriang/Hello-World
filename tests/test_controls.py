"""Content budget, activation gating and secret redaction."""
import pytest

from app import audit, content_budget, ledger
from app.activation import REVIEW_ITEMS, is_active, require_active, NotActive, set_active
from app.models import AuditLog, Notification
from app.permissions import ApprovalInvalid, BudgetExceeded, Gate, decide

WHY = dict(reason="AI video credits for the first product", expected_benefit="28 videos",
           downside_risk="credits wasted if product fails")


def test_content_purchase_needs_approval_and_justification(db):
    with pytest.raises(ApprovalInvalid):
        Gate(db).check("agent:content", "content.purchase", {"tool": "x"}, amount_cents=2000)
    r = Gate(db).check("agent:content", "content.purchase", {"tool": "x"}, amount_cents=2000, **WHY)
    assert not r.allowed and r.status == "pending_approval"
    assert content_budget.summary(db)["approved_cents"] == 0      # nothing reserved until the owner decides


def test_content_cap_is_100_including_pending_requests(db):
    Gate(db).check("agent:content", "content.purchase", {"tool": "a"}, amount_cents=6000, **WHY)
    with pytest.raises(BudgetExceeded, match="content budget"):
        Gate(db).check("agent:content", "content.purchase", {"tool": "b"}, amount_cents=4500, **WHY)
    Gate(db).check("agent:content", "content.purchase", {"tool": "b"}, amount_cents=4000, **WHY)


def test_approved_purchase_reserves_then_counts_and_cost_metrics(db):
    r = Gate(db).check("agent:content", "content.purchase", {"tool": "a"}, amount_cents=3000, **WHY)
    decide(db, r.approval_id, True, "ok")
    s = content_budget.summary(db)
    assert s["approved_cents"] == 3000 and s["purchased_cents"] == 0 and s["remaining_cap_cents"] == 7000
    assert ledger.summary(db)["committed"] == 3000
    Gate(db).check("owner", "content.purchase", {"tool": "a"}, amount_cents=3000, approval_id=r.approval_id)
    content_budget.record_usage(db, tool="a", cost_cents=1200, videos_generated=8, actor="agent:content")
    s = content_budget.summary(db)
    assert s["purchased_cents"] == 3000 and s["cost_per_video_cents"] == 150
    assert s["cost_per_published_cents"] is None          # nothing published yet
    assert db.query(Notification).count() == 0


def test_usage_beyond_purchases_raises_critical_alert(db):
    content_budget.record_usage(db, tool="mystery", cost_cents=500, videos_generated=2, actor="agent:content")
    assert db.query(Notification).one().level == "critical"


def test_usage_validation(db):
    with pytest.raises(content_budget.ContentBudgetError):
        content_budget.record_usage(db, tool="", cost_cents=1, videos_generated=1, actor="x")
    with pytest.raises(content_budget.ContentBudgetError):
        content_budget.record_usage(db, tool="a", cost_cents=-1, videos_generated=1, actor="x")


def test_activation_requires_every_review_item(db):
    assert not is_active(db)
    with pytest.raises(NotActive):
        require_active(db)
    with pytest.raises(ValueError, match="Claude API spending limit"):
        set_active(db, True, list(REVIEW_ITEMS[:-1]))
    set_active(db, True, list(REVIEW_ITEMS), "reviewed with my wife")
    assert is_active(db)
    set_active(db, False, [])
    assert not is_active(db)
    assert db.query(AuditLog).filter(AuditLog.action.like("system.%")).count() == 2


def test_activation_lapses_when_the_reviewed_rules_change(db, monkeypatch):
    from app import activation
    set_active(db, True, list(REVIEW_ITEMS))
    monkeypatch.setattr(activation, "REVIEW_VERSION", "next-version")
    assert not is_active(db)                       # switches OFF, never on


def test_audit_redacts_credentials(db):
    e = audit.record(db, "x", "y", "z", api_key="CJUserNum@api@abcdef123", headers={"CJ-Access-Token": "tok"},
                     msg="failed with Bearer abc.def and CJUserNum@api@zzz", nested=[{"password": "p"}])
    text = str(e.detail)
    for secret in ("abcdef123", "tok", "abc.def", "zzz", "'p'"):
        assert secret not in text
    assert e.detail["msg"].startswith("failed with [REDACTED]")
