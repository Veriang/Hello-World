"""Agent framework.

An agent never touches the store, suppliers or money directly. It calls `self.act(...)`,
which runs the backend permission gate first. Each task run is recorded in agent_runs.
"""
from collections.abc import Callable
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.models import AgentRun
from app.permissions import Gate, GateResult


class Agent:
    name: str = "base"
    # Actions this agent is allowed to even request. Narrower than the global map.
    allowed_actions: frozenset[str] = frozenset()

    def __init__(self, db: Session):
        self.db = db
        self.gate = Gate(db)

    @property
    def actor(self) -> str:
        return f"agent:{self.name}"

    def act(self, action: str, payload: dict | None = None, **kw) -> GateResult:
        if action not in self.allowed_actions:
            from app import audit
            audit.record(self.db, self.actor, action, "denied", why="outside agent role")
            self.db.commit()
            raise PermissionError(f"{self.name} may not request {action}")
        return self.gate.check(self.actor, action, payload, **kw)

    @contextmanager
    def run(self, task: str):
        r = AgentRun(agent=self.name, task=task)
        self.db.add(r)
        self.db.commit()
        try:
            yield r
            r.status = "done"
        except Exception as e:  # recorded, then re-raised
            r.status = "error"
            r.error = f"{type(e).__name__}: {e}"
            raise
        finally:
            r.finished_at = datetime.now(UTC)
            self.db.commit()


REGISTRY: dict[str, Callable[[Session], Agent]] = {}


def register(cls: type[Agent]) -> type[Agent]:
    REGISTRY[cls.name] = cls
    return cls


def get_agent(name: str, db: Session) -> Any:
    return REGISTRY[name](db)
