import ctypes
import ctypes.util
import os
import random
import re
import shutil
import subprocess
import tempfile
import threading
import time

from . import paths, runtime
from .log import log, trace
from .store import new_id, settings

KEYS = {
    "enter": 0xFF0D, "return": 0xFF0D, "tab": 0xFF09, "escape": 0xFF1B, "esc": 0xFF1B, "backspace": 0xFF08, "delete": 0xFFFF, "space": 0x20, "up": 0xFF52, "down": 0xFF54, "left": 0xFF51, "right": 0xFF53,
    "home": 0xFF50, "end": 0xFF57, "pageup": 0xFF55, "pagedown": 0xFF56, "insert": 0xFF63, "ctrl": 0xFFE3, "control": 0xFFE3, "shift": 0xFFE1, "alt": 0xFFE9, "super": 0xFFEB, "meta": 0xFFEB, "win": 0xFFEB,
    "print": 0xFF61, "menu": 0xFF67, **{f"f{number}": 0xFFBD + number for number in range(1, 13)},
}
BUTTONS = {"left": 0x110, "right": 0x111, "middle": 0x112}


class DesktopError(Exception):
    pass


class Ended(DesktopError):
    pass


def check_allowed():
    if not settings.get("desktop"):
        raise DesktopError("Seeing and controlling the desktop is switched off. Your user can switch it on under Settings, Safety")


def keysym(char):
    if char == "\n":
        return KEYS["enter"]
    if char == "\t":
        return KEYS["tab"]
    code = ord(char)
    return code if 0x20 <= code <= 0x7E or 0xA0 <= code <= 0xFF else 0x01000000 + code


class Portal:
    NAME, PATH = "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop"

    def __init__(self):
        import gi
        gi.require_version("Gst", "1.0")
        from gi.repository import Gio, GLib, Gst
        self.Gio, self.GLib, self.Gst = Gio, GLib, Gst
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.context = GLib.MainContext.new()
        self.session = None
        self.pipeline = None
        self.width = self.height = 0
        self.position = (0, 0)
        self.connect()

    def variant(self, options):
        return {key: self.GLib.Variant(kind, value) for key, (kind, value) in options.items()}

    def call(self, interface, method, signature, values, answer=None):
        result = self.bus.call_sync(self.NAME, self.PATH, f"org.freedesktop.portal.{interface}", method, self.GLib.Variant(signature, values), None, self.Gio.DBusCallFlags.NONE, 20000, None)
        return result.unpack() if answer is None else result

    def request(self, interface, method, signature, before, options, patience=120):
        token = "atlas" + new_id()
        sender = self.bus.get_unique_name()[1:].replace(".", "_")
        path = f"/org/freedesktop/portal/desktop/request/{sender}/{token}"
        box = {}

        def answered(connection, name, place, interface_name, signal, parameters):
            box["answer"] = parameters.unpack()
        self.context.push_thread_default()
        try:
            handle = self.bus.signal_subscribe(self.NAME, "org.freedesktop.portal.Request", "Response", path, None, self.Gio.DBusSignalFlags.NONE, answered)
            try:
                self.call(interface, method, signature, (*before, self.variant({**options, "handle_token": ("s", token)})))
                limit = time.time() + patience
                while "answer" not in box and time.time() < limit:
                    self.context.iteration(False)
                    time.sleep(0.02)
            finally:
                self.bus.signal_unsubscribe(handle)
        finally:
            self.context.pop_thread_default()
        code, results = box.get("answer", (3, {}))
        if code:
            raise DesktopError("Desktop access was not allowed. When your system asks, choose Share and allow remote interaction" if code != 3 else "Nobody answered the desktop access question of your system")
        return results

    def connect(self):
        remote = "RemoteDesktop"
        try:
            self.session = self.request(remote, "CreateSession", "(a{sv})", (), {"session_handle_token": ("s", "atlas" + new_id())})["session_handle"]
        except self.GLib.Error as error:
            log("desktop", error.message)
            raise DesktopError("This desktop does not let apps use mouse and keyboard. It works on GNOME, KDE Plasma and other desktops that offer the RemoteDesktop portal, and in every X11 session. Files, terminal and browser work everywhere") from error
        self.request("ScreenCast", "SelectSources", "(oa{sv})", (self.session,), {"types": ("u", 1), "multiple": ("b", False), "cursor_mode": ("u", 2)})
        self.clipboard = True
        try:
            self.call("Clipboard", "RequestClipboard", "(oa{sv})", (self.session, {}))
        except self.GLib.Error:
            self.clipboard = False
        choice = {"types": ("u", 3), "persist_mode": ("u", 2)}
        token = settings.get("desktop_token")
        if token:
            choice["restore_token"] = ("s", token)
        self.request(remote, "SelectDevices", "(oa{sv})", (self.session,), choice)
        results = self.request(remote, "Start", "(osa{sv})", (self.session, ""), {}, 180)
        if results.get("restore_token"):
            settings.set("desktop_token", results["restore_token"])
        if not results.get("devices", 0) & 2:
            raise DesktopError("Your system shared the screen but did not allow remote interaction. Try again and switch it on")
        node, details = results["streams"][0]
        self.stream = node
        self.width, self.height = details.get("size", (1920, 1080))
        answer = self.bus.call_with_unix_fd_list_sync(self.NAME, self.PATH, "org.freedesktop.portal.ScreenCast", "OpenPipeWireRemote", self.GLib.Variant("(oa{sv})", (self.session, {})), None, self.Gio.DBusCallFlags.NONE, 10000, None, None)
        pipe = answer[1].get(answer[0].unpack()[0])
        self.watch(pipe, node)
        self.position = (self.width // 2, self.height // 2)
        for down in (True, False):
            self.key(KEYS["shift"], down)
        time.sleep(0.35)

    def paste(self, text):
        if not self.clipboard:
            return False
        served = []

        def wanted(connection, name, place, interface_name, signal, parameters):
            session, kind, serial = parameters.unpack()
            answer = self.bus.call_with_unix_fd_list_sync(self.NAME, self.PATH, "org.freedesktop.portal.Clipboard", "SelectionWrite", self.GLib.Variant("(ou)", (self.session, serial)), None, self.Gio.DBusCallFlags.NONE, 5000, None, None)
            with os.fdopen(answer[1].get(answer[0].unpack()[0]), "wb") as pipe:
                pipe.write(text.encode())
            self.call("Clipboard", "SelectionWriteDone", "(oub)", (self.session, serial, True))
            served.append(time.time())
        self.context.push_thread_default()
        try:
            handle = self.bus.signal_subscribe(self.NAME, "org.freedesktop.portal.Clipboard", "SelectionTransfer", self.PATH, None, self.Gio.DBusSignalFlags.NONE, wanted)
            try:
                self.call("Clipboard", "SetSelection", "(oa{sv})", (self.session, {"mime_types": self.GLib.Variant("as", ["text/plain;charset=utf-8", "text/plain", "UTF8_STRING"])}))
                time.sleep(0.12)
                for symbol, down in ((KEYS["ctrl"], True), (ord("v"), True), (ord("v"), False), (KEYS["ctrl"], False)):
                    self.key(symbol, down)
                    time.sleep(0.015)
                limit = time.time() + 1.5
                while time.time() < limit and not (served and time.time() - served[-1] > 0.15):
                    self.context.iteration(False)
                    time.sleep(0.01)
            finally:
                self.bus.signal_unsubscribe(handle)
        finally:
            self.context.pop_thread_default()
        return bool(served)

    def watch(self, pipe, node):
        self.Gst.init(None)
        self.pipeline = self.Gst.parse_launch(f"pipewiresrc fd={pipe} path={node} do-timestamp=true keepalive-time=1000 ! videoconvert ! video/x-raw,format=RGB ! appsink name=out max-buffers=1 drop=true sync=false enable-last-sample=true")
        self.pipeline.set_state(self.Gst.State.PLAYING)
        self.sink = self.pipeline.get_by_name("out")

    def alive(self):
        try:
            self.bus.call_sync(self.NAME, self.session, "org.freedesktop.DBus.Properties", "Get", self.GLib.Variant("(ss)", ("org.freedesktop.portal.Session", "version")), None, self.Gio.DBusCallFlags.NONE, 3000, None)
        except self.GLib.Error as error:
            return "does not exist" not in error.message and "UnknownObject" not in error.message
        return True

    def image(self):
        from PIL import Image
        if not self.alive():
            raise Ended("The access to the desktop was ended")
        sample = None
        limit = time.time() + 6
        while time.time() < limit:
            sample = self.sink.emit("try-pull-sample", 150 * self.Gst.MSECOND) or self.sink.get_property("last-sample")
            if sample:
                break
        if not sample:
            raise DesktopError("The screen could not be captured")
        layout = sample.get_caps().get_structure(0)
        width, height = layout.get_value("width"), layout.get_value("height")
        buffer = sample.get_buffer()
        ok, view = buffer.map(self.Gst.MapFlags.READ)
        if not ok:
            raise DesktopError("The screen could not be read")
        try:
            data = bytes(view.data)
        finally:
            buffer.unmap(view)
        return Image.frombuffer("RGB", (width, height), data, "raw", "RGB", len(data) // height, 1)

    def notify(self, method, signature, *values):
        try:
            self.call("RemoteDesktop", method, signature, (self.session, {}, *values))
        except self.GLib.Error as error:
            if "Invalid session" in error.message:
                raise Ended("The access to the desktop was ended") from error
            raise

    def place(self, x, y):
        self.notify("NotifyPointerMotionAbsolute", "(oa{sv}udd)", self.stream, float(x), float(y))
        self.position = (x, y)

    def button(self, name, down):
        self.notify("NotifyPointerButton", "(oa{sv}iu)", BUTTONS[name], 1 if down else 0)

    def key(self, symbol, down):
        self.notify("NotifyKeyboardKeysym", "(oa{sv}iu)", symbol, 1 if down else 0)

    def wheel(self, amount):
        for _ in range(abs(amount)):
            self.notify("NotifyPointerAxisDiscrete", "(oa{sv}ui)", 0, 1 if amount > 0 else -1)
            time.sleep(0.03)

    def close(self):
        if self.pipeline:
            self.pipeline.set_state(self.Gst.State.NULL)
        if self.session:
            try:
                self.bus.call_sync(self.NAME, self.session, "org.freedesktop.portal.Session", "Close", None, None, self.Gio.DBusCallFlags.NONE, 3000, None)
            except self.GLib.Error:
                pass


class XServer:
    def __init__(self):
        self.x = ctypes.CDLL("libX11.so.6")
        self.t = ctypes.CDLL("libXtst.so.6")
        self.x.XOpenDisplay.restype = ctypes.c_void_p
        self.x.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        self.x.XKeysymToKeycode.restype = ctypes.c_ubyte
        self.display = ctypes.c_void_p(self.x.XOpenDisplay(None))
        if not self.display:
            raise DesktopError("The screen is not reachable")
        self.width = self.x.XDisplayWidth(self.display, 0)
        self.height = self.x.XDisplayHeight(self.display, 0)
        self.position = (self.width // 2, self.height // 2)
        self.x.XKeycodeToKeysym.restype = ctypes.c_ulong
        self.spare = self.x.XKeysymToKeycode(self.display, 0xFFCB) or 250

    def image(self):
        from PIL import ImageGrab
        return ImageGrab.grab(xdisplay=os.environ.get("DISPLAY", ":0")).convert("RGB")

    def place(self, x, y):
        self.t.XTestFakeMotionEvent(self.display, -1, int(x), int(y), 0)
        self.x.XFlush(self.display)
        self.position = (x, y)

    def button(self, name, down):
        self.t.XTestFakeButtonEvent(self.display, {"left": 1, "middle": 2, "right": 3}[name], int(down), 0)
        self.x.XFlush(self.display)

    def key(self, symbol, down):
        code = self.x.XKeysymToKeycode(self.display, symbol)
        shift = False
        if code and self.x.XKeycodeToKeysym(self.display, code, 0) != symbol:
            shift = self.x.XKeycodeToKeysym(self.display, code, 1) == symbol
            if not shift:
                code = 0
        if not code:
            symbols = (ctypes.c_ulong * 2)(symbol, symbol)
            self.x.XChangeKeyboardMapping(self.display, self.spare, 2, symbols, 1)
            self.x.XSync(self.display, 0)
            code = self.spare
        if shift and down:
            self.t.XTestFakeKeyEvent(self.display, self.x.XKeysymToKeycode(self.display, KEYS["shift"]), 1, 0)
        self.t.XTestFakeKeyEvent(self.display, code, int(down), 0)
        if shift and not down:
            self.t.XTestFakeKeyEvent(self.display, self.x.XKeysymToKeycode(self.display, KEYS["shift"]), 0, 0)
        self.x.XSync(self.display, 0)

    def wheel(self, amount):
        for _ in range(abs(amount)):
            for down in (1, 0):
                self.t.XTestFakeButtonEvent(self.display, 5 if amount > 0 else 4, down, 0)
            self.x.XFlush(self.display)
            time.sleep(0.03)

    def close(self):
        self.x.XCloseDisplay(self.display)


class Elements:
    WANTED = {"push button", "button", "toggle button", "check box", "radio button", "menu item", "menu", "entry", "text", "password text", "link", "list item", "page tab", "combo box", "spin button", "slider", "switch", "table cell", "tree item", "icon", "check menu item", "radio menu item", "terminal", "document web", "label", "heading", "paragraph"}

    def __init__(self):
        import gi
        gi.require_version("Atspi", "2.0")
        from gi.repository import Atspi, Gio, GLib
        self.A = Atspi
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            bus.call_sync("org.a11y.Bus", "/org/a11y/bus", "org.freedesktop.DBus.Properties", "Set", GLib.Variant("(ssv)", ("org.a11y.Status", "IsEnabled", GLib.Variant("b", True))), None, Gio.DBusCallFlags.NONE, 3000, None)
        except GLib.Error as error:
            log("desktop", f"accessibility: {error}")
        Atspi.init()
        Atspi.set_timeout(800, 3000)
        self.kept = {}

    def windows(self):
        found = []
        root = self.A.get_desktop(0)
        for index in range(root.get_child_count()):
            try:
                app = root.get_child_at_index(index)
                if not app or app.get_name() in ("gnome-shell", "ibus-extension-gtk3", "xdg-desktop-portal-gtk"):
                    continue
                for place in range(app.get_child_count()):
                    window = app.get_child_at_index(place)
                    if window and window.get_role_name() in ("frame", "window", "dialog", "alert", "file chooser"):
                        states = window.get_state_set()
                        if states.contains(self.A.StateType.SHOWING) or states.contains(self.A.StateType.VISIBLE):
                            found.append({"app": app.get_name() or "", "title": window.get_name() or "", "active": states.contains(self.A.StateType.ACTIVE), "node": window})
            except Exception:
                continue
        return found

    def describe(self, wanted="", limit=110):
        windows = self.windows()
        if not windows:
            return "No readable windows. Use a screenshot instead."
        chosen = None
        if wanted:
            chosen = next((item for item in windows if wanted.lower() in f"{item['app']} {item['title']}".lower()), None)
            if not chosen:
                return "No window matches. Open windows: " + "; ".join(f"{item['app']} - {item['title']}" for item in windows)
        chosen = chosen or next((item for item in windows if item["active"]), windows[0])
        self.kept = {}
        lines = ["Open windows: " + "; ".join(f"{item['app']} - {item['title']}{' (active)' if item['active'] else ''}" for item in windows), f"Elements of {chosen['app']} - {chosen['title']}:"]
        limit_time = time.time() + 7
        queue = [(chosen["node"], 0)]
        while queue and len(self.kept) < limit and time.time() < limit_time:
            node, depth = queue.pop(0)
            try:
                role = node.get_role_name()
                states = node.get_state_set()
                if depth and not states.contains(self.A.StateType.SHOWING):
                    continue
                name = (node.get_name() or node.get_description() or "").strip()
                text = ""
                if role in ("entry", "text", "password text", "terminal", "document web", "spin button") or not name:
                    interface = node.get_text_iface()
                    if interface and role != "password text":
                        length = self.A.Text.get_character_count(node)
                        text = self.A.Text.get_text(node, max(0, length - 300), length).strip() if length else ""
                if role in self.WANTED and (name or text or role in ("entry", "text")):
                    number = len(self.kept) + 1
                    self.kept[number] = node
                    extra = f' = "{text[:300]}"' if text and text != name else ""
                    marks = [word for word, state in (("on", self.A.StateType.CHECKED), ("focused", self.A.StateType.FOCUSED), ("selected", self.A.StateType.SELECTED)) if states.contains(state)]
                    lines.append(f"[{number}] {role} {name[:100]}{extra}{' (' + ', '.join(marks) + ')' if marks else ''}")
                for index in range(min(node.get_child_count(), 80)):
                    child = node.get_child_at_index(index)
                    if child:
                        queue.append((child, depth + 1))
            except Exception:
                continue
        if len(lines) == 2:
            lines.append("This app does not describe its elements. Use a screenshot instead.")
        return "\n".join(lines)

    def name(self, number):
        node = self.kept.get(int(number))
        if not node:
            raise DesktopError(f"There is no element [{number}]. Look at the elements again")
        try:
            return node.get_name() or node.get_role_name()
        except Exception:
            return "element"

    def press(self, number):
        node = self.kept[int(number)]
        interface = node.get_action_iface()
        count = self.A.Action.get_n_actions(node) if interface else 0
        names = [(self.A.Action.get_action_name(node, index) or "").lower() for index in range(count)]
        for wanted in ("click", "press", "activate", "toggle", "jump", "open"):
            for index, name in enumerate(names):
                if wanted in name:
                    return bool(self.A.Action.do_action(node, index))
        if count:
            return bool(self.A.Action.do_action(node, 0))
        return self.focus(number)

    def focus(self, number):
        node = self.kept[int(number)]
        return bool(node.get_component_iface() and self.A.Component.grab_focus(node))

    def fill(self, number, text):
        node = self.kept[int(number)]
        if node.get_editable_text_iface():
            return bool(self.A.EditableText.set_text_contents(node, text))
        return False


class Desktop:
    def __init__(self):
        self.lock = threading.RLock()
        self.reading = threading.RLock()
        self.screen = None
        self.elements = None

    def connect(self):
        check_allowed()
        with self.lock:
            if self.screen:
                return self.screen
            kind = XServer if os.environ.get("XDG_SESSION_TYPE") == "x11" or not os.environ.get("WAYLAND_DISPLAY") else Portal
            try:
                self.screen = kind()
            except DesktopError:
                raise
            except Exception as error:
                trace("desktop")
                raise DesktopError(f"Desktop control is not available here: {error}") from error
            return self.screen

    def reader(self):
        check_allowed()
        with self.reading:
            if not self.elements:
                try:
                    self.elements = Elements()
                except Exception as error:
                    trace("desktop")
                    raise DesktopError("The accessibility service is not available. Use a screenshot instead") from error
            return self.elements

    def retry(self, work):
        with self.lock:
            try:
                return work(self.connect())
            except Ended:
                log("desktop", "the system ended the access to the desktop")
                raise
            except DesktopError:
                raise
            except Exception:
                trace("desktop")
                self.release()
                return work(self.connect())

    def shot(self):
        image = self.retry(lambda screen: screen.image())
        target = paths.MEDIA / f"screen-{time.strftime('%Y%m%d-%H%M%S')}-{new_id()[:4]}.jpg"
        image.save(target, "JPEG", quality=88)
        for old in sorted(paths.MEDIA.glob("screen-*.jpg"), key=lambda path: path.stat().st_mtime)[:-150]:
            old.unlink(missing_ok=True)
        return target

    def spot(self, x, y):
        screen = self.connect()
        return max(0, min(1000, float(x))) / 1000 * (screen.width - 1), max(0, min(1000, float(y))) / 1000 * (screen.height - 1)

    def move(self, x, y):
        def work(screen):
            goal = self.spot(x, y)
            start = screen.position
            distance = ((goal[0] - start[0]) ** 2 + (goal[1] - start[1]) ** 2) ** 0.5
            if settings.get("smooth_mouse") and distance > 8:
                steps = max(8, min(40, int(distance / 28)))
                bend = random.uniform(-0.08, 0.08) * distance
                across = (-(goal[1] - start[1]) / distance, (goal[0] - start[0]) / distance)
                for step in range(1, steps):
                    part = step / steps
                    ease = part * part * (3 - 2 * part)
                    arc = 4 * part * (1 - part) * bend
                    screen.place(start[0] + (goal[0] - start[0]) * ease + across[0] * arc, start[1] + (goal[1] - start[1]) * ease + across[1] * arc)
                    time.sleep(0.011)
            screen.place(*goal)
            time.sleep(0.06)
        self.retry(work)

    def click(self, x, y, button="left", count=1):
        self.move(x, y)
        for _ in range(count):
            self.screen.button(button, True)
            time.sleep(0.04)
            self.screen.button(button, False)
            time.sleep(0.07)

    def drag(self, x, y, to_x, to_y):
        self.move(x, y)
        self.screen.button("left", True)
        time.sleep(0.15)
        try:
            self.move(to_x, to_y)
            time.sleep(0.15)
        finally:
            self.screen.button("left", False)

    def type(self, text, cancel=None):
        human = settings.get("human_typing") and len(text) < 600

        def work(screen):
            pasting = hasattr(screen, "paste")
            if pasting and len(text) > 600 and screen.paste(text):
                return
            for piece in re.findall(r"[^\x00-\x7f]+|[\x00-\x7f]", text) if pasting else text:
                if cancel:
                    cancel.check()
                if pasting and ord(piece[0]) > 126 and screen.paste(piece):
                    continue
                for char in piece:
                    screen.key(keysym(char), True)
                    screen.key(keysym(char), False)
                    time.sleep(random.uniform(0.02, 0.07) if human else 0.004)
        self.retry(work)

    def press(self, combo):
        parts = [part.strip().lower() for part in re.split(r"[+ ]+", combo) if part.strip()] or ["+"]
        symbols = []
        for part in parts:
            if part in KEYS:
                symbols.append(KEYS[part])
            elif len(part) == 1:
                symbols.append(keysym(part))
            else:
                raise DesktopError(f"Unknown key {part}")

        def work(screen):
            for symbol in symbols:
                screen.key(symbol, True)
                time.sleep(0.015)
            for symbol in reversed(symbols):
                screen.key(symbol, False)
                time.sleep(0.015)
        self.retry(work)

    def scroll(self, direction, amount=5):
        self.retry(lambda screen: screen.wheel(int(amount) * (1 if direction == "down" else -1)))

    def release(self):
        with self.lock:
            screen, self.screen = self.screen, None
            if screen:
                try:
                    screen.close()
                except Exception:
                    trace("desktop")


def installed():
    from gi.repository import Gio
    return Gio.AppInfo.get_all()


def applications():
    found = {}
    for app in installed():
        if app.should_show():
            found[app.get_id()] = {"id": app.get_id(), "name": app.get_display_name() or app.get_name(), "about": app.get_description() or ""}
    return sorted(found.values(), key=lambda item: item["name"].lower())


def launch(name, target=""):
    wanted = name.strip().lower()
    apps = applications()
    rated = []
    for app in apps:
        title = app["name"].lower()
        score = 4 if title == wanted else 3 if title.startswith(wanted) else 2 if wanted in title else 1 if wanted in app["id"].lower() or wanted in app["about"].lower() else 0
        if score:
            rated.append((score, -len(title), app))
    if not rated:
        raise DesktopError(f"No app called {name} is installed. Installed apps: " + ", ".join(app["name"] for app in apps)[:1500])
    best = max(rated, key=lambda item: item[:2])[2]
    command = ["gtk-launch", best["id"]] + ([target] if target else [])
    env = runtime.clean_environment()
    quiet = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "env": env, "start_new_session": True}
    if not shutil.which("gtk-launch"):
        command = ["gio", "launch", next((info.get_filename() for info in installed() if info.get_id() == best["id"]), best["id"])] + ([target] if target else [])
    with tempfile.TemporaryFile() as output:
        process = subprocess.Popen(command, stderr=output, **quiet)
        for _ in range(30):
            if process.poll() is not None:
                break
            time.sleep(0.1)
        if process.returncode:
            output.seek(0)
            raise DesktopError(output.read().decode("utf-8", "replace").strip()[:300] or "The app did not start")
    return best["name"]


desktop = Desktop()
