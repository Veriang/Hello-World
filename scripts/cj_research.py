"""Run one CJ research pass (read-only; never orders or buys anything).

Credentials come ONLY from .env or the environment: CJ_API_KEY or CJ_ACCESS_TOKEN.
Never pass them as arguments (they would end up in shell history).

    python scripts/cj_research.py --max-calls 150
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.db import SessionLocal  # noqa: E402
from app.integrations.cj import CJError, client_from_env  # noqa: E402
from app.main import run_migrations  # noqa: E402
from app.research.cj_research import run  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--max-calls", type=int, default=150)
a = ap.parse_args()
try:
    client = client_from_env()
except CJError as e:
    sys.exit(str(e))
run_migrations()
with SessionLocal() as db:
    rep = run(db, client, actor="owner", max_calls=a.max_calls)
print(json.dumps(rep.as_dict(), indent=2, default=str))
