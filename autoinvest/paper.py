"""A pretend account saved on this computer: deposits, holdings and a made-up market."""
import random
import sqlite3
from contextlib import closing
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from . import engine
from .config import Config

FUNDS = {
    # symbol: (name, average monthly change, typical monthly swing). Invented, not market data.
    "SPYM": ("S&P 500 index fund", 0.0057, 0.043),
    "BND": ("US bond index fund", 0.0030, 0.015),
}
MIXES = {
    "100": {"SPYM": Decimal(1)},
    "80": {"SPYM": Decimal("0.8"), "BND": Decimal("0.2")},
    "60": {"SPYM": Decimal("0.6"), "BND": Decimal("0.4")},
}
MIN_DEPOSIT, MAX_DEPOSIT = Decimal(5), Decimal(500)
CENT = Decimal("0.01")

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS prices (symbol TEXT PRIMARY KEY, price TEXT);
CREATE TABLE IF NOT EXISTS deposits (id INTEGER PRIMARY KEY, day TEXT, kind TEXT, dollars TEXT);
CREATE TABLE IF NOT EXISTS fills (order_id TEXT PRIMARY KEY, day TEXT, symbol TEXT, dollars TEXT,
                                  price TEXT, status TEXT);
CREATE TABLE IF NOT EXISTS snapshots (id INTEGER PRIMARY KEY, day TEXT, value TEXT, put_in TEXT);
"""


class UserError(ValueError):
    """The request can't be done; the message is safe to show."""


def next_month(day):
    return date(day.year + day.month // 12, day.month % 12 + 1, 1)


def dollars(text):
    try:
        amount = Decimal(str(text))
    except InvalidOperation:
        amount = Decimal("NaN")
    if not amount.is_finite() or not MIN_DEPOSIT <= amount <= MAX_DEPOSIT or amount != amount.quantize(CENT):
        raise UserError(f"Enter an amount from ${MIN_DEPOSIT} to ${MAX_DEPOSIT}.")
    return amount


class Paper:
    """The account, plus the cash()/submit() methods the engine expects of a broker."""

    def __init__(self, folder, rng=None, today=None):
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        self.journal = str(folder / "orders.db")
        self.rng = rng or random.Random()
        self.db = sqlite3.connect(folder / "account.db")
        self.db.executescript(SCHEMA)
        with self.db:
            start = (today or date.today()).replace(day=1).isoformat()
            defaults = {"day": start, "monthly": "", "mix": "80", "paused": "0", "skip": "0"}
            self.db.executemany("INSERT OR IGNORE INTO settings VALUES (?, ?)", defaults.items())
            self.db.executemany("INSERT OR IGNORE INTO prices VALUES (?, '100')", [(s,) for s in FUNDS])

    def close(self):
        self.db.close()

    def _get(self, key):
        return self.db.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()[0]

    def _set(self, key, value):
        self.db.execute("UPDATE settings SET value = ? WHERE key = ?", (value, key))

    def _prices(self):
        return {s: Decimal(p) for s, p in self.db.execute("SELECT symbol, price FROM prices")}

    def _put_in(self):
        return self._total("kind NOT LIKE '% dividend'")

    def _total(self, which):
        rows = self.db.execute(f"SELECT dollars FROM deposits WHERE {which}")
        return sum((Decimal(d) for d, in rows), Decimal(0))

    def _shares(self, before="9999"):
        held = {}
        q = "SELECT symbol, dollars, price FROM fills WHERE status = 'filled' AND day < ?"
        for s, d, p in self.db.execute(q, (before,)):
            held[s] = held.get(s, Decimal(0)) + Decimal(d) / Decimal(p)
        return held

    def _value(self):
        prices = self._prices()
        return self.cash() + sum(n * prices[s] for s, n in self._shares().items())

    # Broker interface used by the engine
    def cash(self):
        spent = (Decimal(d) for d, in self.db.execute("SELECT dollars FROM fills WHERE status = 'filled'"))
        return self._total("1") - sum(spent, Decimal(0))

    def submit(self, order_id, symbol, amount):
        prices = self._prices()
        ok = symbol in prices and amount <= self.cash()
        with self.db:
            self.db.execute(
                "INSERT OR IGNORE INTO fills VALUES (?, ?, ?, ?, ?, ?)",
                (order_id, self._get("day"), symbol, str(amount), str(prices.get(symbol, "")),
                 "filled" if ok else "rejected"),
            )
        return self.db.execute("SELECT status FROM fills WHERE order_id = ?", (order_id,)).fetchone()[0]

    # Things you can do
    def setup(self, monthly, mix):
        amount = dollars(monthly)
        if mix not in MIXES:
            raise UserError("Choose one of the listed mixes.")
        with self.db:
            self._set("monthly", str(amount))
            self._set("mix", mix)

    def pause(self, paused):
        with self.db:
            self._set("paused", "1" if paused else "0")

    def skip(self, skipped):
        with self.db:
            self._set("skip", "1" if skipped else "0")

    def deposit(self, amount):
        self._need_setup()
        amount = dollars(amount)
        with self.db:
            self._add_deposit("One-time deposit", amount)
        self._invest()

    def advance(self):
        """Move to the next month: the market moves, the deposit arrives, it gets invested."""
        self._need_setup()
        with self.db:
            self._set("day", next_month(date.fromisoformat(self._get("day"))).isoformat())
            for s, p in self._prices().items():
                _, average, swing = FUNDS[s]
                self._move(s, p, max(self.rng.gauss(average, swing), -0.5))
            if self._get("paused") == "0":
                if self._get("skip") == "0":
                    self._add_deposit("Monthly deposit", Decimal(self._get("monthly")))
                self._set("skip", "0")
        self._invest()

    def crash(self):
        """Halve the stock fund at once, to see how that feels."""
        self._need_setup()
        with self.db:
            self._move("SPYM", self._prices()["SPYM"], -0.5)
        self._snapshot()

    def _need_setup(self):
        if not self._get("monthly"):
            raise UserError("Set up your monthly plan first.")

    def _move(self, symbol, price, change):
        price = (price * (1 + Decimal(str(change)))).quantize(Decimal("0.0001"))
        self.db.execute("UPDATE prices SET price = ? WHERE symbol = ?", (str(price), symbol))

    def _add_deposit(self, kind, amount):
        self.db.execute(
            "INSERT INTO deposits (day, kind, dollars) VALUES (?, ?, ?)", (self._get("day"), kind, str(amount))
        )

    def _invest(self):
        # The limit leaves room for one full deposit, leftover cents and any dividends.
        limit = MAX_DEPOSIT * 2 + self._total("kind LIKE '% dividend'")
        cfg = Config(MIXES[self._get("mix")], Decimal(0), Decimal(1), limit)
        try:
            engine.run_once(self, cfg, self.journal)
        finally:
            self._snapshot()

    def _snapshot(self):
        with self.db:
            self.db.execute(
                "INSERT INTO snapshots (day, value, put_in) VALUES (?, ?, ?)",
                (self._get("day"), str(self._value()), str(self._put_in())),
            )

    def state(self):
        prices, value = self._prices(), self._value()
        day = date.fromisoformat(self._get("day"))
        rows = self.db.execute(
            "SELECT day, kind, dollars, '' AS price, 0 AS sort, id AS n FROM deposits UNION ALL "
            "SELECT day, symbol, dollars, price, 1, rowid FROM fills WHERE status = 'filled' "
            "ORDER BY 1 DESC, 5 DESC, 6 DESC LIMIT 5000"
        )
        return {
            "day": day.isoformat(),
            "next_deposit": next_month(next_month(day) if self._get("skip") == "1" else day).isoformat(),
            "monthly": self._get("monthly"),
            "mix": self._get("mix"),
            "paused": self._get("paused") == "1",
            "skip": self._get("skip") == "1",
            "value": float(value),
            "put_in": float(self._put_in()),
            "cash": float(self.cash()),
            "holdings": [
                {"symbol": s, "name": FUNDS[s][0], "shares": float(n), "value": float(n * prices[s])}
                for s, n in sorted(self._shares().items(), reverse=True)
            ],
            "history": [
                {"day": d, "what": w, "dollars": float(x), "price": float(p) if p else None}
                for d, w, x, p, *_ in rows
            ],
            "chart": [
                {"day": d, "value": float(v), "put_in": float(c)}
                for d, v, c in self.db.execute("SELECT day, value, put_in FROM snapshots ORDER BY id")
            ],
        }


def reset(folder):
    for name in ("orders.db", "account.db"):
        (Path(folder) / name).unlink(missing_ok=True)


def open_account(folder, kind=Paper):
    return closing(kind(folder))
