import contextlib
import ctypes
import json
import os
import random
import re
import select
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time

from . import compositors, paths, runtime
from .log import log, trace
from .process import spawn
from .screen_worker import matching
from .store import new_id, settings
from .wayland import Hands, drained, offer, poured, suits

KEYS = {
    "enter": 0xFF0D, "return": 0xFF0D, "tab": 0xFF09, "escape": 0xFF1B, "esc": 0xFF1B, "backspace": 0xFF08, "delete": 0xFFFF, "space": 0x20, "up": 0xFF52, "down": 0xFF54, "left": 0xFF51, "right": 0xFF53,
    "home": 0xFF50, "end": 0xFF57, "pageup": 0xFF55, "pagedown": 0xFF56, "insert": 0xFF63, "ctrl": 0xFFE3, "control": 0xFFE3, "shift": 0xFFE1, "alt": 0xFFE9, "super": 0xFFEB, "meta": 0xFFEB, "win": 0xFFEB,
    "print": 0xFF61, "menu": 0xFF67, "capslock": 0xFFE5, "altgr": 0xFE03, "volumeup": 0x1008FF13, "volumedown": 0x1008FF11, "mute": 0x1008FF12, "playpause": 0x1008FF14, "nexttrack": 0x1008FF17, "previoustrack": 0x1008FF16, **{f"f{number}": 0xFFBD + number for number in range(1, 13)},
}
SAME = {"del": "delete", "ins": "insert", "pgup": "pageup", "pgdn": "pagedown", "pgdown": "pagedown", "arrowup": "up", "arrowdown": "down", "arrowleft": "left", "arrowright": "right", "cmd": "super", "command": "super", "windows": "super", "option": "alt", "return": "enter", "printscreen": "print", "spacebar": "space", "play": "playpause", "pause": "playpause"}
MODIFIERS = ("ctrl", "control", "shift", "alt", "super", "meta", "win", "altgr")
BUTTONS = {"left": 0x110, "right": 0x111, "middle": 0x112}


CHATS = re.compile(r"\b(discord|slack|signal|element|teams|whatsapp|vesktop|webcord|ferdium|skype)\b", re.I)


class DesktopError(Exception):
    pass


class Ended(DesktopError):
    pass


def check_allowed():
    if not settings.get("desktop"):
        raise DesktopError("Seeing and controlling the desktop is switched off. Your user can switch it on under Settings, Safety")


def symbols_of(combo):
    found = []
    for part in re.split(r"[+\s]+", combo.strip().lower()):
        if not part:
            part = "+"
        if len(part) > 1:
            part = re.sub(r"[_-]", "", part)
            part = SAME.get(part, part)
        if part in KEYS:
            found.append(KEYS[part])
        elif len(part) == 1:
            found.append(keysym(part))
        else:
            raise DesktopError(f"Unknown key {part}")
    return list(dict.fromkeys(found))


def combos_of(text):
    found = []
    for part in re.split(r"(?<!\+),\s*", re.sub(r"\s*\+\s*(?=\S)", "+", text.strip())):
        words = part.split()
        if len(words) > 1 and SAME.get(words[0].lower(), words[0].lower()) not in MODIFIERS:
            found.extend(words)
        elif words:
            found.append(part)
    return found or [text.strip() or "space"]


def differs(one, two, least=14):
    from PIL import ImageChops
    if one.size != two.size:
        return True
    box = ImageChops.difference(one, two).convert("L").point(lambda value: 255 if value > least else 0).getbbox()
    return bool(box) and not (box[2] - box[0] <= 4 and box[3] - box[1] <= 48)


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
            raise DesktopError("This desktop does not let apps use mouse and keyboard. It works on GNOME, KDE Plasma, Cinnamon, XFCE, MATE, Budgie, Sway, Hyprland and in every X11 session. Files, terminal and browser work everywhere") from error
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
        self.corner = details.get("position", (0, 0))
        answer = self.bus.call_with_unix_fd_list_sync(self.NAME, self.PATH, "org.freedesktop.portal.ScreenCast", "OpenPipeWireRemote", self.GLib.Variant("(oa{sv})", (self.session, {})), None, self.Gio.DBusCallFlags.NONE, 10000, None, None)
        pipe = answer[1].get(answer[0].unpack()[0])
        self.watch(pipe, node)
        self.position = (self.width // 2, self.height // 2)
        for down in (True, False):
            self.key(KEYS["shift"], down)
        time.sleep(0.35)

    def paste(self, what):
        if not self.clipboard:
            return False
        served, kinds = [], offer(what)

        def wanted(connection, name, place, interface_name, signal, parameters):
            session, kind, serial = parameters.unpack()
            answer = self.bus.call_with_unix_fd_list_sync(self.NAME, self.PATH, "org.freedesktop.portal.Clipboard", "SelectionWrite", self.GLib.Variant("(ou)", (self.session, serial)), None, self.Gio.DBusCallFlags.NONE, 5000, None, None)
            done = poured(answer[1].get(answer[0].unpack()[0]), kinds.get(kind, b""))
            self.call("Clipboard", "SelectionWriteDone", "(oub)", (self.session, serial, done))
            served.append(time.time())
        self.context.push_thread_default()
        try:
            handle = self.bus.signal_subscribe(self.NAME, "org.freedesktop.portal.Clipboard", "SelectionTransfer", self.PATH, None, self.Gio.DBusSignalFlags.NONE, wanted)
            try:
                self.call("Clipboard", "SetSelection", "(oa{sv})", (self.session, {"mime_types": self.GLib.Variant("as", list(kinds))}))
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

    def wheel(self, amount, sideways=False):
        smooth, way = compositors.kwin.here(), 1 if amount > 0 else -1
        for _ in range(abs(amount)):
            if smooth:
                self.notify("NotifyPointerAxis", "(oa{sv}dd)", 15.0 * way * sideways, 15.0 * way * (not sideways))
            else:
                self.notify("NotifyPointerAxisDiscrete", "(oa{sv}ui)", int(sideways), way)
            time.sleep(0.03)

    def copied(self, ask):
        if not self.clipboard:
            raise DesktopError("This desktop does not share its clipboard. Read the text with elements or a screenshot instead")
        seen = []
        self.context.push_thread_default()
        try:
            handle = self.bus.signal_subscribe(self.NAME, "org.freedesktop.portal.Clipboard", "SelectionOwnerChanged", self.PATH, None, self.Gio.DBusSignalFlags.NONE, lambda *values: seen.append(values[-1].unpack()[1]))
            try:
                while self.context.iteration(False):
                    pass
                seen.clear()
                ask()
                limit = time.time() + 1.5
                while time.time() < limit and not seen:
                    self.context.iteration(False)
                    time.sleep(0.01)
            finally:
                self.bus.signal_unsubscribe(handle)
        finally:
            self.context.pop_thread_default()
        offered = seen[-1].get("mime_types", ((),)) if seen else ()
        offered = offered[0] if isinstance(offered, tuple) and offered and isinstance(offered[0], (list, tuple)) else offered
        kind = next((kind for kind in ("text/plain;charset=utf-8", "UTF8_STRING", "text/plain") if kind in offered), "")
        if not kind:
            return ""
        answer = self.bus.call_with_unix_fd_list_sync(self.NAME, self.PATH, "org.freedesktop.portal.Clipboard", "SelectionRead", self.GLib.Variant("(os)", (self.session, kind)), None, self.Gio.DBusCallFlags.NONE, 5000, None, None)
        return drained(answer[1].get(answer[0].unpack()[0]))

    def close(self):
        if self.pipeline:
            self.pipeline.set_state(self.Gst.State.NULL)
        if self.session:
            try:
                self.bus.call_sync(self.NAME, self.session, "org.freedesktop.portal.Session", "Close", None, None, self.Gio.DBusCallFlags.NONE, 3000, None)
            except self.GLib.Error:
                pass


class XServer:
    direct = True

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

    def wheel(self, amount, sideways=False):
        for _ in range(abs(amount)):
            for down in (1, 0):
                self.t.XTestFakeButtonEvent(self.display, (5 if amount > 0 else 4) + 2 * int(sideways), down, 0)
            self.x.XFlush(self.display)
            time.sleep(0.03)

    def atom(self, name):
        return self.x.XInternAtom(self.display, name.encode(), 0)

    def clip(self):
        long, pointer = ctypes.c_ulong, ctypes.c_void_p
        self.x.XDefaultRootWindow.argtypes, self.x.XDefaultRootWindow.restype = [pointer], long
        self.x.XCreateSimpleWindow.argtypes, self.x.XCreateSimpleWindow.restype = [pointer, long, ctypes.c_int, ctypes.c_int, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint, long, long], long
        self.x.XInternAtom.argtypes, self.x.XInternAtom.restype = [pointer, ctypes.c_char_p, ctypes.c_int], long
        self.x.XConvertSelection.argtypes = [pointer, long, long, long, long, long]
        self.x.XCheckTypedWindowEvent.argtypes = [pointer, long, ctypes.c_int, pointer]
        self.x.XSelectInput.argtypes = [pointer, long, ctypes.c_long]
        self.x.XGetWindowProperty.argtypes = [pointer, long, long, ctypes.c_long, ctypes.c_long, ctypes.c_int, long] + [pointer] * 5
        self.x.XFree.argtypes = [pointer]
        self.x.XSetSelectionOwner.argtypes = [pointer, long, long, long]
        self.x.XChangeProperty.argtypes = [pointer, long, long, long, ctypes.c_int, ctypes.c_int, pointer, ctypes.c_int]
        self.x.XSendEvent.argtypes = [pointer, long, ctypes.c_int, ctypes.c_long, pointer]
        window = self.x.XCreateSimpleWindow(self.display, self.x.XDefaultRootWindow(self.display), 0, 0, 1, 1, 0, 0, 0)
        self.x.XSelectInput(self.display, window, 1 << 22)
        self.clip = lambda: window
        return window

    def heard(self, window, kind, patience):
        event, until = (ctypes.c_long * 24)(), time.time() + patience
        while not self.x.XCheckTypedWindowEvent(self.display, window, kind, event):
            if time.time() > until:
                return False
            time.sleep(0.005)
        return True

    def taken(self, window, name):
        kind, form, count, left, data = ctypes.c_ulong(), ctypes.c_int(), ctypes.c_ulong(), ctypes.c_ulong(), ctypes.c_void_p()
        self.x.XGetWindowProperty(self.display, window, name, 0, 1 << 20, 1, 0, *(ctypes.byref(item) for item in (kind, form, count, left, data)))
        if not data.value:
            return kind.value, b""
        try:
            return kind.value, ctypes.string_at(data, count.value) if form.value == 8 else b""
        finally:
            self.x.XFree(data)

    def ready(self, symbols):
        pass

    def paste(self, what):
        window, given = self.clip(), []
        kinds = {self.atom(name): data for name, data in ({"UTF8_STRING": what.encode()} if isinstance(what, str) else offer(what)).items()}
        if any(len(data) > 200000 for data in kinds.values()):
            return False
        board, targets = self.atom("CLIPBOARD"), self.atom("TARGETS")
        self.x.XSetSelectionOwner(self.display, board, window, 0)
        for symbol, down in ((KEYS["ctrl"], True), (ord("v"), True), (ord("v"), False), (KEYS["ctrl"], False)):
            self.key(symbol, down)
            time.sleep(0.015)
        event, until = (ctypes.c_ulong * 24)(), time.time() + 1.5
        while time.time() < until and not (given and time.time() - given[-1] > 0.2):
            if not self.x.XCheckTypedWindowEvent(self.display, window, 30, event):
                time.sleep(0.005)
                continue
            asker, kind, place = event[5], event[7], event[8] or event[7]
            if kind == targets:
                self.x.XChangeProperty(self.display, asker, place, 4, 32, 0, (ctypes.c_ulong * (len(kinds) + 1))(targets, *kinds), len(kinds) + 1)
            elif kind in kinds:
                self.x.XChangeProperty(self.display, asker, place, kind, 8, 0, kinds[kind], len(kinds[kind]))
                given.append(time.time())
            else:
                place = 0
            answer = (ctypes.c_ulong * 24)(31, 0, 0, 0, asker, event[6], kind, place, event[9])
            self.x.XSendEvent(self.display, asker, 0, 0, answer)
            self.x.XFlush(self.display)
        self.x.XSetSelectionOwner(self.display, board, 0, 0)
        self.x.XSync(self.display, 0)
        return bool(given)

    def copied(self, ask):
        ask()
        time.sleep(0.3)
        window, name = self.clip(), self.atom("ATLAS_CLIP")
        while self.heard(window, 28, 0) or self.heard(window, 31, 0):
            pass
        self.x.XConvertSelection(self.display, self.atom("CLIPBOARD"), self.atom("UTF8_STRING"), name, window, 0)
        if not self.heard(window, 31, 2):
            return ""
        kind, data = self.taken(window, name)
        if kind == self.atom("INCR"):
            parts, until = [], time.time() + 5
            while time.time() < until and sum(map(len, parts)) < 200000 and self.heard(window, 28, 2):
                part = self.taken(window, name)
                if part[0] and not part[1]:
                    break
                parts.append(part[1])
            data = b"".join(parts)
        return data.decode("utf-8", "replace")

    def close(self):
        self.x.XCloseDisplay(self.display)


SAFE = ("windows", "describe", "ring", "seek", "chat")


class Elements:
    PATIENCE = 25

    def __init__(self):
        self.lock = threading.Lock()
        self.process = None
        self.over = False
        self.start()

    def start(self):
        with open(paths.LOGS / "screen.log", "wb") as record:
            self.process = spawn([sys.executable, "-B", str(paths.ROOT / "atlas" / "screen_worker.py")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=record, env=runtime.clean_environment())
        self.rest = b""
        try:
            self.receive()
        except (OSError, EOFError, ValueError):
            self.close()
            raise

    def receive(self):
        limit, pipe = time.time() + self.PATIENCE, self.process and self.process.stdout
        while b"\n" not in self.rest:
            if not pipe:
                raise EOFError
            if not select.select([pipe], [], [], max(0, limit - time.time()))[0]:
                raise TimeoutError
            block = os.read(pipe.fileno(), 1 << 16)
            if not block:
                raise EOFError
            self.rest += block
        line, self.rest = self.rest.split(b"\n", 1)
        return json.loads(line)

    def close(self):
        process, self.process = self.process, None
        if process:
            process.kill()
            process.wait()
            for pipe in (process.stdin, process.stdout):
                try:
                    pipe.close()
                except OSError:
                    pass

    def ask(self, name, *values):
        with self.lock:
            if self.over:
                raise DesktopError("ATLAS is closing")
            for again in (name in SAFE, False):
                try:
                    if not self.process:
                        self.start()
                        if name not in SAFE:
                            raise DesktopError("The screen has to be read again first. Look at the elements again")
                    self.process.stdin.write(json.dumps([name, values]).encode() + b"\n")
                    self.process.stdin.flush()
                    answer = self.receive()
                    break
                except (OSError, EOFError, ValueError) as error:
                    log("desktop", f"the screen reader stopped: {error.__class__.__name__} {(paths.LOGS / 'screen.log').read_text('utf-8', 'replace')[-1500:]}")
                    self.close()
                    if isinstance(error, TimeoutError) or not again:
                        raise DesktopError("A program did not answer while the screen was read. Use a screenshot instead" if isinstance(error, TimeoutError) else "The screen reader had to start again. Look at the elements again") from error
        if not answer["ok"]:
            raise DesktopError(answer["error"])
        return answer["value"]

    def windows(self):
        return self.ask("windows")

    def describe(self, wanted="", limit=110):
        return self.ask("describe", wanted, limit)

    def name(self, number):
        return self.ask("name", number)

    def size(self, node):
        return tuple(self.ask("size", node))

    def middle(self, number):
        return self.ask("middle", number)

    def press(self, number):
        return self.ask("press", number)

    def focus(self, number):
        return self.ask("focus", number)

    def fill(self, number, text):
        return self.ask("fill", number, text)

    def ring(self, words, accept, decline, avoid):
        return self.ask("ring", words, accept, decline, avoid)

    def take(self):
        return self.ask("take")

    def chat(self, words, person):
        return self.ask("chat", words, person)

    def holds(self):
        return self.ask("holds")

    def grip(self):
        return self.ask("grip")

    def seek(self, words, pattern):
        return self.ask("seek", words, pattern)


def lettering():
    from PIL import ImageFont
    try:
        return ImageFont.load_default(18)
    except TypeError:
        return ImageFont.truetype("DejaVuSans.ttf", 18)


def magnified(image, near, width):
    from PIL import Image, ImageDraw
    width = max(60, min(700, width))
    left, top = (max(0, min(1000 - width, value - width / 2)) for value in near)
    box = [round(value / 1000 * size) for value, size in zip((left, top, left + width, top + width), image.size * 2)]
    factor = min(1400 / (box[2] - box[0]), 1000 / (box[3] - box[1]))
    part = image.crop(box).resize((round((box[2] - box[0]) * factor), round((box[3] - box[1]) * factor)), Image.Resampling.LANCZOS)
    edge = 34
    sheet = Image.new("RGB", (part.width + edge * 2, part.height + edge), "white")
    sheet.paste(part, (edge * 2, edge))
    pen, font = ImageDraw.Draw(sheet), lettering()
    step = next(size for size in (5, 10, 20, 25, 50, 100) if width / size <= 12)
    for mark in range(-(-int(left) // step) * step, int(left + width) + 1, step):
        spot = edge * 2 + (mark - left) / width * part.width
        if spot >= edge * 2:
            pen.line((spot, edge - 8, spot, edge), "black", 2)
            pen.text((spot, 12), str(mark), "black", font, "mm")
    for mark in range(-(-int(top) // step) * step, int(top + width) + 1, step):
        spot = edge + (mark - top) / width * part.height
        if spot >= edge:
            pen.line((edge * 2 - 8, spot, edge * 2, spot), "black", 2)
            pen.text((edge - 4, spot), str(mark), "black", font, "mm")
    return sheet


def on_x11():
    return os.environ.get("XDG_SESSION_TYPE") == "x11" or not os.environ.get("WAYLAND_DISPLAY")


class Desktop:
    def __init__(self):
        self.lock = threading.RLock()
        self.reading = threading.RLock()
        self.screen = None
        self.elements = None
        self.seen = None
        self.waiting = threading.Lock()
        self.user = None

    def turn(self, run, patience=120):
        until = time.time() + patience
        while True:
            with self.waiting:
                if not self.user or self.user[0] is run or self.user[0].cancel.is_set() or time.time() - self.user[1] > 15:
                    self.user = (run, time.time())
                    return
            if time.time() > until:
                raise DesktopError("Another bot is using mouse and keyboard right now. Do something else first or try again later")
            run.cancel.wait(0.4)

    def leave(self, run):
        with self.waiting:
            if self.user and self.user[0] is run:
                self.user = None

    def connect(self):
        check_allowed()
        with self.lock:
            if self.screen:
                return self.screen
            try:
                self.screen = XServer() if on_x11() else Hands(compositors.output()) if suits() else Portal()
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

    def shot(self, near=None, width=250):
        image = self.retry(lambda screen: screen.image())
        if near:
            image = magnified(image, near, width)
        target = paths.MEDIA / f"screen-{time.strftime('%Y%m%d-%H%M%S')}-{new_id()[:4]}.jpg"
        image.save(target, "JPEG", quality=88)
        paths.thin("screen-*", 150)
        return target

    def spot(self, x, y):
        screen = self.connect()
        return max(0, min(1000, float(x))) / 1000 * (screen.width - 1), max(0, min(1000, float(y))) / 1000 * (screen.height - 1)

    def picture(self):
        try:
            return self.retry(lambda screen: screen.image())
        except Ended:
            raise
        except Exception:
            return None

    def settle(self, limit=2.5):
        before, self.seen = self.seen, None
        if before is None:
            time.sleep(0.5)
            return None
        started, last, changed = time.time(), None, False
        while time.time() - started < limit:
            time.sleep(0.12)
            now = self.picture()
            if now is None:
                return None
            changed = changed or differs(before, now)
            if last is not None and (changed or time.time() - started > 0.9) and not differs(last, now):
                break
            last = now
        return changed

    def glide(self, screen, goal, always=False):
        start = screen.position
        distance = ((goal[0] - start[0]) ** 2 + (goal[1] - start[1]) ** 2) ** 0.5
        if distance > 12 and (always or settings.get("smooth_mouse")):
            steps = max(5, min(18, int(distance / 60)))
            for step in range(1, steps):
                part = step / steps
                ease = part * part * (3 - 2 * part)
                screen.place(start[0] + (goal[0] - start[0]) * ease, start[1] + (goal[1] - start[1]) * ease)
                time.sleep(0.011)
        screen.place(*goal)
        time.sleep(0.05)

    def move(self, x, y):
        goal = self.spot(x, y)
        self.retry(lambda screen: self.glide(screen, goal))

    def jump(self, x=None, y=None):
        def work(screen):
            goal = self.spot(500 if x is None else x, 500 if y is None else y)
            screen.place(screen.position[0] if x is None else goal[0], screen.position[1] if y is None else goal[1])
            time.sleep(0.2)
        self.retry(work)

    @contextlib.contextmanager
    def holding(self, keys):
        symbols = symbols_of(keys) if keys else []
        held = []
        try:
            for symbol in symbols:
                self.screen.key(symbol, True)
                held.append(symbol)
                time.sleep(0.02)
            yield
        finally:
            for symbol in reversed(held):
                self.screen.key(symbol, False)

    def click(self, x, y, button="left", count=1, keys="", seconds=0):
        self.move(x, y)
        self.seen = self.picture()
        with self.holding(keys):
            for _ in range(count):
                self.screen.button(button, True)
                try:
                    time.sleep(max(0.04, min(10, seconds)))
                finally:
                    self.screen.button(button, False)
                time.sleep(0.07)

    def drag(self, points, keys=""):
        goals = [self.spot(*point) for point in points]
        self.retry(lambda screen: self.glide(screen, goals[0]))
        self.seen = self.picture()
        with self.holding(keys):
            self.screen.button("left", True)
            try:
                time.sleep(0.15)
                for goal in goals[1:]:
                    self.glide(self.screen, goal, True)
                time.sleep(0.15)
            finally:
                self.screen.button("left", False)

    def type(self, text, cancel=None):
        human = settings.get("human_typing") and len(text) < 600
        self.seen = self.picture()

        def work(screen):
            pasting = hasattr(screen, "paste")
            if pasting and len(text) > 600 and screen.paste(text):
                return
            direct = hasattr(screen, "direct")
            if direct:
                screen.ready([keysym(char) for char in text])
            for piece in re.findall(r"[^\x00-\x7f]+|[\x00-\x7f]", text) if pasting and not direct else text:
                if cancel:
                    cancel.check()
                if pasting and not direct and ord(piece[0]) > 126 and screen.paste(piece):
                    continue
                for char in piece:
                    screen.key(keysym(char), True)
                    screen.key(keysym(char), False)
                    time.sleep(random.uniform(0.02, 0.07) if human else 0.004)
        self.retry(work)

    def insert(self, text):
        if self.retry(lambda screen: hasattr(screen, "paste") and screen.paste(text)):
            return
        for place, line in enumerate(text.split("\n")):
            if place:
                self.press("shift+enter")
            if line:
                self.type(line)

    def give(self, files):
        return bool(self.retry(lambda screen: hasattr(screen, "paste") and screen.paste(list(files))))

    def press(self, combo, times=1, seconds=0):
        symbols = symbols_of(combo)

        def work(screen):
            held = []
            try:
                for symbol in symbols[:-1]:
                    screen.key(symbol, True)
                    held.append(symbol)
                    time.sleep(0.015)
                for _ in range(times):
                    screen.key(symbols[-1], True)
                    held.append(symbols[-1])
                    time.sleep(max(0.015, min(10, seconds)))
                    screen.key(held.pop(), False)
                    time.sleep(0.03)
            finally:
                for symbol in reversed(held):
                    screen.key(symbol, False)
                    time.sleep(0.015)
        self.retry(work)

    def keys(self, text, seconds=0, times=1):
        combos = combos_of(text)
        if not text:
            raise ValueError("Say in text which keys to press, for example enter or ctrl+s")
        for combo in combos:
            symbols_of(combo)
        self.connect()
        self.seen = self.picture()
        for combo in combos:
            self.press(combo, times, seconds)
            time.sleep(0.05 if len(combos) > 1 else 0)

    def copy(self):
        return self.retry(lambda screen: screen.copied(lambda: self.press("ctrl+c")))

    def scroll(self, direction, amount=5):
        self.connect()
        self.seen = self.picture()
        self.retry(lambda screen: screen.wheel(int(amount) * (1 if direction in ("down", "right") else -1), direction in ("left", "right")))

    def release(self):
        with self.lock:
            screen, self.screen = self.screen, None
            if screen:
                try:
                    screen.close()
                except Exception:
                    trace("desktop")

    def close(self):
        elements, self.elements = self.elements, None
        if elements:
            elements.over = True
            elements.close()
        self.release()


def installed():
    from gi.repository import Gio
    return Gio.AppInfo.get_all()


def applications():
    found = {}
    for app in installed():
        if app.should_show():
            found[app.get_id()] = {"id": app.get_id(), "name": app.get_display_name() or app.get_name(), "about": app.get_description() or ""}
    return sorted(found.values(), key=lambda item: item["name"].lower())


def squeezed(text):
    return re.sub(r"[^a-z0-9]", "", str(text or "").lower())


def belongs(app, window):
    info = next((info for info in installed() if info.get_id() == app["id"]), None)
    stem = app["id"].removesuffix(".desktop")
    keys = {squeezed(part) for part in (app["name"], stem, stem.split(".")[-1], stem.split("_")[-1], info and hasattr(info, "get_startup_wm_class") and info.get_startup_wm_class())} - {"", "desktop", "app"}
    name, parts = squeezed(window["app"]), {squeezed(part) for part in re.split(r"[^A-Za-z0-9]+", window["app"])}
    line = os.path.basename((info and info.get_executable()) or "")
    if name in keys or keys & parts or any(len(key) > 5 and key in name for key in keys) or name and squeezed(line) == name:
        return True
    title, last = app["name"].strip().lower(), re.split(r"\s[-–—]\s", window["title"])[-1].strip().lower()
    return title in (window["app"].strip().lower(), last) or bool(squeezed(title)) and squeezed(last) == squeezed(title)


def standard():
    try:
        return subprocess.run(["xdg-settings", "get", "default-web-browser"], capture_output=True, text=True, timeout=4).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def find(name):
    wanted = name.strip().lower()
    apps = applications()
    if re.fullmatch(r"(my |the |web ?|default )*browser", wanted):
        usual = standard()
        chosen = next((app for app in apps if app["id"] == usual), None)
        if chosen:
            return chosen
    rated = []
    for app in apps:
        title = app["name"].lower()
        score = 4 if title == wanted else 3 if title.startswith(wanted) else 2 if wanted in title else 1 if wanted in app["id"].lower() or wanted in app["about"].lower() else 0
        if score:
            rated.append((score, -len(title), app))
    if not rated:
        raise DesktopError(f"No app called {name} is installed. Installed apps: " + ", ".join(app["name"] for app in apps)[:1500])
    return max(rated, key=lambda item: item[:2])[2]


def fenced(app):
    info = next((info for info in installed() if info.get_id() == app["id"]), None)
    place = os.path.realpath((info and info.get_filename()) or "")
    return "/snapd/" in place or "flatpak" in place


def another(info):
    from gi.repository import GLib
    names = [name for name in info.list_actions() if re.search(r"new.?(empty.?)?window", name, re.I)] if info and hasattr(info, "list_actions") else []
    if not names:
        return ""
    keys = GLib.KeyFile()
    try:
        keys.load_from_file(info.get_filename(), GLib.KeyFileFlags.NONE)
        return keys.get_string(f"Desktop Action {names[0]}", "Exec")
    except GLib.Error:
        return ""


def launch(name, target="", readable=False, new=False):
    best = find(name)
    info = next((info for info in installed() if info.get_id() == best["id"]), None)
    fresh = another(info) if new and not target else ""
    line = fresh or info and info.get_commandline()
    show = readable and line and CHATS.search(f"{best['id']} {best['name']}")
    env = runtime.clean_environment()
    quiet = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "env": env, "start_new_session": True}
    if show or fresh:
        command = [part for part in shlex.split(line) if not re.fullmatch(r"%\w|@@u?", part)] + (["--force-renderer-accessibility"] if show else [])
    elif shutil.which("gtk-launch"):
        command = ["gtk-launch", best["id"]]
    else:
        command = ["gio", "launch", info.get_filename() if info else best["id"]]
    command += [target] if target else []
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
