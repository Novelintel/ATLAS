import hashlib
import json
import mmap
import os
import re
import struct
import threading
import time
from pathlib import Path

from . import gguf, hub, net, paths, runtime
from .jobs import jobs
from .store import store

OTHER = re.compile(r"bert|embed|rerank|clip|flux|sd3|sdxl|whisper|encoder|wan|hunyuanvideo|ltx|qwen.?image|z.?image|audio|tts", re.I)
SKIP = {"node_modules", "__pycache__", "venv", "site-packages", "proc", "sys", "lost+found", "Trash", "Steam"}
LATER = re.compile(r"-(\d{5})-of-\d{5}\.gguf$")
known = {}
last = {"time": 0, "items": []}
lock = threading.Lock()


def folders():
    home = Path.home()
    config, cache, data = (Path(os.environ.get(name) or home / fallback) for name, fallback in (("XDG_CONFIG_HOME", ".config"), ("XDG_CACHE_HOME", ".cache"), ("XDG_DATA_HOME", ".local/share")))
    chosen = []
    try:
        chosen.append(("LM Studio", json.loads((home / ".lmstudio/settings.json").read_text("utf-8")).get("downloadsFolder")))
    except (OSError, ValueError, AttributeError):
        pass
    chosen += [
        ("LM Studio", home / ".lmstudio/models"), ("LM Studio", home / ".cache/lm-studio/models"),
        ("Hugging Face", os.environ.get("HF_HUB_CACHE") or os.environ.get("HUGGINGFACE_HUB_CACHE") or Path(os.environ.get("HF_HOME") or cache / "huggingface") / "hub"),
        ("llama.cpp", os.environ.get("LLAMA_CACHE") or cache / "llama.cpp"), ("GPT4All", data / "nomic.ai/GPT4All"),
        ("Jan", data / "Jan"), ("Jan", config / "Jan"), ("Jan", home / "jan"),
    ]
    chosen += [("Flatpak app", place) for place in sorted((home / ".var/app").glob("*")) if re.search(r"jan|gpt4all|alpaca|llama|lmstudio|kobold", place.name, re.I)]
    return [(name, Path(place)) for name, place in chosen if place]


def ollama():
    home = Path.home()
    places = [os.environ.get("OLLAMA_MODELS"), home / ".ollama/models", "/usr/share/ollama/.ollama/models", "/var/lib/ollama/.ollama/models", "/var/lib/ollama/models", "/var/lib/ollama", "/var/snap/ollama/common/models", home / ".var/app/com.jeffser.Alpaca/data/.ollama/models"]
    for place in dict.fromkeys(Path(item) for item in places if item):
        try:
            listed = sorted(path for path in (place / "manifests").rglob("*") if path.is_file())
        except OSError:
            continue
        for path in listed[:300]:
            try:
                layers = json.loads(path.read_text("utf-8")).get("layers") or []
            except (OSError, ValueError, AttributeError):
                continue
            parts = {str(layer.get("mediaType", "")).rsplit(".", 1)[-1]: place / "blobs" / str(layer.get("digest", "")).replace(":", "-") for layer in layers}
            owner = "" if path.parent.parent.name in ("library", "") else f"{path.parent.parent.name}/"
            if parts.get("model"):
                yield f"{owner}{path.parent.name}:{path.name}", parts["model"], parts.get("projector")


def walk(root, depth, limit, hidden=True):
    if paths.closed(root):
        return
    try:
        entries = sorted(os.scandir(root), key=lambda entry: entry.name)
    except OSError:
        return
    for entry in entries:
        if time.time() > limit:
            return
        try:
            if entry.name.lower().endswith(".gguf"):
                if entry.is_file():
                    yield Path(entry.path)
            elif depth and entry.is_dir(follow_symlinks=False) and entry.name not in SKIP and (hidden or not entry.name.startswith(".")):
                yield from walk(entry.path, depth - 1, limit, hidden)
        except OSError:
            continue


def understands(arch):
    engine = runtime.llama_installed()
    if not engine or not arch:
        return True
    folder = runtime.llama_folder(engine["flavour"])
    for path in [*folder.rglob("libllama.so*"), engine["binary"]]:
        key = (str(path), arch)
        if key not in known:
            try:
                with open(path, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as view:
                    known[key] = view.find(b"\0" + arch.encode() + b"\0") >= 0
            except (OSError, ValueError):
                known[key] = True
        if known[key]:
            return True
    return False


def check(path):
    try:
        info = path.stat()
        key = (str(path), info.st_size, info.st_mtime)
        if key not in known:
            parts = gguf.shards(path)
            if not all(os.path.isfile(part) for part in parts):
                return None
            meta, tensors = {}, []
            for part in parts:
                more, found = gguf.scan(part)
                meta = {**more, **meta}
                tensors += found
            facts = gguf.summarise(meta, tensors)
            size = sum(os.path.getsize(part) for part in parts)
            whole = sum(item[1] for item in tensors) <= size
            chat = facts["kind"] == "model" and facts["layers"] and not OTHER.search(facts["arch"]) and not meta.get(f"{facts['arch']}.pooling_type")
            mixed = any(item[0].startswith(("v.", "mm.")) for item in tensors)
            known[key] = {"size": size, "tools": facts["tools"], "context": facts["context"], "arch": facts["arch"], "mixed": mixed} if chat and whole else {}
        return known[key] or None
    except (OSError, EOFError, ValueError, KeyError, IndexError, OverflowError, MemoryError, struct.error):
        return None


def running():
    try:
        answer = net.request("http://127.0.0.1:11434/api/tags", timeout=1)
        return [item for item in answer.get("models", []) if item.get("name")]
    except (OSError, ValueError, AttributeError):
        return []


def look(again=False):
    with lock:
        if again or time.time() - last["time"] > 120:
            last["items"], last["time"] = search(), time.time()
    taken = {os.path.realpath(model["path"]) for model in store.all("models") if model.get("path")}
    engines = {(model.get("url"), model.get("model")) for model in store.all("models") if model["kind"] == "external"}
    return [item for item in last["items"] if (os.path.realpath(item["path"]) not in taken if item["path"] else (item["url"], item["name"]) not in engines)]


def search():
    limit, seen, items = time.time() + 8, set(), []

    def add(path, source, label="", eyes=None):
        real = os.path.realpath(path)
        part = LATER.search(path.name)
        if real in seen or paths.closed(Path(real)) or part and part.group(1) != "00001" or "mmproj" in path.name.lower():
            return
        seen.add(real)
        facts = check(path)
        if not facts:
            return
        label = label or LATER.sub("", path.name).removesuffix(".gguf")
        if label.lower() in ("model", "ggml-model", "gguf"):
            label = path.parent.name
        eyes = eyes or next(iter(sorted(path.parent.glob("*mmproj*.gguf"))), None)
        problem = "Its format only works inside Ollama" if source == "Ollama" and (facts["mixed"] or not understands(facts["arch"])) else "" if understands(facts["arch"]) else "The engine of ATLAS does not know this type yet"
        items.append({"id": hashlib.sha256(real.encode()).hexdigest()[:16], "name": label, "source": source, "path": str(path), "eyes": str(eyes) if eyes and eyes.is_file() else "", "url": "", "problem": problem, **{key: facts[key] for key in ("size", "tools", "context")}})
    for label, path, eyes in ollama():
        add(path, "Ollama", label, eyes)
    for source, place in folders():
        for path in walk(place, 7, limit):
            add(path, source)
    home = Path.home()
    from .system import downloads
    for place, depth in ((downloads(), 4), (home, 4), (Path("/media") / home.name, 5), (Path("/run/media") / home.name, 5), (Path("/mnt"), 5)):
        for path in walk(place, depth, limit, hidden=False):
            add(path, "File")
    names = {item["name"] for item in items if item["source"] == "Ollama" and not item["problem"]}
    for model in running():
        if model["name"] not in names:
            items = [item for item in items if not (item["source"] == "Ollama" and item["name"] == model["name"])]
            items.append({"id": hashlib.sha256(f"ollama:{model['name']}".encode()).hexdigest()[:16], "name": model["name"], "source": "Ollama", "path": "", "eyes": "", "url": "http://127.0.0.1:11434", "problem": "", "size": model.get("size") or 0, "tools": True, "context": 0})
    return items


def use(identity):
    item = next((item for item in last["items"] if item["id"] == identity), None)
    if not item:
        raise ValueError("This model is not there anymore. Search again")
    if item["problem"]:
        raise ValueError(item["problem"])
    if item["url"]:
        return hub.add_external(f"{item['name']} (Ollama)", item["url"], model=item["name"], vision=False)
    if not os.path.isfile(item["path"]):
        raise ValueError("The file is not there anymore")
    model = hub.add_file(Path(item["path"]), item["name"], item["eyes"] or None, item["size"])
    if not runtime.llama_installed():
        jobs.start("engine", "Engine", runtime.ensure_llama)
    return model
