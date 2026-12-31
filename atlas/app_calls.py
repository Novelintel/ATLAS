import re
import threading
import time
from types import SimpleNamespace

from . import desktop, permissions, sound, system, windows
from .bus import bus
from .call import calls, lines, names
from .desktop import DesktopError
from .engine import engine
from .log import background, log, trace
from .page_calls import ACCEPT, AVOID, DECLINE, HANG, same
from .sound import VoiceError
from .store import new_id, settings, store
from .voice import voice

RINGS = ACCEPT + r"|^join( voice| audio)?( call)?$"


def of(app, rows):
    wanted = names(app)
    return [row for row in rows if wanted & names(row["app"])]


class Watcher:
    def __init__(self):
        self.eyes = None
        self.over = False

    def reader(self):
        if self.over:
            raise DesktopError("ATLAS is closing")
        if not self.eyes:
            self.eyes = desktop.Elements()
        return self.eyes

    def close(self):
        self.over = True
        eyes, self.eyes = self.eyes, None
        if eyes:
            eyes.over = True
            eyes.close()


class AppCalls(Watcher):
    def __init__(self):
        super().__init__()
        self.watching = self.busy = False
        self.rest = self.told = 0
        self.loud, self.count, self.fresh = {}, {}, {}

    def items(self):
        return [item for item in settings.get("app_calls") or [] if (not item["until"] or item["until"] > time.time()) and store.get("bots", item["bot_id"])]

    def keep(self, items):
        settings.set("app_calls", items)
        bus.emit("app_calls", items=items)

    def missing(self):
        if not settings.get("desktop"):
            return "Switch on “See and control the desktop” under Settings, Safety first, so that ATLAS can press the button that accepts the call"
        if not settings.get("call_bridge"):
            return "Switch on “Call microphone for other apps” under Settings, Optional features first"
        if not sound.can_plug():
            return "This computer does not use PipeWire, so ATLAS cannot connect the sound of an app by itself"
        return ""

    def add(self, app, bot_id, caller, until=0, chat_id=""):
        app, caller = str(app).strip(), " ".join(str(caller).split())[:80]
        if not caller:
            raise ValueError("Enter your name as the app shows it when you call. Only you are answered")
        if self.missing():
            raise ValueError(self.missing())
        voice.check()
        try:
            app = desktop.find(app)["name"]
            item = {"id": new_id(), "app": app, "bot_id": bot_id, "caller": caller, "until": until, "chat_id": chat_id}
            always = [old for old in self.items() if names(old["app"]) == names(app) and old["caller"].lower() == caller.lower() and old["bot_id"] == bot_id and not old["until"]]
            if until and always:
                item = always[0]
            else:
                self.keep([old for old in self.items() if names(old["app"]) != names(app) or old["caller"].lower() != caller.lower()] + [item])
            self.open(app)
        except DesktopError as error:
            raise ValueError(str(error)) from error
        self.tick()
        return item

    def remove(self, identity):
        self.keep([item for item in self.items() if item["id"] != identity])

    def open(self, app):
        if not of(app, self.reader().windows()):
            desktop.launch(app, readable=True)

    def tick(self):
        kept, now = settings.get("app_calls") or [], self.items()
        if len(now) < len(kept):
            self.keep(now)
        if now and not self.watching and not self.missing() and lines.on():
            self.watching = True
            background(self.watch, name="app-calls")

    def watch(self):
        try:
            while not self.over and self.items() and not self.missing() and lines.on():
                try:
                    self.look()
                except (DesktopError, OSError, ValueError) as error:
                    log("calls", f"looking for calls: {error}")
                    time.sleep(20)
                time.sleep(1.5)
        finally:
            self.watching = False

    def look(self):
        if self.busy or lines.held or time.time() < self.rest or calls.current and calls.current.live:
            return
        rows, windows, now = sound.streams(), self.reader().windows(), time.time()
        for item in self.items():
            key, mine = item["id"], of(item["app"], rows)
            count = len(of(item["app"], windows))
            if count > self.count.get(key, count):
                self.fresh[key] = now + 8
            self.count[key] = count
            self.loud[key] = self.loud.get(key, 0) + 1 if any(row["kind"] == "out" and row["live"] for row in mine) else 0
            if any(row["kind"] == "in" for row in mine) or not self.loud[key] and now > self.fresh.get(key, 0):
                continue
            found = self.reader().ring(sorted(names(item["app"])), RINGS, DECLINE, AVOID)
            if found["who"]:
                if same(item["caller"], found["who"]):
                    self.busy = True
                    return background(self.guard, self.pick, item, found, name="app-call")
                if now - self.told > 60:
                    self.told = now
                    log("calls", "a call from somebody else was not answered")
            elif (not found["clear"] or now < self.fresh.get(key, 0)) and self.loud[key] > 1 and self.may_look(item):
                self.busy = True
                return background(self.guard, self.ask_bot, item, name="app-call")

    def guard(self, work, item, *more):
        try:
            work(item, *more)
        except (DesktopError, VoiceError, OSError, ValueError) as error:
            log("calls", f"{item['app']}: {error}")
        except Exception:
            trace("app call")
        finally:
            self.rest, self.busy = time.time() + 6, False

    def warm(self, item):
        from .agent import model_for
        bot = store.get("bots", item["bot_id"])
        engine.warm(model_for(bot, store.get("chats", self.chat(item)) or {}))
        voice.warm(bot.get("voice") or settings.get("voice"), float(settings.get("call_wait") or 0.55))

    def push(self, found, eyes=None, own=None):
        eyes, hands, mine = eyes or self.reader(), desktop.desktop, own
        own = own or SimpleNamespace(cancel=threading.Event())
        if eyes.take():
            return True
        if system.locked():
            raise VoiceError("the screen is locked, so the button could not be pressed")
        hands.turn(own, 10)
        try:
            windows.arrange("focus", found["window"])
            if not eyes.grip():
                return False
            time.sleep(0.15)
            hands.press("space")
            return True
        finally:
            if not mine:
                hands.leave(own)

    def pick(self, item, found):
        lines.device(item["app"])
        background(self.warm, item, name="call-warm")
        if not self.push(found):
            raise VoiceError("the button that accepts the call did not react")
        if not self.arrives(item, 15, True):
            raise VoiceError("the call was accepted but the app opened no microphone")
        self.begin(item)

    def arrives(self, item, seconds, again=False):
        limit, second = time.time() + seconds, time.time() + 4
        while time.time() < limit:
            if any(row["kind"] == "in" for row in of(item["app"], sound.streams())):
                return True
            if again and time.time() > second:
                again = False
                found = self.reader().ring(sorted(names(item["app"])), RINGS, DECLINE, AVOID)
                if same(item["caller"], found["who"]):
                    self.push(found)
            time.sleep(0.25)
        return False

    def begin(self, item):
        calls.start(self.chat(item), "Hello!", lines.device(item["app"], True), place=item["app"], quiet=240)

    def chat(self, item, title=""):
        from .tasks import tasks
        chat = None if title else tasks.newest(item.get("chat_id") or "")
        if not chat or chat.get("archived"):
            title = title or f"Calls in {item['app']}"
            chat = next((row for row in store.all("chats", "bot_id=? and archived=0", (item["bot_id"],), "updated desc") if row["title"] == title and not row.get("next")), None) or tasks.new_chat(store.get("bots", item["bot_id"]), title, titled=True)
        return chat["id"]

    def may_look(self, item):
        from .agent import model_for
        bot = store.get("bots", item["bot_id"])
        return all(permissions.rule(bot, part) == "allow" for part in ("screen", "desktop")) and bool((store.get("models", model_for(bot, {})) or {}).get("vision"))

    def ask(self, item, title, text, seconds):
        from .tasks import tasks
        chat = self.chat(item, title)
        if tasks.running(chat):
            return ""
        said = []
        run, _ = tasks.send(chat, text, hidden=True, on_done=lambda run, state, answer, reason: said.append(answer if state == "completed" else ""))
        limit = time.time() + seconds
        while not said and time.time() < limit:
            time.sleep(0.2)
        if not said:
            run.cancel.set("too late")
        return said[0] if said else ""

    def ask_bot(self, item):
        said = self.ask(item, f"Calls in {item['app']}", f"[{item['app']} on this computer is ringing. Be quick, a call only rings for some seconds. Take a screenshot. If the caller shown there is {item['caller']}, press the button in {item['app']} that accepts the call, with voice and not with video, and answer only: Accepted. ATLAS connects the sound by itself, so do not use join_call. If somebody else is calling, or no call is visible, press nothing and answer only: No call.]", 90)
        if re.search(r"\baccepted\b", said, re.I) and self.arrives(item, 6):
            self.begin(item)

    def hang_up(self, app):
        try:
            found = settings.get("desktop") and self.reader().seek(sorted(names(app)), HANG)
            return bool(found) and self.push(found)
        except (DesktopError, VoiceError, OSError, ValueError) as error:
            log("calls", f"hang up in {app}: {error}")
            return False


pickup = AppCalls()
