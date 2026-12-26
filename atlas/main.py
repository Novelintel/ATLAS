import argparse
import fcntl
import os
import signal
import sys
import threading
import time

from . import NAME, VERSION, brain, hub, network, paths, plugins, routines, system, tools
from .browser import browsers
from .call import calls, lines
from .channels import channels
from .engine import engine
from .lab import lab
from .log import background, guard, log, trace
from .server import Server
from .store import loads, marks, settings, store, vault
from .tasks import tasks
from .voice import voice

server = None
ended = threading.Event()


def begin():
    global server
    paths.prepare()
    guard()
    crashed = (paths.DATA / "unfinished").exists()
    (paths.DATA / "unfinished").touch()
    store.open(check=crashed)
    for file in (settings, vault, marks, loads):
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
    background(beat, name="beat")
    log("main", f"{NAME} {VERSION} started")


def beat():
    from . import agent, bots
    last_minute = time.time()
    warmed = False
    while not ended.is_set():
        for work in (network.tick, engine.tick, voice.tick, tasks.tick, routines.tick, lines.tick):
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
        ended.wait(3)


def finish():
    if ended.is_set():
        return
    ended.set()
    log("main", "closing")
    server.live = False
    for work in (calls.end, lines.close, lab.leave, tasks.close, channels.close_all, voice.stop_reading, browsers.close, close_desktop, voice.restart, engine.shut, store.close):
        try:
            work()
        except Exception:
            trace("close")
    (paths.DATA / "unfinished").unlink(missing_ok=True)


def close_desktop():
    module = sys.modules.get("atlas.desktop")
    if module:
        module.desktop.release()


def stop():
    threading.Thread(target=lambda: (time.sleep(0.2), finish(), os._exit(0)), daemon=True).start()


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


def run():
    options = argparse.ArgumentParser(prog="atlas", description="ATLAS, local assistants for your Linux computer")
    options.add_argument("--background", action="store_true", help="start without opening the window")
    options.add_argument("--browser", action="store_true", help="show the interface in your web browser")
    options.add_argument("--version", action="version", version=f"{NAME} {VERSION}")
    chosen = options.parse_args()
    sys.dont_write_bytecode = True
    if not chosen.browser:
        try:
            from .window import Application
        except (ImportError, ValueError) as error:
            print(f"The window toolkit is missing ({error}). Opening the browser instead.")
            chosen.browser = True
        else:
            return Application(chosen.background).run([])
    held = lock()
    if not held:
        try:
            show_address((paths.DATA / "address").read_text())
        except OSError:
            print(f"{NAME} is already running.")
        return 0
    in_browser(chosen.background)
    return 0
