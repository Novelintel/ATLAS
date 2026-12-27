import ctypes
import os
import re
import time

from .desktop import DesktopError, applications, desktop, matching

NAMES = {"primary": "ctrl", "control": "ctrl", "super": "super", "shift": "shift", "alt": "alt", "mod1": "alt", "mod4": "super", "page_up": "pageup", "page_down": "pagedown", "return": "enter"}
SHORTCUTS = {
    "begin-move": "", "begin-resize": "", "close": "alt+f4", "minimize": "super+pagedown", "maximize": "super+pageup", "unmaximize": "super+pageup", "toggle-maximized": "", "cycle-windows": "alt+esc", "switch-applications": "alt+tab",
    "left": "super+left", "right": "super+right", "switch-to-workspace-left": "", "switch-to-workspace-right": "", "move-to-workspace-left": "", "move-to-workspace-right": "", "move-to-monitor-left": "super+shift+left", "move-to-monitor-right": "super+shift+right", "show-desktop": "super+d",
}
KEYBINDINGS = "org.gnome.desktop.wm.keybindings"
SPECIAL = {"left": (("org.gnome.mutter.keybindings", "toggle-tiled-left"), ("org.gnome.shell.extensions.tiling-assistant", "tile-left-half")), "right": (("org.gnome.mutter.keybindings", "toggle-tiled-right"), ("org.gnome.shell.extensions.tiling-assistant", "tile-right-half"))}
HALVES = {"left": (0, 0, 500, 1000), "right": (500, 0, 1000, 1000), "top": (0, 0, 1000, 500), "bottom": (0, 500, 1000, 1000)}
STEPS = {"workspace_left": "switch-to-workspace-left", "workspace_right": "switch-to-workspace-right", "to_workspace_left": "move-to-workspace-left", "to_workspace_right": "move-to-workspace-right", "to_monitor_left": "move-to-monitor-left", "to_monitor_right": "move-to-monitor-right"}
WHOLE = ("show_desktop", "workspace_left", "workspace_right")


def readable(shortcut):
    parts = [part.lower() for part in re.findall(r"<(\w+)>", shortcut)] + [re.sub(r"<\w+>", "", shortcut).lower()]
    keys = [NAMES.get(part, part) for part in parts]
    return "+".join(keys) if keys[-1] and not keys[-1].startswith(("kp_", "xf86", "above")) else ""


def setting(schema, key, fallback):
    from gi.repository import Gio
    found = Gio.SettingsSchemaSource.get_default().lookup(schema, True)
    return Gio.Settings.new(schema).get_value(key).unpack() if found and found.has_key(key) else fallback


def saved(schema, key):
    return next(filter(None, map(readable, setting(schema, key, []))), "")


def shortcut(name):
    if "GNOME" not in os.environ.get("XDG_CURRENT_DESKTOP", "").upper():
        return SHORTCUTS[name]
    return next(filter(None, (saved(schema, key) for schema, key in SPECIAL.get(name, ((KEYBINDINGS, name),)))), "")


def needed(name):
    keys = shortcut(name)
    if not keys:
        raise DesktopError("This desktop has no keyboard shortcut for that. Take a screenshot and do it with the mouse: drag the title bar to move a window, drag its edge or corner to stretch it")
    return keys


class Shortcuts:
    def windows(self):
        return desktop.reader().windows()

    def active(self):
        return next((item for item in self.windows() if item["active"]), None)

    def same(self, item, wanted):
        return bool(item) and item["node"] == wanted["node"]

    def size(self, item):
        return desktop.reader().size(item["node"]) if item else (0, 0)

    def steady(self, item, limit=1.6):
        until, last = time.time() + limit, None
        while time.time() < until:
            time.sleep(0.2)
            now = self.size(item)
            if now == last:
                break
            last = now
        return last or (0, 0)

    def arrived(self, before, limit=0.6):
        until = time.time() + limit
        while time.time() < until:
            time.sleep(0.08)
            now = self.active()
            if now and not (before and self.same(now, before)):
                break
        return self.active()

    def cycle(self, name, wanted):
        keys = shortcut(name)
        before = self.active()
        for times in range(1, 16) if keys else ():
            desktop.press(keys, times)
            now = self.arrived(before)
            if self.same(now, wanted):
                return True
            if now is None or before and self.same(now, before):
                return False
            before = now
        return False

    def wander(self, wanted):
        for name in ("switch-to-workspace-right", "switch-to-workspace-left"):
            keys = shortcut(name)
            for _ in range(8 if keys else 0):
                before = self.active()
                desktop.press(keys)
                time.sleep(0.5)
                now = self.active()
                if self.same(now, wanted) or now and self.cycle("cycle-windows", wanted):
                    return True
                if now is None and name.endswith("right") or now and before and self.same(now, before):
                    break
        return False

    def focus(self, wanted):
        if self.same(self.active(), wanted) or self.cycle("cycle-windows", wanted) or self.cycle("switch-applications", wanted) or self.wander(wanted):
            return
        raise DesktopError("The window did not come to the front. Take a screenshot and click on it, or use open_app")

    def summon(self, name):
        wanted = name.lower().strip()
        app = next((item["name"] for item in applications() if wanted in item["name"].lower() or wanted in item["id"].lower()), "")
        if not app or "GNOME" not in os.environ.get("XDG_CURRENT_DESKTOP", "").upper():
            return False
        desktop.press("super")
        time.sleep(0.9)
        desktop.type(app)
        time.sleep(1)
        desktop.press("enter")
        time.sleep(0.9)
        return True

    def zoom(self, item, larger):
        before = self.size(item)
        name = "maximize" if larger else "unmaximize"
        toggle = shortcut("toggle-maximized")
        desktop.press(toggle or needed(name))
        after = self.steady(item)
        if before[0] and (after[0] * after[1] < before[0] * before[1]) == larger and after != before:
            desktop.press(toggle or needed(name))
            self.steady(item)

    def move(self, item, x, y):
        desktop.press(needed("begin-move"))
        time.sleep(0.15)
        desktop.jump(x, y)
        desktop.press("enter")

    def place(self, item, left, top, right, bottom):
        needed("begin-resize")
        top = None if top is None else max(top, self.bar())
        if None not in (left, top, right, bottom):
            self.move(item, (left + right) / 2, (top + bottom) / 2)
            time.sleep(0.2)
            last = None
            for _ in range(3):
                self.stretch(left, top, right, bottom)
                shape = self.shape(item)
                if shape == last or shape and abs(shape[2] - (right - left)) < 4 and abs(shape[3] - (bottom - top)) < 4:
                    return
                last = shape
        else:
            self.stretch(left, top, right, bottom)

    def stretch(self, left, top, right, bottom):
        for pair in ((("left", left), ("up", top)), (("right", right), ("down", bottom))):
            edges = [(key, value) for key, value in pair if value is not None]
            if not edges:
                continue
            desktop.press(needed("begin-resize"))
            time.sleep(0.15)
            for key, value in edges:
                desktop.press(key)
                time.sleep(0.15)
                desktop.jump(value if key in ("left", "right") else None, value if key in ("up", "down") else None)
            desktop.press("enter")
            time.sleep(0.15)

    def bar(self):
        return 32000 / desktop.connect().height if "GNOME" in os.environ.get("XDG_CURRENT_DESKTOP", "").upper() else 0

    def free(self, item):
        needed("begin-resize")
        self.zoom(item, True)
        width, height = self.steady(item)
        if not width:
            return 0, self.bar(), 1000, 1000
        screen, dock = desktop.connect(), setting("org.gnome.shell.extensions.dash-to-dock", "dock-position", "LEFT")
        across, down = max(0, 1000 - width / screen.width * 1000), max(0, 1000 - height / screen.height * 1000 - self.bar())
        return across if dock == "LEFT" else 0, self.bar(), 1000 - across if dock == "RIGHT" else 1000, 1000 - down

    def half(self, item, side):
        if side in ("top", "bottom"):
            left, top, right, bottom = self.free(item)
            middle = (top + bottom) / 2
            return self.place(item, left, top if side == "top" else middle, right, middle if side == "top" else bottom)
        keys = needed(side)
        desktop.press(keys)
        height = self.steady(item)[1]
        if height and height < desktop.connect().height * 0.7:
            desktop.press(keys)
            self.steady(item)
        if item and not self.active():
            desktop.press("esc")

    def close(self, item):
        desktop.press(needed("close"))

    def minimize(self, item):
        desktop.press(needed("minimize"))

    def step(self, action):
        desktop.press(needed(STEPS.get(action, "show-desktop")))

    def shape(self, item):
        width, height = self.steady(item)
        screen = desktop.connect()
        return (None, None, round(width / screen.width * 1000), round(height / screen.height * 1000)) if width else None


class Message(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("sent", ctypes.c_int), ("display", ctypes.c_void_p), ("window", ctypes.c_ulong), ("kind", ctypes.c_ulong), ("format", ctypes.c_int), ("data", ctypes.c_long * 5), ("rest", ctypes.c_long * 24)]


QUIET = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)(lambda display, event: 0)


class XWindows:
    def __init__(self):
        self.x = ctypes.CDLL("libX11.so.6")
        long, pointer = ctypes.c_ulong, ctypes.c_void_p
        self.x.XOpenDisplay.restype = pointer
        self.x.XDefaultRootWindow.argtypes, self.x.XDefaultRootWindow.restype = [pointer], long
        self.x.XInternAtom.argtypes, self.x.XInternAtom.restype = [pointer, ctypes.c_char_p, ctypes.c_int], long
        self.x.XGetWindowProperty.argtypes = [pointer, long, long, ctypes.c_long, ctypes.c_long, ctypes.c_int, long, pointer, pointer, pointer, pointer, pointer]
        self.x.XSendEvent.argtypes = [pointer, long, ctypes.c_int, ctypes.c_long, pointer]
        self.x.XTranslateCoordinates.argtypes = [pointer, long, long, ctypes.c_int, ctypes.c_int, pointer, pointer, pointer]
        self.x.XGetGeometry.argtypes = [pointer, long] + [pointer] * 7
        self.x.XIconifyWindow.argtypes = [pointer, long, ctypes.c_int]
        self.x.XSync.argtypes = [pointer, ctypes.c_int]
        self.x.XFree.argtypes = [pointer]
        self.x.XSetErrorHandler(QUIET)
        self.display = self.x.XOpenDisplay(None)
        if not self.display:
            raise DesktopError("The screen is not reachable")
        self.root = self.x.XDefaultRootWindow(self.display)

    def atom(self, name):
        return self.x.XInternAtom(self.display, name.encode(), 0)

    def read(self, window, name):
        kind, form, count, left, data = ctypes.c_ulong(), ctypes.c_int(), ctypes.c_ulong(), ctypes.c_ulong(), ctypes.c_void_p()
        self.x.XGetWindowProperty(self.display, window, self.atom(name), 0, 4096, 0, 0, *(ctypes.byref(item) for item in (kind, form, count, left, data)))
        if not data.value:
            return [] if form.value == 32 else b""
        try:
            if form.value == 32:
                return list(ctypes.cast(data, ctypes.POINTER(ctypes.c_ulong * count.value)).contents)
            return ctypes.string_at(data, count.value)
        finally:
            self.x.XFree(data)

    def send(self, window, name, *values):
        event = Message(type=33, display=self.display, window=window, kind=self.atom(name), format=32, data=(ctypes.c_long * 5)(*[int(value) for value in values]))
        self.x.XSendEvent(self.display, self.root, 0, 1 << 19 | 1 << 20, ctypes.byref(event))
        self.x.XSync(self.display, 0)

    def summon(self, name):
        return False

    def windows(self):
        front = (self.read(self.root, "_NET_ACTIVE_WINDOW") or [0])[0]
        found = []
        for window in self.read(self.root, "_NET_CLIENT_LIST") or []:
            kinds = self.read(window, "_NET_WM_WINDOW_TYPE") or []
            if self.atom("_NET_WM_WINDOW_TYPE_DESKTOP") in kinds or self.atom("_NET_WM_WINDOW_TYPE_DOCK") in kinds:
                continue
            title = self.read(window, "_NET_WM_NAME") or self.read(window, "WM_NAME") or b""
            app = (self.read(window, "WM_CLASS") or b"").strip(b"\0").split(b"\0")[-1]
            found.append({"app": app.decode("utf-8", "replace"), "title": title.decode("utf-8", "replace"), "active": window == front, "node": window})
        return found

    def active(self):
        return next((item for item in self.windows() if item["active"]), None)

    def margins(self, window):
        frame = [int(value) for value in (self.read(window, "_NET_FRAME_EXTENTS") or [0] * 4)]
        shadow = [int(value) for value in (self.read(window, "_GTK_FRAME_EXTENTS") or [0] * 4)]
        return [frame[index] - shadow[index] for index in range(4)]

    def area(self, window):
        x, y, width, height, other, some = ctypes.c_int(), ctypes.c_int(), ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint(), ctypes.c_ulong()
        if not self.x.XGetGeometry(self.display, window, *(ctypes.byref(item) for item in (some, x, y, width, height, other, other))):
            raise DesktopError("This window is no longer there")
        self.x.XTranslateCoordinates(self.display, window, self.root, 0, 0, ctypes.byref(x), ctypes.byref(y), ctypes.byref(some))
        left, right, top, bottom = self.margins(window)
        return x.value - left, y.value - top, x.value + width.value + right, y.value + height.value + bottom

    def focus(self, wanted):
        self.send(wanted["node"], "_NET_ACTIVE_WINDOW", 2, 0, 0)
        for _ in range(12):
            time.sleep(0.1)
            front = self.active()
            if front and front["node"] == wanted["node"]:
                return
        raise DesktopError("The window did not come to the front")

    def zoom(self, item, larger):
        self.send(item["node"], "_NET_WM_STATE", int(larger), self.atom("_NET_WM_STATE_MAXIMIZED_VERT"), self.atom("_NET_WM_STATE_MAXIMIZED_HORZ"), 2)
        time.sleep(0.3)

    def lay(self, item, left, top, right, bottom):
        self.zoom(item, False)
        margins = self.margins(item["node"])
        self.send(item["node"], "_NET_MOVERESIZE_WINDOW", 1 | 0xF << 8 | 2 << 12, left, top, max(1, right - left - margins[0] - margins[1]), max(1, bottom - top - margins[2] - margins[3]))
        time.sleep(0.3)

    def move(self, item, x, y):
        self.zoom(item, False)
        left, top, right, bottom = self.area(item["node"])
        middle = desktop.spot(x, y)
        across, down = middle[0] - (left + right) / 2, middle[1] - (top + bottom) / 2
        self.lay(item, left + across, top + down, right + across, bottom + down)

    def place(self, item, left, top, right, bottom):
        self.zoom(item, False)
        now = self.area(item["node"])
        wanted = [None if value is None else desktop.spot(value, value)[index % 2] for index, value in enumerate((left, top, right, bottom))]
        self.lay(item, *(old if new is None else new for old, new in zip(now, wanted)))

    def half(self, item, side):
        area = self.read(self.root, "_NET_WORKAREA") or [0, 0, desktop.connect().width, desktop.connect().height]
        left, top, width, height = area[:4]
        edges = HALVES[side]
        self.lay(item, *(start + size * edge // 1000 for start, size, edge in zip((left, top) * 2, (width, height) * 2, edges)))

    def close(self, item):
        self.send(item["node"], "_NET_CLOSE_WINDOW", 0, 2)

    def minimize(self, item):
        self.x.XIconifyWindow(self.display, item["node"], 0)
        self.x.XSync(self.display, 0)

    def step(self, action):
        if action == "show_desktop":
            showing = (self.read(self.root, "_NET_SHOWING_DESKTOP") or [0])[0]
            return self.send(self.root, "_NET_SHOWING_DESKTOP", not showing)
        if "monitor" in action:
            raise DesktopError("Use place or move with positions for that")
        count = (self.read(self.root, "_NET_NUMBER_OF_DESKTOPS") or [1])[0]
        goal = max(0, min(count - 1, (self.read(self.root, "_NET_CURRENT_DESKTOP") or [0])[0] + (1 if action.endswith("right") else -1)))
        front = self.active()
        if action.startswith("to_") and front:
            self.send(front["node"], "_NET_WM_DESKTOP", goal, 2)
        self.send(self.root, "_NET_CURRENT_DESKTOP", goal, 0)

    def shape(self, item):
        screen = desktop.connect()
        left, top, right, bottom = self.area(item["node"])
        return round(left / screen.width * 1000), round(top / screen.height * 1000), round((right - left) / screen.width * 1000), round((bottom - top) / screen.height * 1000)


kept = {}


def manager():
    kind = XWindows if type(desktop.connect()).__name__ == "XServer" else Shortcuts
    if kind not in kept:
        kept[kind] = kind()
    return kept[kind]


def named(items):
    return "; ".join(f"{item['app']} - {item['title']}{' (in front)' if item['active'] else ''}" for item in items) or "none that can be read"


def arrange(action, window="", left=None, top=None, right=None, bottom=None, x=None, y=None):
    hands = manager()
    items = hands.windows()
    if action == "list":
        return "Open windows: " + named(items)
    if action in WHOLE:
        hands.step(action)
        time.sleep(0.5)
        return "Done. Open windows: " + named(hands.windows())
    edges = (left, top, right, bottom)
    if action == "place" and not any(value is not None for value in edges):
        raise DesktopError("Give at least one edge: left, top, right or bottom, from 0 to 1000")
    if left is not None and right is not None and right - left < 30 or top is not None and bottom is not None and bottom - top < 30:
        raise DesktopError("right has to be larger than left, and bottom larger than top")
    if action == "move" and (x is None or y is None):
        raise DesktopError("Give x and y for the middle of the window, from 0 to 1000")
    if window.strip().lower() in ("active", "front", "current"):
        window = ""
    if window:
        found = matching(items, window)
        if found:
            item = next((entry for entry in found if entry["active"]), found[0])
            hands.focus(item)
        elif action != "close" and hands.summon(window):
            item = hands.active()
            item = item if item and matching([item], window) else None
        else:
            raise DesktopError(f"No window matches '{window}'. Open windows: {named(items)}")
    else:
        item = hands.active()
    if not item and not window:
        raise DesktopError(f"No window is in front. Name one. Open windows: {named(items)}")
    title = f"{item['app']} - {item['title']}" if item else window
    if action in ("maximize", "restore"):
        hands.zoom(item, action == "maximize")
    elif action.endswith("_half"):
        hands.half(item, action.split("_")[0])
    elif action == "place":
        hands.place(item, *edges)
    elif action == "move":
        hands.move(item, x, y)
    elif action in ("close", "minimize"):
        getattr(hands, action)(item)
        time.sleep(0.6)
        now = hands.windows()
        if action == "close" and item and any(entry["node"] == item["node"] for entry in now):
            return f"{title} is still open. It may be asking something, for example whether to save. Look at the screen"
        return f"{title} is {'closed' if action == 'close' else 'minimized'}. Open windows: {named(now)}"
    elif action in STEPS:
        hands.step(action)
        time.sleep(0.5)
    if action == "focus":
        return f"{title} is in front" if item else f"Asked the desktop to show {title}. This program does not describe itself, so take a screenshot to check"
    try:
        shape = hands.shape(item)
    except DesktopError:
        shape = None
    if not shape:
        return f"Done with {title}. Take a screenshot to see the result"
    spot = f" at left {shape[0]}, top {shape[1]}" if shape[0] is not None else ""
    note = ""
    wide, high = (edges[2] - edges[0] if None not in (left, right) else None), (edges[3] - edges[1] if None not in (top, bottom) else None)
    if action == "place" and (wide and abs(shape[2] - wide) > 25 or high and abs(shape[3] - high) > 45):
        note = ". The app did not take exactly this size, it probably has a smallest or largest size"
    return f"{title} now takes {round(shape[2] / 10)}% of the width and {round(shape[3] / 10)}% of the height of the screen{spot}{note}"
