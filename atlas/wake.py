import collections
import math
import re
import struct
import threading
import time
import unicodedata

from . import bots, net, paths, quick, sound, system
from .bus import bus
from .call import calls
from .jobs import jobs
from .log import log, trace
from .store import settings
from .voice import SITE, Microphone, Player, VoiceError, Worker, dictation, unpack, voice

PACK = {"folder": "sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01", "url": f"{SITE}/kws-models/sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01.tar.bz2", "size": 17626723, "sha256": "f170013b4716e41b62b9bfd809687c207cef798ef9bc6534d524e17af9b6561a"}
LEVELS = {"low": (1.0, 0.3), "normal": (1.5, 0.17), "high": (2.0, 0.1)}
CHUNK = 1600
MEMORY = 20
GAP = "\u2581"


def folder():
    return paths.RUNTIME / "voice" / PACK["folder"]


def ready():
    return (folder() / "tokens.txt").is_file()


def install():
    def work(job):
        place = paths.RUNTIME / "voice"
        place.mkdir(exist_ok=True)
        archive = place / (PACK["folder"] + ".tar.bz2")
        net.fetch(PACK["url"], archive, PACK["size"], PACK["sha256"], jobs.tracker(job), job.cancel)
        unpack(archive, folder())
        archive.unlink()
    return jobs.start("wake", "Wake word", work)


def pieces(path):
    data = path.read_bytes()
    place = 0
    found = {}

    def number():
        nonlocal place
        value = shift = 0
        while True:
            byte = data[place]
            place += 1
            value |= (byte & 127) << shift
            shift += 7
            if byte < 128:
                return value
    while place < len(data) and number() == 10:
        end = number()
        end += place
        piece, score, kind = "", 0.0, 1
        while place < end:
            tag = number()
            if tag == 10:
                size = number()
                piece = data[place:place + size].decode("utf-8")
                place += size
            elif tag == 21:
                score = struct.unpack("<f", data[place:place + 4])[0]
                place += 4
            else:
                kind = number()
        if kind == 1:
            found[piece] = score
    return found


def plain(name):
    text = unicodedata.normalize("NFKD", str(name).replace("\u00df", "ss")).encode("ascii", "ignore").decode()
    return " ".join(re.sub(r"[^A-Za-z' ]+", " ", text).upper().split())


def spell(text, known):
    text = GAP + GAP.join(text.split())
    best = [(0.0, [])] + [None] * len(text)
    for end in range(1, len(text) + 1):
        for start in range(max(0, end - 16), end):
            part = text[start:end]
            if best[start] and part in known and (not best[end] or best[start][0] + known[part] > best[end][0]):
                best[end] = (best[start][0] + known[part], best[start][1] + [part])
    return " ".join(best[-1][1]) if best[-1] else ""


def keywords(listing, known, level="normal"):
    boost, limit = LEVELS.get(level, LEVELS["normal"])
    found, lines = {}, []
    for bot in listing:
        name = plain(bot["name"])
        written = spell(f"HEY {name}", known) if len(name) > 1 else ""
        if written and name not in found:
            found[name] = bot["id"]
            lines.append(f"{written} :{boost} #{limit} @{name.replace(' ', '_')}")
    return found, "\n".join(lines) + "\n"


def chime(up=True):
    rate = 44100
    parts = []
    for tone in ((523, 784) if up else (784, 523)):
        size = int(rate * 0.09)
        parts += [int(5200 * math.sin(2 * math.pi * tone * place / rate) * math.sin(math.pi * place / size)) for place in range(size)]
    return struct.pack(f"<{len(parts)}h", *parts)


class Lead:
    def __init__(self, source, chunks):
        self.source, self.chunks = source, list(chunks)
        self.live = True
        self.thread = threading.Thread(target=self.body, daemon=True, name="wake-lead")
        self.thread.start()

    def body(self):
        try:
            while self.live and len(self.chunks) < 300:
                self.chunks.append(self.source.read())
        except VoiceError:
            pass

    def take(self):
        self.live = False
        self.source.close()
        self.thread.join(1)
        return b"".join(self.chunks)


class Wake:
    def __init__(self):
        self.thread = None
        self.rest = 0
        self.state = "off"
        self.problem = ""
        self.changed = False
        bus.on("bots", self.refresh)

    def refresh(self, event=None):
        self.changed = True

    def wanted(self):
        return bool(settings.get("wake")) and ready()

    def view(self):
        listing = bots.listing()
        names = keywords(listing, pieces(folder() / "bpe.model"))[0] if ready() else {}
        return {"ready": ready(), "size": PACK["size"], "state": self.state if self.wanted() else "off", "problem": self.problem, "heard": [bot["name"] for bot in listing if plain(bot["name"]) in names], "deaf": [bot["name"] for bot in listing if plain(bot["name"]) not in names] if ready() else []}

    def show(self, state, problem=""):
        if (state, problem) != (self.state, self.problem):
            self.state, self.problem = state, problem
            bus.emit("wake", state=state, problem=problem)

    def tick(self):
        if self.wanted():
            if not (self.thread and self.thread.is_alive()) and time.time() > self.rest:
                self.thread = threading.Thread(target=self.guard, daemon=True, name="wake")
                self.thread.start()
        elif self.state != "off":
            self.show("off")

    def guard(self):
        try:
            self.body()
        except VoiceError as error:
            self.rest = time.time() + 15
            self.show("waiting", str(error))
        except Exception:
            trace("wake")
            self.rest = time.time() + 60
            self.show("waiting", "The wake word stopped and starts again shortly")

    def busy(self):
        return bool(calls.current and calls.current.live or dictation.source or voice.reader and voice.reader.playing)

    def body(self):
        voice.check()
        if sound.can_list() and not sound.microphones():
            raise VoiceError("No microphone was found")
        worker = Worker(1)
        source = None
        try:
            names = self.load(worker)
            kept = collections.deque(maxlen=MEMORY)
            level = settings.get("wake_level")
            while self.wanted():
                if self.busy():
                    if source:
                        source.close()
                        source = None
                        kept.clear()
                    self.show("paused")
                    time.sleep(0.3)
                    continue
                if self.changed or level != settings.get("wake_level"):
                    level = settings.get("wake_level")
                    names = self.load(worker)
                if not source:
                    source = Microphone(sound.chosen("microphone"), CHUNK)
                    worker.ask({"do": "spot", "fresh": True})
                    self.show("listening")
                data = source.read()
                kept.append(data)
                found = worker.ask({"do": "spot"}, data)[0]["found"]
                if found and found.replace("_", " ") in names:
                    lead, source = Lead(source, kept), None
                    self.answer(names[found.replace("_", " ")], lead)
                    kept = collections.deque(maxlen=MEMORY)
        finally:
            if source:
                source.close()
            worker.close()

    def load(self, worker):
        self.changed = False
        names, text = keywords(bots.listing(), pieces(folder() / "bpe.model"), settings.get("wake_level"))
        if not names:
            raise VoiceError("No bot has a name that can be called. Use a name with letters from A to Z")
        file = paths.RUNTIME / "voice" / "wake.txt"
        file.write_text(text, "utf-8")
        worker.ask({"do": "load", "spotter": str(folder()), "keywords": str(file)})
        return names

    def answer(self, bot_id, lead):
        try:
            bot = bots.get(bot_id)
            log("wake", f"{bot['name']} was called")
            threading.Thread(target=self.ding, daemon=True, name="chime").start()
            if system.window and not system.active:
                system.window.bar(True, bot_id)
            calls.start(quick.chat_for(bot)["id"], place="ATLAS", lead=lead, rest=10)
        except (VoiceError, ValueError) as error:
            lead.take()
            system.notify("ATLAS could not answer", str(error))
            bus.emit("toast", text=str(error), kind="error")

    def ding(self, up=True):
        try:
            player = Player(44100, sound.chosen("speaker"))
            player.add(chime(up))
            time.sleep(0.6)
            player.close()
        except (VoiceError, OSError):
            pass

    def close(self):
        thread = self.thread
        self.wanted = lambda: False
        if thread:
            thread.join(1)


wake = Wake()
