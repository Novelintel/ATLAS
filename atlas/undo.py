import hashlib
import os
import shutil
import subprocess
import time
import urllib.parse
from pathlib import Path

from . import code, paths, runtime
from .bus import bus
from .events import events
from .log import trace
from .store import new_id, store

LIMIT = 200_000_000
TOTAL = 2_000_000_000
DAYS = 14
WORDS = {"create": "Created", "change": "Changed", "move": "Moved", "rename": "Renamed", "delete": "Deleted"}

taken = {}


class Changed(ValueError):
    pass


def folder():
    place = paths.DATA / "undo"
    place.mkdir(mode=0o700, exist_ok=True)
    return place


def print_of(path):
    path = Path(path)
    try:
        if path.is_dir():
            return "folder"
        if not path.is_file():
            return "special" if path.exists() else ""
        if path.stat().st_size > LIMIT:
            return f"size:{path.stat().st_size}"
        total = hashlib.sha256()
        with open(path, "rb") as handle:
            while block := handle.read(1 << 20):
                total.update(block)
        return total.hexdigest()
    except OSError:
        return ""


def before(target):
    target = Path(os.path.realpath(target))
    change = {"kind": "change" if target.exists() else "create", "path": str(target), "copy": "", "lost": ""}
    if change["kind"] == "change":
        if target.stat().st_size > LIMIT:
            change["lost"] = "This file is too large to keep a copy"
        else:
            change["copy"] = new_id()
            shutil.copy2(target, folder() / change["copy"])
    else:
        change["made"] = missing(target.parent)
    return change


def missing(place):
    found = []
    while not place.exists() and place != place.parent:
        found.append(str(place))
        place = place.parent
    return found


def after(run, change):
    change["now"] = print_of(change["path"])
    return keep(run, change)


def drop(change):
    if change.get("copy"):
        (folder() / change["copy"]).unlink(missing_ok=True)


def moved(run, source, target, made):
    source, target = Path(source), Path(target)
    keep(run, {"kind": "rename" if source.parent == target.parent else "move", "path": str(target), "origin": str(source), "made": made, "now": print_of(target)})


def deleted(run, target):
    keep(run, {"kind": "delete", "path": str(target), "trash": in_trash(target)})


def keep(run, change):
    events.own(change["path"], run.bot["id"])
    try:
        return store.put("changes", {**change, "chat_id": run.chat_id, "bot_id": run.bot["id"], "turn": run.turn, "state": "done"})
    except Exception:
        trace("undo")


def trashes(target):
    yield Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "Trash", None
    yield Path.home() / ".local/share/Trash", None
    place = Path(target).parent
    while not os.path.ismount(place) and place != place.parent:
        place = place.parent
    for name in (f".Trash-{os.getuid()}", f".Trash/{os.getuid()}"):
        yield place / name, place


def in_trash(target):
    best, found = 0, ""
    for trash, top in trashes(target):
        for note in (trash / "info").glob("*.trashinfo") if (trash / "info").is_dir() else ():
            try:
                named = next((line[5:].strip() for line in note.read_text("utf-8", "replace").splitlines() if line.startswith("Path=")), "")
                named = urllib.parse.unquote(named)
                item = trash / "files" / note.name.removesuffix(".trashinfo")
                if os.path.normpath((top or Path("/")) / named) == str(target) and os.path.lexists(item) and note.stat().st_mtime >= best:
                    best, found = note.stat().st_mtime, str(item)
            except OSError:
                continue
    return found


def to_trash(path):
    result = subprocess.run(["gio", "trash", str(path)], capture_output=True, text=True, timeout=60, env=runtime.clean_environment())
    if result.returncode:
        raise ValueError(f"{Path(path).name} could not be moved to the trash. This folder may not have one")


def aside(path):
    try:
        to_trash(path)
    except (ValueError, OSError, subprocess.SubprocessError):
        spare = folder() / f"aside-{new_id()}"
        shutil.move(str(path), str(spare))
        os.utime(spare)


def described(change):
    path = Path(change["path"])
    text = f"{WORDS[change['kind']]} {path.name}"
    if change["kind"] == "rename":
        text = f"Renamed {Path(change['origin']).name} to {path.name}"
    elif change["kind"] == "move":
        text = f"Moved {path.name} from {Path(change['origin']).parent.name or '/'} to {path.parent.name or '/'}"
    return text


def view(change):
    return {"id": change["id"], "turn": change["turn"], "kind": change["kind"], "text": described(change), "path": change["path"], "origin": change.get("origin", ""), "state": change["state"], "lost": change.get("lost", ""), "created": change["created"], "bot_id": change["bot_id"], "chat_id": change["chat_id"]}


def of_turn(turn):
    return store.all("changes", "turn=?", (turn,), "created")


def latest(limit=60, chat_id="", bot_id=""):
    where, values = ("chat_id=?", (chat_id,)) if chat_id else ("bot_id=?", (bot_id,)) if bot_id else ("1", ())
    return store.all("changes", where, values, "created desc", limit)


def blocked(change):
    path = Path(change["path"])
    if change["kind"] == "delete":
        return f"{path.name} exists again" if os.path.lexists(path) else ""
    if not os.path.lexists(path):
        return "" if change["kind"] == "change" else f"{path.name} is not there anymore"
    if change["kind"] in ("move", "rename"):
        return ""
    return f"{path.name} was changed after that" if print_of(path) != change["now"] else ""


def back(change, force=False):
    if change["state"] != "done":
        return
    if change.get("lost"):
        raise ValueError(change["lost"])
    path, kind = Path(change["path"]), change["kind"]
    reason = blocked(change)
    for place in (change["path"], change.get("origin")):
        if place:
            events.own(place)
    if kind == "delete":
        if reason:
            raise ValueError(reason)
        item = Path(change.get("trash") or in_trash(path) or "/nonexistent")
        if not os.path.lexists(item):
            raise ValueError(f"{path.name} is not in the trash anymore")
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(item), str(path))
        (item.parent.parent / "info" / (item.name + ".trashinfo")).unlink(missing_ok=True)
    elif kind in ("move", "rename"):
        origin = Path(change["origin"])
        if reason:
            raise ValueError(reason)
        if os.path.lexists(origin) and not (origin.exists() and origin.samefile(path)):
            raise ValueError(f"There is another {origin.name} at the old place")
        origin.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(path), str(origin))
        tidy(change)
    else:
        if reason and not force:
            raise Changed(reason)
        if kind == "create":
            if path.exists():
                aside(path)
            tidy(change)
        else:
            copy = folder() / change["copy"]
            if not copy.is_file():
                raise ValueError(f"The old version of {path.name} is not stored anymore")
            if reason and path.exists():
                aside(path)
            path.parent.mkdir(parents=True, exist_ok=True)
            fresh = path.with_name(path.name + ".atlas-part")
            shutil.copy2(copy, fresh)
            os.replace(fresh, path)
            copy.unlink()
    store.change("changes", change["id"], state="undone")


def versions(turn):
    found = {}
    for change in of_turn(turn):
        if change["state"] != "done" or change.get("lost"):
            continue
        path, kind = change["path"], change["kind"]
        if kind in ("create", "change"):
            found.setdefault(path, change)
        elif kind in ("move", "rename") and change["origin"] in found:
            found[path] = found.pop(change["origin"])
        elif kind == "delete":
            found.pop(path, None)
    return found


def both(path, first):
    old = "" if first["kind"] == "create" else code.text_of(folder() / first["copy"])
    return old, code.text_of(path)


def compare(turn):
    files = []
    for path, first in versions(turn).items():
        old, new = both(path, first)
        if old is None or new is None or old == new:
            continue
        parts = code.hunks(old, new)
        rows = [row for part in parts for row in part["rows"]]
        files.append({"path": path, "name": Path(path).name, "fresh": first["kind"] == "create", "mark": print_of(path), "added": sum(row[0] == "+" for row in rows), "removed": sum(row[0] == "-" for row in rows), "parts": parts})
    return files


def part(turn, path, number, mark):
    first = versions(turn).get(path)
    old, new = both(path, first) if first else (None, None)
    if old is None or new is None or print_of(path) != mark:
        raise ValueError("The file has changed in the meantime. Open the changes again")
    how = code.format_of(path, folder() / (first["copy"] or "-"))
    put(turn, path, code.without(old, new, int(number)), how)
    token = new_id()
    while len(taken) > 20:
        taken.pop(next(iter(taken)))
    taken[token] = (turn, path, new, how, print_of(path))
    return token


def again(token):
    turn, path, text, how, mark = taken.pop(token, (None,) * 5)
    if not path or print_of(path) != mark:
        raise ValueError("The file has changed in the meantime")
    put(turn, path, text, how)


def put(turn, path, text, how):
    events.own(path)
    code.store(path, text, how)
    last = [change for change in of_turn(turn) if change["path"] == path and change["state"] == "done"][-1]
    store.change("changes", last["id"], now=print_of(path))
    bus.emit("changes")


def tidy(change):
    for place in change.get("made") or []:
        try:
            os.rmdir(place)
        except OSError:
            return


def back_all(changes, force=False):
    done, problems, asks = [], [], []
    for change in sorted(changes, key=lambda item: item["created"], reverse=True):
        if change["state"] != "done":
            continue
        try:
            back(change, force)
            done.append(described(change))
        except Changed as error:
            asks.append(str(error))
        except (ValueError, OSError) as error:
            problems.append(str(error))
    bus.emit("changes")
    return {"done": done, "problems": problems, "asks": asks}


def clean():
    old = time.time() - DAYS * 86400
    for change in store.all("changes", "created<?", (old,)):
        drop(change)
    store.delete("changes", "created<?", (old,))
    known = {change.get("copy") for change in store.all("changes")}
    size = 0
    for file in sorted(folder().iterdir(), key=lambda item: item.stat().st_mtime, reverse=True):
        size += file.stat().st_size
        age = time.time() - file.stat().st_mtime
        if size > TOTAL or age > (DAYS * 86400 if file.name.startswith("aside-") else 3600) and file.name not in known:
            shutil.rmtree(file) if file.is_dir() else file.unlink(missing_ok=True)
