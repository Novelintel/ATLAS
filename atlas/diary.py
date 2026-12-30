import re
import time
from datetime import date, datetime, timedelta

from . import brain
from .routines import weekday

TITLE, KEPT, MOST = "Daily summary", 90, 60
HEAD = re.compile(r"## (\d{4}-\d{2}-\d{2})")


def read(home):
    found, day = {"": []}, ""
    for line in (home.find(TITLE, "Logs") or {"body": ""})["body"].splitlines():
        head = HEAD.match(line)
        if head:
            day = head[1]
            found.setdefault(day, [])
        elif line.strip():
            found[day].append(line)
    return found


def add(home, text, old=""):
    text = " ".join(str(text).split())[:300]
    if not text:
        return old
    with brain.Brain.lock:
        days = read(home)
        today = time.strftime("%Y-%m-%d")
        place = next((day for day, lines in days.items() if old and old in lines), today)
        lines = days.setdefault(place, [])
        sign = f"{home.bot['name']}: " if home.bot else ""
        line = f"- {old[2:7] if old else time.strftime('%H:%M')} {sign}{text}"
        days[place] = ([line if item == old else item for item in lines] if old in lines else [item for item in lines if item[8:] != line[8:]] + [line])[-MOST:]
        lead = days.pop("")
        parts = ["\n".join(lead)] if lead else []
        parts += [f"## {day} {datetime.fromisoformat(day).strftime('%A')}\n" + "\n".join(days[day]) for day in sorted(days, reverse=True)[:KEPT] if days[day]]
        home.save("Logs", TITLE, "\n\n".join(parts), by="atlas")
    return line


def which(text):
    words, today = " ".join(str(text or "").lower().replace(",", " ").split()), date.today()
    if words in ("", "today", "now", "this day"):
        return today
    if words == "yesterday":
        return today - timedelta(days=1)
    if words == "the day before yesterday" or words == "day before yesterday":
        return today - timedelta(days=2)
    ago = re.fullmatch(r"(\d+) days? ago", words)
    if ago:
        return today - timedelta(days=min(3650, int(ago[1])))
    for form in ("%Y-%m-%d", "%d.%m.%Y", "%d %B %Y", "%B %d %Y"):
        try:
            return datetime.strptime(words, form).date()
        except ValueError:
            continue
    found = weekday(words.removeprefix("last ").removeprefix("on "))
    if found < 0:
        raise ValueError("Give the day as today, yesterday, a weekday or a date like 2026-01-31")
    return today - timedelta(days=(today.weekday() - found) % 7 or 7)


def lines_of(home, day):
    found = read(home).get(day)
    if found:
        return found
    return [line for line in (home.find(day, "Logs") or {"body": ""})["body"].splitlines() if line.startswith("- ") and "Problem while" not in line][-40:]


def tell(home, day):
    day, parts = str(day), []
    for layer in home.layers():
        lines = lines_of(layer, day)
        if layer.key.startswith("group:") and home.key != layer.key:
            lines = [line for line in lines if line[8:].startswith(f"{home.name}: ")]
        if lines:
            parts.append((f"In the group {layer.name}:\n" if layer.key.startswith("group:") else "") + "\n".join(lines))
    name = datetime.fromisoformat(day).strftime("%A, %d %B %Y")
    return f"{name}:\n" + ("\n\n".join(parts) or "Nothing is noted for this day")
