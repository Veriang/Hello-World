"""The ONLY path from this system to the Anthropic Messages API (enforced by tests/test_ai_budget.py).

Every call: budget.reserve (refuses before anything is sent) -> one API request (SDK retries disabled, so one
reservation = one request) -> budget.settle with the response's usage. The API key comes from settings
(ANTHROPIC_API_KEY in the environment / .env) and is never logged, stored in the database or returned.
"""
import anthropic
from sqlalchemy.orm import Session

from app.ai import budget
from app.config import get_settings

# Model by task (owner 2026-12-08): a cost-effective model for routine work, the more capable model only where
# better reasoning materially matters. All models share the one $20/month ceiling in app/ai/budget.py.
ROUTINE_MODEL = "claude-haiku-5-5"
REASONING_MODEL = "claude-opus-5-5"
TASK_MODELS = {
    "research_organization": ROUTINE_MODEL,
    "content_planning": ROUTINE_MODEL,
    "scripts": ROUTINE_MODEL,
    "reporting": ROUTINE_MODEL,
    "analytics": ROUTINE_MODEL,
    "supplier_risk_assessment": REASONING_MODEL,
    "strategic_analysis": REASONING_MODEL,
}


class AINotConfigured(Exception):
    pass


def _sdk_client():
    key = get_settings().anthropic_api_key
    if not key:
        raise AINotConfigured("ANTHROPIC_API_KEY is not configured")
    return anthropic.Anthropic(api_key=key, max_retries=0, timeout=600.0)


class BudgetedClaude:
    """Usage: BudgetedClaude(db).create(actor="agent:research", task="reporting", purpose="weekly report",
    max_tokens=2000, messages=[...]). The model comes from the task; callers cannot pick a pricier one.
    `sdk` is injectable for tests (anything with .messages.create)."""

    def __init__(self, db: Session, sdk=None):
        self.db, self._sdk = db, sdk

    def create(self, *, actor: str, task: str, purpose: str, **params):
        if task not in TASK_MODELS:
            raise budget.AIRequestRefused(f"unknown task '{task}'; one of {tuple(TASK_MODELS)}")
        if "model" in params and params["model"] != TASK_MODELS[task]:
            raise budget.AIRequestRefused(f"task '{task}' uses {TASK_MODELS[task]}; the model is not chosen per call")
        params["model"] = TASK_MODELS[task]
        purpose = f"[{task}] {purpose}"
        row = budget.reserve(self.db, actor=actor, purpose=purpose, params=params)   # raises = nothing sent
        try:
            sdk = self._sdk or _sdk_client()
        except AINotConfigured:
            budget.settle(self.db, row, billed=False, note="not sent: no API key configured")
            raise
        try:
            msg = sdk.messages.create(**params)
        except anthropic.APIStatusError as e:
            if 400 <= e.status_code < 500 and e.status_code != 408:
                budget.settle(self.db, row, billed=False, note=f"rejected by the API ({e.status_code})")
            else:
                budget.settle(self.db, row, None, note=f"API error {e.status_code}: billing unknown")
            raise
        except Exception:
            budget.settle(self.db, row, None, note="no response (timeout/connection): billing unknown")
            raise
        budget.settle(self.db, row, getattr(msg, "usage", None))
        return msg
