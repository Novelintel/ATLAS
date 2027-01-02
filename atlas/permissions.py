import re
import threading
import time

from . import steps
from .code import Diff
from .bus import bus
from .store import new_id, settings, store

GROUPS = [
    {"id": "files_read", "name": "Read files", "about": "Look at folders and open files", "preset": ("allow", "allow", "allow")},
    {"id": "files_write", "name": "Write files", "about": "Create and change files", "preset": ("ask", "allow", "allow")},
    {"id": "files_delete", "name": "Delete files", "about": "Move files to the trash", "preset": ("ask", "ask", "allow")},
    {"id": "terminal", "name": "Terminal", "about": "Run commands", "preset": ("ask", "ask", "allow")},
    {"id": "web", "name": "Web search", "about": "Search and read web pages", "preset": ("allow", "allow", "allow")},
    {"id": "browser", "name": "Browser", "about": "Open, click and type on websites", "preset": ("ask", "allow", "allow")},
    {"id": "screen", "name": "See the screen", "about": "Take screenshots and read windows", "preset": ("ask", "allow", "allow")},
    {"id": "desktop", "name": "Control the desktop", "about": "Use mouse, keyboard and every application", "preset": ("ask", "ask", "allow")},
    {"id": "apps", "name": "Connected apps", "about": "Change things in apps you connected", "preset": ("ask", "ask", "allow")},
    {"id": "accounts", "name": "Sign in", "about": "Use the accounts of this bot on websites", "preset": ("ask", "allow", "allow")},
    {"id": "messages", "name": "Message and call you", "about": "Reach you through chat apps and calls", "preset": ("allow", "allow", "allow")},
    {"id": "routines", "name": "Routines", "about": "Create and change scheduled tasks", "preset": ("allow", "allow", "allow")},
    {"id": "media", "name": "Create media", "about": "Generate images and videos", "preset": ("allow", "allow", "allow")},
    {"id": "profile", "name": "Edit own profile", "about": "Change its own bio and persona", "preset": ("ask", "allow", "allow")},
]
PRESETS = {"careful": 0, "balanced": 1, "full": 2}
FREE = ("web", "media", "messages")
NAMES = {group["id"]: group["name"] for group in GROUPS}
MONEY = re.compile(
    r"\b(pay(?:ing|ment|ments)?(?: now| with)?|buy(?: now| it now)?|purchase|check ?out|place (?:your |the |my )?order|order now|complete (?:order|purchase)|subscribe now|confirm (?:order|payment|purchase)|send money|transfer (?:money|funds)|withdraw|donate|add (?:a )?card|card number|cvv|cvc|iban|"
    r"kaufen|bezahlen|zahlungspflichtig|jetzt bestellen|überweis\w*|comprar|pagar|acheter|payer|acquista|paga ora)\b", re.I)
PAY_PAGES = re.compile(r"checkout\.stripe\.com|paypal\.com/(checkoutnow|webapps|myaccount/transfer|donate)|pay\.google\.com|/checkout(/|\?|$)|/payment(s)?(/|\?|$)|/gp/buy/|buy\.stripe\.com|wise\.com/send", re.I)
CARD = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")
RISKY = re.compile(
    r"\bsudo\b|\bpkexec\b|\bdoas\b|\bsu\s+-|\bmkfs|\bfdisk\b|\bparted\b|\bwipefs\b|\bdd\s+.*of=/dev/|>\s*/dev/(sd|nvme|vd)|\bshred\b|\brm\s+(-\w*\s+)*-\w*[rR]\w*|\brm\s+(-\w*\s+)*(/|~|\$HOME)(\s|$)|\bfind\b.*-delete|"
    r"\bshutdown\b|\breboot\b|\bpoweroff\b|\bsystemctl\s+(poweroff|reboot|disable|mask)|(curl|wget)\b.*\|\s*(sudo\s+)?(ba|z|da)?sh\b|\bchmod\s+-R\b|\bchown\s+-R\b|:\(\)\s*\{|\bgit\s+push\b.*(--force|-f)\b|\bcrontab\s+-r|\buserdel\b|\bpasswd\b", re.I)


class Denied(Exception):
    pass


def luhn(number):
    digits = [int(char) for char in number if char.isdigit()]
    if not 13 <= len(digits) <= 19:
        return False
    total = 0
    for place, digit in enumerate(reversed(digits)):
        if place % 2:
            digit = digit * 2 - 9 if digit > 4 else digit * 2
        total += digit
    return total % 10 == 0


def is_payment(*texts):
    for text in texts:
        text = str(text or "")
        if MONEY.search(text) or PAY_PAGES.search(text) or any(luhn(found) for found in CARD.findall(text)):
            return True
    return False


def preset(name):
    column = PRESETS.get(name, 1)
    return {group["id"]: group["preset"][column] for group in GROUPS}


def rule(bot, group):
    return (bot.get("permissions") or {}).get(group) or preset("balanced").get(group, "ask")


class Approvals:
    def __init__(self):
        self.lock = threading.Lock()
        self.open = {}

    def view(self):
        with self.lock:
            return [item["view"] for item in self.open.values()]

    def ask(self, run, group, summary, detail="", money=False, forced=False):
        guest = getattr(run, "guest", None)
        if guest:
            summary, forced = f"For {guest['name']}: {summary}", True
        view = {
            "id": new_id(), "bot_id": run.bot["id"], "bot": run.bot["name"], "chat_id": run.chat_id, "task_id": run.task_id, "group": group, "group_name": "Payment" if money else NAMES.get(group, group),
            "summary": summary, "detail": str(detail)[:12000 if isinstance(detail, Diff) else 3000], "diff": isinstance(detail, Diff), "money": money, "forced": forced, "created": time.time(),
        }
        item = {"view": view, "event": threading.Event(), "answer": None}
        with self.lock:
            self.open[view["id"]] = item
        bus.emit("approval", approval=view)
        run.waiting(view)
        try:
            while not item["event"].wait(0.25):
                run.cancel.check()
        finally:
            with self.lock:
                self.open.pop(view["id"], None)
            bus.emit("approval_closed", id=view["id"], chat_id=run.chat_id, answer=item["answer"])
            run.resumed()
        return item["answer"]

    def answer(self, identity, answer):
        with self.lock:
            item = self.open.get(identity)
        if not item:
            return False
        view = item["view"]
        if answer == "always" and not view["money"] and not view["forced"]:
            bot = store.get("bots", view["bot_id"])
            if bot:
                store.change("bots", bot["id"], permissions={**(bot.get("permissions") or {}), view["group"]: "allow"})
                bus.emit("bots")
        item["answer"] = answer
        item["event"].set()
        return True

    def pending_for(self, chat_id):
        with self.lock:
            return [item["view"] for item in self.open.values() if item["view"]["chat_id"] == chat_id]


approvals = Approvals()


def require(run, group, summary, detail="", money=False, forced=False):
    again = False
    if hasattr(run, "earlier"):
        if rule(store.get("bots", run.bot["id"]) or run.bot, group) != "deny":
            again = steps.check(run, group, summary, detail, money)
    allowed(run, group, f"{summary} again? It may already have happened before an interruption" if again else summary, detail, money, forced or again)
    if hasattr(run, "open_steps"):
        steps.begin(run, group, summary, detail, money)


def allowed(run, group, summary, detail, money, forced):
    bot = store.get("bots", run.bot["id"]) or run.bot
    level = rule(bot, group)
    if level == "deny":
        raise Denied(f"Your user has switched off the permission '{NAMES.get(group, group)}' for you")
    if money:
        if not settings.get("payments"):
            raise Denied("Payments are switched off in the ATLAS settings. Tell your user that they can switch them on under Settings, Safety")
        forced = True
    guest = getattr(run, "guest", None)
    forced = forced or bool(guest) and not guest.get("known") and group not in FREE
    if level == "allow" and not forced:
        return
    if not forced and group in run.granted:
        return
    answer = approvals.ask(run, group, summary, detail, money, forced)
    if answer in ("once", "always"):
        return
    if answer == "chat" and not forced:
        run.granted.add(group)
        return
    raise Denied("Your user said no to this action. Do not try it again in another way. Ask what they would like instead")
