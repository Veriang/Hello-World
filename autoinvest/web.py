"""Serve the app to this computer only: python3 -m autoinvest.web"""
import argparse
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import paper
from .engine import Halted
from .real import Real

MODES = {"real": Real, "practice": paper.Paper}
PAGE = Path(__file__).with_name("app.html")
ACTIONS = {
    "setup": lambda a, d: a.setup(d.get("monthly"), d.get("mix"), **({"start": d.get("start")} if "start" in d else {})),
    "deposit": lambda a, d: a.deposit(d.get("dollars")),
    "pause": lambda a, d: a.pause(d.get("on") is True),
    "skip": lambda a, d: a.skip(d.get("on") is True),
    "advance": lambda a, d: a.advance(),
    "crash": lambda a, d: a.crash(),
}


def make_server(folder, port=8000):
    lock = threading.Lock()

    def place(mode):
        # The practice account came first, so it keeps its original location.
        return Path(folder) / "real" if mode == "real" else Path(folder)

    def run(mode, name, data):
        """Do one thing, then return (error or None, the account's state)."""
        error = None
        with lock:
            if name == "reset":
                paper.reset(place(mode))
            with paper.open_account(place(mode), MODES[mode]) as account:
                try:
                    if name in ACTIONS:
                        ACTIONS[name](account, data)
                    elif name == "state" and mode == "real":
                        account.update()
                except (paper.UserError, Halted) as e:
                    error = str(e)
                return error, {**account.state(), "mode": mode}

    class Handler(BaseHTTPRequestHandler):
        timeout = 10

        def reply(self, status, body, kind="application/json"):
            body = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", f"{kind}; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(body)

        def local(self):
            # Refuse other names for this machine, so other websites can't reach the app.
            port = self.server.server_port
            if self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}"):
                return True
            self.reply(403, {"error": "Open this app at its own address."})
            return False

        def do_GET(self):
            if not self.local():
                return
            if self.path == "/":
                self.reply(200, PAGE.read_bytes(), "text/html")
            elif self.path in ("/api/real/state", "/api/practice/state"):
                error, state = run(self.path.split("/")[2], "state", {})
                self.reply(200, {**state, **({"error": error} if error else {})})
            else:
                self.reply(404, {"error": "Not found."})

        def do_POST(self):
            if not self.local():
                return
            mode, _, name = self.path[len("/api/"):].partition("/")
            # Browsers won't let another site send JSON here without permission we never give.
            if self.headers.get("Content-Type") != "application/json":
                return self.reply(415, {"error": "Expected JSON."})
            try:
                size = int(self.headers.get("Content-Length", 0))
                if not 0 <= size <= 10_000:
                    raise ValueError
                data = json.loads(self.rfile.read(size) or b"{}")
                if not isinstance(data, dict):
                    raise ValueError
            except ValueError:
                return self.reply(400, {"error": "Bad request."})
            if mode not in MODES or name != "reset" and name not in ACTIONS:
                return self.reply(404, {"error": "Not found."})
            error, state = run(mode, name, data)
            self.reply(400 if error else 200, {**state, **({"error": error} if error else {})})

        def log_message(self, *args):
            pass

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main():
    p = argparse.ArgumentParser(prog="autoinvest.web", description="Simulation only: no real money moves.")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--data", default="paper-data", help="folder for your pretend account")
    a = p.parse_args()
    server = make_server(a.data, a.port)
    print(f"Open http://localhost:{server.server_port} (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
