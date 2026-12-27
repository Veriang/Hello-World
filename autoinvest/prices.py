"""Daily fund prices, dividends and splits from Yahoo Finance.

This is Yahoo's unofficial feed: free and keyless, but it can change or stop.
Only the fund's ticker is sent.
"""
import json
import os
import ssl
import urllib.request
from datetime import datetime, timedelta, timezone
from decimal import Decimal

URL = "https://query1.finance.yahoo.com/v8/finance/chart/{}?period1={}&period2={}&interval=1d&events=div%2Csplits"
FIRST = datetime(2007, 9, 1, tzinfo=timezone.utc)
MAC_CERTS = "/etc/ssl/cert.pem"  # Python from python.org doesn't find these by itself


def tls():
    context = ssl.create_default_context()
    if os.path.exists(MAC_CERTS):
        context.load_verify_locations(MAC_CERTS)
    return context


class PricesUnavailable(Exception):
    pass


def parse(raw):
    """Return {"close": {day: price}, "dividends": {day: per share}, "splits": {day: ratio}}."""
    r = raw["chart"]["result"][0]
    offset = r["meta"]["gmtoffset"]

    def day(seconds):
        return (datetime(1970, 1, 1) + timedelta(seconds=seconds + offset)).date().isoformat()

    closes = zip(r["timestamp"], r["indicators"]["quote"][0]["close"])
    events = r.get("events") or {}
    data = {
        "close": {day(t): Decimal(str(round(c, 4))) for t, c in closes if c is not None},
        "dividends": {day(e["date"]): Decimal(str(e["amount"])) for e in events.get("dividends", {}).values()},
        "splits": {
            day(e["date"]): Decimal(str(e["numerator"])) / Decimal(str(e["denominator"]))
            for e in events.get("splits", {}).values()
        },
    }
    if not data["close"] or any(not v.is_finite() or v <= 0 for part in data.values() for v in part.values()):
        raise ValueError("empty or invalid prices")
    return data


def fetch(symbol):
    now = datetime.now(timezone.utc)
    url = URL.format(symbol, int(FIRST.timestamp()), int(now.timestamp()) + 86400)
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "autoinvest"})
        with urllib.request.urlopen(request, timeout=20, context=tls()) as response:
            return parse(json.load(response))
    except (OSError, ValueError, KeyError, IndexError, TypeError, ArithmeticError) as e:
        raise PricesUnavailable(f"Couldn't get prices for {symbol}: {e}") from e
