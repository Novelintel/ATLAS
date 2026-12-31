import http.server
import json
import mimetypes
import queue
import re
import secrets
import socket
import threading
import urllib.parse
from http.cookies import SimpleCookie
from pathlib import Path

from . import api, documents, paths
from .bus import bus
from .errors import explain
from .log import log, trace
from .store import settings

SHOWN = documents.IMAGES | documents.SOUNDS | documents.FILMS
POLICY = "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob:; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"


def plain(value, usual):
    return value if re.fullmatch(r"[a-z]+", str(value)) else usual


def look():
    theme = plain(settings.get("theme"), "graphite")
    if theme != "system":
        return theme
    back = str((settings.get("window_colours") or [""])[0])
    return "paper" if re.fullmatch(r"#[0-9a-fA-F]{6}", back) and sum(bytes.fromhex(back[1:])) > 384 else "graphite"


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.token = secrets.token_urlsafe(32)
        self.live = True

    @property
    def port(self):
        return self.server_address[1]

    @property
    def address(self):
        return f"http://127.0.0.1:{self.port}/?t={self.token}"

    def run(self):
        threading.Thread(target=self.serve_forever, daemon=True, name="server").start()

    def handle_error(self, request, client_address):
        import sys
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            trace("server")


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def setup(self):
        super().setup()
        self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

    def allowed(self, query=None):
        host = self.headers.get("Host", "")
        if host not in (f"127.0.0.1:{self.server.port}", f"localhost:{self.server.port}"):
            return False
        origin = self.headers.get("Origin")
        if origin and origin not in (f"http://127.0.0.1:{self.server.port}", f"http://localhost:{self.server.port}"):
            return False
        given = (query or {}).get("t", [""])[0]
        if not given:
            jar = SimpleCookie()
            try:
                jar.load(self.headers.get("Cookie", ""))
            except Exception:
                return False
            kept = jar.get(f"atlas{self.server.port}")
            given = kept.value if kept else ""
        return secrets.compare_digest(given, self.server.token)

    def answer(self, code, body=b"", kind="application/json", extra=None):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_GET(self):
        parts = urllib.parse.urlsplit(self.path)
        query = urllib.parse.parse_qs(parts.query)
        if not self.allowed(query if parts.path == "/" else None):
            return self.answer(403, b"Please open ATLAS from the app menu.", "text/plain; charset=utf-8")
        if parts.path == "/" and query.get("t"):
            return self.answer(303, b"", "text/plain", {"Location": "/quick.html" if query.get("go") == ["quick"] else "/" + (f"#{urllib.parse.quote(query['go'][0], safe='/:')}" if query.get("go") else ""), "Set-Cookie": f"atlas{self.server.port}={self.server.token}; HttpOnly; SameSite=Strict; Path=/"})
        if parts.path == "/events":
            return self.events()
        if parts.path == "/media":
            name = query.get("path", [""])[0]
            return self.media(Path(name) if name.startswith("/") else paths.MEDIA / Path(name).name)
        name = parts.path.lstrip("/") or "index.html"
        root = paths.ASSETS if name.startswith("assets/") else paths.UI
        try:
            target = paths.inside(root, urllib.parse.unquote(name.removeprefix("assets/")))
        except ValueError:
            return self.answer(404)
        if not target.is_file():
            return self.answer(404)
        kind = {".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".svg": "image/svg+xml"}.get(target.suffix) or mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        body = target.read_bytes()
        if target.suffix == ".html":
            body = body.replace(b'data-theme="graphite" data-accent="sand"', f'data-theme="{look()}" data-accent="{plain(settings.get("accent"), "sand")}"'.encode(), 1)
        self.answer(200, body, kind + ("; charset=utf-8" if kind.startswith("text") else ""), {"Content-Security-Policy": POLICY, "Cache-Control": "no-cache"})

    def media(self, target):
        if target.suffix.lower() not in SHOWN or not target.is_file():
            return self.answer(404)
        size = target.stat().st_size
        kind = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        start, end = 0, size - 1
        match = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
        if match and size:
            if match.group(1):
                start = min(int(match.group(1)), end)
                end = min(int(match.group(2) or end), end)
            elif match.group(2):
                start = max(0, size - int(match.group(2)))
        self.send_response(206 if match else 200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'none'; sandbox")
        self.send_header("Cache-Control", "private, max-age=3600")
        if match:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        with open(target, "rb") as handle:
            handle.seek(start)
            left = end - start + 1
            while left > 0:
                block = handle.read(min(left, 1 << 18))
                if not block:
                    break
                self.wfile.write(block)
                left -= len(block)

    def events(self):
        channel = bus.open()
        self.close_connection = True
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        try:
            self.wfile.write(b"retry: 800\n\n")
            self.wfile.flush()
            while self.server.live and channel in bus.queues:
                try:
                    batch = [channel.get(timeout=12)]
                except queue.Empty:
                    self.wfile.write(b": still here\n\n")
                    self.wfile.flush()
                    continue
                while len(batch) < 200:
                    try:
                        batch.append(channel.get_nowait())
                    except queue.Empty:
                        break
                text = "".join(f"data: {json.dumps(self.clean(event), ensure_ascii=False, default=str)}\n\n" for event in batch)
                self.wfile.write(text.encode())
                self.wfile.flush()
        except OSError:
            pass
        finally:
            bus.close(channel)

    def clean(self, event):
        if event["type"] == "message":
            return {**event, "message": api.shown(event["message"])}
        return event

    def do_POST(self):
        parts = urllib.parse.urlsplit(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        if not self.allowed() or self.headers.get("X-Atlas") != "1":
            self.close_connection = True
            return self.answer(403, {"error": "Not allowed"})
        if parts.path == "/upload":
            return self.upload(urllib.parse.parse_qs(parts.query).get("name", ["file"])[0], length)
        if length > 20_000_000:
            self.close_connection = True
            return self.answer(413, {"error": "Too large"})
        body = self.rfile.read(length)
        work = api.ACTIONS.get(parts.path.removeprefix("/api/"))
        if not work:
            return self.answer(404, {"error": "Unknown action"})
        try:
            values = json.loads(body or b"{}")
            result = work(**values)
            return self.answer(200, {"result": result})
        except Exception as error:
            log("api", f"{parts.path}: {error!r}")
            return self.answer(400, {"error": explain(error)})

    def upload(self, name, length):
        limit = 4 << 30
        if length > limit:
            self.close_connection = True
            return self.answer(413, {"error": "Files can be up to 4 GB"})
        target = paths.unique(paths.UPLOADS / paths.safe_name(Path(name).name, "file", 120))
        with open(target, "wb") as handle:
            left = length
            while left > 0:
                block = self.rfile.read(min(left, 1 << 20))
                if not block:
                    break
                handle.write(block)
                left -= len(block)
        if left:
            target.unlink(missing_ok=True)
            self.close_connection = True
            return self.answer(400, {"error": "The upload was interrupted"})
        self.answer(200, {"result": {"name": target.name, "path": str(target), "size": length, "image": documents.is_image(target)}})
