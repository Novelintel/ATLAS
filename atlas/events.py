import fnmatch
import json
import os
import re
import time
from datetime import datetime
from pathlib import Path

from . import mails, network, paths, routines, system
from .bus import bus
from .log import log, trace
from .store import marks, store

KINDS = ("file", "mail", "battery", "drive", "online", "start")
PARTS = (".part", ".crdownload", ".download", ".tmp", ".partial", ".atlas-part", ".opdownload", ".aria2")
LIMIT = 30
POWER = Path("/sys/class/power_supply")
MOUNTS = "/proc/mounts"


def short(path):
    home = str(Path.home())
    return "~" + path[len(home):] if path == home or path.startswith(home + "/") else path


def clean(plan, bot_id=""):
    event = plan.get("event")
    if event not in KINDS:
        raise ValueError("Say in event what starts the routine: file, mail, battery, drive, online or start")
    result = {"kind": "event", "event": event}
    if plan.get("first") in (True, "true", "yes"):
        result["first"] = True
    if str(plan.get("until") or "").strip():
        end = routines.instant(plan["until"])
        if end.timestamp() < time.time():
            raise ValueError("The end is already over")
        result["until"] = end.strftime("%Y-%m-%dT%H:%M")
    if event == "mail":
        link = mails.pick(bot_id, plan.get("app"))
        result.update(app=link["id"], box=link.get("who") or link["name"], sender=mails.parts(plan.get("sender")), subject=mails.parts(plan.get("subject")))
    if event == "file":
        folder = Path(os.path.expandvars(str(plan.get("folder") or "").strip())).expanduser()
        if not str(plan.get("folder") or "").strip() or not folder.is_absolute() or not folder.is_dir():
            raise ValueError("Give an existing folder, for example ~/Downloads")
        if paths.closed(folder):
            raise ValueError("The private files of ATLAS cannot be watched")
        names = [part.strip() for part in re.split(r"[,;\s]+", str(plan.get("name") or "")) if part.strip(" *")]
        result.update(folder=str(folder), name=", ".join(part if any(mark in part for mark in "*?[") else f"*.{part.lstrip('.')}" for part in names))
    if event == "battery":
        if battery() is None:
            raise ValueError("This computer has no battery")
        result["level"] = max(5, min(95, int(plan.get("level") or 20)))
    return result


def over(plan, now=None):
    return bool(plan.get("until")) and datetime.fromisoformat(plan["until"]).timestamp() <= (now or time.time())


def describe(plan):
    return told(plan) + (", only the first time" if plan.get("first") else "") + (f", until {datetime.fromisoformat(plan['until']).strftime('%d %B %Y at %H:%M')}" if plan.get("until") else "")


def told(plan):
    event = plan["event"]
    if event == "file":
        return f"When a new file{' (' + plan['name'] + ')' if plan.get('name') else ''} arrives in {short(plan['folder'])}"
    if event == "mail":
        return f"When a new mail arrives in {plan['box']}" + (f" from {plan['sender'].replace(', ', ' or ')}" if plan["sender"] else "") + (f" with {plan['subject'].replace(', ', ' or ')} in the subject" if plan["subject"] else "")
    if event == "battery":
        return f"When the battery falls to {plan['level']} percent"
    return {"drive": "When a USB stick or drive is connected", "online": "When the internet is back", "start": "When ATLAS starts"}[event]


def battery():
    levels = []
    draining = False
    for place in POWER.glob("*") if POWER.is_dir() else ():
        try:
            if (place / "type").read_text().strip() != "Battery" or (place / "scope").exists() and (place / "scope").read_text().strip() == "Device":
                continue
            levels.append(int((place / "capacity").read_text()))
            draining = draining or (place / "status").read_text().strip() == "Discharging"
        except (OSError, ValueError):
            continue
    return (sum(levels) / len(levels), draining) if levels else None


def drives():
    found = set()
    try:
        with open(MOUNTS, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                place = re.sub(r"\\(\d{3})", lambda match: chr(int(match.group(1), 8)), line.split(" ")[1])
                if place.startswith(("/run/media/", "/media/", "/mnt/")):
                    found.add(place)
    except (OSError, IndexError):
        pass
    return found


class Events:
    def __init__(self):
        self.states = {}
        self.made = {}
        self.begun = False

    def own(self, path, bot_id="*"):
        self.made[str(path)] = (bot_id, time.time())

    def forget(self, routine_id):
        self.states.pop(routine_id, None)
        if marks.get(f"seen:{routine_id}") is not None:
            marks.set(f"seen:{routine_id}", None)

    def tick(self):
        first, self.begun = not self.begun, True
        posts = {}
        for item in store.all("routines", "enabled=1 and next_run is null"):
            if item["plan"]["kind"] != "event":
                continue
            state = self.states.setdefault(item["id"], {"waiting": [], "times": [], "sizes": {}})
            if over(item["plan"]) and not state["waiting"]:
                routines.toggle(item["id"], False)
                continue
            if item["plan"]["event"] == "mail" and not self.posted(item, posts):
                continue
            try:
                happened = getattr(self, f"look_{item['plan']['event']}")(item, state, first)
            except OSError:
                continue
            except Exception:
                trace("events")
                continue
            if happened:
                state["waiting"] += happened
            if state["waiting"]:
                self.run(item, state)
        mails.watches.follow(posts)
        old = time.time() - 3600
        for path, entry in list(self.made.items()):
            if entry[1] < old:
                self.made.pop(path, None)

    def posted(self, item, posts):
        link = mails.home(item["bot_id"], item["plan"])
        if not link:
            self.pause(item, f"{item['title']} waits for new mails, but the mail app {item['plan']['box']} is no longer connected. ATLAS paused it")
            return False
        if link["id"] != item["plan"]["app"]:
            item["plan"]["app"] = link["id"]
            store.change("routines", item["id"], plan=item["plan"])
        posts[link["id"]] = item["bot_id"]
        return True

    def pause(self, item, text):
        routines.toggle(item["id"], False)
        log("problem", text)
        bus.emit("toast", text=text, kind="error")
        system.notify("Routine paused", text)

    def run(self, item, state):
        last = store.get("tasks", item.get("last_task") or "")
        if last and last["state"] in ("running", "waiting"):
            return
        now = time.time()
        state["times"] = [moment for moment in state["times"] if now - moment < 3600]
        if len(state["times"]) >= LIMIT:
            self.pause(item, f"{item['title']} was started {LIMIT} times within an hour, so ATLAS paused it")
            return
        once = bool(item["plan"].get("first"))
        happened, state["waiting"] = state["waiting"][:1] if once else state["waiting"], []
        state["times"].append(now)
        if last:
            from .tasks import tasks
            tasks.replace(last, item["title"])
        if once:
            routines.toggle(item["id"], False)
        routines.run(item, "\n".join(happened[:50]) + (f"\nand {len(happened) - 50} more" if len(happened) > 50 else ""))
        bus.emit("routines", bot_id=item["bot_id"])

    def look_file(self, item, state, first):
        plan, key = item["plan"], f"seen:{item['id']}"
        names, sizes = {}, {}
        with os.scandir(plan["folder"]) as entries:
            for entry in entries:
                if entry.is_file() and not entry.name.startswith("."):
                    names[entry.name] = entry
        before = marks.get(key)
        if before is None:
            marks.set(key, sorted(name for name in names if not name.lower().endswith(PARTS)))
            return []
        known = set(before) & set(names)
        patterns = [part.strip().lower() for part in plan.get("name", "").split(",") if part.strip()]
        ready = []
        for name in sorted(set(names) - known):
            if name.lower().endswith(PARTS):
                continue
            path = names[name].path
            maker = self.made.get(path)
            if maker and maker[0] in ("*", item["bot_id"]) or patterns and not any(fnmatch.fnmatch(name.lower(), part) for part in patterns):
                known.add(name)
                continue
            info = names[name].stat()
            sizes[name] = (info.st_size, info.st_mtime)
            if state["sizes"].get(name) != sizes[name] or any(name + ending in names for ending in PARTS) or not info.st_size and time.time() - info.st_mtime < 60:
                continue
            known.add(name)
            ready.append(f"New file: {json.dumps(path, ensure_ascii=False)}")
        state["sizes"] = sizes
        if sorted(known) != before:
            marks.set(key, sorted(known))
        return ready

    def look_mail(self, item, state, first):
        last = store.get("tasks", item.get("last_task") or "")
        return [] if last and last["state"] in ("running", "waiting") else mails.take(item["id"])

    def look_battery(self, item, state, first):
        now = battery()
        if not now:
            return []
        level, draining = now
        if not draining or level > item["plan"]["level"] + 3:
            state["told"] = False
        if draining and level <= item["plan"]["level"] and not state.get("told"):
            state["told"] = True
            return [f"The battery is at {level:.0f} percent and not charging"]
        return []

    def look_drive(self, item, state, first):
        now, before = drives(), state.get("drives")
        state["drives"] = now
        return [f"A drive was connected. It is open at {json.dumps(place, ensure_ascii=False)}" for place in sorted(now - before)] if before is not None else []

    def look_online(self, item, state, first):
        now, before = network.online(), state.get("online")
        state["online"] = now
        return ["The internet connection is back"] if now and before is False else []

    def look_start(self, item, state, first):
        return ["ATLAS was started"] if first else []


events = Events()
