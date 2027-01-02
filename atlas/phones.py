import base64
import email.utils
import functools
import json
import mimetypes
import re
import struct
import time
import urllib.error
import urllib.parse
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import connectors, documents, net, trust
from .channels import Channel
from .errors import explain
from .log import background, trace
from .store import marks
from .voice import decode

SERVERS = {"sms": "https://api.twilio.com", "imessage": "https://api.sendblue.com"}
TROUBLE = {
    21211: "This phone number does not exist. Write it with the country code", 21606: "The number of the bot does not belong to this Twilio account or cannot send texts", 21608: "Twilio only lets a trial account write to numbers that you verified there. Verify your own number at Twilio, or leave the trial",
    21610: "Your phone blocked the bot with the word STOP. Text START to the number of the bot", 21614: "Your number cannot receive texts", 30003: "Your phone could not be reached", 30005: "Your number is not known to the network", 30006: "Your number cannot receive texts",
    30007: "The phone network filtered the text", 30032: "Twilio wants you to verify the toll-free number of the bot first", 30034: "US numbers have to be registered at Twilio (A2P 10DLC) before they can send texts",
}
SIGNS = ((b"\xff\xd8\xff", ".jpg"), (b"\x89PNG", ".png"), (b"GIF8", ".gif"), (b"%PDF", ".pdf"), (b"ID3", ".mp3"), (b"caff", ".caf"), (b"OggS", ".ogg"), (b"#!AMR", ".amr"))


def number(text, name):
    text = str(text).strip()
    if "@" in text:
        return text.lower()
    digits = re.sub(r"[\s()./-]", "", text)
    digits = "+" + digits[2:] if digits.startswith("00") else digits
    if not re.fullmatch(r"\+\d{7,15}", digits):
        raise ValueError(f"{name}: write it with the country code, for example +1 555 123 4567")
    return digits


def prepare(kind, values, names):
    for key in ("bot", "mine"):
        if values.get(key):
            values[key] = number(values[key], names[key])
            if kind == "sms" and "@" in values[key]:
                raise ValueError(f"{names[key]}: a phone number is needed here")
    if values.get("server") and not re.match(r"https?://", values["server"]):
        values["server"] = ("http://" if kind == "bluebubbles" else "https://") + values["server"]
    if values.get("bot") == values["mine"]:
        raise ValueError("The bot needs its own number. It cannot be the same as yours")
    return {"owner": values["mine"], "place": values["mine"]}


def moment(text):
    for read in (email.utils.parsedate_to_datetime, lambda text: datetime.fromisoformat(text.replace("Z", "+00:00"))):
        try:
            found = read(str(text))
            return (found if found.tzinfo else found.replace(tzinfo=timezone.utc)).timestamp()
        except (TypeError, ValueError, IndexError):
            continue
    return 0


def caf(path):
    rate = 24000
    sound = decode(path, rate)
    target = Path(path).with_suffix(".caf")
    target.write_bytes(b"caff" + struct.pack(">HH", 1, 0) + b"desc" + struct.pack(">qd4sIIIII", 32, rate, b"lpcm", 2, 2, 1, 1, 16) + b"data" + struct.pack(">qI", len(sound) + 4, 0) + sound)
    return target


class Phone(Channel):
    QUICK, SLOW, BACK = 3, 12, 3600
    WORDLESS = "The secret word is missing. Begin your message with it."

    def __init__(self, bot_id, item):
        super().__init__(bot_id, item)
        self.heard = self.reminded = 0

    @property
    def base(self):
        return (self.secret.get("server") or SERVERS[self.item["kind"]]).rstrip("/")

    def connect(self):
        self.greet()
        place = f"phone:{self.item['id']}"
        mark = marks.get(place)
        if not mark:
            mark = {"at": time.time(), "seen": [row["id"] for row in self.inbox(time.time() - self.BACK)][-500:]}
            marks.set(place, mark)
        self.tell("online")
        while self.live:
            now = time.time()
            rows, wide = self.inbox(mark["at"] - self.BACK), self.wide
            if wide != mark.get("wide", False):
                since = trust.rule(self.owner()).get("since") or now
                mark = {**mark, "wide": wide, "seen": (mark["seen"] + [row["id"] for row in rows if row.get("from") and not (row.get("at") or 0) > since])[-500:]}
                marks.set(place, mark)
            fresh = [row for row in rows if row["id"] not in mark["seen"]]
            if fresh or now - mark["at"] > 900:
                mark = {**mark, "at": now, "seen": (mark["seen"] + [row["id"] for row in fresh])[-500:]}
                marks.set(place, mark)
            if fresh:
                self.arrived(fresh)
            self.follow_up()
            limit = time.time() + (self.QUICK if time.time() - self.heard < 600 else self.SLOW)
            while self.live and time.time() < limit:
                time.sleep(0.2)

    @property
    def wide(self):
        return True

    DIRECT = "Give the phone number with country code."

    def direct(self, address):
        try:
            return number(address, "Phone number")
        except ValueError:
            return ""

    def sender(self, value):
        value = re.sub(r"[\s()-]", "", str(value or "")).lower()
        return "" if value == self.secret["mine"] else value

    def other(self, row):
        def load(words, spoken=False):
            files = []
            lost = self.load(row, files)
            if spoken:
                files = [path for path in files if documents.is_sound(path)]
                return " ".join([words, *(self.hearing(path) for path in files)]).strip(), files, True
            return "\n".join(part for part in (words, *lost) if part), files, self.SPEAKS and not words and any(documents.is_sound(path) for path in files)
        self.heard = time.time()
        self.meet({"id": row["from"], "name": row["from"], "place": row.get("place") or row["from"], "at": row.get("at"), "proven": row["safe"], "doubt": "Only read, because it came as SMS, and the sender of an SMS can be faked"}, row["text"], load, row.get("parts") or [])

    def arrived(self, rows):
        texts, files, place = [], [], None
        for row in rows:
            if row.get("from"):
                self.other(row)
                continue
            text = self.allowed(row)
            if text is None:
                continue
            self.heard = time.time()
            texts += [text, *self.load(row, files)]
            place = row.get("place") or place
        if not any(texts) and not files:
            return
        if place and place != self.owner().get("place"):
            self.item = self.keep(place=place)
        text = "\n".join(text for text in texts if text)
        background(self.handle, text or ("" if all(documents.is_sound(path) for path in files) else "Look at the files."), files, self.SPEAKS and not text and any(documents.is_sound(path) for path in files), name="phone-message")

    def load(self, row, files):
        lost = []
        for name, address in row["files"]():
            try:
                data = net.request(address, None, row.get("head"), raw=True, timeout=90, limit=60 << 20)[0]
                ending = next((ending for start, ending in SIGNS if data.startswith(start)), None)
                files.append(self.save(str(Path(name).with_suffix(ending)) if ending else name, data))
            except (OSError, ValueError):
                trace("channel")
                lost = ["(A file that came with this message could not be loaded)"]
        return lost

    def fetch(self, ref):
        files = []
        self.load({"files": lambda: [self.again(ref)], "head": self.heading()}, files)
        return files

    def again(self, ref):
        return ref

    def keep(self, **changes):
        from . import bots
        return bots.add_part(self.bot_id, "channels", {**self.owner(), **changes})

    def allowed(self, row):
        word = str(self.secret.get("word") or "").strip()
        if word:
            found = re.match(rf"\s*{re.escape(word)}(?!\w)[\s,:.!-]*", row["text"], re.I)
            if found:
                return row["text"][found.end():]
            if time.time() - self.reminded > 600:
                self.reminded = time.time()
                background(self.deliver, self.WORDLESS, name="phone-message")
            return None
        if not row["safe"]:
            self.tell("online", "A message came as SMS and was ignored, because the sender of an SMS can be faked. Send it as iMessage, or add this app again with a secret word")
            return None
        if self.problem:
            self.tell("online")
        return row["text"]

    SPEAKS = True

    def greet(self):
        pass

    def follow_up(self):
        pass

    def inbox(self, since):
        raise NotImplementedError


class Sms(Phone):
    HINT = "[This is an SMS. Every 160 characters cost your user money. Answer in one to three short sentences, without lists, links they do not need and emoji. Files and voice messages cannot be sent here.]"
    BACK = 86400
    SPEAKS = False
    SIZE, MOST, HOURLY = 1500, 4, 60

    def __init__(self, bot_id, item):
        super().__init__(bot_id, item)
        self.sent, self.times = {}, []

    @property
    def head(self):
        return {"Authorization": "Basic " + base64.b64encode(f"{self.secret['account']}:{self.secret['token']}".encode()).decode()}

    def api(self, path, form=None, **query):
        address = f"{self.base}/2010-04-01/Accounts/{urllib.parse.quote(self.secret['account'])}{path}" + ("?" + urllib.parse.urlencode(query) if query else "")
        try:
            return net.request(address, "POST" if form else "GET", self.head, form=form)
        except urllib.error.HTTPError as error:
            if not form or error.code in (401, 403):
                raise
            try:
                info = json.loads(error.read(4000))
            except ValueError:
                info = {}
            raise connectors.AppError(TROUBLE.get(info.get("code")) or f"The text was not sent. {info.get('message') or explain(error)}") from error

    def greet(self):
        if not self.secret.get("server") and not self.api("/IncomingPhoneNumbers.json", PhoneNumber=self.secret["bot"]).get("incoming_phone_numbers"):
            raise connectors.AppError(f"The number {self.secret['bot']} does not belong to this Twilio account")

    def inbox(self, since):
        answer = self.api("/Messages.json", **{"To": self.secret["bot"], **({} if self.wide else {"From": self.secret["mine"]}), "DateSent>": time.strftime("%Y-%m-%d", time.gmtime(since)), "PageSize": 50})
        rows = [row for row in answer.get("messages", []) if row.get("direction") == "inbound" and row.get("status") != "receiving"]
        return [{"id": row["sid"], "from": self.sender(row.get("from")), "at": moment(row.get("date_created") or row.get("date_sent")), "text": row.get("body") or "", "files": functools.partial(self.pictures, row), "parts": [("a picture", [row["sid"], number]) for number in range(int(row.get("num_media") or 0))], "head": self.head, "safe": True} for row in reversed(rows)]

    def heading(self):
        return self.head

    def again(self, ref):
        return self.pictures({"sid": ref[0], "num_media": 1})[ref[1]]

    def pictures(self, row):
        if not int(row.get("num_media") or 0):
            return []
        listed = self.api(f"/Messages/{row['sid']}/Media.json").get("media_list", [])
        return [(f"{item['sid']}{mimetypes.guess_extension(item.get('content_type') or '') or ''}", f"{self.base}/2010-04-01/Accounts/{self.secret['account']}/Messages/{row['sid']}/Media/{item['sid']}") for item in listed]

    def follow_up(self):
        for sid, sent in list(self.sent.items()):
            if time.time() - sent < 5:
                continue
            try:
                row = self.api(f"/Messages/{sid}.json")
            except urllib.error.HTTPError:
                self.sent.pop(sid, None)
                continue
            state = row.get("status")
            if state in ("failed", "undelivered"):
                self.tell("error", TROUBLE.get(row.get("error_code")) or f"The last text was not delivered. {row.get('error_message') or ''}".strip())
            elif state == "delivered":
                self.tell("online")
            if state in ("failed", "undelivered", "delivered") or time.time() - sent > 90:
                self.sent.pop(sid, None)

    def deliver(self, text, files=(), place=None, voice=False):
        if voice:
            raise ValueError("An SMS cannot carry a voice message. Write the text instead")
        guest = place not in (None, "", self.secret["mine"])
        if files:
            text = f"{text}\n\nFiles cannot be sent here.{'' if guest else ' You find them on the computer: ' + ', '.join(map(str, files))}".strip()
        pieces = list(self.pieces(text, self.SIZE))
        if len(pieces) > self.MOST:
            pieces = pieces[:self.MOST - 1] + ["The rest was too long for an SMS." if guest else "The rest is in ATLAS on your computer."]
        for piece in pieces:
            self.times = [moment for moment in self.times if time.time() - moment < 3600]
            if len(self.times) >= self.HOURLY:
                raise connectors.AppError(f"{self.HOURLY} texts were sent within an hour. ATLAS waits, so that this does not get expensive")
            self.times.append(time.time())
            answer = self.api("/Messages.json", {"To": place or self.secret["mine"], "From": self.secret["bot"], "Body": piece, **({} if self.secret.get("server") else {"SmartEncoded": "true"})})
            if answer.get("sid"):
                self.sent[answer["sid"]] = time.time()


class Sendblue(Phone):
    def __init__(self, bot_id, item):
        super().__init__(bot_id, item)
        self.typed, self.held = 0, {}

    @property
    def head(self):
        return {"sb-api-key-id": self.secret["key"], "sb-api-secret-key": self.secret["token"]}

    def inbox(self, since):
        query = {"is_outbound": "false", "message_type": "message", "sendblue_number": self.secret["bot"], **({} if self.wide else {"from_number": self.secret["mine"]}), "created_at_gte": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(since)), "order_by": "createdAt", "order_direction": "desc", "limit": 50}
        rows = net.request(f"{self.base}/api/v2/messages?{urllib.parse.urlencode(query)}", None, self.head).get("data") or []
        return [self.read(row) for row in reversed(rows) if row.get("message_handle") and not row.get("is_reaction") and not row.get("group_id") and not self.unfinished(row)]

    def unfinished(self, row):
        memo = row.get("voice_memo_transcription") or {}
        return memo.get("status") == "pending" and time.time() - self.held.setdefault(row["message_handle"], time.time()) < 30

    def read(self, row):
        memo = row.get("voice_memo_transcription") or {}
        address = row.get("media_url") or ""
        spoken = memo.get("text") if memo.get("status") == "completed" else ""
        name = Path(urllib.parse.unquote(urllib.parse.urlsplit(address).path)).name or "file"
        part = [] if not address or spoken else [("voice message" if documents.is_sound(name) and not row.get("content") else name, [name, address])]
        return {"id": row["message_handle"], "from": self.sender(row.get("from_number")), "at": moment(row.get("created_at") or row.get("date_sent")), "text": row.get("content") or spoken or "", "files": lambda: [(name, address)] if address and not spoken else [], "parts": part, "safe": row.get("service") == "iMessage"}

    def post(self, path, values):
        try:
            answer = net.request(f"{self.base}{path}", "POST", self.head, values, timeout=60)
        except urllib.error.HTTPError as error:
            if error.code in (401, 403):
                raise
            try:
                answer = json.loads(error.read(4000))
            except ValueError:
                raise connectors.AppError(explain(error)) from error
        if answer.get("status") in ("ERROR", "DECLINED"):
            raise connectors.AppError(f"Sendblue did not send it. {answer.get('error_reason') or answer.get('error_message') or answer.get('message') or ''}".strip())
        return answer

    def typing(self, place=None):
        if time.time() - self.typed > 50:
            self.typed = time.time()
            try:
                self.post("/api/send-typing-indicator", {"number": place or self.secret["mine"], "from_number": self.secret["bot"]})
            except (OSError, ValueError):
                pass

    def deliver(self, text, files=(), place=None, voice=False):
        base = {"number": place or self.secret["mine"], "from_number": self.secret["bot"]}
        for piece in self.pieces(text, 8000):
            self.post("/api/send-message", {**base, "content": piece})
        for path in files:
            path = caf(path) if voice else Path(path)
            try:
                answer = net.multipart(f"{self.base}/api/upload-file", {}, {"file": (path.name, path.read_bytes(), mimetypes.guess_type(path.name)[0] or "application/octet-stream")}, self.head)
            finally:
                if voice:
                    path.unlink(missing_ok=True)
            self.post("/api/send-message", {**base, "media_url": answer["media_url"]})
        self.typed = 0


class BlueBubbles(Phone):
    BACK = 600

    def __init__(self, bot_id, item):
        super().__init__(bot_id, item)
        self.private, self.typed = False, 0

    def address(self, path, **query):
        return f"{self.base}/api/v1{path}?{urllib.parse.urlencode({'password': self.secret['token'], **query})}"

    def api(self, path, values=None, timeout=30):
        return net.request(self.address(path), "POST" if values is not None else "GET", None, values, timeout=timeout).get("data")

    def greet(self):
        about = self.api("/server/info") or {}
        self.private = bool(about.get("private_api") and about.get("helper_connected"))

    def inbox(self, since):
        rows = self.api("/message/query", {"limit": 200, "sort": "DESC", "after": int(since * 1000), "with": ["chat", "attachment"]}) or []
        return [row for row in (self.read(row) for row in reversed(rows) if self.single(row)) if self.wide or not row["from"]]

    def single(self, row):
        return bool((row.get("handle") or {}).get("address")) and not row.get("isFromMe") and not row.get("associatedMessageGuid") and not row.get("itemType") and not any(";+;" in chat.get("guid", "") for chat in row.get("chats") or [])

    def read(self, row):
        found = [(item.get("transferName") or "file", item["guid"]) for item in row.get("attachments") or [] if item.get("guid")]
        kinds = [str((row.get("handle") or {}).get("service") or "")] + [chat.get("guid", "").split(";")[0] for chat in row.get("chats") or []]
        place = next((chat["guid"] for chat in row.get("chats") or [] if chat.get("guid")), None)
        text = str(row.get("text") or "").replace("\ufffc", "").strip()
        return {"id": row["guid"], "from": self.sender(row["handle"]["address"]), "at": (row.get("dateCreated") or 0) / 1000, "text": text, "files": lambda: [self.again(ref) for ref in found], "parts": [("voice message" if documents.is_sound(ref[0]) and not text else ref[0], ref) for ref in found], "place": place, "safe": not any(kind.lower() in ("sms", "rcs") for kind in kinds)}

    def again(self, ref):
        return ref[0], self.address(f"/attachment/{urllib.parse.quote(ref[1])}/download")

    def talk(self, place=None):
        place = place or self.owner().get("place") or self.secret["mine"]
        return place if ";" in place else f"iMessage;-;{place}"

    def manner(self, place=None):
        return {"chatGuid": self.talk(place), "tempGuid": f"atlas-{uuid.uuid4()}", "method": "private-api" if self.private else "apple-script"}

    def typing(self, place=None):
        if self.private and time.time() - self.typed > 50:
            self.typed = time.time()
            try:
                self.api(f"/chat/{urllib.parse.quote(self.talk(place))}/typing", {})
            except (OSError, ValueError):
                trace("channel")

    def deliver(self, text, files=(), place=None, voice=False):
        try:
            for piece in self.pieces(text, 8000):
                self.api("/message/text", {**self.manner(place), "message": piece}, 90)
            for path in files:
                path = caf(path) if voice else Path(path)
                try:
                    net.multipart(self.address("/message/attachment"), {**self.manner(place), "name": path.name.replace("/", "-"), **({"isAudioMessage": "true"} if voice and self.private else {})}, {"attachment": (path.name, path.read_bytes(), mimetypes.guess_type(path.name)[0] or "application/octet-stream")}, timeout=180)
                finally:
                    if voice:
                        path.unlink(missing_ok=True)
        except urllib.error.HTTPError as error:
            if error.code in (401, 403):
                raise
            try:
                info = json.loads(error.read(4000))
            except ValueError:
                info = {}
            raise connectors.AppError(f"Your Mac did not send it. {(info.get('error') or {}).get('message') or info.get('message') or explain(error)} If you never wrote to the bot there, write to it first") from error
        self.typed = 0


CLASSES = {"sms": Sms, "imessage": Sendblue, "bluebubbles": BlueBubbles}
