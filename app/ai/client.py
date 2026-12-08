"""The ONLY path from this system to the Anthropic Messages API (enforced by tests/test_ai_budget.py).

Every call: budget.reserve (refuses before anything is sent) -> one API request (SDK retries disabled, so one
reservation = one request) -> budget.settle with the response's usage. The API key comes from settings
(ANTHROPIC_API_KEY in the environment / .env) and is never logged, stored in the database or returned.
"""
import anthropic
from sqlalchemy.orm import Session

from app.ai import budget
from app.config import get_settings

DEFAULT_MODEL = "claude-opus-5-5"


class AINotConfigured(Exception):
    pass


def _sdk_client():
    key = get_settings().anthropic_api_key
    if not key:
        raise AINotConfigured("ANTHROPIC_API_KEY is not configured")
    return anthropic.Anthropic(api_key=key, max_retries=0, timeout=600.0)


class BudgetedClaude:
    """Usage: BudgetedClaude(db).create(actor="agent:research", purpose="summarise reviews",
    max_tokens=2000, messages=[...]). `sdk` is injectable for tests (anything with .messages.create)."""

    def __init__(self, db: Session, sdk=None):
        self.db, self._sdk = db, sdk

    def create(self, *, actor: str, purpose: str, **params):
        params.setdefault("model", DEFAULT_MODEL)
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
