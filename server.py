"""Loopback-only shopping demo and browser scenario entry point."""

from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from threading import Thread

from mutants import VARIANTS
from shop import CATALOG

WEB = Path(__file__).with_name("web")


def validate_case(steps):
    if not isinstance(steps, list) or not 1 <= len(steps) <= 5:
        raise ValueError("A case must have 1 to 5 operations")
    for step in steps:
        if not isinstance(step, list) or len(step) < 2:
            raise ValueError("Invalid operation")
        op = step[0]
        if op == "checkout" and len(step) == 2 and type(step[1]) is bool:
            continue
        if op in ("set", "remove") and isinstance(step[1], str) and step[1] in CATALOG:
            if op == "remove" and len(step) == 2:
                continue
            if op == "set" and len(step) == 3 and type(step[2]) in (str, int, float, bool):
                if not isinstance(step[2], str) or len(step[2]) <= 24:
                    continue
        raise ValueError("Operation is outside the scenario schema")


class Handler(BaseHTTPRequestHandler):
    def send_content(self, status, data, mime):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, status, value):
        self.send_content(status, json.dumps(value).encode("utf-8"), "application/json")

    def do_GET(self):
        if self.path == "/":
            self.send_content(200, (WEB / "index.html").read_bytes(), "text/html; charset=utf-8")
        elif self.path == "/catalog":
            self.send_json(200, CATALOG)
        else:
            self.send_error(404)

    def do_POST(self):
        if self.path != "/case":
            self.send_error(404)
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= 16384:
                raise ValueError("Invalid request size")
            payload = json.loads(self.rfile.read(length))
            variant, steps = payload["variant"], payload["steps"]
            validate_case(steps)
            shop = VARIANTS[variant]()
        except (ValueError, KeyError, TypeError) as exc:
            self.send_json(400, {"error": str(exc)})
            return
        self.send_json(200, [shop.execute(step) for step in steps])

    def log_message(self, *args):
        pass


@contextmanager
def serve():
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 8000), Handler) as server:
        print("http://127.0.0.1:8000", flush=True)
        server.serve_forever()
