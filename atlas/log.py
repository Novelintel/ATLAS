import faulthandler
import re
import sys
import threading
import time
import traceback

from . import paths

_lock = threading.Lock()
_crash = None
SECRET = re.compile(r"(bot)\d{6,}:[\w-]{20,}|(Bearer\s+)[\w.~+/=-]{8,}|\b(hf_|xox[a-z]-|xapp-|sk-|ghp_|github_pat_)[\w-]{8,}|((?:token|key|password|secret)[\"']?\s*[=:]\s*[\"']?)[^\s\"'&,)]{6,}", re.I)


def hide(text):
    return SECRET.sub(lambda match: next((part for part in match.groups() if part), "") + "•••", str(text))


def log(area, message):
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} [{area}] {hide(message)}\n"
    with _lock:
        try:
            target = paths.LOGS / "atlas.log"
            if target.exists() and target.stat().st_size > 4_000_000:
                target.replace(paths.LOGS / "atlas.old.log")
            with open(target, "a", encoding="utf-8") as handle:
                handle.write(line)
        except OSError:
            pass


def trace(area):
    log(area, traceback.format_exc())


def fatal(kind, error, trail):
    text = "".join(traceback.format_exception(kind, error, trail))
    log("crash", text)
    print(hide(text), file=sys.stderr)


def guard():
    global _crash
    try:
        _crash = open(paths.LOGS / "crash.log", "a", encoding="utf-8")
        faulthandler.enable(_crash)
    except OSError:
        pass
    sys.excepthook = fatal
    threading.excepthook = lambda info: log("crash", f"{info.thread.name if info.thread else ''} " + "".join(traceback.format_exception(info.exc_type, info.exc_value, info.exc_traceback)))


def read(problems=False, size=60000):
    parts = []
    for name in ("atlas.old.log", "atlas.log"):
        try:
            parts.append((paths.LOGS / name).read_text("utf-8", "replace"))
        except OSError:
            pass
    text = "".join(parts)[-600000:]
    if problems:
        entries = re.split(r"(?m)^(?=\d{4}-\d\d-\d\d \d\d:\d\d:\d\d \[)", text)
        text = "".join(entry for entry in entries if "Traceback" in entry or re.match(r"\S+ \S+ \[(problem|crash|repair)\]", entry))
    return text[-size:]


def background(function, *args, name=None, **kwargs):
    def body():
        try:
            function(*args, **kwargs)
        except Exception:
            trace(name or function.__name__)
    thread = threading.Thread(target=body, name=name or function.__name__, daemon=True)
    thread.start()
    return thread
