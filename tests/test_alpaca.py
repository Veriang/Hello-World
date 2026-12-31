import json
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest

from autoinvest import alpaca
from autoinvest.alpaca import Alpaca, load, save_keys
from autoinvest.paper import UserError


@pytest.fixture
def broker():
    """A stand-in that follows Alpaca's documented replies."""
    class Handler(BaseHTTPRequestHandler):
        def reply(self, code, body):
            data = json.dumps(body).encode()
            self.send_response(code)
            if code == 302:
                self.send_header("Location", "/v2/clock")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            s, url = self.server, urlsplit(self.path)
            if s.redirect:
                return self.reply(302, {})
            if self.headers["APCA-API-KEY-ID"] != "good":
                return self.reply(401, {"message": "unauthorized."})
            if url.path == "/v2/clock":
                return self.reply(200, {"timestamp": s.month + "-04T10:00:00-05:00"})
            order = s.orders.get(parse_qs(url.query)["client_order_id"][0])
            self.reply(200, order) if order else self.reply(404, {"message": "order not found"})

        def do_POST(self):
            s = self.server
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if s.refuse == body["symbol"]:
                return self.reply(403, {"message": "insufficient buying power"})
            assert body["client_order_id"] not in s.orders
            s.orders[body["client_order_id"]] = {**body, "status": "accepted"}
            if s.lose_reply:
                s.lose_reply = False
                return self.connection.close()
            self.reply(200, s.orders[body["client_order_id"]])

        def log_message(self, *a):
            pass

    s = HTTPServer(("127.0.0.1", 0), Handler)
    s.orders, s.month, s.refuse, s.lose_reply, s.redirect = {}, "2027-01", None, False, False
    s.client = lambda key="good": Alpaca(key, "x", f"http://127.0.0.1:{s.server_port}")
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s
    s.shutdown()
    s.server_close()


def amounts(broker):
    return {k: o["notional"] for k, o in broker.orders.items()}


JANUARY = {"autoinvest-2027-01-SPYM": "80.00", "autoinvest-2027-01-BND": "20.00"}


def test_buys_the_plan_once_a_month(broker):
    for _ in range(3):
        broker.client().invest("100", "80")
    assert amounts(broker) == JANUARY
    broker.month = "2027-02"
    broker.client().invest("100", "80")
    assert len(broker.orders) == 4


def test_lost_reply_then_rerun_does_not_buy_twice(broker):
    broker.lose_reply = True
    with pytest.raises(UserError, match="safe to run this again"):
        broker.client().invest("100", "80")
    broker.client().invest("100", "80")
    assert amounts(broker) == JANUARY


@pytest.mark.parametrize("monthly,mix", [("200", "80"), ("100", "100")])
def test_changed_plan_cannot_add_to_the_same_month(broker, monthly, mix):
    broker.client().invest("100", "80")
    with pytest.raises(UserError, match="next month"):
        broker.client().invest(monthly, mix)
    assert amounts(broker) == JANUARY


def test_refusals_are_explained(broker):
    broker.refuse = "SPYM"
    with pytest.raises(UserError, match="insufficient buying power"):
        broker.client().invest("100", "80")
    with pytest.raises(UserError, match="keys"):
        broker.client("bad").invest("100", "80")
    assert broker.orders == {}


def test_too_small_an_order_is_refused_before_sending(broker, monkeypatch):
    monkeypatch.setattr(alpaca, "dollars", alpaca.Decimal)
    with pytest.raises(UserError, match="smallest"):
        broker.client().invest("4", "80")
    assert broker.orders == {}


def test_redirects_are_not_followed(broker):
    broker.redirect = True
    with pytest.raises(UserError):
        broker.client().call("/v2/account")


def test_failed_order_is_reported(broker, monkeypatch):
    broker.client().invest("100", "80")
    broker.orders["autoinvest-2027-01-BND"]["status"] = "rejected"
    monkeypatch.setattr(alpaca, "load", broker.client)
    with pytest.raises(UserError, match="did not go through"):
        alpaca.invest("100", "80")


def test_keys_are_private_and_only_used_with_the_paper_account(tmp_path):
    path = tmp_path / "x" / "keys.json"
    save_keys("good", "secret", path)
    if os.name == "posix":
        assert path.stat().st_mode & 0o777 == 0o600
    assert load(path).base == "https://paper-api.alpaca.markets"
    with pytest.raises(UserError, match="connect"):
        load(tmp_path / "missing.json")


def test_cloud_mode_sends_no_keys_and_stays_on_paper(monkeypatch):
    monkeypatch.setenv("AUTOINVEST_KEYS", "proxy")
    client = load()
    assert client.base == "https://paper-api.alpaca.markets"
    assert not any("APCA" in name for name in client.headers)
