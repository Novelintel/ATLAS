import math
import queue
import re
import shutil
import threading
import time
from array import array

from . import paths, permissions, sound
from .bus import bus
from .engine import engine
from .library import fold
from .log import background, trace
from .sound import VoiceError
from .store import new_id, settings, store
from .voice import Microphone, Player, loudness, sentences, spoken, voice

ECHO = """
context.properties = {{ log.level = 0 }}
context.spa-libs = {{ audio.convert.* = audioconvert/libspa-audioconvert support.* = support/libspa-support }}
context.modules = [
  {{ name = libpipewire-module-rt args = {{ nice.level = -11 }} flags = [ ifexists nofail ] }}
  {{ name = libpipewire-module-protocol-native }}
  {{ name = libpipewire-module-client-node }}
  {{ name = libpipewire-module-adapter }}
  {{ name = libpipewire-module-echo-cancel
    args = {{
      library.name = aec/libspa-aec-webrtc
      audio.channels = 1
      audio.position = [ MONO ]
      capture.props = {{ node.name = "atlas_echo_capture" node.passive = true {target} }}
      source.props = {{ node.name = "atlas_echo_source" node.description = "ATLAS microphone" }}
      sink.props = {{ node.name = "atlas_echo_sink" node.description = "ATLAS voice" }}
      playback.props = {{ node.name = "atlas_echo_playback" node.passive = true {output} }}
    }}
  }}
]
"""

GOODBYE = r"\b(good ?bye|bye|bye bye|see you|see you (?:later|soon|tomorrow)|talk to you (?:later|soon|tomorrow)|hang up|end the call|tschüss|tschüß|tschau|auf wiederhören|auf wiedersehen|bis (?:später|bald|dann|morgen)|leg auf|auflegen|beende den anruf|adiós|hasta (?:luego|pronto|mañana)|cuelga|au revoir|à (?:bientôt|plus tard|demain)|raccroche|arrivederci|ciao|a (?:dopo|presto|domani)|riattacca|tchau|até (?:logo|mais|amanhã)|desliga|doei|tot ziens|hang op|do widzenia|pa pa|rozłącz się|hej då|hejdå|farvel|до свидания|пока|再见|さようなら|안녕히 계세요)(?: (?:now|then|please|jetzt|bitte|dann|ahora|por favor|maintenant|ora|agora|nu))?\W*$"


def goodbye(text):
    return "?" not in text and len(text.split()) < 13 and bool(re.search(GOODBYE, text.strip(), re.I)) and not re.search(r"\b(don't|do not|never|say|nicht|no|ne|non|sag)\b.{0,30}$", text, re.I)


def names(app):
    return set(re.findall(r"\w{3,}", fold(re.sub(r"(?<=[a-z])(?=[A-Z])", " ", app)))) - {"desktop", "app", "client", "browser", "web", "the"}


class Local:
    def __init__(self):
        self.helper = None
        self.source, self.sink = sound.chosen("microphone"), sound.chosen("speaker")
        if sound.can_list() and not sound.microphones():
            raise VoiceError("No microphone was found. Connect one and call again")
        self.clean = False
        if settings.get("echo_cancel") and shutil.which("pipewire") and sound.server() == "pipewire":
            place = paths.RUNTIME / "echo.conf"
            place.write_text(ECHO.format(target=f'target.object = "{self.source}"' if self.source else "", output=f'target.object = "{self.sink}"' if self.sink else ""))
            self.helper = sound.start(["pipewire", "-c", str(place)])
            time.sleep(0.6)
            if self.helper.poll() is None:
                self.source, self.sink, self.clean = "atlas_echo_source", "atlas_echo_sink", True

    def close(self):
        if self.helper:
            self.helper.terminate()


class Shared:
    def __init__(self, bridge, app=None, mine=False):
        self.app, self.mine = app, mine
        self.source, self.sink, self.clean = bridge.source, bridge.sink, True

    def close(self):
        pass


class Lines:
    def __init__(self):
        self.bridge = self.held = None
        self.tried = 0
        self.lock = threading.Lock()

    def on(self):
        return bool(self.bridge and self.bridge.alive())

    def tick(self, force=False):
        from .channels import channels
        wanted = bool(settings.get("call_bridge")) or channels.wants_line()
        shared = bool(calls.current and calls.current.live and isinstance(calls.current.device, Shared)) or bool(self.held)
        if wanted == self.on() or not wanted and shared or not force and time.time() - self.tried < (2 if shared else 60):
            return
        with self.lock:
            self.close()
            if wanted and not (calls.current and calls.current.live and isinstance(calls.current.device, sound.Bridge)):
                self.tried = time.time()
                self.bridge = sound.Bridge()
        bus.emit("bridge", on=self.on())

    def device(self, app=None, mine=False):
        if not self.on():
            raise VoiceError("Switch on the call microphone under Settings, Optional features first")
        if app is None and self.held:
            raise VoiceError(self.taken())
        return Shared(self.bridge, app, mine)

    def taken(self):
        held = self.held
        return f"The call in {held['app']} is still open. It has to end there first" if held else ""

    def hold(self, app, rows, later=0):
        self.held = held = {"app": app, "rows": rows}
        background(self.wait_open, held, time.time() + later, name="call-open")

    def wait_open(self, held, limit):
        told = False
        while self.held is held:
            if not any(row["kind"] == "in" and row["app"] == held["app"] for row in sound.streams()):
                return self.give_back()
            if not told and time.time() >= limit:
                told = True
                bus.emit("held", app=held["app"], own=bool(held["rows"]))
            time.sleep(1.5)

    def take_held(self):
        held, self.held = self.held, None
        if held:
            bus.emit("held", app="")
        return held["rows"] if held else []

    def give_back(self):
        sound.unplug(self.take_held())

    def trial(self):
        if calls.current and calls.current.live:
            raise VoiceError("Hang up first, then test again")
        if not self.on():
            self.tick(True)
        if not self.on():
            raise VoiceError("Switch on the call microphone first")
        wires = sound.wires()
        busy = wires["microphone"] + wires["speaker"]
        if busy:
            raise VoiceError(f"{busy[0]} uses the call microphone or speaker right now. End the call there and test again")
        return {"microphone": self.passes(self.bridge.sink, "atlas_mic"), "speaker": self.passes("atlas_speaker", self.bridge.source)}

    def passes(self, into, source):
        ear, mouth, loud = Microphone(source), Player(16000, into), [0.0]

        def listen():
            try:
                while True:
                    loud.append(loudness(ear.read()))
            except (VoiceError, OSError, ValueError):
                pass
        background(listen, name="sound-test")
        time.sleep(0.4)
        mouth.add(array("h", [int(3000 * math.sin(place * 0.2)) for place in range(12800)]).tobytes())
        limit = time.time() + 3
        while time.time() < limit and max(loud) < 0.2:
            time.sleep(0.05)
        for part in (mouth, ear):
            part.close()
        return max(loud) >= 0.2

    def take(self):
        return Shared(self.bridge) if self.on() else sound.Bridge()

    def view(self):
        return self.on()

    def close(self):
        if self.bridge:
            self.bridge.close()
            self.bridge = None


class Call:
    def __init__(self, chat_id, device, opening="", on_end=None, place="ATLAS", lead=None, rest=0, quiet=0, hold=False):
        self.id = new_id()
        self.chat_id = chat_id
        self.chat = store.get("chats", chat_id)
        self.bot = store.get("bots", self.chat["bot_id"])
        self.device = device
        self.opening = opening
        self.on_end = on_end
        self.place = place
        self.live = True
        self.muted = False
        self.ending = False
        self.state = "connecting"
        self.started = time.time()
        self.text = ""
        self.first = True
        self.queue = queue.Queue()
        self.reports = []
        self.turn = 0
        self.speaking = False
        self.user_talks = False
        self.player = None
        self.source = None
        self.input_level = 0.0
        self.making = 0
        self.lock = threading.RLock()
        self.words = 0
        self.lead = lead
        self.rest, self.quiet = rest, quiet
        self.hold = hold and bool(opening)
        self.active = time.time()
        self.wires = None
        self.plugged, self.moved, self.poke = set(), [], threading.Event()

    def view(self):
        return {"id": self.id, "chat_id": self.chat_id, "bot_id": self.bot["id"], "state": self.state, "started": self.started, "muted": self.muted, "place": self.place, "short": self.rest > 0, "wires": self.wires}

    def show(self, state=None):
        if state and state != self.state:
            self.state = state
            bus.emit("call", call=self.view())

    def run(self):
        try:
            voice.stop_reading()
            if getattr(self.device, "app", None) is not None:
                background(self.watch, name="call-wires")
            engine.warm(self.model())
            voice.warm(self.bot.get("voice") or settings.get("voice"), float(settings.get("call_wait") or 0.55))
            self.player = self.device.player(44100) if hasattr(self.device, "player") else Player(44100, self.device.sink)
            self.source = self.device.microphone() if hasattr(self.device, "microphone") else Microphone(self.device.source)
        except (VoiceError, OSError) as error:
            bus.emit("toast", text=str(error), kind="error")
            self.finish()
            return
        self.active = time.time()
        for work in (self.hear, self.talk, self.pulse):
            background(self.guard, work, name=f"call-{work.__name__}")
        self.show("listening")
        if self.opening and not self.hold:
            self.greet()

    def watch(self):
        tries, joined, gone = {}, False, 0
        self.moved = lines.take_held()
        while self.live:
            try:
                lines.tick()
                rows = sound.streams()
                wires = sound.wires(rows)
                name = names(self.device.app)
                self.plugged.update(app for app in wires["free"] if name & names(app))
                stray = [row for row in rows if row["app"] in self.plugged and row["to"] not in ("atlas_mic", "atlas_speaker") and tries.get((row["id"], row["kind"]), 0) < 4]
                if stray and lines.on() and sound.can_plug():
                    with self.lock:
                        if not self.live:
                            return
                        for row in stray:
                            tries[row["id"], row["kind"]] = tries.get((row["id"], row["kind"]), 0) + 1
                            if not any(old["id"] == row["id"] and old["kind"] == row["kind"] for old in self.moved):
                                self.moved.append(row)
                        sound.plug(stray)
                    time.sleep(0.4)
                    wires = sound.wires()
                if wires != self.wires and self.live:
                    self.wires = wires
                    bus.emit("call", call=self.view())
                joined = joined or bool(wires["microphone"])
                gone = gone + 1 if joined and lines.on() and not wires["microphone"] else 0
                if gone > (4 if self.device.mine else 12):
                    self.finish()
            except Exception:
                trace("call wires")
            self.poke.wait(1.5)
            self.poke.clear()

    def plug(self, app):
        self.plugged.add(app)
        self.poke.set()

    def greet(self):
        self.hold = False
        self.say(self.opening)
        row = store.add_message(self.chat_id, {"role": "assistant", "content": self.opening, "call": True})
        bus.emit("message", chat_id=self.chat_id, message=row)

    def model(self):
        from .agent import model_for
        return model_for(self.bot, self.chat)

    def guard(self, work):
        try:
            work()
        except VoiceError as error:
            if self.live:
                bus.emit("toast", text=str(error), kind="error")
                self.finish()
        except Exception:
            trace("call")
            self.finish()

    def busy(self):
        return self.making > 0 or not self.queue.empty() or (self.player and self.player.busy())

    def hear(self):
        streak = 0
        paused = False
        threshold = 5 if self.device.clean else 9
        early = self.lead.take() if self.lead else b""
        while self.live:
            if early:
                data, early = early[:1024].ljust(1024, b"\0"), early[1024:]
            else:
                data = self.source.read()
            if self.muted:
                data = bytes(len(data))
            self.input_level = loudness(data)
            talking, part = voice.watch(data)
            streak = streak + 1 if talking else 0
            self.user_talks = talking
            if talking:
                self.active = time.time()
            if talking and self.busy() and not paused and streak >= threshold:
                paused = True
                self.player.paused = True
                self.show("listening")
            elif talking and not self.busy():
                self.show("listening")
            if part:
                if self.busy() and not paused and not self.device.clean:
                    continue
                text = voice.listen(part)
                useful = any(char.isalnum() for char in text)
                if not useful:
                    if paused:
                        self.player.paused = False
                    paused = False
                    continue
                if self.busy():
                    self.interrupt()
                paused = False
                if self.hold:
                    self.greet()
                else:
                    self.ask(text)

    def idle(self):
        from .tasks import tasks
        if self.busy() or self.user_talks or self.reports or tasks.running(self.chat_id):
            self.active = time.time()
        return time.time() - self.active > (self.rest or self.quiet)

    def interrupt(self):
        from .tasks import tasks
        with self.lock:
            self.turn += 1
            while not self.queue.empty():
                try:
                    self.queue.get_nowait()
                except queue.Empty:
                    break
            heard, left = self.player.clear()
            self.text = ""
        run = tasks.running(self.chat_id)
        if run and run.state in ("thinking", "writing"):
            run.cancel.set("interrupted")
        if left:
            rows = [row for row in store.messages(self.chat_id) if row["role"] == "assistant" and row.get("content")]
            if rows and not (run and run.live):
                last = rows[-1]
                last.update(content=(heard or last["content"].split(".")[0]).strip() + " …", cut=True)
                store.put("messages", last)
                bus.emit("message", chat_id=self.chat_id, message=last)

    def ask(self, text, hidden=False):
        from .tasks import tasks
        self.show("thinking")
        if not hidden:
            bus.emit("heard", chat_id=self.chat_id, text=text)
        with self.lock:
            self.turn += 1
            turn = self.turn
            self.text, self.first = "", True

        def piece(part):
            if self.turn == turn:
                self.feed(part)

        def done(run, state, answer, reason):
            if self.turn == turn:
                self.feed("", True)
            if state == "failed":
                self.say("Sorry, something went wrong. " + spoken(reason)[:150])
            elif not self.busy() and self.turn == turn:
                self.show("listening")
            if not hidden and self.turn == turn and goodbye(text):
                self.hang_up()
        run, _ = tasks.send(self.chat_id, text, kind="call", speak=piece, hidden=hidden, on_done=done)
        if run:
            run.speak = piece

    def feed(self, part, end=False):
        with self.lock:
            self.text += part
            pieces, self.text = sentences(self.text, self.first)
            if end or (part == "" and self.text):
                rest = spoken(self.text)
                if rest:
                    pieces.append(rest)
                self.text = ""
            for piece in pieces:
                self.first = False
                self.queue.put((self.turn, piece))

    def say(self, text):
        for piece in sentences(text + " ")[0]:
            self.queue.put((self.turn, piece))

    def talk(self):
        while self.live:
            try:
                turn, piece = self.queue.get(timeout=0.1)
            except queue.Empty:
                if self.ending and not self.busy():
                    time.sleep(0.4)
                    self.finish()
                    return
                if self.state == "speaking" and not self.busy():
                    from .tasks import tasks
                    self.show("thinking" if tasks.running(self.chat_id) else "listening")
                    self.player.heard = []
                if (self.rest or self.quiet) and self.idle():
                    self.finish()
                    return
                if self.reports and not self.busy() and not self.user_talks:
                    from .tasks import tasks
                    if not tasks.running(self.chat_id):
                        self.ask(self.reports.pop(0), hidden=True)
                continue
            if turn != self.turn:
                continue
            self.making += 1
            try:
                rate, audio = voice.speak(piece, self.bot.get("voice") or settings.get("voice"), float(self.bot.get("voice_speed") or 1) * float(settings.get("voice_speed") or 1))
                if turn == self.turn and self.live:
                    self.player.add(audio + bytes(int(rate * 0.12) * 2), piece)
                    self.show("speaking")
            finally:
                self.making -= 1

    def pulse(self):
        while self.live:
            level = self.player.level if self.state == "speaking" else self.input_level
            bus.emit("level", level=round(level, 3))
            time.sleep(0.05)

    def report(self, event):
        if event.get("chat_id") == self.chat_id:
            title = (event.get("task") or {}).get("title", "a task")
            self.reports.append(f"[Your background task '{title}' {'is finished' if event.get('state') == 'completed' else 'failed'}. Report: {event.get('text', '')[:1500]}]\nTell your user about it in one or two spoken sentences.")

    def hang_up(self):
        self.ending = True

    def release(self, moved):
        app = getattr(self.device, "app", None) is not None and next((row["app"] for row in sound.streams() if row["kind"] == "in" and row["to"] == "atlas_mic"), "")
        if not app:
            return sound.unplug(moved)
        free = settings.get("desktop") and permissions.rule(self.bot, "desktop") == "allow"
        able = self.device.mine or self.ending and free
        lines.hold(app, moved, 60 if able and free else 10 if able else 3)
        if able:
            background(self.leave_app, app, free, name="call-leave")

    def leave_app(self, app, free):
        from .app_calls import pickup
        from .tasks import tasks
        time.sleep(1.5)
        limit = time.time() + (5 if lines.held and pickup.hang_up(app) else 0)
        while lines.held and time.time() < limit:
            time.sleep(0.2)
        if lines.held and free:
            tasks.send(self.chat_id, f"The call is over, but {app} still has it open. End it there now: look at the window of {app} and press its button that leaves or ends the call. Do nothing else there. Then say in a few words that you hung up.", hidden=True)

    def finish(self):
        with self.lock:
            if not self.live:
                return
            self.live = False
            moved, self.moved = self.moved, []
        self.poke.set()
        self.release(moved)
        if self.lead:
            self.lead.take()
        from .tasks import tasks
        run = tasks.running(self.chat_id)
        if run:
            run.speak = None
            if run.kind == "call" and run.state in ("thinking", "writing"):
                run.cancel.set("interrupted")
        for part in (self.source, self.player, self.device):
            if part:
                part.close()
        self.state = "ended"
        seconds = int(time.time() - self.started)
        if store.get("chats", self.chat_id):
            row = store.add_message(self.chat_id, {"role": "note", "content": f"Call on {self.place}, {seconds // 60}:{seconds % 60:02d} minutes"})
            bus.emit("message", chat_id=self.chat_id, message=row)
        store.count("calls", self.bot["name"], seconds)
        bus.emit("call", call=self.view())
        if self.on_end:
            try:
                self.on_end()
            except Exception:
                trace("call")


class Calls:
    def __init__(self):
        self.current = None
        self.ringing = {}
        self.lock = threading.Lock()
        bus.on("report", self.report)
        bus.on("continued", self.follow)

    def report(self, event):
        if self.current and self.current.live:
            self.current.report(event)

    def start(self, chat_id, opening="", device=None, on_end=None, place="ATLAS", lead=None, rest=0, quiet=0, hold=False):
        voice.check()
        if (store.get("chats", chat_id) or {}).get("kind") == "group":
            raise VoiceError("A group cannot be called. Call one of its bots in its own chat")
        with self.lock:
            if self.current and self.current.live:
                raise VoiceError("There is already a call")
            self.current = Call(chat_id, device or Local(), opening, on_end, place, lead, rest, quiet, hold)
        call = self.current
        bus.emit("call", call=call.view())
        background(call.run, name="call")
        return call.view()

    def end(self):
        if self.current:
            self.current.finish()

    def mute(self, on):
        if self.current:
            self.current.muted = bool(on)
            bus.emit("call", call=self.current.view())

    def plug(self, app):
        if self.current and self.current.live:
            self.current.plug(str(app)[:80])

    def view(self):
        return self.current.view() if self.current and self.current.live else None

    def follow(self, event):
        call = self.current
        if call and call.live and call.chat_id == event["chat_id"]:
            call.chat_id = event["chat"]["id"]
            bus.emit("call", call=call.view())

    def ring(self, bot, chat_id, reason, cancel, seconds=45):
        if self.current and self.current.live:
            if self.current.bot["id"] == bot["id"]:
                self.current.reports.append(f"[You wanted to call because of: {reason}] Tell your user now.")
                return "You are already on a call with your user. It will be told there"
            return "Your user is on another call"
        ring = {"id": new_id(), "bot_id": bot["id"], "bot": bot["name"], "chat_id": chat_id, "reason": reason}
        item = self.ringing[ring["id"]] = {"view": ring, "event": threading.Event(), "answer": None}
        bus.emit("ring", ring=ring)
        limit = time.time() + seconds
        try:
            while time.time() < limit and not item["event"].wait(0.2):
                cancel.check()
        finally:
            self.ringing.pop(ring["id"], None)
            bus.emit("ring_end", id=ring["id"])
        if item["answer"] == "accept":
            self.start(chat_id, reason)
            return "Your user picked up. The call is live and they already heard your reason"
        return "Your user declined the call" if item["answer"] == "decline" else "Your user did not pick up"

    def answer(self, identity, accept):
        item = self.ringing.get(identity)
        if item:
            item["answer"] = "accept" if accept else "decline"
            item["event"].set()


calls = Calls()
lines = Lines()
