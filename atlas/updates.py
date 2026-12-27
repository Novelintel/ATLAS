import re
import shutil
import subprocess
import sys

from . import browser, hub, network, paths, runtime
from .bus import bus
from .jobs import jobs
from .store import settings, store

PACKAGES = {
    "gtk3": "the window", "webkit2gtk": "the window", "python-gobject": "the window and the desktop", "at-spi2": "reading other programs", "gstreamer": "seeing the screen", "gstreamer-pipewire": "seeing the screen",
    "gstreamer-plugins-good": "sound in chats", "python-pillow": "pictures", "python-cryptography": "keys and the lab", "openssl-3-library": "the lab",
}
kept = {}


def text_of(command, seconds=8):
    try:
        result = subprocess.run([str(part) for part in command], capture_output=True, text=True, timeout=seconds, env=runtime.clean_environment())
    except (OSError, subprocess.SubprocessError):
        return ""
    return (result.stdout or result.stderr).strip()


def packages(again=False):
    if again or "packages" not in kept:
        kept["packages"] = text_of([sys.executable, "-B", paths.ROOT / "assets" / "check.py"], 30).split()
    return kept["packages"]


def browser_version():
    name = browser.available(settings.get("last_bot"))
    if not name:
        return "", ""
    if name not in kept:
        known = re.search(r"\d+(?:\.\d+)+", text_of([name, "--version"], 20)) if shutil.which(name) else None
        kept[name] = known.group() if known else ""
    return name, kept[name]


def busy(*keys):
    return any(jobs.items.get(key) and jobs.items[key].state == "running" for key in keys)


def entry(identity, name, about, have, need, state, **more):
    return {"id": identity, "name": name, "about": about, "have": have, "need": need, "state": state, **more}


def parts():
    engine, latest = runtime.llama_installed(), settings.get("engine_latest") or ""
    need = runtime.LLAMA[1]
    state = "missing" if not engine else "old" if runtime.build(engine["tag"]) < runtime.build(need) else "ok"
    local = any(model["kind"] == "local" for model in store.all("models"))
    found = [entry("engine", "Chat engine", "llama.cpp, runs the language models", engine["tag"] if engine else "", need, state if engine or local else "unused", busy=busy("engine"), newer=latest if engine and runtime.build(latest) > runtime.build(engine["tag"]) else "")]
    image, need = runtime.diffusion_version(), runtime.DIFFUSION[1]
    found.append(entry("image", "Image engine", "stable-diffusion.cpp, creates pictures and videos", image, need, "ok" if image == need else "old" if image else "unused", busy=busy("image-engine", *(key for key in jobs.items if key.startswith("studio:")))))
    from . import voice
    speech, ready = runtime.speech_version(), voice.status()["ready"]
    found.append(entry("speech", "Speech engine", "sherpa-onnx with its voices, for dictation and calls", speech, runtime.SPEECH_VERSION, "unused" if not speech else "ok" if speech == runtime.SPEECH_VERSION and ready else "old", busy=busy("voice")))
    return found


def view(again=False):
    if again:
        kept.clear()
    found = parts()
    name, version = browser_version()
    found.append(entry("browser", f"Browser for bots{f': {name.capitalize()}' if name else ''}", "Kept up to date by your system" if name else "Install Firefox, Chromium, Chrome, Brave or Edge, so that bots can use websites", version, "", "ok" if name else "missing", system=True))
    lost = packages()
    about = "Missing: " + ", ".join(f"{item} for {PACKAGES.get(item, 'some features')}" for item in lost) if lost else "Everything from your system is there. It is kept up to date by your system"
    found.append(entry("packages", "System packages", about, "", "", "missing" if lost else "ok", system=True, command=f'sh "{paths.ROOT / "install.sh"}"' if lost else ""))
    return {"parts": found, "models": [{"id": model["id"], "name": model["name"], "update": model.get("update") or 0, "known": bool(model.get("repo"))} for model in store.all("models") if model["kind"] == "local"], "online": network.online()}


def waiting():
    return sum(1 for item in parts() if item["state"] in ("old", "missing") and not item["busy"])


def check():
    if not network.online():
        raise ValueError("This computer is offline")
    hub.check_updates()
    return view(True)


def install(identity):
    if identity == "engine":
        return runtime.renew_engine(False)
    if identity == "image":
        def work(job):
            runtime.ensure_diffusion(job, True)
            bus.emit("models")
        return jobs.start("image-engine", "Image engine", work)
    if identity == "speech":
        from . import voice
        return voice.install()
    raise ValueError("This part is updated by your system")
