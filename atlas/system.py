import os
import shutil
import subprocess
import sys
import threading
from functools import wraps
from pathlib import Path

from . import APP_ID, NAME, paths, runtime
from .bus import bus
from .log import log
from .store import settings

window = None
notice = {}
newer = ""
active = True
greeted = bool(os.environ.pop("ATLAS_GREETED", ""))


def calm(work):
    @wraps(work)
    def careful(*values):
        if not window or threading.current_thread() is threading.main_thread():
            return work(*values)
        from gi.repository import GLib
        box, done = {}, threading.Event()

        def act():
            try:
                box["value"] = work(*values)
            except Exception as error:
                box["error"] = error
            done.set()
        GLib.idle_add(act)
        if not done.wait(15):
            raise ValueError("The window of ATLAS is busy. Try again in a moment")
        if "error" in box:
            raise box["error"]
        return box["value"]
    return careful


def downloads():
    try:
        found = subprocess.run(["xdg-user-dir", "DOWNLOAD"], capture_output=True, text=True, timeout=5).stdout.strip()
        if found and Path(found) != Path.home():
            return Path(found)
    except (OSError, subprocess.SubprocessError):
        pass
    return Path.home() / "Downloads"


def command():
    launcher = Path.home() / ".local/bin/atlas"
    shared = Path("/usr/bin/atlas")
    if paths.ROOT == Path("/opt/ATLAS") and shared.exists():
        launcher = shared
    return f'"{launcher}"' if launcher.exists() else f'{sys.executable} -B "{paths.ROOT / "atlas.py"}"'


def autostart(on):
    target = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "autostart" / f"{APP_ID}.desktop"
    if on:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(f"[Desktop Entry]\nType=Application\nName={NAME}\nExec={command()} --background\nIcon={APP_ID}\nX-GNOME-Autostart-enabled=true\n")
    else:
        target.unlink(missing_ok=True)


def launch(target):
    for opener in (["xdg-open"], ["gio", "open"], ["kde-open"], ["exo-open"]):
        if shutil.which(opener[0]):
            subprocess.Popen([*opener, str(target)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=runtime.clean_environment(), start_new_session=True)
            return
    raise ValueError("This needs the package xdg-utils. Install it with your package manager")


def reveal(path):
    address = Path(path).as_uri()
    try:
        from gi.repository import Gio, GLib
        link = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        link.call_sync("org.freedesktop.FileManager1", "/org/freedesktop/FileManager1", "org.freedesktop.FileManager1", "ShowItems", GLib.Variant("(ass)", ([address], "")), None, Gio.DBusCallFlags.NONE, 6000, None)
    except Exception as error:
        log("reveal", str(error))
        launch(Path(path).parent)


def locked():
    from gi.repository import Gio, GLib
    for name in ("org.gnome.ScreenSaver", "org.freedesktop.ScreenSaver", "org.cinnamon.ScreenSaver", "org.mate.ScreenSaver"):
        try:
            if Gio.bus_get_sync(Gio.BusType.SESSION, None).call_sync(name, "/" + name.replace(".", "/"), name, "GetActive", None, None, Gio.DBusCallFlags.NO_AUTO_START, 1500, None).unpack()[0]:
                return True
        except GLib.Error:
            pass
    return False


def notify(title, text, chat_id=""):
    if not settings.get("notify"):
        return
    text = " ".join(str(text).split())[:220]
    if window:
        window.notify(title, text, chat_id)
    elif shutil.which("notify-send"):
        subprocess.Popen(["notify-send", "-a", NAME, "-i", APP_ID, title, text], env=runtime.clean_environment(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        log("notify", title)


def watch():
    def finished(event):
        task = event["task"]
        if active or task.get("part"):
            return
        verb = "is done" if event["type"] == "finished" else "needs you: a task failed"
        notify(f"{event['bot']['name']} {verb}", f"{task['title']}. {event.get('text') or ''}", task["chat_id"])

    def asks(event):
        if not active:
            view = event["approval"]
            notify(f"{view['bot']} asks for permission", view["summary"], view["chat_id"])

    def rings(event):
        notify(f"{event['ring']['bot']} is calling you", event["ring"]["reason"], event["ring"]["chat_id"])
        if window:
            window.show()

    def answered(event):
        message = event["message"]
        if active or message["role"] != "assistant" or message.get("calls") or message.get("about") or not message.get("content"):
            return
        from . import bots
        from .store import store
        from .tasks import tasks
        chat = store.get("chats", event["chat_id"]) or {}
        run = tasks.running(event["chat_id"])
        if chat.get("kind") in ("chat", "group") and not (run and run.task_id):
            notify(bots.get(message.get("who") or chat["bot_id"])["name"], message["content"], chat["id"])
    bus.on("finished", finished)
    bus.on("failed", finished)
    bus.on("approval", asks)
    bus.on("ring", rings)
    bus.on("message", answered)


def close(keep):
    if window:
        window.finish(keep)
    elif not keep:
        from .main import stop
        stop()


def restart():
    if window:
        window.restart()
    else:
        from .main import stop
        stop(True)
