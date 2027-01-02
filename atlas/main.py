import argparse
import fcntl
import os
import re
import signal
import subprocess
import sys
import threading
import time

from . import APP_ID, NAME, VERSION, brain, hub, mcp, network, paths, plugins, routines, system, tools
from .app_calls import pickup
from .app_chats import chats
from .awake import awake
from .briefing import briefing
from .browser import browsers
from .bus import bus
from .call import calls, lines
from .channels import channels
from .engine import engine
from .events import events
from .jobs import jobs
from .lab import lab
from .library import library
from .log import background, guard, log, trace
from .mails import watches
from .office import preview
from .skills import clean as clean_skills, record as skill_record
from .server import Server
from .share import share
from .store import loads, marks, settings, store, vault
from .support import support
from .tasks import tasks
from .teach import teacher
from .tools.terminal import BACKGROUND
from .undo import clean
from .voice import voice
from .wake import wake

server = None
ended = threading.Event()


def newer():
    try:
        file = paths.ROOT / "atlas" / "__init__.py"
        if time.time() - file.stat().st_ctime < 10:
            return ""
        found = re.search(r'^VERSION = "([\w.-]+)"', file.read_text(), re.M)
    except (OSError, ValueError):
        return ""
    return found[1] if found and found[1] not in (VERSION, os.environ.get("ATLAS_TRIED")) else ""


def idle():
    if tasks.runs or engine.active or calls.view() or teacher.lesson:
        return False
    return not (any(job.state == "running" for job in list(jobs.items.values())) or any(page.alive() for page in list(browsers.items.values())) or any(process.poll() is None for process, *_ in list(BACKGROUND.values())))


def renew():
    version = newer()
    if version and version != system.newer:
        system.newer = version
        bus.emit("newer", version=version)
    if version and system.window:
        system.window.renew()


def again(*options):
    about = {**os.environ, "ATLAS_FOLDER": str(paths.ROOT), "ATLAS_TRIED": newer()}
    about.pop("PULSE_SINK", None)
    start = f"while kill -0 {os.getpid()} 2>/dev/null; do sleep 0.1; done; exec {' '.join((system.command(), *options))}"
    subprocess.Popen(["sh", "-c", start], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=about, start_new_session=True)
    os._exit(0)


def begin():
    global server
    paths.prepare()
    guard()
    crashed = (paths.DATA / "unfinished").exists()
    (paths.DATA / "unfinished").touch()
    store.open(check=crashed)
    for file in (settings, vault, marks, loads, skill_record):
        file.load()
    if settings.get("brain_view") == "solar":
        settings.set("brain_view", "nebula")
    if settings.get("desktop_token") and "desktop" not in settings.data:
        settings.set("desktop", True)
    tools.load()
    plugins.load()
    brain.shared()
    stopped = tasks.recover()
    hub.restore()
    system.notice = {"crashed": crashed, "tasks": stopped, "database": store.repaired, "files": [file.name for file in (settings, vault) if file.repaired]}
    system.watch()
    server = Server()
    server.run()
    channels.start()
    background(share.follow, name="share")
    background(clean, name="undo")
    background(beat, name="beat")
    log("main", f"{NAME} {VERSION} started")


def beat():
    from . import agent, bots
    last_minute, last_hour = time.time(), 0
    warmed = False
    while not ended.is_set():
        for work in (network.tick, engine.tick, voice.tick, tasks.tick, wake.tick, routines.tick, events.tick, mcp.servers.tick, teacher.tick, lines.tick, pickup.tick, library.tick, briefing.tick, awake.tick):
            try:
                work()
            except Exception:
                trace("beat")
        if not warmed:
            warmed = True
            first = next(iter(bots.listing()), None)
            if first and system.window and system.active:
                engine.warm(agent.model_for(first))
        if time.time() - last_minute >= 60:
            last_minute = time.time()
            if system.active or tasks.runs:
                store.count("app", NAME, 1)
            brain.daily_backup()
            renew()
        if time.time() - last_hour >= 3600:
            last_hour = time.time()
            preview.clean()
            clean_skills()
        ended.wait(3)


def finish():
    if ended.is_set():
        return
    ended.set()
    log("main", "closing")
    server.live = False
    for work in (awake.release, wake.close, share.close, teacher.cancel, pickup.close, calls.end, lines.give_back, lines.close, library.close, lab.leave, support.stop, tasks.close, watches.close, channels.close_all, chats.close, mcp.servers.close, voice.stop_reading, browsers.close, close_desktop, voice.restart, engine.shut, store.close):
        try:
            work()
        except Exception:
            trace("close")
    (paths.DATA / "unfinished").unlink(missing_ok=True)


def close_desktop():
    module = sys.modules.get("atlas.desktop")
    if module:
        module.desktop.close()


def stop(restart=False):
    def work():
        time.sleep(0.2)
        finish()
        again("--browser") if restart else os._exit(0)
    threading.Thread(target=work, daemon=True).start()


def lock():
    paths.prepare()
    handle = open(paths.DATA / "running", "a+")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return None
    return handle


def in_browser(quiet):
    begin()
    note = paths.DATA / "address"
    descriptor = os.open(note, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as handle:
        handle.write(server.address)
    if not quiet:
        show_address(server.address)
        print(f"{NAME} is running. Press Ctrl+C to stop it.")
    for name in (signal.SIGINT, signal.SIGTERM):
        signal.signal(name, lambda *_: ended.is_set() or stop())
    while True:
        time.sleep(3600)


def show_address(address):
    try:
        system.launch(address)
    except ValueError:
        print(f"Open this address in your browser: {address}")


def knock():
    try:
        from gi.repository import Gio, GLib
        link = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        name = os.environ.get("ATLAS_APP_ID") or APP_ID
        if not link.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner", GLib.Variant("(s)", (name,)), None, 0, 3000, None).unpack()[0]:
            return False
        token = os.environ.get("XDG_ACTIVATION_TOKEN") or os.environ.get("DESKTOP_STARTUP_ID") or ""
        about = {"desktop-startup-id": GLib.Variant("s", token), "activation-token": GLib.Variant("s", token)} if token else {}
        link.call_sync(name, "/" + name.replace(".", "/").replace("-", "_"), "org.gtk.Actions", "Activate", GLib.Variant("(sava{sv})", ("quick", [], about)), None, 0, 5000, None)
        return True
    except Exception as error:
        log("quick", str(error))
        return False


def run():
    options = argparse.ArgumentParser(prog="atlas", description="ATLAS, local assistants for your Linux computer")
    options.add_argument("--background", action="store_true", help="start without opening the window")
    options.add_argument("--browser", action="store_true", help="show the interface in your web browser")
    options.add_argument("--quick", action="store_true", help="open the small input field")
    options.add_argument("--version", action="version", version=f"{NAME} {VERSION}")
    chosen = options.parse_args()
    sys.dont_write_bytecode = True
    if chosen.quick and not chosen.browser and knock():
        return 0
    if not chosen.browser:
        try:
            from .window import Application
        except (ImportError, ValueError) as error:
            print(f"The window toolkit is missing ({error}). Opening the browser instead.")
            chosen.browser = True
        else:
            application = Application(chosen.background or chosen.quick, chosen.quick)
            code = application.run([])
            if application.next is not None:
                again(*application.next)
            return code
    held = lock()
    if not held:
        try:
            show_address((paths.DATA / "address").read_text() + ("&go=quick" if chosen.quick else ""))
        except OSError:
            print(f"{NAME} is already running.")
        return 0
    in_browser(chosen.background)
    return 0
