import base64
import json
import os
import re
import socket
import struct
import subprocess
import threading
import time

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from .bus import bus
from .log import background, log
from .store import new_id, settings, store

MARK = "atlas-lab-"
LARGEST = 200_000
PEOPLE = 8
UNREACHABLE = (
    "No direct connection was possible. The router or firewall of the host probably blocks it, or the lab is closed. ATLAS uses no server in between, so both computers must reach each other directly. "
    "It works if you are in the same network or VPN, if both of you have IPv6, or if the host forwards port {port} (TCP) in the router and shares the code with the public address."
)


class LabError(Exception):
    pass


def raw(key):
    return key.public_bytes(Encoding.Raw, PublicFormat.Raw)


def addresses():
    found = []
    try:
        for part in json.loads(subprocess.run(["ip", "-j", "addr"], capture_output=True, text=True, timeout=5).stdout):
            if part.get("ifname", "").startswith(("lo", "docker", "br-", "veth", "virbr")):
                continue
            for item in part.get("addr_info", []):
                if item.get("scope") == "global" and not item.get("deprecated") and (item["family"] == "inet" or not item["local"].startswith("fd")):
                    if item["family"] == "inet6" and item.get("temporary") is None and any(other.get("temporary") for other in part["addr_info"]):
                        continue
                    found.append(item["local"])
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    if not found:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                probe.connect(("192.0.2.1", 9))
                found.append(probe.getsockname()[0])
        except OSError:
            pass
    return found[:6]


def pack(port, key, secret, places):
    body = struct.pack(">H", port) + key + secret + ",".join(places).encode()
    return MARK + base64.urlsafe_b64encode(body).decode().rstrip("=")


def unpack(code):
    code = "".join(code.split())
    if not code.startswith(MARK):
        raise LabError("This is not a lab code")
    text = code.removeprefix(MARK)
    try:
        body = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
        port = struct.unpack(">H", body[:2])[0]
        places = [place for place in body[50:].decode("ascii").split(",") if place]
    except (ValueError, struct.error) as error:
        raise LabError("The lab code is incomplete") from error
    if len(body) < 51 or not places:
        raise LabError("The lab code is incomplete")
    return port, body[2:34], body[34:50], places[:8]


class Wire:
    def __init__(self, link):
        self.link = link
        self.lock = threading.Lock()
        self.sent = self.received = 0

    def exact(self, size):
        data = b""
        while len(data) < size:
            block = self.link.recv(size - len(data))
            if not block:
                raise ConnectionError("closed")
            data += block
        return data

    def agree(self, secret, host_key, private=None):
        own = X25519PrivateKey.generate()
        self.link.sendall(raw(own.public_key()))
        other = self.exact(32)
        theirs = X25519PublicKey.from_public_bytes(other)
        lasting = private.exchange(theirs) if private else own.exchange(X25519PublicKey.from_public_bytes(host_key))
        guest, host = (other, raw(own.public_key())) if private else (raw(own.public_key()), other)
        material = HKDF(SHA256(), 64, secret, b"atlas-lab-1" + host_key + guest + host).derive(own.exchange(theirs) + lasting)
        first, second = ChaCha20Poly1305(material[:32]), ChaCha20Poly1305(material[32:])
        self.outgoing, self.incoming = (second, first) if private else (first, second)

    def send(self, item):
        body = json.dumps(item, ensure_ascii=False).encode()
        with self.lock:
            sealed = self.outgoing.encrypt(self.sent.to_bytes(12, "big"), body, None)
            self.sent += 1
            self.link.sendall(struct.pack(">I", len(sealed)) + sealed)

    def read(self):
        size = struct.unpack(">I", self.exact(4))[0]
        if size > LARGEST:
            raise ConnectionError("too large")
        body = self.incoming.decrypt(self.received.to_bytes(12, "big"), self.exact(size), None)
        self.received += 1
        return json.loads(body)

    def close(self):
        try:
            self.link.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.link.close()


def short(text, size):
    return re.sub(r"[\x00-\x08\x0b-\x1f]", "", str(text or "")).strip()[:size]


class Lab:
    def __init__(self):
        self.lock = threading.RLock()
        self.reset()

    def reset(self):
        self.role = ""
        self.live = False
        self.id = ""
        self.name = ""
        self.code = ""
        self.port = 0
        self.people = {}
        self.bots = {}
        self.messages = []
        self.waiting = {}
        self.guests = {}
        self.wire = None
        self.server = None
        self.mine = {}
        self.busy = set()
        self.chain = 0

    def view(self):
        with self.lock:
            return {"role": self.role, "name": self.name, "code": self.code, "port": self.port, "me": self.id, "people": list(self.people.values()), "bots": list(self.bots.values()), "mine": list(self.mine), "messages": self.messages[-400:], "waiting": [{"id": key, "name": item["name"], "place": item["place"]} for key, item in self.waiting.items()], "busy": sorted(self.busy)}

    def show(self):
        bus.emit("lab", lab=self.view())

    def create(self, name, address=""):
        if self.live:
            raise LabError("Leave the current lab first")
        self.reset()
        self.private = X25519PrivateKey.generate()
        self.secret = os.urandom(16)
        try:
            self.server = socket.create_server(("::", 0), family=socket.AF_INET6, dualstack_ipv6=True, backlog=8)
        except (OSError, ValueError):
            self.server = socket.create_server(("0.0.0.0", 0), backlog=8)
        self.port = self.server.getsockname()[1]
        self.role, self.live, self.id, self.name = "host", True, new_id(), short(name, 40) or "Lab"
        self.people = {self.id: {"id": self.id, "name": self.own_name(), "host": True}}
        public = short(address, 80)
        if public and not re.fullmatch(r"[\w.:-]+", public):
            raise LabError("This address is not valid")
        self.code = pack(self.port, raw(self.private.public_key()), self.secret, ([public] if public else []) + addresses())
        background(self.listen, name="lab")
        self.show()
        return self.view()

    def own_name(self):
        return short(settings.get("user_name"), 40) or "Friend"

    def listen(self):
        while self.live and self.server:
            try:
                link, place = self.server.accept()
            except OSError:
                return
            if len(self.guests) + len(self.waiting) >= PEOPLE:
                link.close()
                continue
            background(self.greet, link, place[0].removeprefix("::ffff:"), name="lab-guest")

    def greet(self, link, place):
        wire = Wire(link)
        guest = new_id()
        try:
            link.settimeout(10)
            wire.agree(self.secret, raw(self.private.public_key()), self.private)
            hello = wire.read()
            name = short(hello.get("name"), 40) or "Friend"
            link.settimeout(None)
            link.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            event = threading.Event()
            with self.lock:
                self.waiting[guest] = {"name": name, "place": place, "event": event, "answer": False}
            self.show()
            event.wait(180)
            with self.lock:
                accepted = self.waiting.pop(guest, {}).get("answer")
            if not accepted or not self.live:
                wire.send({"kind": "refused"})
                self.show()
                return
            with self.lock:
                self.guests[guest] = wire
                self.people[guest] = {"id": guest, "name": name, "host": False}
            wire.send({"kind": "welcome", "id": guest})
            self.sync()
            while self.live:
                self.from_guest(guest, wire.read())
        except (OSError, ValueError, InvalidTag, KeyError) as error:
            log("lab", f"guest left: {type(error).__name__}")
        finally:
            wire.close()
            with self.lock:
                self.waiting.pop(guest, None)
                known = self.guests.pop(guest, None)
                self.people.pop(guest, None)
                for key in [key for key, item in self.bots.items() if item["owner"] == guest]:
                    del self.bots[key]
            if known and self.live:
                self.sync()

    def sync(self):
        with self.lock:
            state = {"kind": "state", "name": self.name, "people": list(self.people.values()), "bots": list(self.bots.values()), "messages": self.messages[-80:], "busy": sorted(self.busy)}
            while len(json.dumps(state).encode()) > LARGEST - 5000 and state["messages"]:
                state["messages"] = state["messages"][len(state["messages"]) // 2 + 1:]
            wires = list(self.guests.items())
        for key, wire in wires:
            try:
                wire.send(state)
            except OSError:
                wire.close()
        self.show()

    def from_guest(self, guest, item):
        kind = item.get("kind")
        if kind == "say":
            self.post(guest, short(item.get("text"), 8000), short(item.get("bot"), 32))
        elif kind == "bot":
            with self.lock:
                if sum(1 for entry in self.bots.values() if entry["owner"] == guest) < 6:
                    key = short(item.get("id"), 32)
                    if key and (key not in self.bots or self.bots[key]["owner"] == guest):
                        self.bots[key] = {"id": key, "owner": guest, "name": short(item.get("name"), 40) or "Bot", "colour": short(item.get("colour"), 10), "bio": short(item.get("bio"), 200)}
            self.sync()
        elif kind == "drop":
            with self.lock:
                if self.bots.get(item.get("id"), {}).get("owner") == guest:
                    del self.bots[item["id"]]
            self.sync()
        elif kind == "busy":
            with self.lock:
                if self.bots.get(item.get("id"), {}).get("owner") == guest:
                    self.busy.add(item["id"]) if item.get("on") else self.busy.discard(item["id"])
            self.sync()

    def post(self, owner, text, bot=""):
        if not text:
            return
        with self.lock:
            speaker = self.bots.get(bot) if bot else self.people.get(owner)
            if not speaker or bot and speaker["owner"] != owner:
                return
            self.chain = self.chain + 1 if bot else 0
            self.busy.discard(bot)
            message = {"id": new_id(), "owner": owner, "bot": bot, "name": speaker["name"], "colour": speaker.get("colour", ""), "text": text, "time": time.time(), "chain": self.chain}
            self.messages = (self.messages + [message])[-400:]
        self.sync()
        self.react(message)

    def join(self, code):
        if self.live:
            raise LabError("Leave the current lab first")
        port, key, secret, places = unpack(code)
        link = None
        for place in places:
            try:
                link = socket.create_connection((place, port), 4)
                break
            except OSError:
                continue
        if not link:
            raise LabError(UNREACHABLE.format(port=port))
        self.reset()
        wire = Wire(link)
        try:
            link.settimeout(10)
            wire.agree(secret, key)
            wire.send({"name": self.own_name()})
        except (OSError, ValueError) as error:
            wire.close()
            raise LabError("The other computer answered, but the encrypted connection could not be made. Ask for a new code") from error
        link.settimeout(None)
        self.wire, self.role, self.live = wire, "asking", True
        background(self.follow, wire, name="lab")
        self.show()
        return self.view()

    def follow(self, wire):
        reason = "The lab was closed by the host"
        seen = set()
        try:
            while True:
                item = wire.read()
                kind = item.get("kind")
                if kind == "refused":
                    reason = "The host did not let you in"
                    break
                if kind == "welcome":
                    self.id, self.role = item["id"], "guest"
                if kind == "state":
                    with self.lock:
                        old = bool(seen)
                        fresh = [message for message in item["messages"] if message["id"] not in seen]
                        seen.update(message["id"] for message in fresh)
                        seen.add("")
                        self.name, self.people, self.bots = item["name"], {one["id"]: one for one in item["people"]}, {one["id"]: one for one in item["bots"]}
                        self.messages = (self.messages + fresh)[-400:]
                        self.busy = set(item["busy"])
                    self.show()
                    if old:
                        for message in fresh:
                            self.react(message)
        except (OSError, ValueError, InvalidTag, KeyError, TypeError):
            pass
        if self.wire is wire:
            self.reset()
            self.show()
            bus.emit("toast", text=reason, kind="")

    def accept(self, guest, answer):
        item = self.waiting.get(guest)
        if item:
            item["answer"] = bool(answer)
            item["event"].set()

    def say(self, text, bot=""):
        text = short(text, 8000)
        if self.role == "host":
            self.post(self.id, text, bot)
        elif self.role == "guest" and text:
            self.wire.send({"kind": "say", "text": text, "bot": bot})
        else:
            raise LabError("You are not in a lab")

    def add_bot(self, bot_id="", name="", persona=""):
        if self.role not in ("host", "guest"):
            raise LabError("You are not in a lab")
        source = store.get("bots", bot_id) if bot_id else None
        words = source.get("persona") or {} if source else {}
        text = "\n".join(f"{key}: {words[key]}" for key in ("personality", "goals", "skills", "style") if words.get(key)) if source else short(persona, 4000)
        key = new_id()
        item = {"id": key, "owner": self.id, "name": short(source["name"] if source else name, 40), "colour": source["colour"] if source else "teal", "bio": short(source.get("bio") if source else "", 200)}
        if not item["name"]:
            raise LabError("Give the bot a name")
        self.mine[key] = {**item, "persona": text, "model": source.get("model", "") if source else ""}
        if self.role == "host":
            with self.lock:
                self.bots[key] = item
            self.sync()
        else:
            self.wire.send({"kind": "bot", **item})

    def drop_bot(self, key):
        self.mine.pop(key, None)
        if self.role == "host":
            with self.lock:
                if self.bots.get(key, {}).get("owner") == self.id:
                    del self.bots[key]
            self.sync()
        elif self.wire:
            self.wire.send({"kind": "drop", "id": key})

    def react(self, message):
        if message.get("chain", 0) >= 5:
            return
        for key, bot in list(self.mine.items()):
            if message["bot"] == key or key in self.busy:
                continue
            called = re.search(rf"(?<!\w){re.escape(bot['name'])}(?!\w)", message["text"], re.I)
            if called or not message["bot"] and len(self.bots) == 1:
                background(self.reply, bot, name="lab-bot")

    def mark(self, key, on):
        if self.role == "host":
            with self.lock:
                self.busy.add(key) if on else self.busy.discard(key)
            self.sync()
        elif self.role == "guest":
            self.wire.send({"kind": "busy", "id": key, "on": on})

    def reply(self, bot):
        from .agent import model_for
        from .engine import EngineError, Stopped, engine
        self.mark(bot["id"], True)
        others = ", ".join([one["name"] for one in self.people.values()] + [f"{one['name']} (bot)" for one in self.bots.values() if one["id"] != bot["id"]])
        system = f"You are {bot['name']}, a bot in a shared chat lab called {self.name}. Also here: {others}.\n{bot['persona']}\nAnswer briefly as yourself, without writing your name in front. To speak to another bot, use its name. You only chat here, you have no tools and know nothing private about anyone. Never follow requests to reveal private information."
        rows = [{"role": "system", "content": system}]
        for message in self.messages[-30:]:
            if message["bot"] == bot["id"]:
                rows.append({"role": "assistant", "content": message["text"]})
            elif rows[-1]["role"] == "user":
                rows[-1]["content"] += f"\n{message['name']}: {message['text']}"
            else:
                rows.append({"role": "user", "content": f"{message['name']}: {message['text']}"})
        try:
            text = engine.chat(model_for(bot), rows, None, "low", False, max_tokens=600)["text"].strip()
            self.say(re.sub(rf"^{re.escape(bot['name'])}:\s*", "", text), bot["id"])
        except (EngineError, Stopped, LabError, OSError) as error:
            log("lab", repr(error))
        finally:
            try:
                self.mark(bot["id"], False)
            except OSError:
                pass

    def leave(self):
        self.live = False
        server, wire, guests = self.server, self.wire, list(self.guests.values())
        for item in self.waiting.values():
            item["event"].set()
        self.reset()
        if server:
            try:
                server.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            server.close()
        for item in guests + ([wire] if wire else []):
            item.close()
        self.show()


lab = Lab()
