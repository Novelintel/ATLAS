import threading
import time
from datetime import datetime, timedelta

from . import bots, connectors, network
from .log import log

KEEP, AGAIN = 180, 45
lock = threading.Lock()
kept = {}


def moment(value):
    if value.get("dateTime"):
        return datetime.fromisoformat(value["dateTime"].replace("Z", "+00:00")).timestamp()
    return datetime.fromisoformat(value["date"]).timestamp()


def read(bot, link, start, end):
    found = []
    answer = connectors.act(bot, link["id"], "events", {"timeMin": start.astimezone().isoformat(), "timeMax": end.astimezone().isoformat(), "singleEvents": True, "orderBy": "startTime", "maxResults": 50})
    for item in answer.get("items") or []:
        try:
            first, last = moment(item["start"]), moment(item["end"])
        except (KeyError, TypeError, ValueError):
            continue
        refused = any(guest.get("self") and guest.get("responseStatus") == "declined" for guest in item.get("attendees") or [])
        if item.get("status") == "cancelled" or refused or last < start.timestamp() or first >= end.timestamp() or last == start.timestamp() and first < last:
            continue
        address = str(item.get("htmlLink") or "")
        found.append({
            "key": f"{item.get('iCalUID') or item.get('id')}:{int(first)}", "title": " ".join(str(item.get("summary") or "No title").split())[:200], "start": first, "end": last,
            "whole": "date" in item["start"] or first <= start.timestamp() and last >= end.timestamp(), "place": " ".join(str(item.get("location") or "").split())[:200], "link": address if address.startswith("https://") else "",
        })
    return found


def today():
    start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    links = [(bot, link) for bot in bots.listing() for link in bot.get("apps") or [] if link.get("app") == "gcalendar"]
    if not links:
        return {"linked": False, "items": [], "problem": ""}
    found, problem = {}, ""
    with lock:
        for key in [key for key in kept if key not in {(link["id"], start) for _, link in links}]:
            del kept[key]
        for bot, link in links:
            key = (link["id"], start)
            until, items, trouble = kept.get(key) or (0, [], "")
            if until < time.time():
                try:
                    items, trouble = read(bot, link, start, start + timedelta(days=1)), ""
                except Exception as error:
                    trouble = "This computer is offline, so the calendar could not be read" if not network.online() else f"{link['name']} could not be read: {str(error)[:200]}"
                    log("agenda", f"the calendar could not be read: {type(error).__name__}")
                kept[key] = (time.time() + (AGAIN if trouble else KEEP), items, trouble)
            problem = problem or trouble
            for item in items:
                found.setdefault(item["key"], item)
    return {"linked": True, "items": sorted(found.values(), key=lambda item: (not item["whole"], item["start"], item["title"])), "problem": problem}
