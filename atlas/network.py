import time

from .bus import bus
from .log import log

FEATURES = [
    {"need": "never", "name": "Chat, tasks and routines", "about": "Bots think on this computer"},
    {"need": "never", "name": "Files, terminal and desktop apps", "about": "Unless the app itself goes online"},
    {"need": "never", "name": "Second Brains", "about": "Search, backups, export and import"},
    {"need": "never", "name": "Hardware, usage and settings", "about": ""},
    {"need": "once", "name": "Chat models", "about": "Download, then offline", "ready": "models"},
    {"need": "once", "name": "Dictation, calls and reading aloud", "about": "Download, then offline", "ready": "voice"},
    {"need": "once", "name": "Wake word", "about": "Download, then offline", "ready": "wake"},
    {"need": "once", "name": "Pictures and videos", "about": "Download, then offline", "ready": "studio"},
    {"need": "always", "name": "Finding, downloading and updating models", "about": "Hugging Face and GitHub"},
    {"need": "always", "name": "Web search and websites", "about": "DuckDuckGo, Startpage, Bing and Wikipedia, or your own search page. Also signing in on websites"},
    {"need": "always", "name": "Online models", "about": "Only if you added one. Without internet a local model goes on"},
    {"need": "always", "name": "Connected apps", "about": "Except SQLite and apps in your own network"},
    {"need": "always", "name": "Messaging apps", "about": "Telegram, Discord, Slack, Matrix, SMS, iMessage, email and chat websites"},
    {"need": "always", "name": "Community plugins from GitHub", "about": "Adding from a file works offline"},
    {"need": "network", "name": "Lab", "about": "Your own network is enough for friends nearby"},
    {"need": "network", "name": "MCP servers", "about": "Offline if the server works without internet"},
    {"need": "network", "name": "Other engines", "about": "Offline if they run on this computer"},
]

_state = {"online": None, "checked": 0}


def _routes():
    try:
        with open("/proc/net/route", encoding="ascii") as handle:
            for line in handle.readlines()[1:]:
                parts = line.split()
                if len(parts) > 7 and parts[1] == "00000000" and parts[7] == "00000000" and int(parts[3], 16) & 1:
                    return True
    except (OSError, ValueError):
        pass
    try:
        with open("/proc/net/ipv6_route", encoding="ascii") as handle:
            for line in handle:
                parts = line.split()
                if len(parts) > 9 and set(parts[0]) == {"0"} and parts[1] == "00" and parts[9] != "lo" and set(parts[4]) != {"0"}:
                    return True
    except OSError:
        return True
    return False


def online():
    if _state["online"] is None or time.time() - _state["checked"] > 2:
        look()
    return _state["online"]


def look():
    now = _routes()
    before, _state["online"], _state["checked"] = _state["online"], now, time.time()
    if before is not None and before != now:
        log("network", "online" if now else "offline")
        bus.emit("online", online=now)
    return now


def tick():
    look()


def view():
    return {"online": online(), "features": FEATURES}
