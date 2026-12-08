"""Enforced Claude API monthly limit (owner 2026-12-08). No real API calls: a fake SDK records what would
have been sent. All usage numbers are SIMULATED."""
import pathlib
import re
from types import SimpleNamespace

import anthropic
import httpx2
import pytest

from app import ledger
from app.ai import budget
from app.ai.client import AINotConfigured, BudgetedClaude
from app.models import AIUsage, LedgerEntry, Notification
from tests.conftest import activate

MSG = [{"role": "user", "content": "Summarise these three reviews in one line."}]


class FakeSDK:
    def __init__(self, usage=None, error=None):
        self.sent, self._usage, self._error = [], usage, error
        self.messages = self

    def create(self, **kw):
        self.sent.append(kw)
        if self._error:
            raise self._error
        return SimpleNamespace(usage=self._usage, content=[SimpleNamespace(type="text", text="ok")])


def usage(i=1000, o=200, cw=None, cr=None):
    return SimpleNamespace(input_tokens=i, output_tokens=o, cache_creation_input_tokens=cw, cache_read_input_tokens=cr)


def call(db, sdk, actor="agent:research", task="strategic_analysis", **kw):
    params = dict(max_tokens=1000, messages=MSG)
    params.update(kw)
    return BudgetedClaude(db, sdk=sdk).create(actor=actor, task=task, purpose="test", **params)


def console(db):
    budget.confirm_console_limit(db, "prepaid_credits", "SIMULATED: $20 prepaid, auto-reload off")


@pytest.fixture
def on(db):
    activate(db)
    console(db)
    return db


def test_no_call_until_the_anthropic_side_limit_is_confirmed(db):
    activate(db)
    sdk = FakeSDK(usage())
    with pytest.raises(budget.AIRequestRefused, match="Anthropic-side limit"):
        call(db, sdk, actor="owner")
    assert sdk.sent == []
    with pytest.raises(budget.AIRequestRefused):
        budget.confirm_console_limit(db, "trust me", "SIMULATED note here")
    console(db)
    call(db, sdk, actor="owner")
    assert len(sdk.sent) == 1


def test_routine_tasks_use_the_cost_effective_model_and_cannot_upgrade(on):
    sdk = FakeSDK(usage())
    for task in ("research_organization", "content_planning", "scripts", "reporting", "analytics"):
        call(on, sdk, task=task)
    assert {k["model"] for k in sdk.sent} == {"claude-haiku-5-5"}
    call(on, sdk, task="supplier_risk_assessment")
    assert sdk.sent[-1]["model"] == "claude-opus-5-5"
    with pytest.raises(budget.AIRequestRefused, match="not chosen per call"):
        call(on, sdk, task="reporting", model="claude-opus-5-5")
    with pytest.raises(budget.AIRequestRefused, match="unknown task"):
        call(on, sdk, task="anything")
    assert len(sdk.sent) == 6


def test_unpriced_model_is_refused_by_the_budget(on):
    with pytest.raises(budget.AIRequestRefused, match="no price"):
        budget.reserve(on, actor="agent:x", purpose="p", params=dict(model="claude-unknown-9", max_tokens=10,
                                                                       messages=MSG))


def test_agents_cannot_call_the_api_until_the_owner_activates(db):
    console(db)
    sdk = FakeSDK(usage())
    with pytest.raises(budget.AIRequestRefused, match="not activated"):
        call(db, sdk)
    assert sdk.sent == []
    call(db, sdk, actor="owner")                      # the owner can, still inside the limit
    assert len(sdk.sent) == 1


def test_reserve_before_settle_after_with_real_usage(on):
    sdk = FakeSDK(usage(i=1000, o=200))
    call(on, sdk)
    row = on.query(AIUsage).one()
    # actual: 1000 in x $4/M + 200 out x $20/M = $0.004 + $0.004 = 8000 micro-USD
    assert row.status == "settled" and row.actual_micros == 8000 and row.estimate_micros > row.actual_micros
    le = on.get(LedgerEntry, row.ledger_id)
    assert (le.category, le.status, le.amount_cents) == ("ai_api", "confirmed", 1)    # rounded UP to the cent
    assert sdk.sent[0]["max_tokens"] == 1000


def test_the_limit_is_enforced_before_anything_is_sent(on):
    on.add(AIUsage(month=budget.month_key(), actor="x", model="claude-opus-5-5", status="settled",
                   estimate_micros=19_990_000, actual_micros=19_990_000))
    on.commit()
    sdk = FakeSDK(usage())
    with pytest.raises(budget.AIBudgetExceeded, match="monthly Claude API limit \\$20.00"):
        call(on, sdk)
    assert sdk.sent == []                              # never sent
    assert on.query(AIUsage).filter_by(status="refused").count() == 1
    assert "refused by the spending limit" in on.query(Notification).one().title


def test_in_flight_reservations_count_against_the_limit(on):
    est = budget.max_cost_micros(dict(model="claude-opus-5-5", max_tokens=16_000, messages=MSG))
    n = budget.limit_micros() // est
    for _ in range(n):                                  # reserve but never settle (calls still running)
        budget.reserve(on, actor="agent:x", purpose="p", params=dict(model="claude-opus-5-5", max_tokens=16_000,
                                                                       messages=MSG))
    with pytest.raises(budget.AIBudgetExceeded):
        budget.reserve(on, actor="agent:x", purpose="p", params=dict(model="claude-opus-5-5", max_tokens=16_000,
                                                                       messages=MSG))
    assert budget.used_micros(on)["total"] <= budget.limit_micros()


def test_config_can_lower_but_never_raise_the_limit(monkeypatch):
    monkeypatch.setattr(budget, "get_settings", lambda: SimpleNamespace(ai_monthly_limit_cents=100_000))
    assert budget.limit_micros() == 20_000_000
    monkeypatch.setattr(budget, "get_settings", lambda: SimpleNamespace(ai_monthly_limit_cents=500))
    assert budget.limit_micros() == 5_000_000


def test_last_months_spend_does_not_count_this_month(on):
    on.add(AIUsage(month="2000-01", actor="x", model="claude-opus-5-5", status="settled", estimate_micros=1,
                   actual_micros=19_999_999))
    on.commit()
    call(on, FakeSDK(usage()))
    assert on.query(AIUsage).filter_by(status="settled").count() == 2


def test_ai_spend_counts_inside_the_500_and_respects_the_reserve(on):
    ledger.set_budget_cap(on, 10_000, "SIMULATED: only the $100 reserve left")
    sdk = FakeSDK(usage())
    with pytest.raises(budget.AIBudgetExceeded, match="reserve"):
        call(on, sdk)
    assert sdk.sent == []


@pytest.mark.parametrize("kw,msg", [
    (dict(speed="fast"), "enforced price"),
    (dict(max_tokens=64_000), "max_tokens"),
    (dict(tools=[{"type": "web_search_20260318", "name": "web_search"}]), "server tools"),
    (dict(thinking={"type": "enabled", "budget_tokens": 2000}), "adaptive"),
    (dict(messages=[{"role": "user", "content": [{"type": "image", "source": {"type": "url",
                                                                             "url": "https://x.test/a.png"}}]}]),
     "image"),
])
def test_features_without_an_enforced_price_are_refused(on, kw, msg):
    sdk = FakeSDK(usage())
    with pytest.raises(budget.AIRequestRefused, match=msg):
        call(on, sdk, **kw)
    assert sdk.sent == [] and on.query(AIUsage).filter_by(status="refused").count() == 1


def test_missing_usage_or_unknown_outcome_keeps_the_full_reservation(on):
    call(on, FakeSDK(usage=None))
    row = on.query(AIUsage).one()
    assert row.actual_micros == row.estimate_micros and "full reservation" in row.note
    with pytest.raises(anthropic.APITimeoutError):
        call(on, FakeSDK(error=anthropic.APITimeoutError(request=httpx2.Request("POST", "https://api.test"))))
    r2 = on.query(AIUsage).order_by(AIUsage.id.desc()).first()
    assert r2.actual_micros == r2.estimate_micros and "billing unknown" in r2.note


def test_a_rejected_request_costs_nothing(on):
    resp = httpx2.Response(400, request=httpx2.Request("POST", "https://api.test"))
    with pytest.raises(anthropic.BadRequestError):
        call(on, FakeSDK(error=anthropic.BadRequestError("bad", response=resp, body=None)))
    row = on.query(AIUsage).one()
    assert row.actual_micros == 0 and on.get(LedgerEntry, row.ledger_id).amount_cents == 0


def test_overrun_is_counted_and_reported(on):
    call(on, FakeSDK(usage(i=900_000, o=1000)))          # far more input than the request could hold
    row = on.query(AIUsage).one()
    assert row.actual_micros > row.estimate_micros
    assert "cost more than reserved" in on.query(Notification).one().title
    assert budget.used_micros(on)["total"] == row.actual_micros


def test_cache_tokens_are_priced(on):
    call(on, FakeSDK(usage(i=100, o=100, cw=1000, cr=10_000)))
    # 100x4 + 100x20 + 1000x8 (cache write, 1h rate) + 10000x0.20 = 400 + 2000 + 8000 + 2000
    assert on.query(AIUsage).one().actual_micros == 12_400


def test_no_api_key_means_nothing_is_sent_and_nothing_is_charged(on, monkeypatch):
    from app.ai import client as c
    monkeypatch.setattr(c, "get_settings", lambda: SimpleNamespace(anthropic_api_key=""))
    with pytest.raises(AINotConfigured):
        BudgetedClaude(on).create(actor="agent:x", task="reporting", purpose="t", max_tokens=100, messages=MSG)
    assert on.query(AIUsage).one().actual_micros == 0


def test_budgeted_client_is_the_only_path_to_the_api():
    root = pathlib.Path(__file__).resolve().parents[1] / "app"
    pattern = re.compile(r"^\s*(import anthropic|from anthropic)|api\.anthropic\.com", re.M)
    offenders = [str(p.relative_to(root)) for p in root.rglob("*.py")
                 if pattern.search(p.read_text()) and p.relative_to(root).as_posix() != "ai/client.py"]
    assert offenders == []
    src = (root / "ai" / "client.py").read_text()
    assert "budget.reserve(" in src and "max_retries=0" in src


def test_finance_page_shows_enforced_limit(owner_client, db):
    activate(db)
    console(db)
    call(db, FakeSDK(usage()))
    page = owner_client.get("/finance").text
    assert "Claude API spending limit (enforced)" in page and "$20.00" in page and "Recent Claude API calls" in page
