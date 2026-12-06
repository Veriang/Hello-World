"""Consistent SQLite backup (safe while the app runs) with retention.

    python scripts/backup.py            # backup now, keep newest 30
    python scripts/backup.py --restore backups/business-20261206T120000Z.db

Schedule it daily (cron/systemd timer) and copy backups/ off the server.
"""
import argparse
import shutil
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import get_settings  # noqa: E402


def db_path() -> Path:
    url = get_settings().database_url
    if not url.startswith("sqlite:///"):
        sys.exit("For PostgreSQL use pg_dump instead; see docs/OPERATIONS.md")
    return Path(url.removeprefix("sqlite:///"))


def backup(dest_dir: Path, keep: int) -> Path:
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"business-{datetime.now(UTC):%Y%m%dT%H%M%SZ}.db"
    src = sqlite3.connect(db_path())
    out = sqlite3.connect(dest)
    with out:
        src.backup(out)
    src.close()
    ok = out.execute("PRAGMA integrity_check").fetchone()[0]
    out.close()
    if ok != "ok":
        dest.unlink()
        sys.exit(f"Backup failed integrity check: {ok}")
    for old in sorted(dest_dir.glob("business-*.db"))[:-keep]:
        old.unlink()
    return dest


def restore(src: Path) -> None:
    target = db_path()
    if target.exists():
        safety = target.with_suffix(f".pre-restore-{datetime.now(UTC):%Y%m%dT%H%M%SZ}.db")
        shutil.copy2(target, safety)
        print(f"Current DB saved to {safety}")
    shutil.copy2(src, target)
    print(f"Restored {src} -> {target}. Restart the app.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="backups")
    ap.add_argument("--keep", type=int, default=30)
    ap.add_argument("--restore")
    a = ap.parse_args()
    if a.restore:
        restore(Path(a.restore))
    else:
        print(backup(Path(a.dir), a.keep))
