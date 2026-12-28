import glob
import json
import os
import socket
import struct
import threading
import time
from pathlib import Path

from .log import log
from .store import new_id


def current():
    return os.environ.get("XDG_CURRENT_DESKTOP", "").lower()


def folder():
    return os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"


def newest(pattern):
    return max(glob.glob(pattern), key=os.path.getmtime, default="")


def dialled(path, patience=3):
    link = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        link.settimeout(patience)
        link.connect(path)
    except OSError:
        link.close()
        raise
    return link


class Sway:
    MAGIC = b"i3-ipc"

    def path(self):
        path = os.environ.get("SWAYSOCK") or ""
        return path if os.path.exists(path) else newest(f"{folder()}/sway-ipc.{os.getuid()}.*.sock")

    def here(self):
        return bool("sway" in current() or os.environ.get("SWAYSOCK")) and bool(self.path())

    def write(self, link, kind, words=""):
        data = words.encode()
        link.sendall(self.MAGIC + struct.pack("=II", len(data), kind) + data)

    def read(self, link):
        def exactly(size):
            data = b""
            while len(data) < size:
                part = link.recv(size - len(data))
                if not part:
                    raise OSError("Sway closed the connection")
                data += part
            return data
        size, kind = struct.unpack("=II", exactly(14)[6:])
        return kind, json.loads(exactly(size))

    def ask(self, kind, words=""):
        with dialled(self.path()) as link:
            self.write(link, kind, words)
            return self.read(link)[1]

    def do(self, words):
        for answer in self.ask(0, words):
            if not answer.get("success"):
                raise OSError(answer.get("error") or f"Sway refused: {words}")

    def outputs(self):
        return [{"name": item["name"], "focused": item.get("focused", False), "area": tuple(item["rect"][key] for key in ("x", "y", "width", "height"))} for item in self.ask(3) if item.get("active")]

    def listen(self, again, ended):
        while not ended.is_set():
            try:
                with dialled(self.path()) as link:
                    self.write(link, 2, '["workspace"]')
                    link.settimeout(None)
                    while not ended.is_set():
                        if self.read(link)[1].get("change") == "reload":
                            again()
            except (OSError, ValueError):
                ended.wait(5)


class Hyprland:
    def path(self, name=".socket.sock"):
        mark = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE") or ""
        path = f"{folder()}/hypr/{mark}/{name}"
        return path if mark and os.path.exists(path) else newest(f"{folder()}/hypr/*/{name}")

    def here(self):
        return bool("hyprland" in current() or os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")) and bool(self.path())

    def ask(self, words):
        with dialled(self.path()) as link:
            link.sendall(words.encode())
            parts = []
            while part := link.recv(65536):
                parts.append(part)
        return b"".join(parts).decode("utf-8", "replace")

    def look(self, what):
        return json.loads(self.ask("j/" + what))

    def do(self, words):
        answer = self.ask(words).strip()
        if answer != "ok":
            raise OSError(answer or f"Hyprland refused: {words}")

    def outputs(self):
        found = []
        for item in self.look("monitors"):
            width, height = (item["height"], item["width"]) if item.get("transform", 0) & 1 else (item["width"], item["height"])
            found.append({"name": item["name"], "focused": item.get("focused", False), "area": (item["x"], item["y"], round(width / item["scale"]), round(height / item["scale"])), "reserved": item.get("reserved") or [0] * 4, "workspace": item["activeWorkspace"]["id"]})
        return found

    def listen(self, again, ended):
        while not ended.is_set():
            try:
                with dialled(self.path(".socket2.sock")) as link:
                    link.settimeout(None)
                    while not ended.is_set():
                        part = link.recv(65536)
                        if not part:
                            raise OSError("Hyprland closed the connection")
                        if b"configreloaded>>" in part:
                            again()
            except OSError:
                ended.wait(5)


class KWin:
    NAME, PLACE = "org.kde.KWin", "/Scripting"
    ANSWER = '<node><interface name="org.atlas.Answer"><method name="take"><arg type="s" direction="in"/></method></interface></node>'

    def __init__(self):
        self.lock = threading.Lock()
        self.bus = None

    def here(self):
        return "kde" in current().split(":")

    def begin(self):
        from gi.repository import Gio, GLib
        self.Gio, self.GLib = Gio, GLib
        self.context = GLib.MainContext.new()
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)

    def call(self, path, interface, method, signature="", *values):
        return self.bus.call_sync(self.NAME, path, interface, method, self.GLib.Variant(signature, values) if signature else None, None, self.Gio.DBusCallFlags.NONE, 5000, None).unpack()

    def ask(self, script, patience=4):
        with self.lock:
            if not self.bus:
                self.begin()
            box, name = [], "atlas" + new_id()
            place, file = f"/org/atlas/{name}", Path(folder()) / f"{name}.js"
            file.write_text(f"const answer = value => callDBus({json.dumps(self.bus.get_unique_name())}, {json.dumps(place)}, 'org.atlas.Answer', 'take', JSON.stringify(value));\ntry {{ answer({{ good: (() => {{ {script} }})() ?? null }}); }} catch (error) {{ answer({{ bad: String(error) }}); }}\n")
            self.context.push_thread_default()
            try:
                def told(connection, sender, path, interface, method, values, invocation):
                    box.append(json.loads(values.unpack()[0]))
                    invocation.return_value(None)
                held = self.bus.register_object(place, self.Gio.DBusNodeInfo.new_for_xml(self.ANSWER).interfaces[0], told, None, None)
                try:
                    number = self.call(self.PLACE, "org.kde.kwin.Scripting", "loadScript", "(ss)", str(file), name)[0]
                    if number < 0:
                        raise OSError("KWin did not accept the request")
                    try:
                        self.run(number)
                        until = time.time() + patience
                        while not box and time.time() < until:
                            self.context.iteration(False)
                            time.sleep(0.003)
                    finally:
                        self.call(self.PLACE, "org.kde.kwin.Scripting", "unloadScript", "(s)", name)
                finally:
                    self.bus.unregister_object(held)
            except self.GLib.Error as error:
                raise OSError(error.message) from error
            finally:
                self.context.pop_thread_default()
                file.unlink(missing_ok=True)
        if not box:
            raise OSError("KWin did not answer")
        if "bad" in box[0]:
            raise OSError(box[0]["bad"])
        return box[0]["good"]

    def run(self, number):
        try:
            self.call(f"/Scripting/Script{number}", "org.kde.kwin.Script", "run")
        except self.GLib.Error:
            self.call(f"/{number}", "org.kde.kwin.Script", "run")


sway, hyprland, kwin = Sway(), Hyprland(), KWin()


def output():
    for one in (sway, hyprland):
        if one.here():
            try:
                return next((item["name"] for item in one.outputs() if item["focused"]), "")
            except (OSError, ValueError, KeyError) as error:
                log("desktop", str(error))
    return ""
