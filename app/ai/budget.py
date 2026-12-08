"""Enforced Claude API spending limit (owner 2026-12-08: "A setting that displays a limit but cannot enforce
it is not a spending control").

How it is enforced
* Before a call: its MAXIMUM possible cost is computed (conservative input-token estimate + the full
  max_tokens at the output price; thinking tokens are output tokens and are bounded by max_tokens) and
  RESERVED in the ai_usage table and the ledger. If this month's reserved + settled spend plus the new
  reservation would pass the limit, or the $500 capital / $100 reserve, the call is refused and never sent.
* After a call: the reservation is settled to the real cost from the response's usage fields. If usage is
  missing or the outcome is unknown (timeout, connection error), the full reservation is kept as spent.
* The limit is min(AI_MONTHLY_LIMIT_CENTS config, RULES.ai_monthly_limit_cents): config can lower it,
  never raise it. Raising it is an owner code change.
* Only priced features are allowed: unknown models, server tools, fast mode, batches, images/documents and
  other options with separate pricing are refused rather than guessed.

Prices: Anthropic first-party list prices per million tokens, from the Claude API reference cached
2026-11-03 (claude-api skill). Cache writes are charged at 2x input (the 1-hour TTL rate, the higher of the
two); where a cache-read price was not documented, the full input price is used. All rounding is upward.
"""
import json
import math
import threading
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import audit
from app.config import get_settings
from app.models import AIUsage, LedgerEntry, Notification
from app.testing.rules import RULES

PRICES_AS_OF = "2026-11-03"


@dataclass(frozen=True)
class Price:
    """USD per million tokens == micro-USD per token."""
    input: float
    output: float
    cache_write: float
    cache_read: float
    long_context_over: int | None = None      # prompts above this many tokens use the long prices
    long_input: float | None = None
    long_output: float | None = None


PRICES = {
    "claude-opus-5-5": Price(4.00, 20.00, 8.00, 0.20),
    "claude-sonnet-5-5": Price(2.00, 10.00, 4.00, 0.10),
    "claude-haiku-5-5": Price(0.10, 0.50, 0.20, 0.10, long_context_over=100_000, long_input=0.50,
                              long_output=2.50),
}

MAX_TOKENS_LIMIT = 16_000         # non-streaming calls only (longer outputs risk HTTP timeouts)
CHARS_PER_TOKEN_ESTIMATE = 2      # conservative: real text averages ~4 characters per token
ALLOWED_PARAMS = {"model", "max_tokens", "messages", "system", "tools", "tool_choice", "stop_sequences",
                  "metadata", "output_config", "thinking", "cache_control"}
ALLOWED_BLOCKS = {"text", "tool_use", "tool_result", "thinking", "redacted_thinking"}

_lock = threading.Lock()          # check-and-reserve is atomic within this process


class AIBudgetExceeded(Exception):
    pass


class AIRequestRefused(Exception):
    pass


def month_key(now: datetime | None = None) -> str:
    return (now or datetime.now(UTC)).strftime("%Y-%m")


def limit_micros() -> int:
    cents = min(get_settings().ai_monthly_limit_cents, RULES.ai_monthly_limit_cents)
    return max(cents, 0) * 10_000


def _cents_up(micros: int) -> int:
    return math.ceil(micros / 10_000)


def used_micros(db: Session, month: str | None = None) -> dict:
    month = month or month_key()
    q = select(AIUsage.status, func.coalesce(func.sum(AIUsage.estimate_micros), 0),
               func.coalesce(func.sum(AIUsage.actual_micros), 0), func.count(AIUsage.id)).where(
        AIUsage.month == month).group_by(AIUsage.status)
    out = {"reserved": 0, "settled": 0, "calls": 0, "refused": 0}
    for status, est, act, n in db.execute(q):
        if status == "reserved":
            out["reserved"] += int(est)
            out["calls"] += n
        elif status == "settled":
            out["settled"] += int(act)
            out["calls"] += n
        elif status == "refused":
            out["refused"] += n
    out["total"] = out["reserved"] + out["settled"]
    out["limit"] = limit_micros()
    out["remaining"] = max(out["limit"] - out["total"], 0)
    out["month"] = month
    return out


# ---------- request checks and cost ----------
def _check_blocks(content) -> None:
    if isinstance(content, str):
        return
    for b in content or []:
        t = b.get("type") if isinstance(b, dict) else getattr(b, "type", None)
        if t not in ALLOWED_BLOCKS:
            raise AIRequestRefused(f"content block type '{t}' has no enforced price here (text and tool blocks "
                                   "only); refused rather than estimated")
        if t == "tool_result" and isinstance(b, dict):
            _check_blocks(b.get("content"))


def check_request(params: dict) -> Price:
    extra = set(params) - ALLOWED_PARAMS
    if extra:
        raise AIRequestRefused(f"options without an enforced price are refused: {sorted(extra)}")
    model = params.get("model")
    if model not in PRICES:
        raise AIRequestRefused(f"model '{model}' has no price in the budget table; refused")
    mt = params.get("max_tokens")
    if not isinstance(mt, int) or not 1 <= mt <= MAX_TOKENS_LIMIT:
        raise AIRequestRefused(f"max_tokens must be set, 1..{MAX_TOKENS_LIMIT} (it bounds the cost)")
    for t in params.get("tools") or []:
        if not isinstance(t, dict) or "input_schema" not in t or t.get("type") not in (None, "custom"):
            raise AIRequestRefused("only your own tools (with input_schema) are allowed; server tools such as "
                                   "web search are billed separately and are refused")
    th = params.get("thinking")
    if th is not None and th.get("type") != "adaptive":
        raise AIRequestRefused("thinking must be adaptive or omitted")
    oc = params.get("output_config") or {}
    if set(oc) - {"effort", "format"}:
        raise AIRequestRefused("output_config may only set effort / format")
    sysp = params.get("system")
    if isinstance(sysp, list):
        _check_blocks(sysp)
    for m in params.get("messages") or []:
        _check_blocks(m.get("content") if isinstance(m, dict) else None)
    return PRICES[model]


def estimate_input_tokens(params: dict) -> int:
    text = json.dumps({k: params.get(k) for k in ("system", "messages", "tools", "tool_choice")},
                      default=str, ensure_ascii=False)
    return math.ceil(len(text) / CHARS_PER_TOKEN_ESTIMATE) + 200


def _rates(p: Price, input_tokens: int) -> tuple[float, float]:
    if p.long_context_over is not None and input_tokens > p.long_context_over:
        return p.long_input, p.long_output
    return p.input, p.output


def max_cost_micros(params: dict) -> int:
    p = check_request(params)
    n_in = estimate_input_tokens(params)
    rin, rout = _rates(p, n_in)
    # assume every input token could be a cache write (the most expensive input rate)
    return math.ceil(n_in * max(rin, p.cache_write) + params["max_tokens"] * rout)


def actual_cost_micros(model: str, usage) -> int | None:
    if usage is None:
        return None
    g = (lambda k: getattr(usage, k, None)) if not isinstance(usage, dict) else usage.get
    i, o = g("input_tokens"), g("output_tokens")
    if i is None or o is None:
        return None
    cw, cr = g("cache_creation_input_tokens") or 0, g("cache_read_input_tokens") or 0
    p = PRICES[model]
    rin, rout = _rates(p, i + cw + cr)
    return math.ceil(i * rin + o * rout + cw * p.cache_write + cr * p.cache_read)


# ---------- reserve / settle ----------
def _refuse(db: Session, actor: str, purpose: str, model: str, est: int, why: str):
    db.add(AIUsage(month=month_key(), actor=actor, purpose=purpose[:200], model=str(model)[:64],
                   status="refused", estimate_micros=est, note=why))
    db.add(Notification(level="warning", title="Claude API call refused by the spending limit",
                        body=f"{actor} ({purpose}): {why}", link="/finance"))
    audit.record(db, actor, "ai.api_call", "denied", why=why, purpose=purpose, estimate_micros=est)
    db.commit()


CONSOLE_KEY = "anthropic_console_limit"
CONSOLE_METHODS = {
    "console_spend_limit": "Anthropic Console monthly spend limit set to $20 or less",
    "prepaid_credits": "prepaid API credits of $20 or less loaded, auto-reload OFF",
}


def console_limit(db: Session) -> dict | None:
    """The owner's confirmation that an independent second ceiling exists at Anthropic (owner 2026-12-08)."""
    from app.models import SettingKV
    row = db.get(SettingKV, CONSOLE_KEY)
    return row.value if row and row.value.get("confirmed") else None


def confirm_console_limit(db: Session, method: str, note: str) -> None:
    from app.models import SettingKV
    if method not in CONSOLE_METHODS:
        raise AIRequestRefused(f"method must be one of {tuple(CONSOLE_METHODS)}")
    if len(note.strip()) < 10:
        raise AIRequestRefused("note what you set and where (10+ chars)")
    val = {"confirmed": True, "method": method, "note": note.strip(), "at": datetime.now(UTC).isoformat()}
    row = db.get(SettingKV, CONSOLE_KEY)
    if row:
        row.value = val
    else:
        db.add(SettingKV(key=CONSOLE_KEY, value=val))
    audit.record(db, "owner", "ai.console_limit", "confirmed", method=method, note=note)
    db.commit()


def reserve(db: Session, *, actor: str, purpose: str, params: dict) -> AIUsage:
    """Reserve the maximum cost of one call, or raise. Nothing is sent to the API if this raises."""
    if console_limit(db) is None:
        raise AIRequestRefused("no API calls until you confirm the independent Anthropic-side limit "
                               "(Settings -> Claude API second limit)")
    if actor != "owner":
        from app.activation import is_active
        if not is_active(db):
            raise AIRequestRefused("system not activated by the owner: agents may not call the Claude API")
    model = params.get("model", "")
    try:
        est = max_cost_micros(params)
    except AIRequestRefused as e:
        _refuse(db, actor, purpose, model, 0, str(e))
        raise
    from app.permissions import capital_problem
    with _lock:
        u = used_micros(db)
        if u["total"] + est > u["limit"]:
            why = (f"monthly Claude API limit ${u['limit']/1e6:.2f}: ${u['total']/1e6:.4f} used or reserved + "
                   f"this call's maximum ${est/1e6:.4f} would exceed it")
            _refuse(db, actor, purpose, model, est, why)
            raise AIBudgetExceeded(why)
        problem = capital_problem(db, "ai.api_call", _cents_up(est), include_pending=False)
        if problem:
            _refuse(db, actor, purpose, model, est, problem)
            raise AIBudgetExceeded(problem)
        le = LedgerEntry(kind="expense", category="ai_api", amount_cents=_cents_up(est), status="committed",
                         description=f"Claude API reservation ({model}) for {purpose}"[:300])
        db.add(le)
        db.flush()
        row = AIUsage(month=month_key(), actor=actor, purpose=purpose[:200], model=model, status="reserved",
                      estimate_micros=est, ledger_id=le.id)
        db.add(row)
        db.flush()
        audit.record(db, actor, "ai.api_call", "reserved", usage_id=row.id, model=model, estimate_micros=est)
        db.commit()
    return row


def settle(db: Session, row: AIUsage, usage=None, *, billed: bool = True, note: str = "") -> AIUsage:
    """billed=False only when the API definitively rejected the request (4xx): nothing was processed."""
    actual = 0 if not billed else actual_cost_micros(row.model, usage)
    if actual is None:
        actual, note = row.estimate_micros, (note or "usage unknown: full reservation kept as spent")
    if usage is not None and billed:
        g = (lambda k: getattr(usage, k, None)) if not isinstance(usage, dict) else usage.get
        row.input_tokens, row.output_tokens = g("input_tokens"), g("output_tokens")
        row.cache_write_tokens, row.cache_read_tokens = g("cache_creation_input_tokens"), g("cache_read_input_tokens")
    row.actual_micros, row.status, row.note = actual, "settled", note[:500]
    le = db.get(LedgerEntry, row.ledger_id) if row.ledger_id else None
    if le is not None:
        le.amount_cents, le.status = _cents_up(actual), "confirmed"
    if actual > row.estimate_micros:
        db.add(Notification(level="warning", title="Claude API call cost more than reserved",
                            body=f"usage #{row.id}: ${actual/1e6:.4f} > reserved ${row.estimate_micros/1e6:.4f}. "
                                 "The overrun is counted; later calls are refused once the limit is reached.",
                            link="/finance"))
    audit.record(db, row.actor, "ai.api_call", "settled", usage_id=row.id, actual_micros=actual,
                 estimate_micros=row.estimate_micros, note=note)
    db.commit()
    return row
