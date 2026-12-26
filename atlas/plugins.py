import importlib.util
import io
import json
import re
import shutil
import sys
import zipfile

from . import net, paths
from .log import trace
from .store import settings

loaded = {}
problems = {}


def manifest(folder):
    info = json.loads((folder / "plugin.json").read_text("utf-8"))
    return {"id": folder.name, "folder": str(folder), "name": str(info.get("name") or folder.name)[:60], "about": str(info.get("about") or "")[:300], "author": str(info.get("author") or "")[:60], "version": str(info.get("version") or "")[:20]}


def view():
    found = []
    off = settings.get("plugins_off") or []
    for folder in sorted(paths.PLUGINS.iterdir()) if paths.PLUGINS.exists() else []:
        try:
            found.append({**manifest(folder), "enabled": folder.name not in off, "problem": problems.get(folder.name, ""), "tools": loaded.get(folder.name, [])})
        except (OSError, ValueError):
            continue
    return found


def load():
    from . import tools
    for names in loaded.values():
        for name in names:
            tools.REGISTRY.pop(name, None)
    loaded.clear()
    problems.clear()
    if not settings.get("plugins"):
        return
    for item in view():
        if not item["enabled"]:
            continue
        before = dict(tools.REGISTRY)
        try:
            spec = importlib.util.spec_from_file_location(f"atlas_plugin_{re.sub(r'[^a-z0-9]', '_', item['id'].lower())}", paths.PLUGINS / item["id"] / "main.py")
            module = importlib.util.module_from_spec(spec)
            sys.dont_write_bytecode = True
            spec.loader.exec_module(module)
            for name, value in before.items():
                tools.REGISTRY[name] = value
            loaded[item["id"]] = [name for name in tools.REGISTRY if name not in before]
        except Exception as error:
            trace("plugin")
            problems[item["id"]] = f"{type(error).__name__}: {error}"[:300]
            for name in list(tools.REGISTRY):
                if name not in before:
                    del tools.REGISTRY[name]


def install(data):
    with zipfile.ZipFile(io.BytesIO(data)) as box:
        names = [entry for entry in box.infolist() if not entry.is_dir()]
        root = next((entry.filename.removesuffix("plugin.json") for entry in names if entry.filename.endswith("plugin.json") and entry.filename.count("/") <= 1), None)
        if root is None or root + "main.py" not in box.namelist():
            raise ValueError("A plugin needs the files plugin.json and main.py")
        if sum(entry.file_size for entry in names) > 60_000_000:
            raise ValueError("This plugin is too large")
        info = json.loads(box.read(root + "plugin.json"))
        folder = paths.PLUGINS / paths.safe_name(info.get("name"), "plugin").lower()
        shutil.rmtree(folder, ignore_errors=True)
        for entry in names:
            if entry.filename.startswith(root):
                target = paths.inside(folder, entry.filename.removeprefix(root))
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(box.read(entry))
    settings.set("plugins_off", sorted({*(settings.get("plugins_off") or []), folder.name}))
    load()
    return manifest(folder)


def fetch(address):
    match = re.match(r"https://github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?/?$", address.strip())
    if not match:
        raise ValueError("Give the address of a GitHub project, for example https://github.com/name/project")
    target = paths.RUNTIME / "plugin.zip"
    try:
        net.fetch(f"https://codeload.github.com/{match.group(1)}/{match.group(2)}/zip/HEAD", target)
        return install(target.read_bytes())
    finally:
        target.unlink(missing_ok=True)


def enable(identity, on):
    off = set(settings.get("plugins_off") or [])
    off.discard(identity) if on else off.add(identity)
    settings.set("plugins_off", sorted(off))
    load()


def remove(identity):
    folder = paths.inside(paths.PLUGINS, identity)
    if folder != paths.PLUGINS and folder.is_dir():
        shutil.rmtree(folder)
    load()
