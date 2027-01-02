import email
import email.utils
import imaplib
import json
import re
import select
import threading
import time

from . import catalog, connectors, network
from .bus import bus
from .errors import explain
from .log import background, trace
from .store import marks, store, vault

APPS = ("mail", "gmail")
KEEP = 300
PAUSE = 15
MOST = 200
HEADS = ("From", "Subject", "Date", "Message-ID")
TAG = b"ATLAS"

guard = threading.Lock()


def boxes(bot_id):
    return [link for link in (store.get("bots", bot_id) or {}).get("apps", []) if link["app"] in APPS]


def pick(bot_id, wanted=""):
    found = boxes(bot_id)
    if not found:
        raise ValueError("No mail app is connected yet. Email and Gmail are under Apps in the profile of the bot")
    wanted = str(wanted or "").strip().lower()
    link = next((link for link in found if wanted in (link["id"].lower(), link["name"].lower(), str(link.get("who") or "").lower())), None) or next((link for link in found if wanted and link["name"].lower().startswith(wanted)), None)
    if not link and wanted and len(found) > 1:
        raise ValueError(f"No mail app is called {wanted}. Connected: {', '.join(link.get('who') or link['name'] for link in found)}")
    return link or found[0]


def home(bot_id, plan):
    found = boxes(bot_id)
    return next((link for link in found if link["id"] == plan["app"]), None) or next((link for link in found if (link.get("who") or link["name"]) == plan["box"]), None)


def machine(message):
    marked = str(message["Auto-Submitted"] or "no").strip().lower() != "no" or str(message["Precedence"] or "").strip().lower() in ("bulk", "junk", "list", "auto_reply")
    return bool(marked or message["List-Unsubscribe"] or message["List-Id"] or str(message["Return-Path"] or "").strip() == "<>" or re.search(r"(?:^|[-_.+])(?:no[-_.]?reply|do[-_.]?not[-_.]?reply|mailer-daemon|postmaster|bounces?)\b[^@]*@", connectors.sender(message)))


def named(message):
    return email.utils.parseaddr(connectors.decode(message["From"]))[0].strip()[:80]


def parts(text):
    return ", ".join(part.strip() for part in re.split(r"[,;\n]+", str(text or "")) if part.strip())[:300]


def sent_by(name, mail):
    return mail["address"] == name or name.startswith("@") and mail["address"].endswith(name) if "@" in name else name in mail["from"].lower()


def fits(plan, mail):
    names, words = ([part for part in plan.get(key, "").lower().split(", ") if part] for key in ("sender", "subject"))
    return (not names or any(sent_by(name, mail) for name in names)) and (not words or any(word in mail["subject"].lower() for word in words))


def routines_of(link_id):
    return [item for item in store.all("routines", "enabled=1") if item["plan"].get("event") == "mail" and item["plan"]["app"] == link_id]


def take(routine_id):
    with guard:
        lines = marks.get(f"seen:{routine_id}") or []
        if lines:
            marks.set(f"seen:{routine_id}", None)
    return lines


def able(box):
    return b"IDLE" in b" ".join(part for part in box.capability()[1] if part).upper().split()


def leave(box):
    try:
        box.logout()
    except (imaplib.IMAP4.error, OSError):
        box.shutdown()


def idle(box, live, limit=None):
    line = box.sock
    heard, end = b"", time.time() + (limit or KEEP)

    def hear(patience):
        nonlocal heard
        if not (getattr(line, "pending", int)() or select.select([line], [], [], patience)[0]):
            return False
        data = line.recv(8192)
        if not data:
            raise ConnectionError("The mail server closed the connection")
        heard += data
        return True

    def until(start):
        nonlocal heard
        late = time.time() + 25
        while True:
            while b"\n" in heard:
                row, _, heard = heard.partition(b"\n")
                if row.startswith(start) or row.startswith(TAG):
                    return row
            if not hear(1) and time.time() > late:
                raise TimeoutError("The mail server does not answer")

    box.send(TAG + b" IDLE\r\n")
    if not until(b"+").startswith(b"+"):
        return False
    while live() and not heard and time.time() < end:
        hear(1)
    box.send(b"DONE\r\n")
    until(TAG)
    return True


class Watch:
    def __init__(self, bot_id, link):
        self.bot_id, self.link = bot_id, link
        self.live = True
        background(self.loop, name="mail-watch")

    @property
    def mark(self):
        return f"mails:{self.link['id']}"

    def rest(self, seconds):
        end = time.time() + seconds
        while self.live and time.time() < end:
            time.sleep(0.3)

    def tell(self, problem=""):
        for item in routines_of(self.link["id"]):
            if problem != item.get("problem", ""):
                store.change("routines", item["id"], problem=problem)
                bus.emit("routines", bot_id=item["bot_id"])

    def loop(self):
        pause = 3
        while self.live:
            began = time.time()
            try:
                self.gmail() if self.link["app"] == "gmail" else self.imap()
                pause = 3
            except Exception as error:
                cause = error.__cause__
                refused = isinstance(cause, imaplib.IMAP4.error) or getattr(cause, "code", 0) in (400, 401, 403)
                if not isinstance(error, (OSError, ValueError, imaplib.IMAP4.error)):
                    trace("mails")
                pause = 600 if refused else 5 if time.time() - began > 60 else min(pause * 2, 60)
                if self.live and (refused or pause > 20 and network.online()):
                    self.tell(str(error) if isinstance(error, connectors.AppError) else explain(error))
            self.rest(pause)

    def imap(self):
        box = connectors.mailbox(vault.get(f"apps:{self.link['id']}") or {}, "INBOX")
        try:
            valid, following = (int((box.response(name)[1] or [0])[0] or 0) for name in ("UIDVALIDITY", "UIDNEXT"))
            mark = marks.get(self.mark) or {}
            if mark.get("valid") != valid:
                mark = {"valid": valid, "last": following - 1 if following else max(self.numbers(box, "ALL"), default=0)}
                marks.set(self.mark, mark)
            self.tell()
            quick = able(box)
            while self.live:
                last = mark["last"]
                fresh = [number for number in sorted(self.numbers(box, f"UID {last + 1}:*")) if number > last]
                if fresh:
                    self.hand_out([mail for mail in (self.head(box, number) for number in fresh[-MOST:]) if mail])
                    mark = {"valid": valid, "last": fresh[-1]}
                    self.keep(mark)
                quick = quick and idle(box, lambda: self.live)
                if not quick:
                    self.rest(PAUSE)
                    box.noop()
        finally:
            leave(box)

    def keep(self, mark):
        with guard:
            if self.live:
                marks.set(self.mark, mark)

    @staticmethod
    def numbers(box, rule):
        return [int(number) for number in (box.uid("search", None, rule)[1][0] or b"").split()]

    @staticmethod
    def head(box, number):
        data = box.uid("fetch", str(number), f"(BODY.PEEK[HEADER.FIELDS ({' '.join(HEADS).upper()})])")[1]
        found = next((part[1] for part in data or [] if isinstance(part, tuple)), None)
        return told(str(number), email.message_from_bytes(found)) if found else None

    def gmail(self):
        app, values = catalog.BY_ID["gmail"], vault.get(f"apps:{self.link['id']}") or {}
        history = (marks.get(self.mark) or {}).get("history")
        if not history:
            history = str(connectors.send(app, values, "GET", "/profile")["historyId"])
            marks.set(self.mark, {"history": history})
        self.tell()
        while self.live:
            found, page, latest = [], "", history
            while self.live:
                try:
                    answer = connectors.send(app, values, "GET", "/history", query={"startHistoryId": history, "historyTypes": "messageAdded", "labelId": "INBOX", **({"pageToken": page} if page else {})})
                except connectors.AppError as error:
                    if getattr(error.__cause__, "code", 0) != 404:
                        raise
                    marks.set(self.mark, None)
                    return
                found += [item["message"]["id"] for row in answer.get("history", []) for item in row.get("messagesAdded", []) if "INBOX" in item["message"].get("labelIds", ["INBOX"])]
                latest, page = str(answer.get("historyId") or latest), answer.get("nextPageToken")
                if not page:
                    break
            if found and self.live:
                self.hand_out([mail for mail in (self.letter(app, values, number) for number in list(dict.fromkeys(found))[-MOST:]) if mail])
            if latest != history:
                history = latest
                self.keep({"history": history})
            self.rest(PAUSE)

    @staticmethod
    def letter(app, values, number):
        try:
            answer = connectors.send(app, values, "GET", f"/messages/{number}?format=metadata&" + "&".join(f"metadataHeaders={name}" for name in HEADS))
        except connectors.AppError as error:
            if getattr(error.__cause__, "code", 0) == 404:
                return None
            raise
        message = email.message.Message()
        for item in (answer.get("payload") or {}).get("headers", []):
            message[item["name"]] = re.sub(r"[\r\n]+", " ", item["value"])
        return {**told(number, message), "key": number}

    def hand_out(self, mails):
        for item in routines_of(self.link["id"]):
            lines = [f"New mail in {self.link.get('who') or self.link['name']}: " + json.dumps({key: mail[key] for key in ("id", "from", "subject", "date")}, ensure_ascii=False) for mail in mails if fits(item["plan"], mail) and connectors.SENT.get(mail["key"]) != item["bot_id"]]
            if lines:
                with guard:
                    marks.set(f"seen:{item['id']}", ((marks.get(f"seen:{item['id']}") or []) + lines)[-MOST:])


def told(number, message):
    return {"id": number, "from": connectors.decode(message["From"])[:200], "address": connectors.sender(message), "subject": connectors.decode(message["Subject"])[:300], "date": connectors.decode(message["Date"])[:60], "key": str(message["Message-ID"] or number).strip()}


class Watches:
    def __init__(self):
        self.items = {}

    def follow(self, wanted):
        for key in set(self.items) - set(wanted):
            with guard:
                self.items.pop(key).live = False
                marks.set(f"mails:{key}", None)
        for key, bot_id in wanted.items():
            link = None if key in self.items else next((link for link in boxes(bot_id) if link["id"] == key), None)
            if link:
                self.items[key] = Watch(bot_id, link)

    def close(self):
        for watch in self.items.values():
            watch.live = False
        self.items.clear()


watches = Watches()
