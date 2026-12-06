# Operations

## Backups
- `python scripts/backup.py` — consistent online SQLite backup, integrity-checked, keeps the newest 30.
- Schedule daily (cron: `17 3 * * * cd /app && .venv/bin/python scripts/backup.py`) and copy
  `backups/` off the machine (another disk / cloud storage). A backup on the same disk is not a backup.
- Restore: stop the app, `python scripts/backup.py --restore backups/<file>.db` (the current DB is
  saved first), start the app.
- PostgreSQL later: `pg_dump` with the same schedule.

## Database changes
Every schema change is an Alembic migration in `migrations/versions/`, applied automatically on
start (`AUTO_MIGRATE=true`) or with `alembic upgrade head`.

## Security checklist
- Real `SECRET_KEY` (app refuses to start with the default once a password is set).
- Owner password ≥ 12 chars, bcrypt-hashed; 5 failed logins → 15-minute lockout per IP.
- Session cookie: signed, SameSite=strict, 12h expiry; set `COOKIE_SECURE=true` behind HTTPS.
- Never expose the dashboard without HTTPS. For remote access prefer a private tunnel
  (e.g. Tailscale) over opening a public port.
- API docs endpoints (/docs) are disabled.
