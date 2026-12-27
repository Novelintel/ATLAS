import base64
import collections
import json
import os
import queue
import re
import shlex
import signal
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import NAME, VERSION, paths, runtime
from .errors import explain
from .log import log
from .process import spawn

PROTOCOL = "2025-06-18"
IDLE = 900
LARGEST = 32_000_000


class ServerError(ValueError):
    pass


def places():
    home = Path.home()
    found = [home / ".local/bin", home / ".npm-global/bin", home / ".cargo/bin", home / ".bun/bin", home / ".deno/bin", home / "go/bin", Path("/usr/local/bin"), Path("/snap/bin")]
    return found + sorted(home.glob(".nvm/versions/node/*/bin"), reverse=True)[:1]


def read_setup(values):
    target = values.get("target", "").strip()
    setup = {"command": [], "url": "", "env": {}, "headers": {}, "name": values.get("name", "").strip()}
    if target.startswith("{"):
        try:
            data = json.loads(target)
        except ValueError as error:
            raise ServerError("The pasted setup is not complete. Copy it with all brackets") from error
        data = data.get("mcpServers") or data.get("servers") or data
        if isinstance(data, dict) and "command" not in data and "url" not in data:
            name, data = next(((key, value) for key, value in data.items() if isinstance(value, dict)), ("", {}))
            setup["name"] = setup["name"] or name
        setup["url"] = str(data.get("url") or "")
        setup["headers"] = {str(key): str(value) for key, value in (data.get("headers") or {}).items()}
        setup["env"] = {str(key): str(value) for key, value in (data.get("env") or {}).items()}
        if data.get("command"):
            setup["command"] = shlex.split(str(data["command"])) + [str(part) for part in data.get("args") or []]
    elif re.match(r"https?://", target):
        setup["url"] = target
    else:
        try:
            setup["command"] = shlex.split(target)
        except ValueError as error:
            raise ServerError("The command has an open quotation mark") from error
    try:
        pairs = shlex.split(values.get("env", ""))
    except ValueError as error:
        raise ServerError("The extra values have an open quotation mark") from error
    for pair in pairs:
        key, mark, value = pair.partition("=")
        if not mark or not re.fullmatch(r"\w+", key):
            raise ServerError("Write extra values like NAME=value, separated by spaces")
        setup["env"][key] = value
    if values.get("key"):
        setup["headers"]["Authorization"] = values["key"] if " " in values["key"] else f"Bearer {values['key']}"
    setup["command"] = [os.path.expanduser(part) for part in setup["command"]]
    if not setup["command"] and not setup["url"]:
        raise ServerError("Give a command, a web address or the setup text of the server")
    return setup


class Local:
    def __init__(self, setup):
        env = runtime.clean_environment()
        env["PATH"] = os.pathsep.join([env.get("PATH", os.defpath)] + [str(place) for place in places() if place.is_dir()])
        env.update(setup["env"])
        self.answers = {}
        self.lock = threading.Lock()
        self.closed = threading.Event()
        self.last = ""
        try:
            self.process = spawn(setup["command"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=str(paths.WORKSPACE), start_new_session=True)
        except FileNotFoundError as error:
            raise ServerError(f"The program {setup['command'][0]} is not installed. Many of these servers need Node.js (npx) or uv (uvx)") from error
        except OSError as error:
            raise ServerError(f"{setup['command'][0]} could not be started: {error.strerror}") from error
        threading.Thread(target=self.read, daemon=True, name="mcp").start()
        threading.Thread(target=self.complaints, daemon=True, name="mcp-errors").start()

    def complaints(self):
        with self.process.stderr:
            for line in self.process.stderr:
                text = line.decode("utf-8", "replace").strip()
                if text:
                    self.last = text[:300]

    def read(self):
        try:
            with self.process.stdout:
                while line := self.process.stdout.readline(LARGEST):
                    try:
                        message = json.loads(line)
                    except ValueError:
                        continue
                    for part in message if isinstance(message, list) else [message]:
                        if isinstance(part, dict):
                            self.sort(part)
        except (OSError, ValueError):
            pass
        self.closed.set()

    def sort(self, message):
        if "method" in message:
            if "id" in message:
                self.write(reply(message))
            return
        box = self.answers.get(message.get("id"))
        if box:
            box.put(message)

    def write(self, message):
        try:
            with self.lock:
                self.process.stdin.write(json.dumps(message).encode() + b"\n")
                self.process.stdin.flush()
        except (OSError, ValueError) as error:
            raise ServerError(self.ended()) from error

    def ended(self):
        return "The server stopped" + (f": {self.last}" if self.last else "")

    def ask(self, message, timeout, cancel):
        if "id" not in message:
            return self.write(message)
        box = self.answers[message["id"]] = queue.Queue()
        try:
            self.write(message)
            limit = time.time() + timeout
            while True:
                try:
                    return box.get(timeout=0.2)
                except queue.Empty:
                    if cancel and cancel.is_set():
                        self.write({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": message["id"]}})
                        cancel.check()
                    if self.closed.is_set() and box.empty():
                        raise ServerError(self.ended()) from None
                    if time.time() > limit:
                        raise ServerError(f"The server did not answer within {int(timeout)} seconds") from None
        finally:
            self.answers.pop(message["id"], None)

    def alive(self):
        return not self.closed.is_set() and self.process.poll() is None

    def close(self):
        try:
            self.process.stdin.close()
        except OSError:
            pass
        for step in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(self.process.pid, step)
                self.process.wait(2)
                return
            except subprocess.TimeoutExpired:
                continue
            except OSError:
                return


class Remote:
    def __init__(self, setup):
        self.url, self.headers = setup["url"], setup["headers"]
        self.session = ""
        self.version = ""

    def ask(self, message, timeout, cancel):
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream", "User-Agent": f"{NAME}-Desktop", **self.headers}
        if self.session:
            headers["Mcp-Session-Id"] = self.session
        if self.version:
            headers["MCP-Protocol-Version"] = self.version
        try:
            with urllib.request.urlopen(urllib.request.Request(self.url, json.dumps(message).encode(), headers, method="POST"), timeout=timeout) as response:
                self.session = response.headers.get("Mcp-Session-Id") or self.session
                if "id" not in message:
                    return None
                if "event-stream" in (response.headers.get("Content-Type") or ""):
                    return self.stream(response, message["id"], timeout, cancel)
                found = json.loads(response.read(LARGEST) or b"{}")
                return next((part for part in found if part.get("id") == message["id"]), {}) if isinstance(found, list) else found
        except urllib.error.HTTPError as error:
            if error.code in (401, 403):
                raise ServerError("The server did not accept the access. It needs an access key. Servers that only offer a sign-in page do not work with ATLAS yet") from error
            if error.code == 404 and self.session:
                self.session = ""
                raise Again from error
            raise ServerError(f"The server answered with error {error.code}. {error.read(300).decode('utf-8', 'replace')}") from error
        except OSError as error:
            raise ServerError(explain(error)) from error
        except ValueError as error:
            raise ServerError("This address is not an MCP server") from error

    def stream(self, response, wanted, timeout, cancel):
        limit = time.time() + timeout
        lines = []
        while time.time() < limit:
            if cancel:
                cancel.check()
            line = response.readline(LARGEST)
            if not line:
                break
            line = line.decode("utf-8", "replace").rstrip("\r\n")
            if line.startswith("data:"):
                lines.append(line[5:].lstrip())
            elif not line and lines:
                message, lines = json.loads("\n".join(lines)), []
                for part in message if isinstance(message, list) else [message]:
                    if part.get("id") == wanted and "method" not in part:
                        return part
        raise ServerError("The server ended the connection without an answer")

    def alive(self):
        return True

    def close(self):
        if self.session:
            try:
                urllib.request.urlopen(urllib.request.Request(self.url, headers={**self.headers, "Mcp-Session-Id": self.session}, method="DELETE"), timeout=3).close()
            except (OSError, ValueError):
                pass


class Again(Exception):
    pass


def reply(message):
    if message["method"] == "ping":
        return {"jsonrpc": "2.0", "id": message["id"], "result": {}}
    return {"jsonrpc": "2.0", "id": message["id"], "error": {"code": -32601, "message": "Not supported"}}


class Server:
    def __init__(self, setup):
        self.number = 0
        self.used = time.time()
        self.lock = threading.Lock()
        self.tools = []
        self.link = Remote(setup) if setup["url"] else Local(setup)
        try:
            self.greet()
        except BaseException:
            self.link.close()
            raise

    def greet(self):
        answer = self.ask("initialize", {"protocolVersion": PROTOCOL, "capabilities": {}, "clientInfo": {"name": NAME, "version": VERSION}}, 150)
        self.info = answer.get("serverInfo") or {}
        self.about = str(answer.get("instructions") or "")[:1500]
        if isinstance(self.link, Remote):
            self.link.version = answer.get("protocolVersion") or PROTOCOL
        self.link.ask({"jsonrpc": "2.0", "method": "notifications/initialized"}, 20, None)
        found, cursor = [], None
        for _ in range(50):
            page = self.ask("tools/list", {"cursor": cursor} if cursor else {}, 60)
            found += [item for item in page.get("tools") or [] if isinstance(item, dict) and item.get("name")]
            cursor = page.get("nextCursor")
            if not cursor:
                break
        self.tools = found

    def ask(self, method, params, timeout=180, cancel=None):
        with self.lock:
            self.number += 1
            number = self.number
        self.used = time.time() + timeout
        try:
            answer = self.link.ask({"jsonrpc": "2.0", "id": number, "method": method, "params": params}, timeout, cancel)
        finally:
            self.used = time.time()
        if answer.get("error"):
            raise ServerError(str(answer["error"].get("message") or "The server reported a problem")[:1500])
        return answer.get("result") or {}


class Servers:
    def __init__(self):
        self.open = {}
        self.locks = collections.defaultdict(threading.Lock)

    def get(self, identity, values):
        with self.locks[identity]:
            server = self.open.get(identity)
            if server and not server.link.alive():
                self.drop(identity)
                server = None
            if not server:
                server = self.open[identity] = Server(read_setup(values))
                log("mcp", f"{server.info.get('name') or 'server'} with {len(server.tools)} tools")
            return server

    def drop(self, identity):
        server = self.open.pop(identity, None)
        if server:
            server.link.close()

    def close(self, identity=None):
        for key in [identity] if identity else list(self.open):
            self.drop(key)

    def tick(self):
        for key, server in list(self.open.items()):
            if time.time() - server.used > IDLE or not server.link.alive():
                self.drop(key)


servers = Servers()


def test(values):
    setup = read_setup(values)
    server = Server(setup)
    try:
        name = setup["name"] or server.info.get("title") or server.info.get("name") or "MCP server"
        return str(name)[:60], f"{len(server.tools)} tool{'' if len(server.tools) == 1 else 's'}"
    finally:
        server.link.close()


def kind_of(schema):
    if not isinstance(schema, dict):
        return "value"
    if schema.get("enum"):
        return " or ".join(json.dumps(item, ensure_ascii=False) for item in schema["enum"][:12])
    kind = schema.get("type") or "value"
    return "/".join(map(str, kind)) if isinstance(kind, list) else str(kind)


def reads(item):
    return bool((item.get("annotations") or {}).get("readOnlyHint"))


def described(item, full=False):
    schema = item.get("inputSchema") or {}
    needed = schema.get("required") or []
    fields = ", ".join(f"{key}{'' if key in needed else '?'}: {kind_of(field)}" for key, field in (schema.get("properties") or {}).items())
    about = " ".join(str(item.get("description") or item.get("title") or "").split())
    line = f"{item['name']}({fields}) - {about if full else about[:260]}{'' if reads(item) else ' [may change something]'}"
    return line + (f"\nExact fields: {json.dumps(schema, ensure_ascii=False)[:8000]}" if full else "")


def describe(link, values, action=""):
    server = servers.get(link["id"], values)
    if action:
        return described(tool_of(server, link, action), True)
    lines = [described(item) for item in server.tools]
    if sum(map(len, lines)) > 12000:
        lines = [f"{item['name']} - {' '.join(str(item.get('description') or '').split())[:90]}" for item in server.tools]
        lines.append("Use app_info with the name of an action to see its fields")
    return "\n".join([f"{link['name']} (MCP server){': ' + server.about if server.about else ''}", "Actions, ? means optional:"] + lines)[:13500]


def tool_of(server, link, name):
    item = next((item for item in server.tools if item["name"] == name), None)
    if not item:
        raise ServerError(f"{link['name']} has no action {name}. It has: {', '.join(item['name'] for item in server.tools)[:2000]}")
    return item


def act(link, values, name, params, cancel=None):
    server = servers.get(link["id"], values)
    tool_of(server, link, name)
    try:
        result = server.ask("tools/call", {"name": name, "arguments": params or {}}, 300, cancel)
    except Again:
        servers.close(link["id"])
        result = servers.get(link["id"], values).ask("tools/call", {"name": name, "arguments": params or {}}, 300, cancel)
    texts, images = [], []
    for part in result.get("content") or []:
        if part.get("type") == "text":
            texts.append(str(part.get("text") or ""))
        elif part.get("type") == "image":
            images.append(picture(part))
        elif part.get("type") == "resource":
            inner = part.get("resource") or {}
            texts.append(str(inner.get("text") or inner.get("uri") or ""))
        elif part.get("type") == "resource_link":
            texts.append(f"{part.get('name') or ''} {part.get('uri') or ''}".strip())
    if not texts and result.get("structuredContent"):
        texts.append(json.dumps(result["structuredContent"], ensure_ascii=False))
    text = "\n".join(texts)
    if result.get("isError"):
        raise ServerError(text[:3000] or "The server reported a problem")
    return text or ("A picture" if images else "Done"), [path for path in images if path]


def picture(part):
    ending = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "image/gif": "gif"}.get(part.get("mimeType"))
    if not ending:
        return ""
    target = paths.MEDIA / f"mcp-{time.time_ns()}.{ending}"
    try:
        target.write_bytes(base64.b64decode(part.get("data") or "", validate=True))
    except ValueError:
        return ""
    return str(target)
