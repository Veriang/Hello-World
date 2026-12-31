"""Place the monthly plan in an Alpaca paper (practice) account.

    python3 -m autoinvest.alpaca connect
    python3 -m autoinvest.alpaca invest --monthly 100 --mix 80
    python3 -m autoinvest.alpaca status

Only the paper address is used, and Alpaca's live keys don't work there. Order
ids name the month and fund, so running this twice never buys twice.

In a Claude cloud session that has the keys saved as a network secret, set
AUTOINVEST_KEYS=proxy: requests go out without keys and the proxy adds them.
"""
import argparse
import getpass
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from decimal import ROUND_DOWN, Decimal
from pathlib import Path

from .paper import CENT, MIXES, UserError, dollars
from .prices import tls

PAPER = "https://paper-api.alpaca.markets"
KEYS = Path.home() / ".config" / "autoinvest" / "alpaca-paper.json"  # outside the public repository
FAILED = ("canceled", "expired", "rejected", "suspended")


class NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None  # never forward the keys to another address


class Alpaca:
    def __init__(self, key, secret, base=PAPER):
        self.base = base
        self.headers = {"Content-Type": "application/json"}
        if key:
            self.headers.update({"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret})
        self.open = urllib.request.build_opener(NoRedirects, urllib.request.HTTPSHandler(context=tls())).open

    def call(self, path, body=None):
        """Return the reply, or None if it doesn't exist."""
        data = None if body is None else json.dumps(body).encode()
        try:
            with self.open(urllib.request.Request(self.base + path, data, self.headers), timeout=20) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 404 and body is None:
                return None
            if e.code == 401:
                raise UserError("Alpaca didn't accept the keys. Use your paper account's keys: run 'connect' again.") from e
            try:
                reason = json.load(e)["message"]
            except (ValueError, KeyError, TypeError):
                reason = "no reason given"
            raise UserError(f"Alpaca refused the request ({e.code}): {reason}") from e
        except (OSError, ValueError) as e:
            raise UserError("Couldn't reach Alpaca. It's safe to run this again: nothing gets bought twice.") from e

    def order(self, month, symbol):
        query = urllib.parse.urlencode({"client_order_id": f"autoinvest-{month}-{symbol}"})
        return self.call(f"/v2/orders:by_client_order_id?{query}")

    def invest(self, monthly, mix):
        """Place this month's orders if they aren't there yet. Returns (month, orders)."""
        monthly = dollars(monthly)
        plan = {s: (monthly * w).quantize(CENT, ROUND_DOWN) for s, w in MIXES[mix].items()}
        if min(plan.values()) < 1:
            raise UserError("Alpaca's smallest order is $1. Choose a larger amount.")
        month = self.call("/v2/clock")["timestamp"][:7]  # New York time, so a wrong local clock can't matter
        placed = {s: self.order(month, s) for s in {s for m in MIXES.values() for s in m}}
        for symbol, order in placed.items():
            if order and Decimal(order.get("notional") or 0) != plan.get(symbol):
                raise UserError(f"{month} already has a different {symbol} order. Your new plan can start next month.")
        for symbol, amount in plan.items():
            placed[symbol] = placed[symbol] or self.call("/v2/orders", {
                "symbol": symbol, "notional": str(amount), "side": "buy", "type": "market",
                "time_in_force": "day", "client_order_id": f"autoinvest-{month}-{symbol}",
            })
        return month, [placed[s] for s in plan]


def save_keys(key, secret, path=KEYS):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        json.dump({"key": key, "secret": secret}, f)


def load(path=KEYS):
    if os.environ.get("AUTOINVEST_KEYS") == "proxy":
        return Alpaca(None, None)
    try:
        keys = json.loads(path.read_text())
        return Alpaca(keys["key"], keys["secret"])
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise UserError("Not connected yet. Run: python3 -m autoinvest.alpaca connect") from e


def connect():
    print("Paste your Alpaca PAPER keys. They stay on this computer, and the secret won't show as you paste it.")
    key, secret = input("Key: ").strip(), getpass.getpass("Secret: ").strip()
    if not key or not secret or not all("!" <= c <= "~" for c in key + secret):
        raise UserError("Those don't look like Alpaca keys. Copy each one again.")
    Alpaca(key, secret).call("/v2/account")
    save_keys(key, secret)
    print("Connected to your practice account.")


def invest(monthly, mix):
    month, orders = load().invest(monthly, mix)
    print(f"Practice orders for {month}:")
    for o in orders:
        print(f"  {o['symbol']}: ${Decimal(o['notional']):.2f}, {o['status']}")
    if any(o["status"] in FAILED for o in orders):
        raise UserError("An order did not go through. Check it on Alpaca's website. It won't be retried.")
    if any(o["status"] != "filled" for o in orders):
        print("Not filled yet. If the market is closed, orders wait until it opens. Run 'status' later.")


def status():
    broker = load()
    print(f"Practice account value: ${Decimal(broker.call('/v2/account')['equity']):,.2f} (includes Alpaca's pretend cash)")
    for p in broker.call("/v2/positions"):
        print(f"  {p['symbol']}: {p['qty']} shares worth ${Decimal(p['market_value']):,.2f}")
    print("Recent orders:")
    for o in broker.call("/v2/orders?status=all&limit=100"):
        if o["client_order_id"].startswith("autoinvest-"):
            print(f"  {o['client_order_id'][11:]}: ${Decimal(o['notional'] or 0):.2f}, {o['status']}")


def main():
    p = argparse.ArgumentParser(prog="autoinvest.alpaca", description="Practice account only: no real money moves.")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("connect", help="save your paper account keys on this computer")
    sub.add_parser("status", help="show the practice account")
    i = sub.add_parser("invest", help="place this month's orders, at most once a month")
    i.add_argument("--monthly", required=True, help="dollars")
    i.add_argument("--mix", choices=MIXES, required=True, help="percent in stocks")
    a = p.parse_args()
    try:
        {"connect": connect, "status": status, "invest": lambda: invest(a.monthly, a.mix)}[a.command]()
    except UserError as e:
        sys.exit(f"Stopped: {e}")


if __name__ == "__main__":
    main()
