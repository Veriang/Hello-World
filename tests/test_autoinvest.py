import sqlite3
from decimal import Decimal as D

import pytest

from autoinvest.__main__ import simulate
from autoinvest.broker import BrokerUnavailable, SimBroker
from autoinvest.config import Config, ConfigError, load
from autoinvest.engine import Halted, plan, run_once


def cfg(**kw):
    base = dict(funds={"AAA": D("0.7"), "BBB": D("0.3")}, cash_buffer=D(0), min_order=D(1), max_per_run=D(500))
    return Config(**{**base, **kw})


def sim(cash="100"):
    return SimBroker({"AAA": D(10), "BBB": D(20)}, cash)


@pytest.fixture
def log(tmp_path):
    return str(tmp_path / "orders.db")


def test_invests_deposit_once(log):
    b = sim()
    assert run_once(b, cfg(), log) == [("AAA", D("70.00")), ("BBB", D("30.00"))]
    assert run_once(b, cfg(), log) == []
    assert b.shares == {"AAA": D(7), "BBB": D("1.5")} and b.cash() == 0


def test_never_spends_more_than_spare_cash():
    c = cfg(funds={"AAA": D("0.335"), "BBB": D("0.665")}, cash_buffer=D(10))
    assert sum(d for _, d in plan(D("43.339"), c)) <= D("33.33")


def test_waits_when_cash_is_too_small_or_below_buffer():
    assert plan(D("2.00"), cfg()) == []
    assert plan(D("5"), cfg(cash_buffer=D(50))) == []


def test_unexpectedly_large_deposit_buys_nothing(log):
    b = sim("500.01")
    with pytest.raises(Halted):
        run_once(b, cfg(), log)
    assert b.orders == {}


@pytest.mark.parametrize("accepted", [True, False])
def test_lost_reply_does_not_buy_twice(log, accepted):
    b, real = sim(), SimBroker.submit

    def flaky(*args):
        if accepted:
            real(b, *args)
        raise BrokerUnavailable

    b.submit = flaky
    with pytest.raises(BrokerUnavailable):
        run_once(b, cfg(), log)
    del b.submit
    run_once(b, cfg(), log)
    assert len(b.orders) == 2 and b.shares == {"AAA": D(7), "BBB": D("1.5")}


def test_open_order_blocks_new_ones(log):
    b = sim()
    b.submit = lambda *a: "open"
    for _ in range(2):
        with pytest.raises(Halted):
            run_once(b, cfg(), log)
    assert sqlite3.connect(log).execute("SELECT count(*) FROM orders").fetchone() == (2,)


def test_rejection_stops_every_later_run(log):
    b = SimBroker({"BBB": D(20)}, "100")
    for _ in range(2):
        with pytest.raises(Halted):
            run_once(b, cfg(), log)
    assert b.shares == {}


def test_two_runs_cannot_overlap(log):
    b = sim()
    inner = b.cash

    def cash():
        with pytest.raises(Halted, match="already in progress"):
            run_once(sim(), cfg(), log)
        return inner()

    b.cash = cash
    assert len(run_once(b, cfg(), log)) == 2


@pytest.mark.parametrize("bad", [
    dict(funds={}), dict(funds={"REPLACE_ME": D(1)}), dict(funds={"AAA": D("0.9")}),
    dict(funds={"AAA": D("1.5"), "BBB": D("-0.5")}), dict(cash_buffer=D(-1)), dict(max_per_run=D("NaN")),
])
def test_bad_config_is_refused(bad):
    with pytest.raises(ConfigError):
        cfg(**bad)


def test_example_config_forces_a_choice():
    with pytest.raises(ConfigError, match="Choose"):
        load("config.example.json")


def test_simulation_matches_compound_interest_formula():
    m = 1.07 ** (1 / 12)
    expected = 50 * m * (m ** 216 - 1) / (m - 1)
    got = simulate(cfg(funds={"AAA": D(1)}), D(50), 18, "0.07")
    assert abs(float(got) - expected) < 0.01
