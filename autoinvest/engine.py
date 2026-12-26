"""Turn spare cash into orders without ever buying twice.

Orders are saved before they are sent. After a crash or lost reply, the next
run resends the same order ids and plans nothing new until all are settled.
"""
import sqlite3
import uuid
from contextlib import closing
from decimal import ROUND_DOWN, Decimal

CENT = Decimal("0.01")


class Halted(Exception):
    """Something needs a person to look at it. No new orders were planned."""


def plan(cash, config):
    """Return [(symbol, dollars)], never totalling more than the spare cash."""
    spare = (cash - config.cash_buffer).quantize(CENT, ROUND_DOWN)
    if spare > config.max_per_run:
        raise Halted(f"${spare} to invest is over your ${config.max_per_run} limit. Expected?")
    orders = [(s, (spare * w).quantize(CENT, ROUND_DOWN)) for s, w in config.funds.items()]
    if any(dollars < config.min_order for _, dollars in orders):
        return []  # wait for more cash, so the split between funds stays right
    return orders


def run_once(broker, config, journal_path):
    """Settle unfinished orders, then invest spare cash. Returns new orders."""
    with closing(sqlite3.connect(f"{journal_path}.lock", timeout=0, isolation_level=None)) as lock:
        try:
            lock.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError as e:
            raise Halted("Another run is already in progress.") from e
        with closing(sqlite3.connect(journal_path)) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS orders (id TEXT PRIMARY KEY, symbol TEXT, dollars TEXT,"
                " status TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP)"
            )
            db.commit()
            _settle(broker, db)
            orders = plan(broker.cash(), config)
            with db:
                db.executemany(
                    "INSERT INTO orders (id, symbol, dollars, status) VALUES (?, ?, ?, 'planned')",
                    [(str(uuid.uuid4()), s, str(d)) for s, d in orders],
                )
            _settle(broker, db)
            return orders


def _settle(broker, db):
    if db.execute("SELECT 1 FROM orders WHERE status = 'rejected'").fetchone():
        raise Halted("An earlier order was rejected. Review the order log before continuing.")
    rows = db.execute(
        "SELECT id, symbol, dollars FROM orders WHERE status IN ('planned', 'open') ORDER BY rowid"
    ).fetchall()
    for order_id, symbol, dollars in rows:
        status = broker.submit(order_id, symbol, Decimal(dollars))
        if status not in ("filled", "open", "rejected"):
            raise Halted(f"Unknown order status {status!r}.")
        with db:
            db.execute("UPDATE orders SET status = ? WHERE id = ?", (status, order_id))
        if status != "filled":
            raise Halted(f"Order for ${dollars} of {symbol} is {status}.")
