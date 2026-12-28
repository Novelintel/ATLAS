import os
import re
import shlex
import subprocess
import sys
import threading

from . import NAME, paths, runtime, system
from .compositors import current, hyprland, kwin, sway
from .log import log
from .process import spawn
from .store import settings

OTHERS = ("org.gnome.desktop.wm.keybindings", "org.gnome.shell.keybindings", "org.gnome.mutter.keybindings", "org.gnome.mutter.wayland.keybindings")
KEYS = re.compile(r"(<(Control|Alt|Shift|Super)>)*[A-Za-z0-9_]+")
MATE = ("org.mate.Marco.global-keybindings", "org.mate.Marco.window-keybindings", "org.mate.SettingsDaemon.plugins.media-keys")
ORDER = ("control", "alt", "shift", "super")


def command():
    return shlex.join(shlex.split(system.command()) + ["--quick"])


def simple(keys):
    parts = {part.lower().replace("primary", "control").replace("ctrl", "control") for part in re.findall(r"<(\w+)>", keys)}
    return frozenset(parts), re.sub(r"<\w+>", "", keys).lower()


def pressed(moment=0):
    if system.window:
        system.window.quick_key(moment)


def occupied(name):
    return ValueError(f"This combination is already used for: {name}")


@system.calm
def chosen(schemas, keys):
    from gi.repository import Gio
    source, wanted = Gio.SettingsSchemaSource.get_default(), simple(keys)
    for name in schemas:
        schema = source.lookup(name, True) if source else None
        if not schema:
            continue
        found = Gio.Settings.new(name)
        for key in schema.list_keys():
            value = found.get_value(key)
            if value.get_type_string() in ("s", "as") and key not in ("custom-keybindings", "custom-list"):
                for item in [value.get_string()] if value.get_type_string() == "s" else value.unpack():
                    if item and simple(item) == wanted:
                        return key.replace("-", " ")
    return ""


class Gnome:
    replaces = True

    def __init__(self, family, desktops):
        self.media, self.desktops = f"{family}.settings-daemon.plugins.media-keys", desktops
        self.path = f"/{self.media.replace('.', '/')}/custom-keybindings/atlas-quick/"

    def here(self):
        try:
            from gi.repository import Gio
        except ImportError:
            return False
        self.Gio, self.source = Gio, Gio.SettingsSchemaSource.get_default()
        return bool(self.source and re.search(self.desktops, current()) and self.source.lookup(self.media, True))

    def taken(self, keys):
        Gio, wanted = self.Gio, simple(keys)
        other = chosen((self.media, *OTHERS), keys)
        if other:
            return other
        for place in Gio.Settings.new(self.media).get_strv("custom-keybindings"):
            if place != self.path:
                other = Gio.Settings.new_with_path(self.media + ".custom-keybinding", place)
                if other.get_string("binding") and simple(other.get_string("binding")) == wanted:
                    return other.get_string("name") or "another shortcut"
        return ""

    @system.calm
    def put(self, keys):
        Gio, other = self.Gio, self.taken(keys)
        if other:
            raise occupied(other)
        entry = Gio.Settings.new_with_path(self.media + ".custom-keybinding", self.path)
        entry.set_string("name", f"{NAME} quick bar")
        entry.set_string("command", command())
        entry.set_string("binding", keys)
        main = Gio.Settings.new(self.media)
        listed = main.get_strv("custom-keybindings")
        if self.path not in listed:
            main.set_strv("custom-keybindings", listed + [self.path])
        Gio.Settings.sync()

    @system.calm
    def drop(self, keys):
        Gio = self.Gio
        main = Gio.Settings.new(self.media)
        listed = main.get_strv("custom-keybindings")
        if self.path in listed:
            main.set_strv("custom-keybindings", [place for place in listed if place != self.path])
            entry = Gio.Settings.new_with_path(self.media + ".custom-keybinding", self.path)
            for key in ("name", "command", "binding"):
                entry.reset(key)
            Gio.Settings.sync()

    @system.calm
    def begin(self, keys):
        if self.path not in self.Gio.Settings.new(self.media).get_strv("custom-keybindings"):
            self.put(keys)

    def rest(self):
        pass


class Cinnamon:
    replaces = True
    LIST, ENTRY = "org.cinnamon.desktop.keybindings", "org.cinnamon.desktop.keybindings.custom-keybinding"
    NOTHING = "__dummy__"
    ID, PATH = "custom-atlas", "/org/cinnamon/desktop/keybindings/custom-keybindings/custom-atlas/"

    def here(self):
        if "cinnamon" not in current():
            return False
        from gi.repository import Gio
        self.Gio, source = Gio, Gio.SettingsSchemaSource.get_default()
        return bool(source and source.lookup(self.LIST, True) and source.lookup(self.ENTRY, True))

    def show(self, on):
        main = self.Gio.Settings.new(self.LIST)
        listed = main.get_strv("custom-list")
        fresh = [item for item in listed if item not in (self.ID, self.NOTHING)] + [self.ID] * on
        main.set_strv("custom-list", fresh + [self.NOTHING] * (self.NOTHING not in listed))
        self.Gio.Settings.sync()

    @system.calm
    def put(self, keys):
        other = chosen((self.LIST, f"{self.LIST}.wm", f"{self.LIST}.media-keys"), keys)
        if other:
            raise occupied(other)
        entry = self.Gio.Settings.new_with_path(self.ENTRY, self.PATH)
        entry.set_string("name", f"{NAME} quick bar")
        entry.set_string("command", command())
        entry.set_strv("binding", [keys])
        self.show(True)

    @system.calm
    def drop(self, keys):
        self.show(False)

    @system.calm
    def begin(self, keys):
        if self.ID not in self.Gio.Settings.new(self.LIST).get_strv("custom-list"):
            self.put(keys)

    def rest(self):
        pass


class Plasma:
    replaces = True
    NAME, PATH = "org.kde.kglobalaccel", "/kglobalaccel"
    WHO = ["atlas", "quick", NAME, "Open the quick bar"]
    HELD = {"shift": 0x02000000, "control": 0x04000000, "alt": 0x08000000, "super": 0x10000000}

    def __init__(self):
        self.signal = 0

    def here(self):
        return kwin.here()

    def call(self, method, signature, *values):
        from gi.repository import Gio, GLib
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        try:
            return self.bus.call_sync(self.NAME, self.PATH, "org.kde.KGlobalAccel", method, GLib.Variant(signature, values), None, Gio.DBusCallFlags.NONE, 4000, None).unpack()
        except GLib.Error as error:
            log("quick", error.message)
            raise ValueError("Your desktop did not accept the shortcut") from error

    def code(self, keys):
        held, name = simple(keys)
        plain = 0x20 if name == "space" else 0x0100002F + int(name[1:]) if re.fullmatch(r"f\d+", name) else ord(name.upper()) if len(name) == 1 else 0
        if not plain:
            raise ValueError("Use a letter, a number, Space or an F key")
        return plain + sum(self.HELD[part] for part in held)

    def put(self, keys):
        from gi.repository import Gio
        code = self.code(keys)
        for item in self.call("getGlobalShortcutsByKey", "(i)", code)[0]:
            if self.WHO[0] not in item[:3]:
                raise occupied(": ".join(filter(None, (item[3], item[1]))) or "another shortcut")
        self.call("doRegister", "(as)", self.WHO)
        if code not in self.call("setShortcut", "(asaiu)", self.WHO, [code], 6)[0]:
            raise occupied("another shortcut")
        if not self.signal:
            self.signal = self.bus.signal_subscribe(self.NAME, "org.kde.kglobalaccel.Component", "globalShortcutPressed", "/component/atlas", None, Gio.DBusSignalFlags.NONE, lambda *values: pressed(values[-1].unpack()[2]))

    def begin(self, keys):
        self.put(keys)

    def drop(self, keys):
        self.rest()
        self.call("unregister", "(ss)", *self.WHO[:2])

    def rest(self):
        if self.signal:
            self.bus.signal_unsubscribe(self.signal)
            self.signal = 0
            self.call("setInactive", "(as)", self.WHO)


class Tiling:
    def __init__(self, talk):
        self.talk = talk
        self.keys = ""
        self.ended = None

    def here(self):
        return self.talk.here()

    def told(self, work):
        try:
            return work()
        except (OSError, LookupError) as error:
            log("quick", str(error))
            raise ValueError("Your desktop did not accept the shortcut") from error

    def put(self, keys):
        other = self.told(lambda: self.taken(keys))
        if other:
            raise occupied(other)
        self.begin(keys)

    def begin(self, keys):
        self.told(lambda: self.bind(keys))
        self.keys = keys
        if not self.ended:
            self.ended = threading.Event()
            threading.Thread(target=self.talk.listen, args=(self.again, self.ended), name="shortcut", daemon=True).start()

    def again(self):
        if self.keys:
            try:
                self.bind(self.keys)
            except OSError as error:
                log("quick", str(error))

    def drop(self, keys):
        self.keys = ""
        self.told(lambda: self.loose(keys))

    def rest(self):
        self.keys = ""
        if self.ended:
            self.ended.set()


class SwayKeys(Tiling):
    HELD = {"control": "Ctrl", "alt": "Mod1", "shift": "Shift", "super": "Mod4"}

    def combo(self, keys):
        held, name = simple(keys)
        return "+".join([self.HELD[part] for part in ORDER if part in held] + [name.upper() if re.fullmatch(r"f\d+", name) else name])

    def taken(self, keys):
        words, same = {}, {"control": "ctrl", "alt": "mod1", "super": "mod4", "win": "mod4"}
        wanted = set(self.combo(keys).lower().split("+"))
        for line in self.talk.ask(9).get("config", "").splitlines():
            parts = line.split()
            if len(parts) > 2 and parts[0] == "set":
                words[parts[1]] = parts[2]
            if len(parts) > 2 and parts[0] == "bindsym":
                rest = [part for part in parts[1:] if not part.startswith("--")]
                combo = re.sub(r"\$\w+", lambda found: words.get(found[0], found[0]), rest[0]).lower()
                if {same.get(part, part) for part in combo.split("+")} == wanted and "--quick" not in line:
                    return " ".join(rest[1:])[:60]
        return ""

    def bind(self, keys):
        self.talk.do(f"bindsym {self.combo(keys)} exec {command()}")

    def loose(self, keys):
        self.talk.do(f"unbindsym {self.combo(keys)}")


class HyprKeys(Tiling):
    HELD = {"control": "CTRL", "alt": "ALT", "shift": "SHIFT", "super": "SUPER"}
    MASKS = {"control": 4, "alt": 8, "shift": 1, "super": 64}

    def combo(self, keys):
        held, name = simple(keys)
        return f"{' '.join(self.HELD[part] for part in ORDER if part in held)},{name}"

    def found(self, keys):
        held, name = simple(keys)
        return [item for item in self.talk.look("binds") if item["modmask"] == sum(self.MASKS[part] for part in held) and item["key"].lower() == name and not item.get("submap")]

    def taken(self, keys):
        return next((f"{item['dispatcher']} {item['arg']}"[:60] for item in self.found(keys) if "--quick" not in item["arg"]), "")

    def bind(self, keys):
        if not self.found(keys):
            self.talk.do(f"keyword bind {self.combo(keys)},exec,{command()}")

    def loose(self, keys):
        self.talk.do(f"keyword unbind {self.combo(keys)}")


class Grab:
    def __init__(self):
        self.process = None

    def here(self):
        return bool(os.environ.get("DISPLAY")) and (os.environ.get("XDG_SESSION_TYPE") == "x11" or not os.environ.get("WAYLAND_DISPLAY"))

    def put(self, keys):
        other = chosen(MATE, keys) if "mate" in current() else ""
        if other:
            raise occupied(other)
        held, name = simple(keys)
        self.rest()
        name = name.upper() if re.fullmatch(r"f\d+", name) else name
        process = spawn([sys.executable, "-B", str(paths.ROOT / "atlas" / "grab_worker.py"), name, *held], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=runtime.clean_environment(), text=True)
        answer = process.stdout.readline().strip()
        if answer != "ready":
            process.wait()
            process.stdout.close()
            raise occupied("another program or your desktop") if answer == "taken" else ValueError("Your desktop did not accept the shortcut")
        self.process = process
        threading.Thread(target=self.listen, args=(process,), name="shortcut", daemon=True).start()

    def listen(self, process):
        with process.stdout:
            for line in process.stdout:
                if line.startswith("pressed"):
                    pressed(int(line.split()[1]))
        process.wait()

    def begin(self, keys):
        self.put(keys)

    def drop(self, keys):
        self.rest()

    def rest(self):
        process, self.process = self.process, None
        if process:
            process.kill()


WAYS = (Gnome("org.buddiesofbudgie", "budgie"), Gnome("org.gnome", "gnome|ubuntu|unity|budgie"), Cinnamon(), Plasma(), SwayKeys(sway), HyprKeys(hyprland), Grab())


def way():
    return next((item for item in WAYS if item.here()), None)


def possible():
    return way() is not None


def put(keys):
    if not KEYS.fullmatch(keys or "") or not re.search("<(Control|Alt|Super)>", keys) and not re.fullmatch(r"(<Shift>)?F\d+", keys):
        raise ValueError("Use a combination with Ctrl, Alt or Super, for example Ctrl Alt Space")
    found, old = way(), settings.get("quick_keys")
    if not found:
        return False
    if settings.get("quick") and simple(old) != simple(keys) and not hasattr(found, "replaces"):
        found.drop(old)
        try:
            found.put(keys)
        except ValueError:
            found.begin(old)
            raise
    else:
        found.put(keys)
    return True


def drop():
    found = way()
    if found:
        found.drop(settings.get("quick_keys"))


def begin():
    found = way()
    if found and settings.get("quick"):
        try:
            found.begin(settings.get("quick_keys"))
        except ValueError as error:
            log("quick", str(error))


def close():
    found = way()
    if found:
        found.rest()
