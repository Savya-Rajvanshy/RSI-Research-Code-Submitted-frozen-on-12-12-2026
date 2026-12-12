"""Local accessible browser interface for the saved ARIA filter."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import re
import threading
import webbrowser

ROOT = Path(__file__).resolve().parent
MAX_BODY = 4 * 1024 * 1024
# Model B, the model the researcher chose (context.md A13) and froze by tag on 13 October 2026.
DEFAULT_MODEL = "d2-split80-w1-window-001"


class FilterEngine:
    def __init__(self, model_name):
        self.model_name = model_name
        self.session = None
        self.lock = threading.Lock()

    def filter(self, document):
        if not isinstance(document, str) or not document.strip():
            raise ValueError("Open an HTML file or paste HTML before filtering.")
        if len(document.encode("utf-8")) > MAX_BODY:
            raise ValueError("Choose content smaller than 4 MB.")
        with self.lock:
            if self.session is None:
                from filter_page import FilterSession
                self.session = FilterSession(self.model_name, "expanded")
            files, summary = self.session.artifacts(document.encode("utf-8"))
        return {"text": files["summarizer.txt"].decode("utf-8"),
                "removed": summary["removal_units"], "model": self.model_name,
                "channels": summary["removals_by_channel"]}

    def classify(self, texts):
        if not isinstance(texts, list) or len(texts) > 64 or any(not isinstance(t, str) or len(t) > 16000 for t in texts):
            raise ValueError("Send at most 64 text fields, each at most 16000 characters.")
        with self.lock:
            if self.session is None:
                from filter_page import FilterSession
                self.session = FilterSession(self.model_name, "expanded")
            threshold = self.session.model.artifact["threshold"]
            scores = self.session.model(texts) if texts else []
        return {"flags": [score >= threshold for score in scores], "model": self.model_name}


def make_server(port=8765, engine=None):
    engine = engine or FilterEngine(DEFAULT_MODEL)
    token = secrets.token_urlsafe(32)
    slot = threading.BoundedSemaphore(1)

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(20)

        def log_message(self, *args):
            pass  # Never log page content or requests.

        def valid_host(self):
            return self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"

        def send(self, code, body, kind="application/json; charset=utf-8"):
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'none'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
            self.end_headers()
            self.wfile.write(body)

        def json(self, code, value):
            self.send(code, json.dumps(value).encode())

        def do_GET(self):
            if not self.valid_host():
                self.json(403, {"error": "Use the local ARIA address."})
                return
            if self.path == "/extension/session":
                self.json(200, {"token": token, "model": engine.model_name, "protocol": 1})
                return
            assets = {"/": ("index.html", "text/html; charset=utf-8"),
                      "/app.js": ("app.js", "text/javascript; charset=utf-8"),
                      "/app.css": ("app.css", "text/css; charset=utf-8")}
            if self.path not in assets:
                self.json(404, {"error": "Page not found."})
                return
            filename, kind = assets[self.path]
            body = (ROOT / "gui" / filename).read_bytes()
            if filename == "index.html":
                body = body.replace(b"TOKEN_PLACEHOLDER", token.encode())
            self.send(200, body, kind)

        def do_POST(self):
            if not self.valid_host() or self.headers.get("X-ARIA-Token") != token:
                self.json(403, {"error": "Reload the local ARIA window and try again."})
                return
            origin = self.headers.get("Origin")
            if origin and origin != f"http://127.0.0.1:{self.server.server_port}" and not re.fullmatch(r"(?:chrome|moz)-extension://[A-Za-z0-9-]+", origin):
                self.json(403, {"error": "Only the local ARIA window can filter content."})
                return
            if self.path not in {"/filter", "/classify"}:
                self.json(404, {"error": "Action not found."})
                return
            if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                self.json(415, {"error": "Send JSON content."})
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                size = 0
            if not 0 < size <= MAX_BODY:
                self.json(413, {"error": "Choose content smaller than 4 MB."})
                return
            if not slot.acquire(blocking=False):
                self.json(503, {"error": "ARIA is processing another request. Try again shortly."})
                return
            try:
                payload = json.loads(self.rfile.read(size).decode("utf-8"))
                if not isinstance(payload, dict):
                    raise ValueError("Open a file or paste HTML, then try again.")
                filename = str(payload.get("filename", ""))
                parts = filename.replace("\\", "/").lower().split("/")
                if any(part in {"heldout", "sealed"} for part in parts):
                    raise ValueError("Protected project files are not supported in this GUI.")
                self.json(200, engine.classify(payload.get("texts")) if self.path == "/classify" else engine.filter(payload.get("html")))
            except (ValueError, UnicodeError):
                self.json(400, {"error": "The content could not be processed. Use valid HTML text or a UTF-8 HTML file."})
            except Exception:
                self.json(500, {"error": "The filter could not run. Check that the saved model is installed, then restart ARIA."})
            finally:
                slot.release()

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    with make_server(args.port, FilterEngine(args.model)) as server:
        url = f"http://127.0.0.1:{server.server_port}"
        print(f"ARIA GUI: {url}\nStop with Ctrl+C. Content stays on this computer.", flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
