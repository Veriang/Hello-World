import http.client
import json
import random
import threading
from datetime import date

import pytest

from autoinvest.paper import Paper, UserError
from autoinvest.web import make_server


@pytest.fixture
def acct(tmp_path):
    a = Paper(tmp_path, random.Random(1), date(2026, 12, 26))
    a.setup("100", "80")
    yield a
    a.close()


def test_each_month_deposits_and_invests_by_mix(acct):
    acct.advance()
    s = acct.state()
    assert s["day"] == "2027-01-01" and s["next_deposit"] == "2027-02-01"
    assert s["put_in"] == 100 and s["cash"] == 0
    assert [(h["what"], h["dollars"]) for h in s["history"]] == [
        ("BND", 20), ("SPYM", 80), ("Monthly deposit", 100)]


def test_long_run_never_loses_or_invents_money(acct):
    for _ in range(240):
        acct.advance()
    s = acct.state()
    assert s["put_in"] == 24000 and 0 <= acct.cash() < 1
    assert s["value"] == pytest.approx(sum(h["value"] for h in s["holdings"]) + s["cash"])


def test_pause_skip_and_resume(acct):
    acct.skip(True)
    assert acct.state()["next_deposit"] == "2027-02-01"
    acct.advance()
    assert acct.state()["put_in"] == 0 and not acct.state()["skip"]
    acct.pause(True)
    acct.advance()
    assert acct.state()["put_in"] == 0
    acct.pause(False)
    acct.advance()
    assert acct.state()["put_in"] == 100


def test_largest_deposit_with_leftover_cents_still_invests(acct):
    acct.deposit("5.01")
    acct.setup("500", "80")
    acct.advance()
    assert acct.cash() < 1


def test_crash_halves_stocks_only(acct):
    acct.deposit("100")
    acct.crash()
    assert acct.state()["value"] == 60


def test_interrupted_purchase_finishes_once(acct, monkeypatch):
    real = Paper.submit

    def dies(self, *a):
        real(self, *a)
        raise RuntimeError

    monkeypatch.setattr(Paper, "submit", dies)
    with pytest.raises(RuntimeError):
        acct.deposit("100")
    monkeypatch.undo()
    acct._invest()
    assert acct.cash() == 0 and len(acct.state()["history"]) == 3


@pytest.mark.parametrize("bad", ["4.99", "500.01", "10.001", "NaN", "Infinity", "abc", None, "1e999999"])
def test_bad_amounts_are_refused(acct, bad):
    with pytest.raises(UserError):
        acct.deposit(bad)
    assert acct.state()["put_in"] == 0


def test_saved_between_restarts(acct, tmp_path):
    acct.advance()
    again = Paper(tmp_path)
    assert again.state() == acct.state()
    again.close()


@pytest.fixture
def ask(tmp_path):
    server = make_server(tmp_path, 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def ask(method, path, body=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", server.server_port)
        c.request(method, path, None if body is None else json.dumps(body), headers)
        r = c.getresponse()
        return r.status, r.read()

    yield ask
    server.shutdown()
    server.server_close()


def test_web_flow(ask):
    js = {"Content-Type": "application/json"}
    assert ask("GET", "/")[0] == 200
    assert ask("POST", "/api/practice/advance", {}, **js)[0] == 400
    assert ask("POST", "/api/practice/setup", {"monthly": "50", "mix": "100"}, **js)[0] == 200
    assert json.loads(ask("POST", "/api/practice/advance", {}, **js)[1])["put_in"] == 50
    assert json.loads(ask("POST", "/api/practice/reset", {}, **js)[1])["monthly"] == ""


def test_other_websites_are_refused(ask):
    assert ask("GET", "/api/practice/state", Host="evil.example")[0] == 403
    assert ask("POST", "/api/practice/reset", {}, **{"Content-Type": "text/plain"})[0] == 415
