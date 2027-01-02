import base64
import email
import hashlib
import imaplib
import json
import mimetypes
import random
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path

from . import bots, brain, connectors, desktop, discord_voice, documents, mails, net, page_calls, paths, proof, runtime, system, trust
from .bus import bus
from .desktop import DesktopError
from .errors import explain
from .log import background, trace
from .jobs import jobs
from .permissions import approvals
from .sound import Bridge, VoiceError
from .store import marks, settings, store, vault
from .voice import shape, voice
from .ws import Closed, WebSocket

KINDS = [
    {"id": "telegram", "name": "Telegram", "about": "Chat, files and voice messages", "fields": [{"id": "token", "name": "Bot token", "secret": True}], "link": "https://t.me/BotFather", "help": "Write to BotFather in Telegram, send /newbot and paste the token you get."},
    {"id": "discord", "name": "Discord", "about": "Private messages and voice channels", "calls": True, "fields": [{"id": "token", "name": "Bot token", "secret": True}], "link": "https://discord.com/developers/applications", "help": "Create an application, open Bot, copy the token and invite the bot to one of your servers so that you can write to it."},
    {"id": "slack", "name": "Slack", "about": "Private messages in your workspace", "fields": [{"id": "token", "name": "Bot token (xoxb)", "secret": True}, {"id": "app", "name": "App token (xapp)", "secret": True}], "link": "https://api.slack.com/apps", "help": "Create an app, switch on Socket Mode and the event message.im, add the scopes chat:write, im:history, im:write and files:write."},
    {"id": "matrix", "name": "Matrix", "about": "Element and other Matrix apps, rooms without encryption", "fields": [{"id": "url", "name": "Home server, for example https://matrix.org"}, {"id": "token", "name": "Access token", "secret": True}], "link": "https://app.element.io", "help": "Create an account for the bot and copy its access token from the settings."},
    {"id": "sms", "name": "SMS", "about": "Text messages to a number you rent", "fields": [{"id": "account", "name": "Account SID"}, {"id": "token", "name": "Auth token", "secret": True}, {"id": "bot", "name": "Phone number of the bot, with country code"}, {"id": "mine", "name": "Your own phone number, with country code"}, {"id": "word", "name": "Secret word (recommended)", "secret": True, "optional": True}, {"id": "server", "name": "Other provider with the same interface, for example SignalWire", "optional": True}], "link": "https://console.twilio.com", "help": "Rent a number for the bot at Twilio. The number and every text cost money there, and US numbers have to be registered first. Your texts pass through Twilio. The sender of an SMS can be faked, so choose a secret word: then the bot only obeys texts that begin with it."},
    {"id": "imessage", "name": "iMessage", "about": "With a number from Sendblue", "fields": [{"id": "key", "name": "API key"}, {"id": "token", "name": "API secret", "secret": True}, {"id": "bot", "name": "Sendblue number of the bot, with country code"}, {"id": "mine", "name": "Your own phone number, with country code"}, {"id": "word", "name": "Secret word, needed if you write from a phone without iMessage", "secret": True, "optional": True}], "link": "https://dashboard.sendblue.com", "help": "Apple offers no way in for programs, so this works through the company Sendblue. Your messages pass through it. It has a free plan with a shared number for trying, and an own number costs money every month. On the free plan add your number there as a contact, and text the bot once."},
    {"id": "bluebubbles", "name": "iMessage with your Mac", "about": "Free, with the program BlueBubbles", "fields": [{"id": "server", "name": "Address of BlueBubbles, for example http://192.168.1.20:1234"}, {"id": "token", "name": "Password of BlueBubbles", "secret": True}, {"id": "mine", "name": "Your number or Apple email that you write from"}], "link": "https://bluebubbles.app", "help": "You need a Mac that stays on. Sign in to Messages there with an Apple account for the bot, not with yours, and install the free BlueBubbles server. Nothing passes through another company except Apple. Then write to the bot from your iPhone."},
    {"id": "email", "name": "Email", "about": "Write mails to your bot", "fields": [{"id": "user", "name": "Email address of the bot"}, {"id": "key", "name": "App password", "secret": True}, {"id": "owner", "name": "Your own email address"}, {"id": "imap", "name": "IMAP server (empty = automatic)", "optional": True}, {"id": "smtp", "name": "SMTP server (empty = automatic)", "optional": True}], "link": "", "help": "The bot answers mails from your address that have the pairing code in the subject."},
    *({"id": id, "name": name, "about": about, "as": "website", "url": url, "calls": id != "messages", "fields": [], "link": "", "help": f"ATLAS opens {name} in the browser of the bot. {how}, and open your conversation with it. From then on the bot reads new messages there and answers. Use an own account for the bot and leave the conversation open."} for id, name, about, url, how in (
        ("telegram-account", "Telegram with own account", "In the browser, also for calls", "https://web.telegram.org/a/", "Sign in there once with a second Telegram account, not with your own"),
        ("whatsapp", "WhatsApp", "In the browser of your bot", "https://web.whatsapp.com", "Link it once with the phone of the bot's account"),
        ("messenger", "Messenger", "In the browser of your bot", "https://www.facebook.com/messages", "Sign in there once with the account of the bot"),
        ("instagram", "Instagram", "In the browser of your bot", "https://www.instagram.com/direct/inbox/", "Sign in there once with the account of the bot"),
        ("teams", "Microsoft Teams", "In the browser of your bot", "https://teams.microsoft.com", "Sign in there once with the account of the bot"),
        ("messages", "Google Messages", "SMS and RCS in the browser", "https://messages.google.com/web", "Link it once with the phone of the bot"),
    )),
    {"id": "app", "name": "App on this computer", "about": "Signal and other programs without a connection", "fields": [{"id": "app", "name": "Name of the app"}, {"id": "caller", "name": "Your name, exactly as the app shows it", "optional": True}], "link": "", "help": "To write with the bot there, sign in to the app on this computer with an account of the bot, not with yours. ATLAS notices your message through the notification of the app, and the bot writes the answer there. The screen has to stay unlocked, and everybody who writes under your name can give the bot orders. If the bot should only read the messages that you get with your own account, leave your name empty. The app must show names and text in its notifications."},
    {"id": "website", "name": "Any other chat", "about": "Every messenger that has a website", "calls": True, "fields": [{"id": "name", "name": "Name"}, {"id": "url", "name": "Address of the conversation"}], "link": "", "help": "ATLAS opens the page in the browser of the bot. Sign in there once with the account of the bot and open your conversation. The bot reads new messages and answers on the page. Calls work too if the website offers them."},
]


YES, ALWAYS, NO = ("yes", "y", "ja", "ok", "okay", "allow", "si", "oui"), ("always", "immer"), ("no", "n", "nein", "deny", "non", "stop")
REPEATED = YES + ALWAYS + NO + ("stopp", "again", "nochmal", "next", "continue", "goon", "weiter", "hi", "hello", "hallo")
MOMENT = r"\W*\d{1,2}[:.]\d{2}(?:[:.]\d{2})?\s*(?:[AaPp]\.?\s?[Mm]\.?)?\W*|.{0,40}(?:is typing|typing|schreibt|escribiendo|écrit|scrivendo)\W*|\W*(?i:delivered|sent|seen|read|today|yesterday|online|you sent|zugestellt|gesendet|gesehen|gelesen|heute|gestern)\W*"

CALLED = r"(?i).{0,40}\b(?:calls?|anrufe?|sprachanruf|videoanruf|llamadas?|appels?|chiamat[ae]|chamadas?|oproep(?:en)?|połączenie|arama|samtal|звонок)\b.{0,40}|\W*\d{1,3}\s?(?:s|m|min|sec|sek|secs?|seconds?|minutes?|sekunden?|minuten?)\b.{0,12}|\W*\d{1,2}:\d{2}\b.{0,12}"


class Channel:
    HINT = ""

    def __init__(self, bot_id, item):
        self.bot_id, self.item = bot_id, item
        self.secret = vault.get(f"channels:{item['id']}") or {}
        self.live = True
        self.turn = threading.Lock()
        self.state = "connecting"
        self.problem = ""
        self.reader = trust.Reader(self)
        self.knocks, self.paces = {}, {}
        self.asked, self.asking = "", threading.Lock()

    def view(self):
        return {"id": self.item["id"], "state": self.state, "problem": self.problem, "knocks": list(self.knocks.values())[::-1], "tell": trust.target(store.get("bots", self.bot_id) or {}, self.owner())}

    def tell(self, state, problem=""):
        if (state, problem) != (self.state, self.problem):
            self.state, self.problem = state, problem
            bus.emit("channel", bot_id=self.bot_id, channel=self.view())

    def loop(self):
        pause = 3
        while self.live:
            try:
                self.connect()
                pause = 3
            except (urllib.error.HTTPError, connectors.AppError) as error:
                lost = isinstance(error.__cause__, OSError) and not isinstance(error.__cause__, urllib.error.HTTPError)
                refused = isinstance(error, connectors.AppError) and not lost or getattr(error, "code", 0) in (401, 403, 404)
                self.tell("offline" if lost else "error", str(error) if isinstance(error, connectors.AppError) else "The access data was not accepted" if refused else explain(error))
                pause = 120 if refused else min(pause * 2, 90)
            except (OSError, Closed, ValueError, imaplib.IMAP4.error) as error:
                self.tell("offline", "No connection" if isinstance(error, (OSError, Closed)) else str(error))
                pause = min(pause * 2, 90)
            except Exception:
                trace("channel")
                self.tell("error", "Unexpected problem, see the log")
                pause = 60
            limit = time.time() + pause + random.random()
            while self.live and time.time() < limit:
                time.sleep(0.3)

    def close(self):
        self.live = False

    def owner(self):
        bot = store.get("bots", self.bot_id) or {}
        return next((item for item in bot.get("channels", []) if item["id"] == self.item["id"]), self.item)

    def mine(self, sender):
        return str(sender) == str(self.owner().get("owner") or "")

    def incoming(self, sender, name, text, place, load=None, handles=(), parts=()):
        current = self.owner()
        if not current.get("owner"):
            if current["code"].lower() in text.lower():
                self.item = bots.add_part(self.bot_id, "channels", {**current, "owner": str(sender), "place": str(place), "owner_name": name})
                self.deliver(f"Hello {name}! We are connected now. You can write to me here at any time while ATLAS is running on the computer.", place=place)
                self.tell("online")
            else:
                self.deliver("This is a private assistant. Send the pairing code from ATLAS to connect.", place=place)
            return
        if not self.mine(sender):
            return self.meet({"id": str(sender), "name": name or str(sender), "handles": handles, "place": str(place)}, text, load, parts)
        if str(place) != str(current.get("place")):
            self.item = bots.add_part(self.bot_id, "channels", {**current, "place": str(place)})
        words, files, sound = load(text) if load else (text, [], False)
        background(self.handle, words, files, sound, name="channel-message")

    def meet(self, who, text, load=None, parts=()):
        item = self.owner()
        known = trust.listed(item, who)
        given = known["name"] if known and known["name"] != known["id"] and not known["id"].startswith("@") else ""
        who = {**who, "name": given or " ".join(str(who["name"]).split())[:80] or str(who["id"]), "known": bool(known)}
        allowed = trust.level(item, who)
        if not allowed or who.get("at") and who["at"] + 2 < trust.rule(item).get("since", 0):
            names = ", ".join(label for label, _ in parts)
            trust.keep(item, who, parts)
            self.knock(who, " ".join(part for part in (text, f"({names})" if names else "") if part))
            return
        trust.remember(self.item, who)
        trust.keep(item, who, parts)
        if allowed == "read" and trust.level(item, {**who, "proven": True}) == "act":
            who["note"] = who.get("doubt") or ""
        if allowed == "act" and not self.paced(who["id"]):
            allowed, who["note"] = "read", f"Only read, because more than {trust.HOURLY} messages came within an hour"
        background(self.welcome, who, allowed, text, load, parts, name="channel-guest")

    def welcome(self, who, allowed, text, load, parts):
        if allowed == "act":
            words, files, sound = load(text) if load else (text, [], False)
            brain.of_bot(self.bot_id).log(f"{who['name']} wrote on {self.item['name']}: {' '.join(words.split())[:200]}")
            return self.handle(words, files, sound, who)
        names = [label for label, _ in parts]
        if load and "voice message" in names:
            words, files, _ = load(text, True)
            text, names = words, [name for name in names if name != "voice message"]
            for path in files:
                Path(path).unlink(missing_ok=True)
        self.reader.add({**who, "files": names}, "\n".join(part for part in (text, f"({', '.join(names)})" if names else "") if part))

    DIRECT = "On this app you can only write to people who wrote to you before."
    CLOSED = ""

    def direct(self, address):
        return ""

    def place_of(self, identity):
        return identity

    def knock(self, who, text=""):
        trust.met(self.item, who, text)
        fresh = str(who["id"]) not in self.knocks
        self.knocks.pop(str(who["id"]), None)
        self.knocks[str(who["id"])] = {"id": str(who["id"]), "name": who["name"]}
        while len(self.knocks) > 8:
            self.knocks.pop(next(iter(self.knocks)))
        if fresh:
            bus.emit("channel", bot_id=self.bot_id, channel=self.view())

    def paced(self, identity):
        now = time.time()
        times = [moment for moment in self.paces.get(identity, []) if now - moment < 3600]
        self.paces[identity] = [*times, now][-trust.HOURLY - 1:]
        return len(times) < trust.HOURLY

    def ask(self, view, guest):
        with self.asking:
            if guest and self.asked:
                return
            self.asked = view["id"]
        detail = f"\n{view['detail'][:600]}" if view["detail"] else ""
        choices = "Answer yes or no." if view["money"] or view["forced"] else "Answer yes, always or no."
        self.deliver(f"May I do this? {view['summary']}{detail}\n{choices}")

    def asks(self):
        found = []
        for view in approvals.view():
            chat = store.get("chats", view["chat_id"]) or {}
            if chat.get("channel") == self.item["id"]:
                found.append((view, chat.get("guest")))
        return sorted(found, key=lambda part: bool(part[1]))

    def answered(self, identity):
        with self.asking:
            if self.asked != identity:
                return
            self.asked = ""
        for view, guest in self.asks()[:1]:
            self.ask(view, guest)

    def pass_on(self, text, files=()):
        self.deliver(text, files)
        row = store.add_message(self.chat()["id"], {"role": "assistant", "content": text, "passed": True})
        bus.emit("message", chat_id=row["chat_id"], message=row)

    def write_to(self, other, text, files=()):
        try:
            other = {**other, "place": other["place"] or self.place_of(other["id"])}
        except (OSError, ValueError, connectors.AppError) as error:
            raise ValueError(f"{self.item['name']} did not open a conversation with {other['name']}. {self.CLOSED} ({error})") from error
        self.deliver(text, files, other["place"])
        if not trust.level(self.owner(), other):
            trust.met(self.item, other, "")
        brain.of_bot(self.bot_id).log(f"Wrote to {other['name']} on {self.item['name']}: {' '.join(text.split())[:200]}")
        if trust.level(self.owner(), other) == "act":
            row = store.add_message(self.chat({**{key: other[key] for key in ("id", "name", "place")}, "known": bool(trust.listed(self.owner(), other))})["id"], {"role": "assistant", "content": text})
            bus.emit("message", chat_id=row["chat_id"], message=row)

    def chat(self, guest=None):
        found = store.all("chats", "bot_id=? and archived=0", (self.bot_id,), "updated desc")
        for chat in found:
            if chat.get("channel") == self.item["id"] and chat.get("kind") == "channel" and not chat.get("next") and (chat.get("guest") or {}).get("id") == (guest or {}).get("id"):
                return store.change("chats", chat["id"], guest=guest) if guest and chat["guest"] != guest else chat
        from .tasks import tasks
        more = {"guest": guest, "memory": False} if guest else {}
        return tasks.new_chat(store.get("bots", self.bot_id), f"{guest['name']}, {self.item['name']}" if guest else self.item["name"], "channel", channel=self.item["id"], titled=True, **more)

    def handle(self, text, files, sound, who=None):
        from .tasks import tasks
        guest = {key: who[key] for key in ("id", "name", "place", "known")} if who else None
        with self.turn:
            run = self.begin(text, files, sound, guest)
        while run and tasks.running(run.chat_id) is run and self.live:
            self.typing(guest and guest["place"])
            for _ in range(20):
                if tasks.running(run.chat_id) is not run:
                    break
                time.sleep(0.2)

    def begin(self, text, files, sound, guest=None):
        from .tasks import tasks
        chat, place = self.chat(guest), guest and guest["place"]
        waiting = [] if guest else [view for view, other in self.asks() if view["id"] == self.asked or not other]
        waiting.sort(key=lambda view: view["id"] != self.asked)
        word = plain(text)
        if waiting and word in YES + ALWAYS + NO:
            answer = "always" if word in ALWAYS else "deny" if word in NO else "once"
            approvals.answer(waiting[0]["id"], answer)
            return None
        if word in ("stop", "stopp", "halt") and tasks.running(chat["id"]):
            tasks.stop(chat["id"])
            self.deliver("Stopped.", place=place)
            return None
        self.typing(place)

        def done(run, state, answer, reason):
            if not (state == "completed" and run.voiced and len(answer) < 200 and not files_of(run.chat_id)):
                self.finish(run.chat_id, state, answer, reason, sound)
        return tasks.send(chat["id"], text, files, kind="channel", on_done=done, extra="\n".join(part for part in (trust.about(guest, self.item) if guest else "", self.HINT) if part))[0]

    def finish(self, chat_id, state, answer, reason, sound=False):
        guest = (store.get("chats", chat_id) or {}).get("guest")
        if state == "completed" and answer:
            self.answer(answer, files_of(chat_id), sound, guest and guest["place"])
            if guest:
                brain.of_bot(self.bot_id).log(f"Answered {guest['name']} on {self.item['name']}: {' '.join(answer.split())[:200]}")
        elif state == "failed" and guest:
            self.deliver("I cannot answer right now. Please write again later.", place=guest["place"])
            brain.of_bot(self.bot_id).log(f"Could not answer {guest['name']} on {self.item['name']}: {reason}")
        elif state == "failed":
            self.deliver(f"Something went wrong: {reason}")

    def attached(self, items, head):
        files = []
        for name, address in items:
            try:
                files.append(self.save(name, self.bring(address, head)))
            except (OSError, ValueError):
                trace("channel")
        return files

    def bring(self, address, head):
        return net.request(address, None, head, raw=True, limit=60 << 20)[0]

    def heading(self):
        return {}

    def fetch(self, ref):
        return self.attached([ref], self.heading())

    def hearing(self, path):
        try:
            return voice.transcribe_file(path)
        except Exception as error:
            return f"(voice message that could not be understood: {error})"

    def loader(self, items, head, text, refs=None):
        def load(words, spoken=False):
            files = self.attached([item for item in items if not spoken or documents.is_sound(item[0])], head)
            if spoken:
                return " ".join([words, *(self.hearing(path) for path in files)]).strip(), files, True
            return words, files, not words and any(documents.is_sound(path) for path in files)
        return load, [("voice message" if not text and documents.is_sound(item[0]) else item[0], ref) for item, ref in zip(items, refs or items)]

    def places(self):
        known = marks.get(f"people:{self.item['id']}") or {}
        return [self.owner().get("place"), *(about["place"] for identity, about in list(known.items())[-20:] if trust.level(self.owner(), {"id": identity, **about}))]

    def catch_up(self, messages):
        if not messages:
            return
        texts, files = [], []
        for text, attached in messages:
            texts.append(text)
            files += attached
        background(self.handle, "\n".join(text for text in texts if text) or "Look at the files.", files, False, name="channel-message")

    def answer(self, text, files, sound, place=None):
        if sound:
            try:
                self.speak(text, place)
                if files:
                    self.deliver("", files, place)
                return
            except Exception:
                trace("channel")
        self.deliver(text, files, place)

    def typing(self, place=None):
        pass

    def speak(self, text, place=None):
        bot = store.get("bots", self.bot_id)
        self.deliver("", [str(voice.record(text, bot.get("voice"), bot.get("voice_speed") or 1))], place, voice=True)

    def deliver(self, text, files=(), place=None, voice=False):
        raise NotImplementedError

    def connect(self):
        raise NotImplementedError

    def pieces(self, text, size):
        while text:
            if len(text) <= size:
                yield text
                return
            cut = max(text.rfind("\n", 0, size), text.rfind(" ", 0, size))
            cut = cut if cut > size // 2 else size
            yield text[:cut]
            text = text[cut:].lstrip()

    def save(self, name, data):
        target = paths.unique(paths.UPLOADS / paths.safe_name(name, "file"))
        target.write_bytes(data)
        return str(target)


def files_of(chat_id):
    rows = store.messages(chat_id)
    last = next((row for row in reversed(rows) if row["role"] == "assistant"), {})
    return [path for path in last.get("files", []) if isinstance(path, str) and Path(path).is_file() and Path(path).stat().st_size < 45 << 20][:6]


class Telegram(Channel):
    DIRECT = "Telegram lets a bot only write to people who wrote to the bot first. Your user can ask them to send the bot one message."

    def __init__(self, bot_id, item):
        super().__init__(bot_id, item)
        self.accounts = {}

    @property
    def base(self):
        return (self.secret.get("server") or "https://api.telegram.org").rstrip("/")

    def api(self, method, patience=40, **values):
        answer = net.request(f"{self.base}/bot{self.secret['token']}/{method}", "POST", data=values, timeout=patience)
        return answer.get("result")

    def connect(self):
        me = self.api("getMe")
        if me.get("username") and me["username"] != self.item.get("user"):
            self.item = bots.add_part(self.bot_id, "channels", {**self.owner(), "user": me["username"]})
        self.tell("online" if self.owner().get("owner") else "pairing")
        place = f"telegram:{self.item['id']}"
        offset = int(marks.get(place) or 0)
        while self.live:
            for update in self.api("getUpdates", offset=offset, timeout=25, allowed_updates=["message", "business_message", "business_connection"]) or []:
                offset = update["update_id"] + 1
                marks.set(place, offset)
                self.accounts.pop((update.get("business_connection") or {}).get("id"), None)
                self.take(update.get("message") or update.get("business_message") or {})

    def connected(self, account):
        if not self.owner().get("owner"):
            return False
        if account not in self.accounts:
            try:
                about = self.api("getBusinessConnection", business_connection_id=account) or {}
            except urllib.error.HTTPError:
                about = {}
            self.accounts[account] = bool(about.get("is_enabled")) and self.mine((about.get("user") or {}).get("id"))
        return self.accounts[account]

    def take(self, message):
        if message.get("chat", {}).get("type") != "private":
            return
        sender, account = message.get("from", {}), message.get("business_connection_id")
        text, place = message.get("text") or message.get("caption") or "", str(message["chat"]["id"])
        found = [(kind, message[kind]) for kind in ("document", "voice", "audio", "video", "video_note") if message.get(kind)] + ([("photo", message["photo"][-1])] if message.get("photo") else [])
        called = lambda kind, about: about.get("file_name") or {"voice": "voice.ogg", "audio": "audio.mp3", "video": "video.mp4", "video_note": "video_note.mp4", "photo": "photo.jpg"}.get(kind, kind)

        def load(words, spoken=False):
            files, sound = [], False
            for kind, about in found:
                if spoken and kind != "voice":
                    continue
                try:
                    path = self.load(about["file_id"], called(kind, about))
                except (OSError, ValueError):
                    trace("channel")
                    words = f"{words}\n(A file that came with this message could not be loaded)".strip()
                    continue
                if kind == "voice" and (spoken or not words):
                    words, sound = f"{words} {self.hearing(path)}".strip(), True
                    if not spoken:
                        continue
                files.append(path)
            return words, files, sound
        parts = [("voice message" if kind == "voice" else about.get("file_name") or {"photo": "a photo", "audio": "a sound file"}.get(kind, "a video"), [about["file_id"], called(kind, about)]) for kind, about in found]
        name, handles = " ".join(part for part in (sender.get("first_name"), sender.get("last_name")) if part), (sender.get("username"),)
        if account:
            if self.connected(account) and not self.mine(sender.get("id")) and not sender.get("is_bot"):
                self.meet({"id": str(sender.get("id")), "name": name, "handles": handles, "place": f"{place}:{account}"}, text, load, parts)
        elif not sender.get("is_bot"):
            self.incoming(sender.get("id"), name, text, place, load, handles, parts)

    def load(self, identity, name):
        info = self.api("getFile", file_id=identity)
        data, _ = net.request(f"{self.base}/file/bot{self.secret['token']}/{info['file_path']}", raw=True, timeout=90, limit=60 << 20)
        return self.save(name.replace(" ", ""), data)

    def fetch(self, ref):
        return [self.load(*ref)]

    def to(self, place):
        chat, _, account = str(place).partition(":")
        return {"chat_id": chat, **({"business_connection_id": account} if account else {})}

    def typing(self, place=None):
        place = place or self.owner().get("place")
        if place:
            try:
                self.api("sendChatAction", 10, **self.to(place), action="typing")
            except OSError:
                pass

    def deliver(self, text, files=(), place=None, voice=False):
        place = place or self.owner().get("place")
        if not place:
            raise ValueError("Telegram is not paired yet")
        for part in self.pieces(text, 4000):
            self.api("sendMessage", **self.to(place), text=part)
        for path in files:
            path = Path(path)
            kind = "voice" if voice else "photo" if documents.is_image(path) and path.stat().st_size < 9 << 20 else "document"
            net.multipart(f"{self.base}/bot{self.secret['token']}/send{kind.capitalize()}", self.to(place), {kind: (path.name, path.read_bytes(), mimetypes.guess_type(path.name)[0] or "application/octet-stream")})


class Discord(Channel):
    DIRECT = "Discord needs somebody who wrote to you before, or the user ID, a long number."
    CLOSED = "You have to be on a server together, and the person has to allow private messages from it."

    def direct(self, address):
        return address if re.fullmatch(r"\d{15,21}", address) else ""

    def place_of(self, identity):
        return net.request(f"{self.API}/users/@me/channels", "POST", self.head(), {"recipient_id": identity})["id"]

    API = "https://discord.com/api/v10"

    def __init__(self, bot_id, item):
        super().__init__(bot_id, item)
        self.rooms = discord_voice.Rooms(self)
        self.me = self.gate = None

    def member(self, guild):
        try:
            net.request(f"{self.API}/guilds/{guild}/members/{self.owner()['owner']}", None, self.head())
            return True
        except urllib.error.HTTPError:
            return False

    def close(self):
        super().close()
        self.rooms.close()

    def head(self):
        return {"Authorization": f"Bot {self.secret['token']}", "User-Agent": "DiscordBot (https://github.com, 1.0)"}

    def connect(self):
        address = net.request(f"{self.API}/gateway/bot", None, self.head())["url"]
        link = self.gate = WebSocket(address + "/?v=10&encoding=json")
        link.settimeout(90)
        self.count = None
        try:
            hello = json.loads(link.receive())
            beat = hello["d"]["heartbeat_interval"] / 1000

            def pulse():
                time.sleep(beat * random.random())
                while self.live and link.sock.fileno() >= 0:
                    try:
                        link.send(json.dumps({"op": 1, "d": self.count}))
                    except OSError:
                        return
                    time.sleep(beat)
            background(pulse, name="discord-pulse")
            link.send(json.dumps({"op": 2, "d": {"token": self.secret["token"], "intents": 1 << 12 | (1 | 1 << 7 if self.owner().get("calls") else 0), "properties": {"os": "linux", "browser": "atlas", "device": "atlas"}}}))
            while self.live:
                event = json.loads(link.receive())
                self.count = event.get("s") or self.count
                if event["op"] == 7 or event["op"] == 9:
                    raise Closed("Reconnect")
                if event.get("t") == "READY":
                    self.me = event["d"]["user"]["id"]
                    self.tell("online" if self.owner().get("owner") else "pairing")
                    self.missed()
                if self.owner().get("calls") and event["op"] == 0 and self.me:
                    self.rooms.event(event["t"], event["d"])
                if event.get("t") == "MESSAGE_CREATE" and not event["d"].get("guild_id"):
                    data = event["d"]
                    if data["author"].get("bot") or data["author"]["id"] == self.me or not self.fresh(data):
                        continue
                    load, parts = self.carried(data, data["channel_id"])
                    self.incoming(data["author"]["id"], data["author"].get("global_name") or data["author"].get("username", ""), data.get("content", ""), data["channel_id"], load, (data["author"].get("username"),), parts)
        finally:
            link.close()

    def fresh(self, data):
        place = f"discord:{self.item['id']}"
        if int(data["id"]) <= int(marks.get(place) or 0):
            return False
        marks.set(place, data["id"])
        return True

    def load(self, data):
        return self.attached([(item["filename"], item["url"]) for item in data.get("attachments", [])], {})

    def carried(self, data, place):
        listed = data.get("attachments", [])
        return self.loader([(item["filename"], item["url"]) for item in listed], {}, data.get("content"), [[place, data.get("id"), number] for number in range(len(listed))])

    def fetch(self, ref):
        place, message, number = ref
        item = net.request(f"{self.API}/channels/{place}/messages/{message}", None, self.head())["attachments"][number]
        return self.attached([(item["filename"], item["url"])], {})

    def missed(self):
        current, last = self.owner(), marks.get(f"discord:{self.item['id']}")
        if not (current.get("owner") and current.get("place") and last):
            return
        rows, own = [], []
        for place in self.places():
            try:
                found = net.request(f"{self.API}/channels/{place}/messages?after={last}&limit=50", None, self.head())
            except urllib.error.HTTPError:
                continue
            rows += [{**row, "channel_id": place} for row in found] if isinstance(found, list) else []
        for row in sorted(rows, key=lambda row: int(row["id"])):
            if row["author"].get("bot") or row["author"]["id"] == self.me or not self.fresh(row):
                continue
            if self.mine(row["author"]["id"]):
                own.append((row.get("content", ""), self.load(row)))
            else:
                load, parts = self.carried(row, row["channel_id"])
                self.incoming(row["author"]["id"], row["author"].get("global_name") or row["author"].get("username", ""), row.get("content", ""), row["channel_id"], load, (row["author"].get("username"),), parts)
        self.catch_up(own)

    def typing(self, place=None):
        place = place or self.owner().get("place")
        if place:
            try:
                net.request(f"{self.API}/channels/{place}/typing", "POST", self.head(), b"", timeout=10)
            except OSError:
                pass

    def deliver(self, text, files=(), place=None, voice=False):
        place = place or self.owner().get("place")
        if not place:
            raise ValueError("Discord is not paired yet")
        for part in self.pieces(text, 1900):
            net.request(f"{self.API}/channels/{place}/messages", "POST", self.head(), {"content": part})
        for path in files:
            path = Path(path)
            if voice and self.spoken(place, path):
                continue
            net.multipart(f"{self.API}/channels/{place}/messages", {}, {"files[0]": (path.name, path.read_bytes(), mimetypes.guess_type(path.name)[0] or "application/octet-stream")}, self.head())

    def spoken(self, place, path):
        try:
            seconds, curve = shape(path)
            about = {"flags": 8192, "attachments": [{"id": "0", "filename": "voice-message.ogg", "duration_secs": round(seconds, 2), "waveform": base64.b64encode(bytes(curve)).decode()}]}
            net.multipart(f"{self.API}/channels/{place}/messages", {"payload_json": json.dumps(about)}, {"files[0]": ("voice-message.ogg", path.read_bytes(), "audio/ogg")}, self.head())
            return True
        except (OSError, ValueError, VoiceError):
            trace("channel")
            return False


class Slack(Channel):
    DIRECT = "Slack needs somebody who wrote to you before, or the member ID from the profile of the person, such as U012ABCDEF."
    CLOSED = "The Slack app needs the scope im:write for that."

    def direct(self, address):
        return address.upper() if re.fullmatch(r"[UW][A-Z0-9]{6,}", address.upper()) and any(letter.isdigit() for letter in address) else ""

    def place_of(self, identity):
        return self.api("conversations.open", users=identity)["channel"]["id"]

    def __init__(self, bot_id, item):
        super().__init__(bot_id, item)
        self.names = {}

    def api(self, method, token="token", **values):
        answer = net.request(f"https://slack.com/api/{method}", "POST", {"Authorization": f"Bearer {self.secret[token]}"}, form=values)
        if not answer.get("ok"):
            raise connectors.AppError(f"Slack reported {answer.get('error')}")
        return answer

    def connect(self):
        address = self.api("apps.connections.open", "app")["url"]
        self.me = self.api("auth.test").get("user_id")
        link = WebSocket(address)
        link.settimeout(120)
        self.tell("online" if self.owner().get("owner") else "pairing")
        self.missed()
        try:
            while self.live:
                event = json.loads(link.receive())
                if event.get("envelope_id"):
                    link.send(json.dumps({"envelope_id": event["envelope_id"]}))
                if event.get("type") == "disconnect":
                    return
                data = (event.get("payload") or {}).get("event") or {}
                if data.get("type") == "message" and data.get("channel_type") == "im" and not data.get("bot_id") and data.get("user") != self.me and data.get("subtype") in (None, "file_share") and self.fresh(data):
                    self.hear(data, data["channel"])
        finally:
            link.close()

    def fresh(self, data):
        place, moment = f"slack:{self.item['id']}", data.get("ts") or "0"
        if float(moment) <= float(marks.get(place) or 0):
            return False
        marks.set(place, moment)
        return True

    def load(self, data):
        return self.attached([(item["name"], item["url_private"]) for item in data.get("files", []) if item.get("url_private")], self.heading())

    def heading(self):
        return {"Authorization": f"Bearer {self.secret['token']}"}

    def hear(self, data, place):
        load, parts = self.loader([(item["name"], item["url_private"]) for item in data.get("files", []) if item.get("url_private")], self.heading(), data.get("text"))
        self.incoming(data["user"], "" if self.mine(data["user"]) or not self.owner().get("owner") else self.called(data["user"]), data.get("text", ""), place, load, (), parts)

    def called(self, identity):
        if identity not in self.names:
            try:
                about = self.api("users.info", user=identity)["user"]
                self.names[identity] = (about.get("profile") or {}).get("display_name") or about.get("real_name") or about.get("name") or identity
            except (connectors.AppError, OSError, KeyError):
                self.names[identity] = identity
        return self.names[identity]

    def missed(self):
        current, last = self.owner(), marks.get(f"slack:{self.item['id']}")
        if not (current.get("owner") and current.get("place") and last):
            return
        rows, own = [], []
        for place in self.places():
            try:
                rows += [{**row, "channel": place} for row in self.api("conversations.history", channel=place, oldest=last, limit=50).get("messages", [])]
            except (connectors.AppError, urllib.error.HTTPError):
                continue
        for row in sorted(rows, key=lambda row: float(row["ts"])):
            if not row.get("user") or row.get("bot_id") or row["user"] == self.me or not self.fresh(row):
                continue
            if self.mine(row["user"]):
                own.append((row.get("text", ""), self.load(row)))
            else:
                self.hear(row, row["channel"])
        self.catch_up(own)

    def deliver(self, text, files=(), place=None, voice=False):
        place = place or self.owner().get("place")
        if not place:
            raise ValueError("Slack is not paired yet")
        for part in self.pieces(text, 3500):
            self.api("chat.postMessage", channel=place, text=part)
        for path in files:
            path = Path(path)
            ticket = self.api("files.getUploadURLExternal", filename=path.name, length=path.stat().st_size)
            net.request(ticket["upload_url"], "POST", {"Content-Type": "application/octet-stream"}, path.read_bytes(), timeout=120)
            self.api("files.completeUploadExternal", files=json.dumps([{"id": ticket["file_id"], "title": path.name}]), channel_id=place)


class Matrix(Channel):
    DIRECT = "Matrix needs the full name, such as @anna:matrix.org."

    def direct(self, address):
        return address if re.fullmatch(r"@[^:\s]+:\S+", address) else ""

    def place_of(self, identity):
        return self.api("POST", "/createRoom", {"invite": [identity], "is_direct": True, "preset": "trusted_private_chat"})["room_id"]

    def api(self, method, path, data=None, timeout=45, query=None):
        return net.request(f"{self.secret['url'].rstrip('/')}/_matrix/client/v3{path}" + ("?" + urllib.parse.urlencode(query) if query else ""), method, {"Authorization": f"Bearer {self.secret['token']}"}, data, timeout=timeout)

    def connect(self):
        me = self.api("GET", "/account/whoami")["user_id"]
        place = f"matrix:{self.item['id']}"
        mark = marks.get(place)
        if mark:
            try:
                self.api("GET", "/sync", query={"timeout": 0, "since": mark, "filter": json.dumps({"room": {"rooms": []}})})
            except urllib.error.HTTPError as error:
                mark = None if error.code == 400 else mark
        if not mark:
            mark = self.api("GET", "/sync", query={"timeout": 0})["next_batch"]
            marks.set(place, mark)
        self.tell("online" if self.owner().get("owner") else "pairing")
        while self.live:
            answer = self.api("GET", "/sync", query={"timeout": 25000, "since": mark})
            mark = answer["next_batch"]
            rooms = answer.get("rooms", {})
            if rooms:
                marks.set(place, mark)
            for room in rooms.get("invite", {}):
                self.api("POST", f"/rooms/{urllib.parse.quote(room)}/join", {})
            for room, content in rooms.get("join", {}).items():
                for event in content.get("timeline", {}).get("events", []):
                    if event.get("type") == "m.room.message" and event["sender"] != me:
                        self.hear(event["sender"], event["content"], room)

    FILES = ("m.file", "m.image", "m.audio", "m.video")

    def hear(self, sender, content, room):
        kind, text, items = content.get("msgtype"), content.get("body", ""), []
        if kind in self.FILES and str(content.get("url", "")).startswith("mxc://"):
            name = content.get("filename") or text or "file"
            text, items = "" if text == name else text, [(name if Path(name).suffix else name + (mimetypes.guess_extension((content.get("info") or {}).get("mimetype") or "") or ""), content["url"])]
        elif kind != "m.text" and not (kind == "m.notice" and self.mine(sender)):
            return
        load, parts = self.loader(items, self.heading(), text)
        self.incoming(sender, sender.split(":")[0].lstrip("@"), text, room, load, (), parts)

    def heading(self):
        return {"Authorization": f"Bearer {self.secret['token']}"}

    def bring(self, address, head):
        place = urllib.parse.quote(address.removeprefix("mxc://"))
        try:
            return super().bring(f"{self.secret['url'].rstrip('/')}/_matrix/client/v1/media/download/{place}", head)
        except urllib.error.HTTPError as error:
            if error.code not in (400, 404, 405):
                raise
            return super().bring(f"{self.secret['url'].rstrip('/')}/_matrix/media/v3/download/{place}", head)

    def deliver(self, text, files=(), place=None, voice=False):
        place = place or self.owner().get("place")
        if not place:
            raise ValueError("Matrix is not paired yet")

        def send(content):
            self.api("PUT", f"/rooms/{urllib.parse.quote(place)}/send/m.room.message/{secrets.token_hex(8)}", content)
        for part in self.pieces(text, 8000):
            send({"msgtype": "m.text", "body": part})
        for path in files:
            path = Path(path)
            kind = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            answer = net.request(f"{self.secret['url'].rstrip('/')}/_matrix/media/v3/upload?filename={urllib.parse.quote(path.name)}", "POST", {"Authorization": f"Bearer {self.secret['token']}", "Content-Type": kind}, path.read_bytes(), timeout=120)
            about = {"msgtype": "m.image" if kind.startswith("image") else "m.audio" if voice else "m.file", "body": path.name, "url": answer["content_uri"], "info": {"mimetype": kind}}
            if voice:
                about["org.matrix.msc3245.voice"] = {}
                try:
                    seconds, curve = shape(path, 100)
                    about["info"]["duration"] = round(seconds * 1000)
                    about["org.matrix.msc1767.audio"] = {"duration": round(seconds * 1000), "waveform": [value * 4 for value in curve]}
                except (OSError, ValueError, VoiceError):
                    trace("channel")
            send(about)


class Email(Channel):
    DIRECT = "Give the email address."

    def direct(self, address):
        return address.lower() if re.fullmatch(r"[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+", address) else ""

    def __init__(self, bot_id, item):
        super().__init__(bot_id, item)
        self.passed = set()
        self.valid = 0

    def connect(self):
        connectors.mailbox(self.secret).logout()
        current = self.owner()
        if not current.get("owner"):
            self.item = bots.add_part(self.bot_id, "channels", {**current, "owner": self.secret["owner"].lower(), "place": self.secret["owner"]})
        self.tell("online")
        while self.live:
            box = connectors.mailbox(self.secret)
            try:
                box.select("INBOX")
                self.valid = int((box.response("UIDVALIDITY")[1] or [0])[0] or 0)
                quick = mails.able(box)
                self.collect(box)
                while self.live and quick:
                    quick = mails.idle(box, lambda: self.live)
                    self.collect(box)
            finally:
                mails.leave(box)
            for _ in range(120):
                if not self.live:
                    return
                time.sleep(0.5)

    def collect(self, box):
        if not self.live:
            return
        found = box.uid("search", None, f'(UNSEEN FROM "{re.sub(chr(34), "", self.secret["owner"])}")')[1]
        for identity in (found[0] or b"").split():
            if identity in self.passed:
                continue
            data = box.uid("fetch", identity, "(BODY.PEEK[])")[1]
            if not data or not data[0]:
                continue
            message = email.message_from_bytes(data[0][1])
            subject = connectors.decode(message["Subject"])
            if self.item["code"].lower() not in subject.lower() or mails.machine(message):
                self.passed.add(identity)
                continue
            box.uid("store", identity, "+FLAGS", "(\\Seen)")
            if connectors.sender(message) != self.secret["owner"].lower():
                continue
            self.subject = subject
            background(self.handle, self.words(message), self.files(message), False, name="mail")
        self.others(box)

    def words(self, message):
        return re.split(r"\n\s*(?:On .+wrote:|Am .+schrieb.*:|-{3,} ?Original)|\n>", connectors.body_of(message)[0])[0].strip()

    def files(self, message):
        return [self.save(*part) for part in connectors.enclosed(message)]

    def fetch(self, ref):
        valid, number, place = ref
        box = connectors.mailbox(self.secret, "INBOX")
        try:
            data = box.uid("fetch", str(number), "(BODY.PEEK[])")[1] if int((box.response("UIDVALIDITY")[1] or [0])[0] or 0) == valid else None
        finally:
            mails.leave(box)
        if not data or not data[0]:
            raise ValueError("This mail is not in the inbox anymore")
        return [self.save(*connectors.enclosed(email.message_from_bytes(data[0][1]))[place])]

    def others(self, box):
        place, mark = f"mails-others:{self.item['id']}", marks.get(f"mails-others:{self.item['id']}")
        if not trust.active(self.owner()):
            return marks.set(place, None) if mark else None
        if not mark or mark["valid"] != self.valid:
            return marks.set(place, {"valid": self.valid, "last": max(mails.Watch.numbers(box, "UID *"), default=0)})
        for number in [number for number in sorted(mails.Watch.numbers(box, f"UID {mark['last'] + 1}:*")) if number > mark["last"]]:
            if not self.live:
                return
            try:
                self.letter(box, str(number))
            except (OSError, imaplib.IMAP4.error):
                raise
            except Exception:
                trace("channel")
            marks.set(place, {"valid": self.valid, "last": number})

    def letter(self, box, number):
        def fetch(part):
            data = box.uid("fetch", number, f"(BODY.PEEK[{part}])")[1]
            return next((row[1] for row in data or [] if isinstance(row, tuple)), b"")
        head = email.message_from_bytes(fetch("HEADER"))
        address, machine = connectors.sender(head), mails.machine(head)
        if "@" not in address or address in (self.secret["owner"].lower(), self.secret["user"].lower()):
            return
        who = {"id": address, "name": mails.named(head) or address, "place": address}
        if not trust.level(self.owner(), who):
            return None if machine else self.knock(who, f"Mail with the subject: {connectors.decode(head['Subject'])[:300]}")
        raw = fetch("")
        message = email.message_from_bytes(raw)
        who |= {"subject": connectors.decode(message["Subject"])[:300], "letter": str(message["Message-ID"] or "").strip()[:300], "machine": machine}
        if trust.level(self.owner(), who) == "act" or trust.listed(self.owner(), who):
            who |= {"proven": proof.proven(raw, address), "doubt": "Only read, because the mail could not prove that it really comes from this address"}
        text = f"{who['subject']}\n\n{self.words(message)}".strip()
        self.meet(who, text, lambda words, spoken=False: (words, [] if spoken else self.files(message), False), [(name, [self.valid, number, place]) for place, name in enumerate(connectors.body_of(message)[1])])

    subject = ""

    def deliver(self, text, files=(), place=None, voice=False):
        if place and place.lower() != self.secret["owner"].lower():
            about = (marks.get(f"people:{self.item['id']}") or {}).get(place.lower()) or {}
            subject = about.get("subject") or f"Message from {(store.get('bots', self.bot_id) or {}).get('name', 'ATLAS')}"
            subject, more = subject if subject.lower().startswith("re:") or not about.get("subject") else "Re: " + subject, {"reply_to": about.get("letter")}
        else:
            place, more = self.secret["owner"], {}
            subject = self.subject or f"[{self.item['code']}] Message from {(store.get('bots', self.bot_id) or {}).get('name', 'ATLAS')}"
            subject = subject if subject.lower().startswith("re:") or not self.subject else "Re: " + subject
        connectors.mail(self.secret, "send", {"to": place, "subject": subject, "body": text or "See the attachment.", "attachment": files[0] if files else None, "machine": True, **more}, self.bot_id)
        for path in files[1:]:
            connectors.mail(self.secret, "send", {"to": place, "subject": subject, "body": "", "attachment": path, "machine": True, **more}, self.bot_id)


class Website(Channel):
    FIND = r"""const fields = [...document.querySelectorAll('textarea,[contenteditable=true],[role=textbox],input[type=text]')].filter(e => { const b = e.getBoundingClientRect(); return b.width > 60 && b.height > 8 && !/search|suche|buscar|recherche|cerca|zoek/i.test((e.ariaLabel || '') + (e.placeholder || '') + (e.title || '')); }); const field = [...document.querySelectorAll('input[type=password]')].some(e => e.offsetWidth) ? null : fields.sort((a, b) => b.getBoundingClientRect().bottom - a.getBoundingClientRect().bottom)[0];"""
    READ = "(() => { " + FIND + r""" if (!field) return null; let box = field; while (box.parentElement && box.getBoundingClientRect().height < innerHeight * 0.6) box = box.parentElement; return box.innerText.slice(-9000); })()"""
    BOX = "(() => { " + FIND + r""" if (!field) return 'none'; field.focus(); if (field.isContentEditable) { const caret = getSelection(); caret.selectAllChildren(field); caret.collapseToEnd(); } return field.tagName === 'INPUT' ? 'line' : 'ok'; })()"""
    ATTACH = "(() => { " + FIND + r""" if (!field) return false; const data = new DataTransfer(); data.items.add(new File([Uint8Array.from(atob(CONTENT), c => c.charCodeAt(0))], NAME, { type: KIND })); field.focus(); const paste = new ClipboardEvent('paste', { clipboardData: data, bubbles: true, cancelable: true }); if (!paste.clipboardData?.files.length) Object.defineProperty(paste, 'clipboardData', { value: data }); if (!field.dispatchEvent(paste)) return true; field.dispatchEvent(new DragEvent('dragenter', { dataTransfer: data, bubbles: true, cancelable: true })); field.dispatchEvent(new DragEvent('dragover', { dataTransfer: data, bubbles: true, cancelable: true })); return !field.dispatchEvent(new DragEvent('drop', { dataTransfer: data, bubbles: true, cancelable: true })); })()"""
    PICKER = r"""[...document.querySelectorAll('input[type=file]')].filter(e => !e.accept || e.accept.includes('*/*') || (KIND.startsWith('image/') && e.accept.includes('image'))).at(-1)"""

    def __init__(self, bot_id, item):
        super().__init__(bot_id, item)
        self.sent, self.shown = [], []
        self.landed = None
        self.patience = self.sought = 0
        self.calls = page_calls.PageCalls(self)

    def host(self, page):
        return urllib.parse.urlsplit(page.driver.run("location.href") or "").netloc

    def here(self, page):
        return self.host(page) in (urllib.parse.urlsplit(self.item["url"]).netloc, self.landed)

    def page(self, audio=None):
        from .browser import browsers
        page = browsers.get(self.bot_id, audio or channels.sound_of(self.bot_id))
        wanted = urllib.parse.urlsplit(self.item["url"]).netloc
        with page_lock(self.bot_id):
            here = self.host(page)
            if here not in (wanted, self.landed) and time.time() > self.patience:
                page.open(self.item["url"])
                time.sleep(4)
                self.landed = self.host(page)
                self.patience = time.time() + 600 if self.landed != wanted else 0
        return page

    @property
    def mark(self):
        return f"website:{self.item['id']}"

    def connect(self):
        from .browser import BrowserError
        from .tasks import tasks
        if not self.owner().get("owner"):
            self.item = bots.add_part(self.bot_id, "channels", {**self.owner(), "owner": "page", "place": "page"})
        self.shown = list(marks.get(self.mark) or ())
        known = set(self.shown)
        try:
            while self.live:
                if tasks.of_bot(self.bot_id):
                    self.patience = 0
                elif not self.calls.busy:
                    known = self.look(known)
                for step in range(16):
                    if not self.live:
                        return
                    if step % 3 == 0 and self.owner().get("calls"):
                        self.calls.watch()
                    time.sleep(0.5)
        except BrowserError as error:
            raise ValueError(str(error)) from error

    def look(self, known):
        page = self.page()
        text = page.driver.run(self.READ)
        if text is None and self.owner().get("caller") and time.time() > self.sought:
            self.sought = time.time() + 300
            text = page.driver.run(self.READ) if self.calls.open_talk(page) else None
        if text is None:
            self.tell("waiting", "Open the browser, sign in there and open your conversation")
            return known
        self.tell("online")
        lines = [(fingerprint(line), line.strip()) for line in text.splitlines() if line.strip()]
        if not lines:
            return known
        view = [key for key, _ in lines]
        more = Counter(view) - Counter(self.shown)
        if known and len(known & set(view)) >= min(3, len(set(view)), len(known)):
            added = {place for tag, start, _, low, high in SequenceMatcher(None, self.shown, view, False).get_opcodes() if tag in ("insert", "replace") and self.shown and start >= len(self.shown) - 4 for place in range(low, high)}
            fresh = [line for place, (key, line) in enumerate(lines) if (key not in known or place in added and more[key] and plain(line) in REPEATED) and not re.fullmatch(MOMENT, line) and not self.own(line) and not (time.time() < self.calls.rest and re.fullmatch(CALLED, line))]
            if fresh and trust.rule(self.owner()).get("here") == "read":
                self.reader.add({"id": "page", "name": "Somebody"}, "\n".join(fresh[-12:]))
            elif fresh:
                background(self.handle, "\n".join(fresh[-12:]), [], False, name="website-message")
        if view != self.shown:
            self.shown = view
            marks.set(self.mark, view[-400:])
        return set(view) | (known if len(known) < 3000 else set())

    def own(self, line):
        return any(line == text or min(len(line), len(text)) >= 12 and (line in text or text in line) for text in self.sent)

    def deliver(self, text, files=(), place=None, voice=False):
        if trust.rule(self.owner()).get("here") == "read":
            raise ValueError(f"The conversation on {self.item['name']} is only read. Nothing is written there")
        page = self.page()
        with page_lock(self.bot_id):
            missing = [str(path) for path in files if not self.attach(page, Path(path))]
            if missing:
                text = f"{text}\n\nThis could not be attached here. You find it on the computer: {', '.join(missing)}".strip()
            for part in self.pieces(text, 3000):
                state = page.driver.run(self.BOX)
                if state == "none":
                    raise ValueError("No message field was found on the page. Is the bot signed in there?")
                written = [re.sub(r"\s*\n\s*", " ", part)] if state == "line" else part.split("\n")
                self.sent = (self.sent + [line.strip() for line in written if line.strip()])[-80:]
                for number, line in enumerate(written):
                    if number:
                        page.driver.newline()
                    page.driver.keys(line)
                page.driver.keys(page.driver.ENTER)
                time.sleep(0.4)

    def attach(self, page, path):
        kind = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        values = {"NAME": json.dumps(path.name), "KIND": json.dumps(kind)}
        self.sent = (self.sent + [path.name])[-80:]
        done = False
        if path.stat().st_size < 16 << 20:
            values["CONTENT"] = json.dumps(base64.b64encode(path.read_bytes()).decode())
            done = bool(page.driver.run(re.sub("NAME|KIND|CONTENT", lambda found: values[found[0]], self.ATTACH)))
        if not done:
            done = page.driver.upload(self.PICKER.replace("KIND", values["KIND"]), str(page.reachable(path)))
        if done:
            time.sleep(2.5)
            page.driver.keys(page.driver.ENTER)
            time.sleep(1.5)
        return done


class App(Channel):
    @property
    def HINT(self):
        return f"[This message came from {self.item['app']} on this computer, through its notification. A notification can be cut off, and photos, voice messages and files are only named in it. If something is missing, look at the conversation in the app first, with your desktop tools. Your answer is written into the conversation by itself, so do not send it there yourself.]"

    def connect(self):
        from .app_chats import chats
        item = self.owner()
        writes = trust.owned(item) or any(person["level"] == "act" for person in trust.rule(item).get("people") or [])
        if writes and chats.missing():
            raise ValueError(chats.missing())
        try:
            if writes:
                chats.open(item["app"])
            chats.notices.listen(item["id"], item["app"], self.arrived)
            self.tell("online")
            while self.live:
                if writes and chats.missing() or not chats.notices.alive():
                    raise ValueError(writes and chats.missing() or "The notifications are read again in a moment")
                if self.late and not system.locked():
                    late, self.late = self.late, []
                    self.tell("online")
                    for text, files, place in late:
                        self.deliver(text, files, place)
                time.sleep(1)
        except DesktopError as error:
            raise ValueError(str(error)) from error
        finally:
            chats.notices.forget(item["id"], self.arrived)

    def __init__(self, bot_id, item):
        super().__init__(bot_id, item)
        self.late = []

    DIRECT = "Give the name exactly as the app shows it."

    def direct(self, address):
        return address

    def handed(self, chats, item, path):
        try:
            return chats.hand_over(item, [path])
        except (DesktopError, OSError, ValueError):
            trace("channel")
            return False

    def arrived(self, title, text):
        from .app_chats import by, clean
        item, silent = self.owner(), "[A message without text, for example a photo or a voice message]"
        if item.get("caller") and by(item["caller"], title):
            return background(self.handle, text or silent, [], False, name="app-message")
        name = clean(title)[:80]
        if name and (trust.active(item) or item.get("caller")):
            known = trust.listed(item, {"id": name, "name": name})
            self.meet({"id": known["id"] if known else name, "name": name, "place": known["id"] if known else name}, text or silent)

    def deliver(self, text, files=(), place=None, voice=False):
        from .app_chats import chats
        item = {**self.owner(), "bot_id": self.bot_id}
        guest = place not in (None, "", item.get("place"))
        item["caller"] = place if guest else item.get("caller")
        if not item["caller"]:
            raise ValueError(f"{self.item['app']} is only read. There is no conversation with your user there")
        if guest and chats.missing():
            raise ValueError(chats.missing())
        if system.locked():
            self.late.append((text, list(files), place))
            return self.tell("waiting", "The screen is locked. The answer is written as soon as it is unlocked")
        if files:
            left = [str(path) for path in files if not self.handed(chats, item, str(path))]
            if left and voice:
                raise ValueError(f"The voice message could not be put into the conversation in {self.item['app']}. Write the text instead")
            if left:
                text = f"{text}\n\n{'A file could not be sent here.' if guest else 'You find it on the computer: ' + ', '.join(left)}".strip()
        try:
            for part in self.pieces(text, 3000):
                chats.send(item, part)
        except ValueError as error:
            self.tell("error", str(error))
            raise
        self.tell("online")


def plain(text):
    return re.sub(r"[^\w]", "", text.lower())


def fingerprint(line):
    return hashlib.blake2s(line.strip().encode(), digest_size=6).hexdigest()


LOCKS = {}


def page_lock(bot_id):
    return LOCKS.setdefault(bot_id, threading.RLock())


PHONES = ("sms", "imessage", "bluebubbles")
CLASSES = {"telegram": Telegram, "discord": Discord, "slack": Slack, "matrix": Matrix, "email": Email, "website": Website, "app": App}


class Channels:
    def __init__(self):
        self.items = {}
        bus.on("approval", self.approval)
        bus.on("approval_closed", self.closed)
        bus.on("finished", self.report)
        bus.on("failed", self.report)

    def open(self, bot_id, item):
        self.close(item["id"])
        from . import phones
        channel = self.items[item["id"]] = (CLASSES.get(item["kind"]) or phones.CLASSES[item["kind"]])(bot_id, item)
        background(channel.loop, name=f"channel-{item['kind']}")
        return channel

    def start(self):
        for bot in store.all("bots"):
            for item in bot.get("channels", []):
                self.open(bot["id"], item)

    def add(self, bot_id, kind, values):
        info = next(item for item in KINDS if item["id"] == kind)
        values = {key: str(value).strip() for key, value in values.items() if str(value).strip()}
        for field in info["fields"]:
            if not field.get("optional") and not values.get(field["id"]):
                raise ValueError(f"{field['name']} is missing")
        if kind == "app":
            return self.add_app(bot_id, **values)
        if values.get("url") and not re.match(r"https?://", values["url"]):
            values["url"] = "https://" + values["url"]
        item = {"kind": info.get("as", kind), "name": values.get("name") or info["name"], "url": values.get("url") or info.get("url", ""), "code": "atlas-" + "".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(6))}
        if kind in PHONES:
            from . import phones
            item.update(phones.prepare(kind, values, {field["id"]: field["name"].split(",")[0] for field in info["fields"]}))
        item = bots.add_part(bot_id, "channels", item, values)
        self.open(bot_id, item)
        return item

    def add_app(self, bot_id, app, caller=""):
        from .app_chats import chats
        caller = " ".join(caller.split())[:80]
        if caller and chats.missing():
            raise ValueError(chats.missing())
        try:
            name = desktop.find(app)["name"]
        except DesktopError as error:
            raise ValueError(str(error)) from error
        for bot in store.all("bots"):
            if any(item["kind"] == "app" and item["app"] == name and item["caller"].lower() == caller.lower() for item in bot.get("channels", [])):
                raise ValueError(f"{bot['name']} already answers {caller} in {name}" if caller else f"{bot['name']} already reads {name}")
        item = bots.add_part(bot_id, "channels", {"kind": "app", "name": name, "app": name, "caller": caller, "owner": "app", "place": "app", "owner_name": caller, "url": "", "code": "", **({} if caller else {"trust": {"all": "read", "people": [], "tell": "", "since": time.time()}})})
        self.open(bot_id, item)
        return item

    def trust(self, bot_id, identity, values):
        bot = bots.get(bot_id)
        item = next((item for item in bot.get("channels", []) if item["id"] == identity), None)
        if not item:
            raise ValueError("This messaging app is not connected anymore")
        fresh = trust.clean(item, values)
        if item["kind"] == "app" and any(person["level"] == "act" for person in fresh["people"]):
            from .app_chats import chats
            if chats.missing():
                raise ValueError(chats.missing())
        if fresh["tell"] not in ("", "no", "atlas") and not any(part["id"] == fresh["tell"] and trust.owned({**part, "trust": fresh} if part["id"] == identity else part) for part in bot.get("channels", [])):
            raise ValueError("The bot cannot reach you there. Choose another place for the messages")
        item = bots.add_part(bot_id, "channels", {**item, "trust": fresh})
        channel = self.items.get(identity)
        if item["kind"] in ("app", "email") or not channel:
            channel = self.open(bot_id, item)
        else:
            channel.item = item
            channel.knocks = {key: who for key, who in channel.knocks.items() if not trust.level(item, {**who, **((marks.get(f"people:{identity}") or {}).get(key) or {})})}
        self.withdraw(bot_id, item)
        bus.emit("channel", bot_id=bot_id, channel=channel.view())
        return item

    def withdraw(self, bot_id, item):
        from .tasks import tasks
        known = marks.get(f"people:{item['id']}") or {}
        for chat in store.all("chats", "bot_id=?", (bot_id,)):
            guest = chat.get("guest") if chat.get("channel") == item["id"] else None
            if guest and tasks.running(chat["id"]) and trust.level(item, {**guest, **(known.get(guest["id"]) or {})}) != "act":
                tasks.stop(chat["id"])

    def wants_line(self):
        return any(channel.item["kind"] == "website" and channel.owner().get("calls") for channel in list(self.items.values()))

    def sound_of(self, bot_id):
        return Bridge.ENV if any(item["kind"] == "website" and item.get("calls") for item in (store.get("bots", bot_id) or {}).get("channels", [])) else None

    def let_call(self, bot_id, identity, on, values):
        item = next(item for item in bots.get(bot_id).get("channels", []) if item["id"] == identity)
        if not self.can_call(item):
            raise ValueError(f"{item['name']} does not offer calls for bots")
        caller, room = str(values.get("caller") or "").strip()[:80], str(values.get("room") or "").strip()[:100]
        if on:
            voice.check()
            if item["kind"] == "website" and not caller:
                raise ValueError("Enter your name as the app shows it when you call. Only you are answered")
            if item["kind"] == "discord":
                discord_voice.opus()
        change = {"calls": bool(on), **({"caller": caller, "room": room} if on else {})}

        def work(job=None):
            from .call import lines
            if job:
                runtime.ensure_shield(job)
            current = next((part for part in bots.get(bot_id).get("channels", []) if part["id"] == identity), None)
            if current:
                self.open(bot_id, bots.add_part(bot_id, "channels", {**current, **change}))
                if item["kind"] == "website":
                    lines.tick(True)
        if on and item["kind"] == "discord" and not runtime.shield_ready():
            jobs.start("shield", "Encryption for calls", work)
        else:
            work()

    def can_call(self, item):
        return item["kind"] == "discord" or item["kind"] == "website" and "messages.google" not in item.get("url", "")

    def close(self, identity):
        channel = self.items.pop(identity, None)
        if channel:
            channel.close()

    def view(self):
        return {key: channel.view() for key, channel in self.items.items()}

    def find(self, bot, identity):
        wanted = str(identity or "").lower()
        for item in bot.get("channels", []):
            if wanted in (item["id"].lower(), item["name"].lower(), item["kind"]):
                return self.items.get(item["id"])
        return None

    def report(self, event):
        task = event["task"]
        chat = store.get("chats", task["chat_id"]) or {}
        channel = self.items.get(chat.get("channel"))
        if not channel or chat.get("kind") != "task" or event.get("told"):
            return
        if event["type"] == "finished":
            background(channel.finish, chat["id"], "completed", event["text"], "")
        elif not task.get("complained"):
            store.change("tasks", task["id"], complained=True)
            background(channel.finish, chat["id"], "failed", "", f"{task['title']}. {event['text'].rstrip('.')}." + (" I try again by myself." if settings.get("auto_resume") else ""))

    def approval(self, event):
        view = event["approval"]
        chat = store.get("chats", view["chat_id"]) or {}
        channel = self.items.get(chat.get("channel"))
        if channel and trust.owned(channel.owner()):
            background(channel.ask, view, chat.get("guest"))

    def closed(self, event):
        for channel in list(self.items.values()):
            if channel.asked == event["id"]:
                background(channel.answered, event["id"])

    def close_all(self):
        for key in list(self.items):
            self.close(key)


channels = Channels()
