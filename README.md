# AI Dropshipping OS

Owner-controlled system that researches products, scores real profitability, and runs a
dropshipping business with AI agents behind a backend-enforced approval gate.

**Status:** Stage 1 (foundation) complete. See `DEVELOPMENT_LOG.md`.

## Run locally

```bash
python3.13 -m venv .venv && . .venv/bin/activate   # needs Python 3.12+ (python.org)
pip install -r requirements.txt
cp .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(48))"   # -> SECRET_KEY in .env
python scripts/hash_password.py                                 # -> OWNER_PASSWORD_HASH in .env
uvicorn app.main:app --port 8000                                # migrations run on start
```
Open http://127.0.0.1:8000. Tests: `python -m pytest -q`. Backups: `python scripts/backup.py`.

## Docs
- `docs/LAUNCH.md` – launch runbook: activate, connect CJ and Claude, research, test
- `docs/ARCHITECTURE.md` – system design, stack, data sources, roadmap
- `docs/BUSINESS_STRUCTURE.md` – US entity / banking / payments / tax comparison
- `docs/BUDGET.md` – $500 allocation and monthly operating costs
- `docs/ACCOUNTS_AND_KEYS.md` – every external account and key, and when it's needed
- `docs/OPERATIONS.md` – backup, restore, deployment, security
