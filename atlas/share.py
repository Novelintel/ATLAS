import http.client
import http.server
import json
import re
import secrets
import threading

from . import power
from .engine import Cancel, EngineError, Stopped, engine
from .log import log, trace
from .store import settings, store, vault

PORT = 11535
MOST = 80 << 20
WAYS = ("/v1/chat/completions", "/v1/completions", "/v1/responses", "/v1/messages", "/v1/messages/count_tokens")


def key(fresh=False):
    if fresh or not vault.get("share"):
        vault.set("share", "atlas-" + secrets.token_urlsafe(24))
    return vault.get("share")


def models():
    return [model for model in store.all("models") if model["kind"] == "local"]


def chosen(name):
    plain = lambda text: re.sub(r"[\W_]+", "", str(text or "")).lower()
    have = models()
    for wanted in (name, engine.model, settings.get("default_model")):
        found = next((model for model in have if wanted and (model["id"] == wanted or plain(model["name"]) == plain(wanted))), None)
        if found:
            return found
    return have[0] if have else None


def fitting(body):
    data, changed = json.loads(body), False
    for place, name in ((data, "reasoning_effort"), (data.get("reasoning"), "effort"), (data.get("output_config"), "effort")):
        wanted = place.get(name) if isinstance(place, dict) else None
        if isinstance(wanted, str) and engine.effort(wanted) != wanted:
            place[name], changed = engine.effort(wanted), True
    return json.dumps(data).encode() if changed else body


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def answer(self, code, body):
        data = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def fail(self, code, text):
        self.close_connection = True
        self.answer(code, {"error": {"message": text, "type": "atlas", "code": code}})

    def allowed(self):
        if self.headers.get("Host", "").rsplit(":", 1)[0] not in ("127.0.0.1", "localhost"):
            return False
        given = self.headers.get("Authorization", "").removeprefix("Bearer ").strip() or self.headers.get("X-Api-Key", "")
        return secrets.compare_digest(given.encode(), key().encode())

    def do_GET(self):
        if not self.allowed():
            return self.fail(401, "The key is wrong. You find it in the settings of ATLAS under Models")
        if self.path.split("?")[0].rstrip("/") != "/v1/models":
            return self.fail(404, "Unknown address")
        self.answer(200, {"object": "list", "data": [{"id": model["name"], "object": "model", "created": 0, "owned_by": "atlas"} for model in models()]})

    def do_POST(self):
        if not self.allowed():
            return self.fail(401, "The key is wrong. You find it in the settings of ATLAS under Models")
        way, length = self.path.split("?")[0].rstrip("/"), int(self.headers.get("Content-Length") or 0)
        if way not in WAYS:
            return self.fail(404, "Unknown address")
        if not 0 < length <= MOST:
            return self.fail(413, "The request is empty or too large")
        body = self.rfile.read(length)
        try:
            model = chosen(json.loads(body).get("model"))
        except (ValueError, AttributeError):
            return self.fail(400, "The request is not readable")
        if not model:
            return self.fail(503, "No model is installed in ATLAS yet")
        try:
            engine.acquire(model["id"], Cancel())
        except (EngineError, Stopped) as error:
            return self.fail(503, str(error))
        work, end = power.meter.start(), b""
        try:
            end = self.forward(way, fitting(body))
        finally:
            engine.release()
            store.count("energy", model["name"], power.meter.stop(work))
            for kind, names in (("in", ("prompt_tokens", "input_tokens", "prompt_n")), ("out", ("completion_tokens", "output_tokens", "predicted_n"))):
                counts = [int(found) for name in names for found in re.findall(rf'"{name}":\s*(\d+)', end.decode("utf-8", "replace"))[-1:]]
                store.count(kind, model["name"], max(counts, default=0))

    def forward(self, way, body):
        connection, end, told = http.client.HTTPConnection("127.0.0.1", engine.port, timeout=900), b"", False
        try:
            connection.request("POST", way, body, {"Content-Type": "application/json", "Authorization": f"Bearer {engine.key}"})
            reply = connection.getresponse()
            stream = "event-stream" in (reply.getheader("Content-Type") or "")
            data = b"" if stream else reply.read()
            self.send_response(reply.status)
            told = True
            self.send_header("Content-Type", reply.getheader("Content-Type") or "application/json")
            self.send_header("Connection" if stream else "Content-Length", "close" if stream else str(len(data)))
            self.end_headers()
            self.close_connection = stream
            self.wfile.write(data)
            while stream and (data := reply.read1(65536)):
                self.wfile.write(data)
                self.wfile.flush()
                end = (end + data)[-6000:]
            return end or data[-6000:]
        except (OSError, http.client.HTTPException):
            self.close_connection = True
            if not told:
                self.fail(502, "The model stopped working")
            return end
        finally:
            connection.close()


class Share:
    def __init__(self):
        self.server = None
        self.problem = ""
        self.lock = threading.Lock()

    def view(self):
        return {"on": bool(self.server), "address": f"http://127.0.0.1:{PORT}/v1", "key": key() if self.server else "", "problem": self.problem}

    def follow(self):
        with self.lock:
            self.problem = ""
            if not settings.get("share"):
                return self.close()
            if self.server:
                return
            try:
                self.server = Server(("127.0.0.1", PORT), Handler)
            except OSError as error:
                log("share", str(error))
                self.problem = f"The port {PORT} is used by another program"
                return
            threading.Thread(target=self.server.serve_forever, daemon=True, name="share").start()

    def close(self):
        server, self.server = self.server, None
        if server:
            server.shutdown()
            server.server_close()


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    block_on_close = False

    def handle_error(self, request, client_address):
        import sys
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            trace("share")


share = Share()
