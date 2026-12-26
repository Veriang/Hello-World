from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from autoinvest.paper import UserError
from autoinvest.prices import PricesUnavailable, parse
from autoinvest.real import Real


def market(until, spym=D(100), splits=None, dividends=None):
    """Weekday prices that never move, so every change comes from the app."""
    days, d = [], date(2007, 9, 3)
    while d <= until:
        if d.weekday() < 5:
            days.append(d.isoformat())
        d += timedelta(1)

    def fetch(symbol):
        mine = symbol == "SPYM"
        return {"close": {x: spym if mine else D(50) for x in days},
                "dividends": (dividends or {}) if mine else {}, "splits": (splits or {}) if mine else {}}
    return fetch


def offline(symbol):
    raise PricesUnavailable


@pytest.fixture
def account(tmp_path):
    opened = []

    def make(today, fetch):
        a = Real(tmp_path, today, fetch)
        with a.db:
            a._set("fetched_at", "0")
        opened.append(a)
        return a
    yield make
    for a in opened:
        a.close()


TODAY = date(2026, 12, 26)  # a Saturday


def test_replays_past_deposits_on_open_days(account):
    a = account(TODAY, market(TODAY))
    a.setup("100", "80", "1")
    s = a.state()
    deposits = [h["day"] for h in s["history"] if h["what"] == "Monthly deposit"]
    assert len(deposits) == 13 and s["put_in"] == s["value"] == 1300
    assert "2026-08-03" in deposits  # August 1st was a Saturday
    assert s["day"] == "2026-12-25" and s["next_deposit"] == "2027-01-01"


def test_start_now_waits_for_next_month_then_catches_up_once(account):
    account(TODAY, market(TODAY)).setup("100", "100", "0")
    later = date(2027, 3, 10)
    a = account(later, market(later))
    assert a.state()["put_in"] == 0
    a.update()
    a.update()
    assert a.state()["put_in"] == 300 and a.state()["next_deposit"] == "2027-04-01"


def test_dividends_are_paid_once_on_shares_held_before_and_reinvested(account):
    pays = {"2026-11-02": D(1), "2026-12-01": D(1)}  # both are also deposit days
    a = account(TODAY, market(TODAY, dividends=pays))
    a.setup("100", "100", "1")
    a.update()
    s = a.state()
    paid = {h["day"]: h["dollars"] for h in s["history"] if h["what"] == "SPYM dividend"}
    assert paid == {"2026-11-02": 11, "2026-12-01": 12.11}
    assert s["put_in"] == 1300 and s["value"] == pytest.approx(1323.11) and s["cash"] == 0


def test_split_does_not_change_value(account):
    account(TODAY, market(TODAY)).setup("100", "100", "1")
    later = date(2026, 12, 30)
    a = account(later, market(later, spym=D(25), splits={"2026-12-29": D(4)}))
    a.update()
    assert a.state()["value"] == 1300 and a.state()["holdings"][0]["shares"] == 52


def test_old_splits_are_not_applied_again(account):
    a = account(TODAY, market(TODAY, splits={"2026-06-01": D(4)}))
    a.setup("100", "100", "1")
    assert a.state()["value"] == 1300


def test_offline_uses_saved_prices_and_says_so(account):
    account(TODAY, market(TODAY)).setup("100", "80", "1")
    a = account(TODAY, offline)
    a.update()
    assert a.state()["value"] == 1300 and "last ones saved" in a.state()["note"]


def test_offline_first_time_saves_nothing(account):
    a = account(TODAY, offline)
    with pytest.raises(UserError, match="internet"):
        a.setup("100", "80", "1")
    assert a.state()["monthly"] == ""


def test_pause_stops_deposits(account):
    account(TODAY, market(TODAY)).setup("100", "80", "0")
    later = date(2027, 3, 10)
    a = account(later, market(later))
    a.pause(True)
    a.update()
    assert a.state()["put_in"] == 0


def test_time_travel_is_refused(account):
    a = account(TODAY, market(TODAY))
    a.setup("100", "80", "0")
    for action in (a.advance, a.crash):
        with pytest.raises(UserError):
            action()


def test_parse_skips_gaps_and_rejects_nonsense():
    raw = {"chart": {"result": [{"meta": {"gmtoffset": -18000}, "timestamp": [1798122600, 1798209000],
           "indicators": {"quote": [{"close": [87.07, None]}]}}]}}
    assert parse(raw)["close"] == {"2026-12-24": D("87.07")}
    raw["chart"]["result"][0]["indicators"]["quote"][0]["close"] = [-1, None]
    with pytest.raises(ValueError):
        parse(raw)
