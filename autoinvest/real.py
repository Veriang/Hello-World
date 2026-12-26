"""A pretend account that follows the real calendar and real fund prices.

It can start in the past: every deposit since then is replayed at that day's
actual closing price, with dividends reinvested.
"""
import time
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from . import prices
from .paper import CENT, FUNDS, MIXES, Paper, UserError, dollars, next_month

REFRESH_SECONDS = 15 * 60
STARTS = ("0", "1", "3", "5", "10", "2007")  # years ago, or just before the 2008 crash

SCHEMA = """
CREATE TABLE IF NOT EXISTS closes (symbol TEXT, day TEXT, price TEXT, PRIMARY KEY (symbol, day));
CREATE TABLE IF NOT EXISTS dividends (symbol TEXT, day TEXT, amount TEXT, PRIMARY KEY (symbol, day));
"""


class Real(Paper):
    def __init__(self, folder, today=None, fetch=prices.fetch):
        super().__init__(folder, today=today)
        self.today, self.fetch, self.note = today or date.today(), fetch, ""
        self.db.executescript(SCHEMA)
        with self.db:
            defaults = {"start": "", "next_due": "", "fetched_at": "0", "fetched_day": ""}
            self.db.executemany("INSERT OR IGNORE INTO settings VALUES (?, ?)", defaults.items())

    def _prices(self):
        day = self._get("day")
        q = "SELECT price FROM closes WHERE symbol = ? AND day <= ? ORDER BY day DESC LIMIT 1"
        found = {s: self.db.execute(q, (s, day)).fetchone() for s in FUNDS}
        return {s: Decimal(row[0]) for s, row in found.items() if row}

    def _latest(self):
        """The newest day on which every fund has a price."""
        return self.db.execute(
            "SELECT max(day) FROM (SELECT day FROM closes WHERE day <= ? GROUP BY day HAVING count(*) = ?)",
            (self.today.isoformat(), len(FUNDS)),
        ).fetchone()[0]

    def refresh(self):
        if 0 <= time.time() - float(self._get("fetched_at")) < REFRESH_SECONDS:
            return
        try:
            data = {s: self.fetch(s) for s in FUNDS}
        except prices.PricesUnavailable as e:
            if not self._latest():
                raise UserError("Couldn't get real prices. Check your internet connection and try again.") from e
            self.note = "Couldn't update prices just now, so these are the last ones saved."
            return
        with self.db:
            last = self._get("fetched_day")
            for s, d in data.items():
                # Past prices arrive already adjusted for splits; adjust past purchases to match.
                for day, ratio in d["splits"].items():
                    if last and day > last:
                        for order, price in self.db.execute(
                            "SELECT order_id, price FROM fills WHERE symbol = ? AND day < ?", (s, day)
                        ).fetchall():
                            self.db.execute("UPDATE fills SET price = ? WHERE order_id = ?",
                                            (str(Decimal(price) / ratio), order))
                for table, part in (("closes", "close"), ("dividends", "dividends")):
                    self.db.execute(f"DELETE FROM {table} WHERE symbol = ?", (s,))
                    self.db.executemany(f"INSERT INTO {table} VALUES (?, ?, ?)",
                                        [(s, day, str(v)) for day, v in d[part].items()])
            self._set("fetched_at", str(time.time()))
            self._set("fetched_day", self.today.isoformat())

    def setup(self, monthly, mix, start="0"):
        dollars(monthly)
        if mix not in MIXES or start not in STARTS:
            raise UserError("Choose one of the listed options.")
        if not self._get("monthly"):
            self.refresh()
            this_month = self.today.replace(day=1)
            if start == "0":
                first, due = self.today, next_month(this_month)
            else:
                first = due = date(2007, 10, 1) if start == "2007" else this_month.replace(year=self.today.year - int(start))
            with self.db:
                self._set("start", first.isoformat())
                self._set("next_due", due.isoformat())
                self._set("day", min(first.isoformat(), self._latest()))
                self._set("mix", mix)
                self._set("monthly", str(dollars(monthly)))
        super().setup(monthly, mix)
        self.update()

    def update(self):
        """Catch up to the latest prices: dividends, due deposits, purchases."""
        if not self._get("monthly"):
            return
        self.refresh()
        latest = self._latest()
        while True:
            due = date.fromisoformat(self._get("next_due"))
            day = self.db.execute(  # markets close on weekends and holidays: use the next open day
                "SELECT min(day) FROM (SELECT day FROM closes WHERE day >= ? AND day <= ?"
                " GROUP BY day HAVING count(*) = ?)", (due.isoformat(), latest, len(FUNDS))
            ).fetchone()[0]
            if not day:
                break
            self._dividends_until(day)
            with self.db:
                self._set("day", day)
                if self._get("paused") == "0":
                    if self._get("skip") == "0":
                        self._add_deposit("Monthly deposit", Decimal(self._get("monthly")))
                    self._set("skip", "0")
                self._set("next_due", next_month(due).isoformat())
            self._invest()
        self._dividends_until(latest)
        with self.db:
            self._set("day", max(latest, self._get("day")))

    def _dividends_until(self, day):
        """Credit each dividend once, on shares bought before it. Reinvested with the next purchase."""
        rows = self.db.execute(
            "SELECT symbol, day, amount FROM dividends WHERE day > ? AND day <= ? AND NOT EXISTS"
            " (SELECT 1 FROM deposits WHERE deposits.day = dividends.day AND kind = symbol || ' dividend')"
            " ORDER BY day", (self._get("start"), day)
        ).fetchall()
        for symbol, ex_day, amount in rows:
            shares = self._shares(before=ex_day).get(symbol, Decimal(0))
            paid = (shares * Decimal(amount)).quantize(CENT, ROUND_HALF_UP)
            if paid:
                with self.db:
                    self.db.execute("INSERT INTO deposits (day, kind, dollars) VALUES (?, ?, ?)",
                                    (ex_day, f"{symbol} dividend", str(paid)))

    def deposit(self, amount):
        self.update()
        super().deposit(amount)

    def advance(self):
        raise UserError("Real prices follow the real calendar, so you can't skip ahead.")

    crash = advance

    def state(self):
        s = super().state()
        if not s["monthly"]:
            s["day"] = self.today.isoformat()
        else:
            due = date.fromisoformat(self._get("next_due"))
            s["next_deposit"] = (next_month(due) if s["skip"] else due).isoformat()
            s["chart"].append({"day": s["day"], "value": s["value"], "put_in": s["put_in"]})
        return {**s, "note": self.note}
