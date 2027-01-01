"""Localhost-only HTTP server.

Keeping other websites out:
  * binds 127.0.0.1 only;
  * rejects any Host header but its own (DNS rebinding);
  * rejects web Origins other than its own, and sends no CORS headers;
  * every /api route needs the token from ~/.lectern/token in a header.
The static files are public and contain no secrets or data.
"""
import base64
import hmac
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np

WEB = Path(__file__).resolve().parent / "web"
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/landing.js": ("landing.js", "text/javascript; charset=utf-8"),
    "/landing.css": ("landing.css", "text/css; charset=utf-8"),
    "/lectern.user.js": ("lectern.user.js", "text/javascript; charset=utf-8"),
}
EXTENSION_ORIGINS = ("chrome-extension://", "moz-extension://", "safari-web-extension://")
MAX_BODY = 64 * 1024
MAX_TEXT = 2000
PAGE_CSP = "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"


class App:
    def __init__(self, engine, history, token):
        self.engine, self.history, self.token = engine, history, token
        self.lock = threading.Lock()  # engines are not assumed thread-safe

    def speak(self, body):
        text, voice, speed = body.get("text"), body.get("voice") or self.engine.default_voice, body.get("speed", 1.0)
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
            raise ValueError(f"text must be 1-{MAX_TEXT} characters")
        if voice not in self.engine.voices():
            voice = self.engine.default_voice
        if not isinstance(speed, (int, float)) or not 0.5 <= speed <= 2.0:
            raise ValueError("speed must be between 0.5 and 2")
        if not re.search(r"[^\W_]", text):
            return {"rate": self.engine.sample_rate, "pcm": "", "words": []}
        with self.lock:
            audio, words = self.engine.synthesize(text, voice, float(speed))
            rate = self.engine.sample_rate
        pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes()
        return {"rate": rate, "pcm": base64.b64encode(pcm).decode(), "words": words}


def make_server(app, port):
    class Handler(BaseHTTPRequestHandler):
        server_version = "lectern"
        timeout = 30

        def log_message(self, fmt, *args):  # keep page text and URLs out of logs
            pass

        def send(self, status, body=b"", content_type="application/json"):
            if not isinstance(body, bytes):
                body = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            if content_type.startswith("text/html"):
                self.send_header("Content-Security-Policy", PAGE_CSP)
                self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(body)

        def allowed(self):
            port_ = self.server.server_address[1]
            hosts = {f"127.0.0.1:{port_}", f"localhost:{port_}"}
            if self.headers.get("Host") not in hosts:
                return False
            origin = self.headers.get("Origin")
            return origin is None or origin.startswith(EXTENSION_ORIGINS) or origin in {f"http://{h}" for h in hosts}

        def authorized(self):
            given = self.headers.get("X-Lectern-Token", "")
            return hmac.compare_digest(given.encode(), app.token.encode())

        def handle_request(self, method):
            path = self.path.split("?")[0]
            if not self.allowed():
                return self.send(403, {"error": "forbidden"})
            if method == "GET" and path in STATIC:
                name, content_type = STATIC[path]
                data = (WEB / name).read_bytes()
                if name == "lectern.user.js":
                    data = data.replace(b"__PORT__", str(self.server.server_address[1]).encode())
                return self.send(200, data, content_type)
            if not path.startswith("/api/"):
                return self.send(404, {"error": "not found"})
            if not self.authorized():
                return self.send(401, {"error": "missing or wrong token"})
            try:
                self.api(method, path)
            except ValueError as e:
                self.send(400, {"error": str(e)})
            except Exception as e:
                # the type only: an engine's message can quote page text, and the service logs to a file
                print(f"error on {method} {path}: {type(e).__name__}", flush=True)
                self.send(500, {"error": "server error"})

        def body(self):
            if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                raise ValueError("Content-Type must be application/json")
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 < length <= MAX_BODY:
                raise ValueError("bad body size")
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError("body must be a JSON object")
            return data

        def api(self, method, path):
            item = re.fullmatch(r"/api/history/(\d{1,12})", path)
            if method == "GET" and path == "/api/config":
                e = app.engine
                return self.send(200, {"engine": e.name, "voices": e.voices(), "voice": e.default_voice})
            if method == "POST" and path == "/api/tts":
                return self.send(200, app.speak(self.body()))
            if method == "GET" and path == "/api/history":
                return self.send(200, app.history.list())
            if method == "POST" and path == "/api/history":
                return self.send(200, {"id": app.history.save(self.body())})
            if item and method == "GET":
                entry = app.history.get(int(item[1]))
                return self.send(200, entry) if entry else self.send(404, {"error": "not found"})
            if item and method == "DELETE":
                return self.send(200, {"deleted": app.history.delete(int(item[1]))})
            self.send(404, {"error": "not found"})

        def do_GET(self):
            self.handle_request("GET")

        def do_POST(self):
            self.handle_request("POST")

        def do_DELETE(self):
            self.handle_request("DELETE")

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)
