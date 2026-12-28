import array
import ctypes
import ctypes.util
import functools
import importlib
import json
import re
import socket
import struct
import sys
import threading
import time

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM, ChaCha20Poly1305

from . import runtime
from .log import background, log, trace
from .sound import VoiceError
from .store import marks
from .voice import Player
from .ws import Closed, WebSocket

MODES = ("aead_aes256_gcm_rtpsize", "aead_xchacha20_poly1305_rtpsize")
SILENCE = b"\xf8\xff\xfe"
OVER = (4004, 4006, 4009, 4011, 4014, 4017, 4021, 4022)


@functools.lru_cache
def opus():
    for name in ("libopus.so.0", ctypes.util.find_library("opus") or "libopus.so"):
        try:
            box = ctypes.CDLL(name)
            break
        except OSError:
            continue
    else:
        raise VoiceError("Calls on Discord need the system package libopus0 (on Fedora and Arch: opus)")
    box.opus_encoder_create.restype = box.opus_decoder_create.restype = ctypes.c_void_p
    box.opus_encoder_create.argtypes = [ctypes.c_int32, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_int)]
    box.opus_decoder_create.argtypes = [ctypes.c_int32, ctypes.c_int, ctypes.POINTER(ctypes.c_int)]
    box.opus_encode.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_int32]
    box.opus_decode.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int32, ctypes.c_char_p, ctypes.c_int, ctypes.c_int]
    box.opus_encoder_destroy.argtypes = box.opus_decoder_destroy.argtypes = [ctypes.c_void_p]
    return box


class Encoder:
    def __init__(self):
        self.box = opus()
        self.made = self.box.opus_encoder_create(48000, 1, 2048, ctypes.byref(ctypes.c_int()))
        self.space = ctypes.create_string_buffer(1500)

    def pack(self, sound):
        size = self.box.opus_encode(self.made, sound, len(sound) // 2, self.space, 1500)
        return self.space.raw[:size] if size > 0 else SILENCE

    def __del__(self):
        self.box.opus_encoder_destroy(self.made)


class Decoder:
    def __init__(self):
        self.box = opus()
        self.made = self.box.opus_decoder_create(16000, 1, ctypes.byref(ctypes.c_int()))
        self.space = ctypes.create_string_buffer(3840)

    def open(self, data):
        size = self.box.opus_decode(self.made, data, len(data or b""), self.space, 1920 if data else 320, 0)
        return self.space.raw[:size * 2] if size > 0 else b""

    def __del__(self):
        self.box.opus_decoder_destroy(self.made)


def narrow(key, start):
    words = list(struct.unpack("<16I", b"expand 32-byte k" + key + start))

    def mix(a, b, c, d):
        for first, second, third, turn in ((a, b, d, 16), (c, d, b, 12), (a, b, d, 8), (c, d, b, 7)):
            words[first] = (words[first] + words[second]) & 0xFFFFFFFF
            value = words[third] ^ words[first]
            words[third] = (value << turn | value >> 32 - turn) & 0xFFFFFFFF
    for _ in range(10):
        for step in ((0, 4, 8, 12), (1, 5, 9, 13), (2, 6, 10, 14), (3, 7, 11, 15), (0, 5, 10, 15), (1, 6, 11, 12), (2, 7, 8, 13), (3, 4, 9, 14)):
            mix(*step)
    return struct.pack("<8I", *words[:4], *words[12:])


class Cipher:
    def __init__(self, mode, key):
        self.key, self.count = key, 0
        self.plain = AESGCM(key) if mode == MODES[0] else None

    def box(self, mark):
        if self.plain:
            return self.plain, mark + bytes(8)
        return ChaCha20Poly1305(narrow(self.key, mark + bytes(12))), bytes(12)

    def seal(self, head, body):
        self.count = (self.count + 1) & 0xFFFFFFFF
        mark = struct.pack(">I", self.count)
        box, nonce = self.box(mark)
        return head + box.encrypt(nonce, body, head) + mark

    def open(self, packet):
        size = 12 + 4 * (packet[0] & 15) + (4 if packet[0] & 16 else 0)
        box, nonce = self.box(packet[-4:])
        body = box.decrypt(nonce, packet[size:-4], packet[:size])
        if packet[0] & 16:
            body = body[4 * struct.unpack(">H", packet[size - 2:size])[0]:]
        return body[:-body[-1]] if packet[0] & 32 and body else body


STEPS = [(int(place * 0.91875), place * 0.91875 % 1) for place in range(960)]


def widen(block, before):
    line = [before, *memoryview(block).cast("h")]
    return array.array("h", [int(line[place] + (line[place + 1] - line[place]) * part) for place, part in STEPS]).tobytes(), line[-1]


def shield():
    folder = str(runtime.shield_folder())
    if folder not in sys.path:
        sys.path.append(folder)
    try:
        return importlib.import_module("davey")
    except ImportError as error:
        raise VoiceError("The part for encrypted Discord calls is missing. Switch calls for Discord off and on again to load it") from error


class Speaker(Player):
    def connect(self, link):
        self.link = link

    def write(self, block, quiet):
        self.link.speak(None if quiet else block)

    def close(self):
        self.open = False


class Ear:
    def __init__(self, link):
        self.link = link
        self.clock = time.monotonic()

    def read(self):
        link = self.link
        self.clock = max(self.clock + 0.032, time.monotonic() - 0.2)
        with link.lock:
            while link.live and len(link.heard) < 1024:
                now = time.monotonic()
                if now - link.last > 0.12 and now >= self.clock:
                    break
                link.lock.wait(0.01)
            if not link.live:
                raise VoiceError("The call on Discord has ended")
            data = bytes(link.heard[:1024])
            del link.heard[:1024]
        return data.ljust(1024, b"\0")

    def close(self):
        pass


class VoiceLink:
    clean = True
    source = sink = None

    def __init__(self, me, owner, guild, room, session, token, endpoint, leave):
        self.me, self.owner, self.guild, self.room, self.session, self.token, self.endpoint, self.leave = str(me), str(owner), str(guild), str(room), session, token, endpoint, leave
        self.live, self.lost = True, False
        self.known = False
        self.ready = threading.Event()
        self.lock, self.guard = threading.Condition(), threading.RLock()
        self.heard, self.last = bytearray(), 0.0
        self.link = self.line = self.cipher = self.secret = None
        self.version, self.planned, self.bare = 0, {}, False
        self.ssrc = 0
        self.names = {}
        self.order, self.stamp = 0, 0
        self.seen = (0, 0)
        self.before, self.talking, self.tail = 0, False, 5
        self.place = None
        self.encoder, self.decoder = Encoder(), Decoder()
        self.shield = shield()
        background(self.run, name="discord-voice")

    def player(self, rate):
        return Speaker(rate, self)

    def microphone(self):
        return Ear(self)

    def run(self):
        tries, removed = 0, False
        try:
            while self.live and tries < 4:
                begun = time.time()
                try:
                    self.connect()
                except Closed as error:
                    code = int((re.findall(r"\d+", str(error)) or [0])[0])
                    if self.live and self.known is not None and code in OVER:
                        log("discord", f"voice closed with {code}")
                        removed = code == 4014
                        break
                except (OSError, ValueError):
                    pass
                tries = 1 if time.time() - begun > 30 else tries + 1
                if self.live and self.known is not None:
                    time.sleep(tries * 0.4)
        except Exception:
            trace("discord-voice")
        if self.live:
            self.lost = not removed
            self.close()

    def move(self, token, endpoint):
        with self.guard:
            self.ready.clear()
            self.token, self.endpoint, self.known = token, endpoint, None
        if self.link:
            self.link.close()

    def connect(self):
        address = self.endpoint if "://" in self.endpoint else "wss://" + self.endpoint
        link = self.link = WebSocket(address + "/?v=8")
        link.settimeout(60)
        self.acknowledged = -1 if not self.known else self.acknowledged
        try:
            if self.known:
                self.tell(7, {"server_id": self.guild, "session_id": self.session, "token": self.token, "seq_ack": self.acknowledged})
            else:
                self.known = False
                self.tell(0, {"server_id": self.guild, "user_id": self.me, "session_id": self.session, "token": self.token, "max_dave_protocol_version": self.shield.DAVE_PROTOCOL_VERSION})
            while self.live:
                message = link.receive()
                if isinstance(message, bytes):
                    self.acknowledged = struct.unpack(">H", message[:2])[0]
                    with self.guard:
                        self.group(message[2], message[3:])
                else:
                    message = json.loads(message)
                    self.acknowledged = message.get("seq", self.acknowledged)
                    self.event(message["op"], message.get("d") or {}, link)
        finally:
            link.close()

    def tell(self, op, data):
        self.link.send(json.dumps({"op": op, "d": data}))

    def pulse(self, link, pause):
        while self.live and self.link is link and link.sock.fileno() >= 0:
            try:
                link.send(json.dumps({"op": 3, "d": {"t": int(time.time() * 1000), "seq_ack": self.acknowledged}}))
                if self.line and self.place:
                    self.line.sendto(struct.pack("<Q", int(time.time())), self.place)
            except OSError:
                return
            time.sleep(pause)

    def event(self, op, data, link):
        if op == 8:
            background(self.pulse, link, min(5, data["heartbeat_interval"] / 1000), name="discord-voice-pulse")
        elif op == 2:
            with self.guard:
                self.ready.clear()
                self.ssrc, self.place = data["ssrc"], (data["ip"], data["port"])
            mode = next((mode for mode in MODES if mode in data["modes"]), None)
            if not mode:
                raise ValueError("Discord offers no known encryption")
            address, port = self.discover()
            self.tell(1, {"protocol": "udp", "data": {"address": address, "port": port, "mode": mode}})
        elif op == 4:
            with self.guard:
                self.cipher = Cipher(data["mode"], bytes(data["secret_key"]))
                self.version = data.get("dave_protocol_version") or 0
                self.renew()
            self.known, self.tail = True, 5
            self.tell(5, {"speaking": 0, "delay": 0, "ssrc": self.ssrc})
            background(self.listen, self.line, name="discord-ear")
            self.ready.set()
        elif op in (5, 12):
            self.names[data.get("ssrc") or data.get("audio_ssrc")] = str(data.get("user_id"))
        elif op == 13:
            self.names = {key: name for key, name in list(self.names.items()) if name != str(data.get("user_id"))}
        elif op in (21, 22, 24):
            with self.guard:
                self.change(op, data)

    def change(self, op, data):
        if op == 21:
            number, version = data["transition_id"], data["protocol_version"]
            self.planned[number] = version
            if self.secret:
                self.secret.prepare_transition(number, version)
                if number and not version:
                    self.secret.set_passthrough_mode(True)
            if number:
                self.tell(23, {"transition_id": number})
            else:
                self.switch(0)
        elif op == 22:
            self.switch(data["transition_id"])
        elif data["epoch"] == 1:
            self.version = data["protocol_version"]
            self.renew()

    def switch(self, number):
        if number not in self.planned:
            return
        if number and self.secret:
            self.secret.execute_transition(number)
        self.version = self.planned.pop(number)
        if not self.version:
            self.bare = True
        elif self.bare and number:
            self.bare = False
            self.secret.set_passthrough_mode(False, 10)

    def renew(self):
        if not self.version:
            self.bare = True
            if self.secret:
                self.secret.reset()
                self.secret.set_passthrough_mode(True)
            return
        if self.secret:
            self.secret.reinit(self.version, int(self.me), int(self.room))
        else:
            self.secret = self.shield.DaveSession(self.version, int(self.me), int(self.room))
        if self.bare:
            self.secret.set_passthrough_mode(True)
        self.link.send(b"\x1a" + self.secret.get_serialized_key_package())

    def group(self, op, body):
        if not self.secret:
            return
        if op == 25:
            self.secret.set_external_sender(body)
        elif op == 27:
            kinds = self.shield.ProposalsOperationType
            found = self.secret.process_proposals(kinds.revoke if body[0] else kinds.append, body[1:])
            if found:
                self.link.send(b"\x1c" + found.commit + (found.welcome or b""))
        elif op in (29, 30):
            number = struct.unpack(">H", body[:2])[0]
            try:
                if op == 29:
                    if not self.secret.process_commit(body[2:]):
                        return
                else:
                    self.secret.process_welcome(body[2:])
                self.secret.prepare_transition(number, self.secret.protocol_version)
                if number:
                    self.planned[number] = self.version
                    self.tell(23, {"transition_id": number})
            except Exception as error:
                log("discord", f"new encryption group: {error}")
                self.tell(31, {"transition_id": number})
                self.renew()

    def discover(self):
        if self.line:
            self.line.close()
        self.line = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.line.settimeout(2)
        for _ in range(4):
            self.line.sendto(struct.pack(">HHI", 1, 70, self.ssrc) + bytes(66), self.place)
            try:
                data = self.line.recv(200)
            except TimeoutError:
                continue
            if len(data) == 74 and data[1] == 2:
                self.line.settimeout(None)
                return data[8:data.index(0, 8)].decode(), struct.unpack(">H", data[-2:])[0]
        raise OSError("The sound connection to Discord was blocked")

    def listen(self, line):
        while self.live and self.line is line:
            try:
                packet = line.recv(4096)
            except OSError:
                return
            if len(packet) < 29 or packet[0] >> 6 != 2 or packet[1] & 127 != 120:
                continue
            try:
                self.take(packet)
            except (InvalidTag, IndexError, struct.error):
                continue

    def take(self, packet):
        order, _, number = struct.unpack(">HII", packet[2:12])
        speaker = self.names.get(number)
        if speaker not in (None, self.owner):
            return
        with self.guard:
            body = self.cipher.open(packet)
            hidden = bool(self.version and self.secret)
            if hidden and body != SILENCE:
                try:
                    body = self.secret.decrypt(int(self.owner), self.shield.MediaType.audio, body)
                except Exception:
                    return
                self.names[number] = self.owner
        if self.names.get(number) != self.owner or not body:
            return
        ahead = (order - self.seen[1]) & 0xFFFF if self.seen[0] == number else 1
        if ahead == 0 or ahead > 0x8000:
            return
        self.seen = (number, order)
        sound = b"".join(self.decoder.open(None) for _ in range(ahead - 1)) if ahead < 5 else b""
        sound += self.decoder.open(body)
        with self.lock:
            self.heard += sound
            self.last = time.monotonic()
            self.lock.notify_all()
            if len(self.heard) > 640000:
                del self.heard[:-640000]

    def speak(self, block):
        if not self.ready.is_set() or not self.live:
            return
        self.stamp = (self.stamp + 960) & 0xFFFFFFFF
        if block is None:
            self.before = 0
            if self.talking:
                self.talking, self.tail = False, 5
            if not self.tail:
                return
            self.tail -= 1
            data = SILENCE
        else:
            if not self.talking:
                self.talking = True
                self.tell(5, {"speaking": 1, "delay": 0, "ssrc": self.ssrc})
            sound, self.before = widen(block, self.before)
            data = self.encoder.pack(sound)
        with self.guard:
            if not self.ready.is_set():
                return
            if self.version and self.secret and data != SILENCE:
                if not self.secret.can_encrypt:
                    return
                data = self.secret.encrypt_opus(data)
            self.order = (self.order + 1) & 0xFFFF
            packet = self.cipher.seal(struct.pack(">BBHII", 0x80, 0x78, self.order, self.stamp, self.ssrc), data)
            try:
                self.line.sendto(packet, self.place)
            except OSError:
                pass

    def private(self):
        return not self.version or bool(self.secret and self.secret.can_encrypt)

    def close(self):
        if not self.live:
            return
        self.live = False
        for part in (self.link, self.line):
            if part:
                try:
                    part.close()
                except OSError:
                    pass
        self.leave(self)


class Rooms:
    def __init__(self, channel):
        self.channel = channel
        self.people, self.rooms = {}, {}
        self.link = self.wish = self.handled = None
        self.session = self.server = None
        self.fresh = threading.Event()
        self.lock = threading.Lock()

    def event(self, kind, data):
        guild = str(data.get("guild_id") or data.get("id") or "")
        if kind == "GUILD_CREATE":
            robots = {member["user"]["id"] for member in data.get("members", []) if member.get("user", {}).get("bot")}
            self.rooms[guild] = {item["id"]: (item.get("position", 0), item.get("name", "")) for item in data.get("channels", []) if item.get("type") == 2}
            self.people[guild] = {item["user_id"]: (item["channel_id"], item["user_id"] in robots) for item in data.get("voice_states", []) if item.get("channel_id")}
        elif kind == "GUILD_DELETE":
            self.rooms.pop(guild, None)
            self.people.pop(guild, None)
        elif kind in ("CHANNEL_CREATE", "CHANNEL_UPDATE") and data.get("type") == 2:
            self.rooms.setdefault(guild, {})[data["id"]] = (data.get("position", 0), data.get("name", ""))
        elif kind == "CHANNEL_DELETE":
            self.rooms.get(guild, {}).pop(data["id"], None)
        elif kind == "VOICE_SERVER_UPDATE":
            if self.link and self.link.live and self.link.guild == guild and data.get("endpoint"):
                self.link.move(data["token"], data["endpoint"])
            else:
                self.server = data
                self.arrive()
        elif kind == "VOICE_STATE_UPDATE":
            self.moved(guild, data)
        if kind in ("GUILD_CREATE", "GUILD_DELETE", "VOICE_STATE_UPDATE"):
            self.check()

    def moved(self, guild, data):
        name, room = data["user_id"], data.get("channel_id")
        inside = self.people.setdefault(guild, {})
        if room:
            inside[name] = (room, bool((data.get("member") or {}).get("user", {}).get("bot")))
        else:
            inside.pop(name, None)
        if name == self.channel.me:
            if room:
                self.session = data
                self.arrive()
            if self.link and self.link.live and room != self.link.room:
                self.link.close()

    def arrive(self):
        if self.session and self.server and self.server.get("endpoint") and self.session.get("guild_id") == self.server.get("guild_id"):
            self.fresh.set()

    def where(self):
        owner = str(self.channel.owner().get("owner") or "")
        return next(((guild, inside[owner][0]) for guild, inside in list(self.people.items()) if owner in inside), None)

    def check(self):
        item, place = self.channel.owner(), self.where()
        if self.link and self.link.live and place != (self.link.guild, self.link.room):
            self.link.close()
        if not place:
            self.handled = None
            return
        if place == self.handled or not item.get("calls"):
            return
        wish = self.wish if self.wish and self.wish["until"] > time.time() else None
        if not wish:
            wanted = (item.get("room") or "").strip().lower()
            if wanted and self.rooms.get(place[0], {}).get(place[1], (0, ""))[1].strip().lower() != wanted:
                return
            if any(room == place[1] and not robot and name != str(item["owner"]) for name, (room, robot) in self.people[place[0]].items()):
                return
        self.handled, self.wish = place, None
        background(self.visit, place, wish or {}, name="discord-visit")

    def visit(self, place, wish):
        try:
            self.join(place, wish.get("chat") or self.channel.chat()["id"], wish.get("text") or "Hello!")
        except (VoiceError, OSError) as error:
            self.channel.deliver(f"I could not join your voice channel. {error}" + (f"\n\nI wanted to tell you: {wish['text']}" if wish else ""))

    def ask(self, guild, room):
        self.channel.gate.send(json.dumps({"op": 4, "d": {"guild_id": guild, "channel_id": room, "self_mute": False, "self_deaf": False}}))

    def join(self, place, chat_id, opening):
        from .call import calls
        from .voice import voice
        voice.check()
        with self.lock:
            if calls.current and calls.current.live:
                raise VoiceError("I am on another call right now")
            self.session = self.server = None
            self.fresh.clear()
            self.ask(*place)
            if not self.fresh.wait(12):
                self.ask(place[0], None)
                raise VoiceError("Discord did not let me in. I need the permissions Connect and Speak there")
            link = self.link = VoiceLink(self.channel.me, self.channel.owner()["owner"], *place, self.session["session_id"], self.server["token"], self.server["endpoint"], self.left)
            limit = time.time() + 30
            while link.live and time.time() < limit and not (link.ready.is_set() and link.private()):
                time.sleep(0.05)
            if not (link.live and link.ready.is_set() and link.private()):
                link.lost = False
                link.close()
                raise VoiceError("The sound connection to Discord did not work. A firewall or VPN may block it")
            marks.set(f"discord-room:{self.channel.item['id']}", list(place))
        try:
            calls.start(chat_id, opening, link, place=self.channel.item["name"], quiet=600)
        except VoiceError:
            link.close()
            raise

    def left(self, link):
        from .call import calls
        try:
            self.ask(link.guild, None)
        except OSError:
            pass
        call = calls.current
        if call and call.device is link:
            background(call.finish, name="discord-end")
            if link.lost and time.time() - call.started > 20:
                background(self.again, name="discord-again")

    def again(self):
        time.sleep(3)
        self.handled = None
        self.check()

    def best(self):
        kept = marks.get(f"discord-room:{self.channel.item['id']}")
        if kept and kept[1] in self.rooms.get(kept[0], {}):
            return tuple(kept)
        wanted = (self.channel.owner().get("room") or "").strip().lower()
        for guild, rooms in list(self.rooms.items()):
            found = sorted((bool(wanted) and name.strip().lower() != wanted, position, room) for room, (position, name) in rooms.items())
            if found and self.channel.member(guild):
                return guild, found[0][2]
        return None

    def ring(self, chat_id, reason, cancel, seconds=60):
        place = self.where()
        if place:
            self.handled = place
            self.join(place, chat_id, reason)
            return "Your user is in the voice channel. You joined, the call is live and they already heard your reason"
        place = self.best()
        if not place:
            raise ValueError("There is no voice channel on a server that you share with your user. Ask them to create a server with a voice channel and invite you")
        self.wish = {"chat": chat_id, "text": reason, "until": time.time() + 900}
        self.channel.deliver(f"I am calling you. Join the voice channel to pick up: https://discord.com/channels/{place[0]}/{place[1]}")
        limit = time.time() + seconds
        while time.time() < limit and self.wish:
            cancel.check()
            time.sleep(0.2)
        if not self.wish:
            return "Your user picked up. The call runs by itself and they hear your reason"
        return "Your user did not pick up yet. They have an invitation as a message. If they join within the next 15 minutes, you come in and tell them by yourself"

    def close(self):
        if self.link:
            self.link.close()
