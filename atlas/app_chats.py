import html
import re
import shutil
import threading
import time
from pathlib import Path
from types import SimpleNamespace

from . import desktop, paths, system, windows
from .app_calls import of, pickup
from .call import names
from .desktop import DesktopError
from .library import fold
from .log import background, log, trace
from .store import settings

RULES = ("type='method_call',interface='org.freedesktop.Notifications',member='Notify'", "type='method_call',interface='org.gtk.Notifications',member='AddNotification'", "type='method_call',interface='org.freedesktop.impl.portal.Notification',member='AddNotification'")
SEND = r"send( message)?|senden|nachricht senden|absenden|enviar( mensaje| mensagem)?|envoyer( le message)?|invia( messaggio)?|verzenden|verstuur|wyślij|skicka|gönder|отправить|发送|送信|보내기|전송"


def told(message):
    body, member = message.get_body(), message.get_member()
    if member == "Notify":
        entry = body.get_child_value(6).lookup_value("desktop-entry", None)
        return f"{body.get_child_value(0).get_string()} {entry.get_string() if entry and entry.get_type_string() == 's' else ''}", body.get_child_value(3).get_string(), body.get_child_value(4).get_string()
    values = body.get_child_value(2)
    title, text = (values.lookup_value(key, None) for key in ("title", "body"))
    return body.get_child_value(0).get_string(), title.get_string() if title else "", text.get_string() if text else ""


def clean(text):
    return html.unescape(re.sub(r"</?(?:b|i|u|a|img|br)\b[^>]*>", "", text)).strip()


def by(person, title):
    return bool(re.fullmatch(r"(?:new message from |\[[^\]]+\] from )?" + re.escape(" ".join(fold(person).split())), " ".join(fold(clean(title)).split())))


class Notices:
    def __init__(self):
        self.lock = threading.Lock()
        self.works, self.last = {}, {}
        self.loop = None

    def alive(self):
        return bool(self.loop)

    def listen(self, key, app, person, work):
        with self.lock:
            self.works[key] = (app, person, work)
            if self.loop:
                return
            ready, problem = threading.Event(), []
            background(self.follow, ready, problem, name="notices")
            ready.wait(8)
        if problem or not self.loop:
            raise ValueError("The notifications of this desktop cannot be read" + (f": {problem[0]}" if problem else ""))

    def forget(self, key):
        with self.lock:
            self.works.pop(key, None)
            if not self.works and self.loop:
                self.loop.quit()

    def follow(self, ready, problem):
        from gi.repository import Gio, GLib
        context = GLib.MainContext.new()
        context.push_thread_default()
        link = None
        try:
            kind = Gio.DBusConnectionFlags
            link = Gio.DBusConnection.new_for_address_sync(Gio.dbus_address_get_for_bus_sync(Gio.BusType.SESSION, None), kind.AUTHENTICATION_CLIENT | kind.MESSAGE_BUS_CONNECTION, None, None)
            loop = GLib.MainLoop.new(context, False)
            link.add_filter(self.seen)
            link.connect("closed", lambda *values: loop.quit())
            link.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus.Monitoring", "BecomeMonitor", GLib.Variant("(asu)", (RULES, 0)), None, Gio.DBusCallFlags.NONE, 5000, None)
            self.loop = loop
            ready.set()
            loop.run()
        except GLib.Error as error:
            problem.append(error.message)
        finally:
            self.loop = None
            ready.set()
            if link and not link.is_closed():
                link.close_sync(None)
            context.pop_thread_default()

    def seen(self, link, message, incoming, *rest):
        if not incoming or message.get_member() not in ("Notify", "AddNotification"):
            return message
        try:
            self.hear(*told(message))
        except Exception:
            trace("notices")
        return None

    def hear(self, app, title, text):
        for key, (wanted, person, work) in list(self.works.items()):
            if not of(wanted, [{"app": app}]) or not by(person, title):
                continue
            now, words = time.time(), clean(text)
            words = re.sub(rf"^{re.escape(person)}:\s+", "", words, flags=re.I)
            if self.last.get(key, ("", 0))[0] == words and now - self.last[key][1] < 1.5:
                continue
            self.last[key] = (words, now)
            work(words)


def squeezed(text):
    return re.sub(r"\W+", "", fold(text or ""))


class AppChats:
    def __init__(self):
        self.notices = Notices()
        self.lock = threading.RLock()
        self.eyes = None
        self.over = False

    def missing(self):
        return "" if settings.get("desktop") else "Switch on “See and control the desktop” under Settings, Safety first, so that ATLAS can write the answers in the app"

    def reader(self):
        if self.over:
            raise DesktopError("ATLAS is closing")
        if not self.eyes:
            self.eyes = desktop.Elements()
        return self.eyes

    def running(self, app):
        for place in Path("/proc").glob("[0-9]*/comm"):
            try:
                if of(app, [{"app": place.read_text().strip()}]):
                    return True
            except OSError:
                pass
        return False

    def open(self, app):
        with self.lock:
            if self.running(app) or of(app, self.reader().windows()):
                return
            desktop.launch(app, readable=True)
            window = self.window(app, 20)
            if window and not system.locked():
                time.sleep(1.5)
                self.away(window)

    def window(self, app, seconds):
        limit = time.time() + seconds
        while time.time() < limit:
            found = of(app, self.reader().windows())
            if found:
                return f"{found[0]['app']} {found[0]['title']}"
            time.sleep(0.5)
        return ""

    def away(self, window):
        try:
            windows.arrange("minimize", window)
        except DesktopError as error:
            log("messages", f"the window stays open: {error}")

    def attach(self, app, files, hands):
        before = hands.picture()
        if not hands.give(files):
            return self.gave_up(app, "the app does not take files from the clipboard")
        time.sleep(1.5)
        after = hands.picture()
        if before and after and not desktop.differs(before, after):
            return self.gave_up(app, "the file did not arrive in the conversation")
        hands.press("enter")
        time.sleep(1.5)
        return True

    def hand_over(self, item, files):
        app = desktop.find(item["app"])
        copies = []
        if desktop.fenced(app):
            copies = [paths.unique(system.downloads() / Path(path).name) for path in files]
            for source, target in zip(files, copies):
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
            background(self.tidy, copies, name="handed-over")
        return self.write(item["app"], item["caller"], "", files=copies or files)

    def tidy(self, files):
        time.sleep(180)
        for path in files:
            path.unlink(missing_ok=True)

    def write(self, app, person, text, own=None, files=()):
        words, eyes, hands = sorted(names(app)), self.reader(), desktop.desktop
        own = own or SimpleNamespace(cancel=threading.Event())
        with self.lock:
            hands.turn(own, 90)
            before = next((item for item in eyes.windows() if item["active"]), None)
            seen = None
            try:
                seen = self.face(app, words, person, own)
                if not seen:
                    return self.gave_up(app, "the conversation could not be opened")
                if not eyes.grip():
                    return self.gave_up(app, "the message field took no focus")
                time.sleep(0.2)
                if files:
                    return self.attach(app, files, hands)
                hands.insert(text if seen["lines"] else " ".join(text.split()))
                time.sleep(0.4)
                start, held = squeezed(text)[:40], eyes.holds()
                if held is not None and start not in squeezed(held):
                    return self.gave_up(app, "the text did not arrive in the message field")
                now = eyes.chat(words, person)
                if not now or not now["open"] or not eyes.grip():
                    return self.gave_up(app, "another conversation was open before sending")
                hands.press("enter")
                time.sleep(0.7)
                if start and start in squeezed(eyes.holds()):
                    found = eyes.seek(words, SEND)
                    return bool(found) and pickup.push(found, eyes, own)
                return True
            finally:
                if seen and not (before and of(app, [before])):
                    self.away(seen["window"])
                hands.leave(own)

    def face(self, app, words, person, own):
        eyes = self.reader()
        if not eyes.chat(words, person):
            desktop.launch(app, readable=True)
            if not self.window(app, 20):
                return None
            time.sleep(1.5)
        limit, pushes = time.time() + 9, 0
        while time.time() < limit:
            seen = eyes.chat(words, person)
            if not seen:
                return None
            if seen["open"]:
                windows.arrange("focus", seen["window"])
                seen = eyes.chat(words, person)
                if seen and seen["open"]:
                    return seen
            elif seen["row"] and pushes < 3:
                windows.arrange("focus", seen["window"])
                pushes += 1
                pickup.push(seen, eyes, own)
            time.sleep(0.9)
        return None

    def gave_up(self, app, why):
        log("messages", f"{app}: {why}")
        return False

    def send(self, item, text):
        try:
            if self.write(item["app"], item["caller"], text):
                return
        except (DesktopError, OSError, ValueError) as error:
            log("messages", f"{item['app']}: {error}")
        said = pickup.may_look(item) and pickup.ask(item, f"Messages in {item['app']}", f"[Write one message in {item['app']} on this computer, to {item['caller']}. Look at the screen, open the conversation with {item['caller']} and make sure that the name above it is right. If other text stands in the message field, remove it. Write exactly the text below, send it once, and check that it stands in the conversation. Then answer only: Sent. If you cannot do it, or are not sure that it is the right conversation, send nothing and answer only: Not sent.]\n\n{text}", 240)
        if not said or not re.match(r"\W*sent\b", said, re.I):
            raise ValueError(f"The answer could not be written in {item['app']}. The conversation with {item['caller']} was not found there")

    def close(self):
        self.over = True
        eyes, self.eyes = self.eyes, None
        if eyes:
            eyes.over = True
            eyes.close()


chats = AppChats()
