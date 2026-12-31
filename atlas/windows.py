import ctypes
import json
import os
import re
import time
from pathlib import Path

from . import desktop as control, paths, system
from .compositors import current, hyprland, kwin, sway
from .desktop import DesktopError, applications, desktop
from .screen_worker import matching

NAMES = {"primary": "ctrl", "control": "ctrl", "super": "super", "shift": "shift", "alt": "alt", "mod1": "alt", "mod4": "super", "page_up": "pageup", "page_down": "pagedown", "return": "enter"}
SHORTCUTS = {
    "": "", "top": "", "bottom": "", "begin-move": "", "begin-resize": "", "close": "alt+f4", "minimize": "super+pagedown", "maximize": "super+pageup", "unmaximize": "super+pageup", "toggle-maximized": "", "cycle-windows": "alt+esc", "switch-applications": "alt+tab",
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


@system.calm
def setting(schema, key, fallback):
    from gi.repository import Gio
    found = Gio.SettingsSchemaSource.get_default().lookup(schema, True)
    return Gio.Settings.new(schema).get_value(key).unpack() if found and found.has_key(key) else fallback


def saved(schema, key):
    return next(filter(None, map(readable, setting(schema, key, []))), "")


def shortcut(name):
    if not re.search("gnome|budgie", current()):
        return SHORTCUTS[name]
    if not name:
        return ""
    return next(filter(None, (saved(schema, key) for schema, key in SPECIAL.get(name, ((KEYBINDINGS, name),)))), "")


def needed(name):
    keys = shortcut(name)
    if not keys:
        raise DesktopError("This desktop has no keyboard shortcut for that. Take a screenshot and do it with the mouse: drag the title bar to move a window, drag its edge or corner to stretch it")
    return keys


SHADOW = 70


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


class Listed(Shortcuts):
    ACTIVATE, CLOSE, MINIMIZE = 4, 5, 2

    def hands(self):
        return desktop.connect()

    def windows(self):
        return self.hands().windows()

    def summon(self, name):
        return False

    def focus(self, wanted):
        hands = self.hands()
        hands.ask(wanted["node"], 3)
        hands.ask(wanted["node"], self.ACTIVATE, hands.seat)
        if not self.same(self.arrived(None, 1.2), wanted):
            raise DesktopError("The window did not come to the front")

    def arrived(self, before, limit=0.6):
        until = time.time() + limit
        time.sleep(0.15)
        while not self.active() and time.time() < until:
            time.sleep(0.08)
        return self.active()

    def zoom(self, item, larger):
        self.hands().ask(item["node"], 0 if larger else 1)
        time.sleep(0.3)

    def half(self, item, side):
        self.zoom(item, False)
        desktop.press(needed(side))
        time.sleep(0.3)

    def place(self, item, *edges):
        needed("")

    def move(self, item, x, y):
        needed("")

    def close(self, item):
        self.hands().ask(item["node"], self.CLOSE)

    def minimize(self, item):
        self.hands().ask(item["node"], self.MINIMIZE)

    def shape(self, item):
        return None


class Message(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("sent", ctypes.c_int), ("display", ctypes.c_void_p), ("window", ctypes.c_ulong), ("kind", ctypes.c_ulong), ("format", ctypes.c_int), ("data", ctypes.c_long * 5), ("rest", ctypes.c_long * 24)]


QUIET = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)(lambda display, event: 0)


class Exact:
    def summon(self, name):
        return False

    def active(self):
        return next((item for item in self.windows() if item["active"]), None)

    def point(self, x, y):
        left, top, width, height = self.bounds()
        return left + max(0, min(1000, x)) / 1000 * (width - 1), top + max(0, min(1000, y)) / 1000 * (height - 1)

    def focus(self, wanted):
        self.front(wanted)
        for _ in range(12):
            time.sleep(0.1)
            front = self.active()
            if front and front["node"] == wanted["node"]:
                return
        raise DesktopError("The window did not come to the front")

    def move(self, item, x, y):
        self.loosen(item)
        left, top, right, bottom = self.area(item["node"])
        middle = self.point(x, y)
        across, down = middle[0] - (left + right) / 2, middle[1] - (top + bottom) / 2
        self.lay(item, left + across, top + down, right + across, bottom + down)

    def place(self, item, left, top, right, bottom):
        self.loosen(item)
        now = self.area(item["node"])
        wanted = [None if value is None else self.point(value, value)[index % 2] for index, value in enumerate((left, top, right, bottom))]
        self.lay(item, *(old if new is None else new for old, new in zip(now, wanted)))

    def half(self, item, side):
        self.loosen(item)
        left, top, width, height = self.room()
        self.lay(item, *(start + size * edge // 1000 for start, size, edge in zip((left, top) * 2, (width, height) * 2, HALVES[side])))

    def shape(self, item):
        x, y, width, height = self.bounds()
        left, top, right, bottom = self.area(item["node"])
        return round((left - x) / width * 1000), round((top - y) / height * 1000), round((right - left) / width * 1000), round((bottom - top) / height * 1000)


class XWindows(Exact):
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

    def windows(self):
        front = (self.read(self.root, "_NET_ACTIVE_WINDOW") or [0])[0]
        found = []
        for window in self.read(self.root, "_NET_CLIENT_LIST") or []:
            kinds = self.read(window, "_NET_WM_WINDOW_TYPE") or []
            if self.atom("_NET_WM_WINDOW_TYPE_DESKTOP") in kinds or self.atom("_NET_WM_WINDOW_TYPE_DOCK") in kinds:
                continue
            title = self.read(window, "_NET_WM_NAME") or self.read(window, "WM_NAME") or b""
            app = (self.read(window, "WM_CLASS") or b"").strip(b"\0").split(b"\0")[-1]
            found.append({"app": app.decode("utf-8", "replace"), "title": title.decode("utf-8", "replace"), "active": window == front, "node": window, "pid": (self.read(window, "_NET_WM_PID") or [0])[0]})
        return found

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

    def bounds(self):
        screen = desktop.connect()
        return 0, 0, screen.width, screen.height

    def room(self):
        return (self.read(self.root, "_NET_WORKAREA") or self.bounds())[:4]

    def front(self, wanted):
        self.send(wanted["node"], "_NET_ACTIVE_WINDOW", 2, 0, 0)

    def loosen(self, item):
        self.zoom(item, False)

    def zoom(self, item, larger):
        self.send(item["node"], "_NET_WM_STATE", int(larger), self.atom("_NET_WM_STATE_MAXIMIZED_VERT"), self.atom("_NET_WM_STATE_MAXIMIZED_HORZ"), 2)
        time.sleep(0.3)

    def lay(self, item, left, top, right, bottom):
        margins = self.margins(item["node"])
        self.send(item["node"], "_NET_MOVERESIZE_WINDOW", 1 | 0xF << 8 | 2 << 12, left, top, max(1, right - left - margins[0] - margins[1]), max(1, bottom - top - margins[2] - margins[3]))
        time.sleep(0.3)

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


class KWindows(Exact):
    TOOLS = """
const six = workspace.windowList !== undefined, list = six ? workspace.windowList() : workspace.clientList(), front = six ? workspace.activeWindow : workspace.activeClient;
const find = id => { const one = list.find(item => String(item.internalId) === id); if (!one) throw "This window is no longer there"; return one; };
const box = one => { const area = one.frameGeometry; return [area.x, area.y, area.x + area.width, area.y + area.height]; };
const raise = one => { one.minimized = false; if (six) workspace.activeWindow = one; else workspace.activeClient = one; };
const desks = six ? workspace.desktops : Array.from({ length: workspace.desktops }, (_, index) => index + 1);
"""

    def ask(self, script, **values):
        return kwin.ask("".join(f"const {name} = {json.dumps(value)};\n" for name, value in values.items()) + self.TOOLS + script)

    def windows(self):
        return self.ask("return list.filter(one => (one.normalWindow || one.dialog) && !one.skipTaskbar).map(one => ({ app: String(one.desktopFileName || one.resourceClass || ''), title: String(one.caption), active: one === front, node: String(one.internalId), pid: Number(one.pid) || 0 }));")

    def bounds(self):
        screen = desktop.connect()
        return (*screen.corner, screen.width, screen.height) if hasattr(screen, "corner") else (0, 0, screen.width, screen.height)

    def room(self):
        return self.ask("const one = front || list[0], area = workspace.clientArea(2, one); return [area.x, area.y, area.width, area.height];")

    def area(self, node):
        return self.ask("return box(find(id));", id=node)

    def front(self, wanted):
        self.ask("raise(find(id));", id=wanted["node"])

    def loosen(self, item):
        self.ask("const one = find(id); one.setMaximize(false, false); if ('tile' in one && one.tile) one.tile = null; one.fullScreen = false;", id=item["node"])

    def zoom(self, item, larger):
        self.ask("find(id).setMaximize(larger, larger);", id=item["node"], larger=larger)
        time.sleep(0.25)

    def lay(self, item, left, top, right, bottom):
        self.ask("find(id).frameGeometry = { x: area[0], y: area[1], width: area[2], height: area[3] };", id=item["node"], area=[round(left), round(top), max(1, round(right - left)), max(1, round(bottom - top))])
        time.sleep(0.35)

    def close(self, item):
        self.ask("find(id).closeWindow();", id=item["node"])

    def minimize(self, item):
        self.ask("find(id).minimized = true;", id=item["node"])

    def step(self, action):
        if action == "show_desktop":
            return self.ask("if (workspace.slotToggleShowDesktop) workspace.slotToggleShowDesktop(); else list.forEach(one => { if (one.normalWindow) one.minimized = true; });")
        way = 1 if action.endswith("right") else -1
        if "monitor" in action:
            return self.ask("const screens = six ? workspace.screens : Array.from({ length: workspace.numScreens }, (_, index) => index), at = screens.indexOf(six ? front.output : front.screen) + way; if (at < 0 || at >= screens.length) throw 'There is no screen on that side'; workspace.sendClientToScreen(front, screens[at]);", way=way)
        self.ask("const goal = desks[Math.max(0, Math.min(desks.length - 1, desks.indexOf(workspace.currentDesktop) + way))]; if (carry && front) { if (six) front.desktops = [goal]; else front.desktop = goal; } workspace.currentDesktop = goal; if (carry && front) raise(front);", way=way, carry=action.startswith("to_"))


class Tiles(Exact):
    def __init__(self):
        self.before = {}

    def output(self):
        name = desktop.connect().name
        found = self.talk.outputs()
        return next((item for item in found if item["name"] == name), None) or found[0]

    def bounds(self):
        return self.output()["area"]

    def zoom(self, item, larger):
        if larger:
            left, top, width, height = self.room()
            loose, area = self.loosen(item), self.area(item["node"])
            self.before.setdefault(item["node"], (loose, area))
            return self.lay(item, left, top, left + width, top + height)
        loose, area = self.before.pop(item["node"], (False, None))
        if loose:
            return self.lay(item, *area)
        self.settle(item)
        time.sleep(0.2)


class SwayWindows(Tiles):
    talk = sway

    def tell(self, node, words):
        sway.do(f"[con_id={node}] {words}")

    def leaves(self):
        def walk(node, place):
            place = node["name"] if node["type"] == "workspace" else place
            if node.get("pid") and not node["nodes"]:
                yield node, place
            for one in node["nodes"] + node.get("floating_nodes", []):
                yield from walk(one, place)
        return list(walk(sway.ask(4), ""))

    def windows(self):
        return [{"app": node.get("app_id") or (node.get("window_properties") or {}).get("class") or "", "title": node.get("name") or "", "active": node["focused"], "node": node["id"], "pid": node.get("pid")} for node, place in self.leaves()]

    def node(self, number):
        found = next((node for node, place in self.leaves() if node["id"] == number), None)
        if not found:
            raise DesktopError("This window is no longer there")
        return found

    def room(self):
        name = self.output()["name"]
        spot = next((item["rect"] for item in sway.ask(1) if item["output"] == name and item["visible"]), None)
        return tuple(spot[key] for key in ("x", "y", "width", "height")) if spot else self.bounds()

    def area(self, number):
        node = self.node(number)
        spot, bar = node["rect"], node["deco_rect"]["height"] if node.get("type") == "floating_con" else 0
        return spot["x"], spot["y"] - bar, spot["x"] + spot["width"], spot["y"] + spot["height"]

    def front(self, wanted):
        self.tell(wanted["node"], "focus")

    def loosen(self, item):
        loose = self.node(item["node"])["type"] == "floating_con"
        self.tell(item["node"], "fullscreen disable, floating enable")
        if not loose:
            time.sleep(0.4)
        return loose

    def settle(self, item):
        self.tell(item["node"], "fullscreen disable, floating disable")

    def lay(self, item, left, top, right, bottom):
        self.tell(item["node"], f"resize set width {round(right - left)} px height {round(bottom - top)} px, move absolute position {round(left)} px {round(top)} px")
        time.sleep(0.3)

    def close(self, item):
        self.tell(item["node"], "kill")

    def minimize(self, item):
        self.tell(item["node"], "move scratchpad")

    def step(self, action):
        side = action.rsplit("_", 1)[-1]
        if "monitor" in action:
            return sway.do(f"move container to output {side}, focus output {side}")
        spaces = sway.ask(1)
        if action == "show_desktop":
            used = {item["num"] for item in spaces if item.get("representation") or item.get("floating_nodes")}
            return sway.do(f"workspace number {next(number for number in range(1, 100) if number not in used)}")
        now = next((item["num"] for item in spaces if item["focused"]), 1)
        goal = max(1, now + (1 if side == "right" else -1))
        sway.do((f"move container to workspace number {goal}, " if action.startswith("to_") else "") + f"workspace number {goal}")


class HyprWindows(Tiles):
    talk = hyprland

    def tell(self, name, *values):
        hyprland.do(f"dispatch {name} {','.join(map(str, values))}")

    def clients(self):
        return [item for item in hyprland.look("clients") if item.get("mapped", True)]

    def windows(self):
        front = (hyprland.look("activewindow") or {}).get("address")
        return [{"app": item["class"], "title": item["title"], "active": item["address"] == front, "node": item["address"], "pid": item.get("pid")} for item in self.clients()]

    def client(self, node):
        found = next((item for item in self.clients() if item["address"] == node), None)
        if not found:
            raise DesktopError("This window is no longer there")
        return found

    def room(self):
        screen = self.output()
        (x, y, width, height), (left, top, right, bottom) = screen["area"], screen["reserved"]
        return x + left, y + top, width - left - right, height - top - bottom

    def area(self, node):
        found = self.client(node)
        (x, y), (width, height) = found["at"], found["size"]
        return x, y, x + width, y + height

    def front(self, wanted):
        if self.client(wanted["node"])["workspace"]["name"].startswith("special"):
            self.tell("movetoworkspace", self.output()["workspace"], f"address:{wanted['node']}")
        self.tell("focuswindow", f"address:{wanted['node']}")

    def loosen(self, item):
        found = self.client(item["node"])
        if found.get("fullscreen"):
            self.tell("focuswindow", f"address:{item['node']}")
            self.tell("fullscreenstate", 0, 0)
        if not found["floating"]:
            self.tell("setfloating", f"address:{item['node']}")
        return found["floating"]

    def settle(self, item):
        self.tell("settiled", f"address:{item['node']}")

    def lay(self, item, left, top, right, bottom):
        self.tell("resizewindowpixel", f"exact {round(right - left)} {round(bottom - top)}", f"address:{item['node']}")
        self.tell("movewindowpixel", f"exact {round(left)} {round(top)}", f"address:{item['node']}")
        time.sleep(0.4)

    def close(self, item):
        self.tell("closewindow", f"address:{item['node']}")

    def minimize(self, item):
        self.tell("movetoworkspacesilent", "special:atlas", f"address:{item['node']}")

    def step(self, action):
        side = action.rsplit("_", 1)[-1]
        if "monitor" in action:
            return self.tell("movewindow", f"mon:{side[0]}")
        goal = "empty" if action == "show_desktop" else "r+1" if side == "right" else "r-1"
        self.tell("movetoworkspace" if action.startswith("to_") else "workspace", goal)


kept = {}


def manager():
    kind = XWindows if type(desktop.connect()).__name__ == "XServer" else KWindows if kwin.here() else SwayWindows if sway.here() else HyprWindows if hyprland.here() else Listed if hasattr(desktop.connect(), "tops") else Shortcuts
    if kind not in kept:
        kept[kind] = kind()
    return kept[kind]


def own(item):
    try:
        line = Path(f"/proc/{int(item.get('pid') or 0)}/cmdline").read_bytes()
    except (OSError, ValueError):
        return False
    return bool(re.search(rb"/ATLAS-[0-9a-f]{16}(?![0-9a-z])", line)) or os.fsencode(paths.BOTS) in line


def opened(name):
    app = control.find(name)
    return app["name"], [item for item in manager().windows() if control.belongs(app, item) and not own(item)]


def show(item):
    hands = manager()
    now = next((entry for entry in hands.windows() if entry["node"] == item["node"]), None)
    if not now:
        raise DesktopError("The window is not there any more. Look at the list again")
    hands.focus(now)
    return f"{now['app']} - {now['title']}"


def named(items):
    return "; ".join(f"{item['app']} - {item['title']}{' (in front)' if item['active'] else ''}" for item in items) or "none that can be read"


def arrange(action, *place, **edges):
    try:
        return arranged(action, *place, **edges)
    except OSError as error:
        raise DesktopError(f"The desktop did not do this: {error}") from error
    except (LookupError, StopIteration) as error:
        raise DesktopError("The window is not there any more. Look at the list again") from error


def arranged(action, window="", left=None, top=None, right=None, bottom=None, x=None, y=None):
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
    if action == "place" and shape[0] is None:
        screen = desktop.connect()
        shape = (None, None, *(wanted if wanted and 0 < size - wanted < SHADOW / whole * 1000 else size for size, wanted, whole in ((shape[2], wide, screen.width), (shape[3], high, screen.height))))
    if action == "place" and (wide and abs(shape[2] - wide) > 25 or high and abs(shape[3] - high) > 45):
        note = ". The app did not take exactly this size, it probably has a smallest or largest size"
    return f"{title} now takes {round(shape[2] / 10)}% of the width and {round(shape[3] / 10)}% of the height of the screen{spot}{note}"
