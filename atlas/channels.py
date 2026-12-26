import email
import email.utils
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
from pathlib import Path

from . import bots, connectors, documents, net, paths
from .bus import bus
from .errors import explain
from .log import background, trace
from .permissions import approvals
from .store import marks, store, vault
from .ws import Closed, WebSocket

KINDS = [
    {"id": "telegram", "name": "Telegram", "about": "Chat, files and voice messages", "fields": [{"id": "token", "name": "Bot token", "secret": True}], "link": "https://t.me/BotFather", "help": "Write to BotFather in Telegram, send /newbot and paste the token you get."},
    {"id": "discord", "name": "Discord", "about": "Private messages with your bot", "fields": [{"id": "token", "name": "Bot token", "secret": True}], "link": "https://discord.com/developers/applications", "help": "Create an application, open Bot, copy the token and invite the bot to one of your servers so that you can write to it."},
    {"id": "slack", "name": "Slack", "about": "Private messages in your workspace", "fields": [{"id": "token", "name": "Bot token (xoxb)", "secret": True}, {"id": "app", "name": "App token (xapp)", "secret": True}], "link": "https://api.slack.com/apps", "help": "Create an app, switch on Socket Mode and the event message.im, add the scopes chat:write, im:history and files:write."},
    {"id": "matrix", "name": "Matrix", "about": "Element and other Matrix apps, rooms without encryption", "fields": [{"id": "url", "name": "Home server, for example https://matrix.org"}, {"id": "token", "name": "Access token", "secret": True}], "link": "https://app.element.io", "help": "Create an account for the bot and copy its access token from the settings."},
    {"id": "email", "name": "Email", "about": "Write mails to your bot", "fields": [{"id": "user", "name": "Email address of the bot"}, {"id": "key", "name": "App password", "secret": True}, {"id": "owner", "name": "Your own email address"}, {"id": "imap", "name": "IMAP server (empty = automatic)", "optional": True}, {"id": "smtp", "name": "SMTP server (empty = automatic)", "optional": True}], "link": "", "help": "The bot answers mails from your address that have the pairing code in the subject."},
    {"id": "website", "name": "Chat website", "about": "WhatsApp Web, Messenger, Signal bridges, Teams and any other chat in the browser", "fields": [{"id": "name", "name": "Name"}, {"id": "url", "name": "Address of the conversation"}], "link": "", "help": "ATLAS opens the page in the browser of the bot. Sign in there once with the account of the bot. The bot reads new messages and answers on the page. Voice calls work too if the website offers them."},
]


class Channel:
    def __init__(self, bot_id, item):
        self.bot_id, self.item = bot_id, item
        self.secret = vault.get(f"channels:{item['id']}") or {}
        self.live = True
        self.state = "connecting"
        self.problem = ""

    def view(self):
        return {"id": self.item["id"], "state": self.state, "problem": self.problem}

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
                refused = isinstance(error, connectors.AppError) or error.code in (401, 403, 404)
                self.tell("error", str(error) if isinstance(error, connectors.AppError) else "The access data was not accepted" if refused else explain(error))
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

    def incoming(self, sender, name, text, place, files=(), sound=False):
        current = self.owner()
        if not current.get("owner"):
            if current["code"].lower() in text.lower():
                self.item = bots.add_part(self.bot_id, "channels", {**current, "owner": str(sender), "place": str(place), "owner_name": name})
                self.deliver(f"Hello {name}! We are connected now. You can write to me here at any time while ATLAS is running.", place=place)
                self.tell("online")
            else:
                self.deliver("This is a private assistant. Send the pairing code from ATLAS to connect.", place=place)
            return
        if str(sender) != str(current["owner"]):
            return
        if str(place) != str(current.get("place")):
            self.item = bots.add_part(self.bot_id, "channels", {**current, "place": str(place)})
        background(self.handle, text, list(files), sound, name="channel-message")

    def chat(self):
        found = store.all("chats", "bot_id=? and archived=0", (self.bot_id,), "updated desc")
        for chat in found:
            if chat.get("channel") == self.item["id"] and chat.get("kind") == "channel" and not chat.get("next"):
                return chat
        from .tasks import tasks
        return tasks.new_chat(store.get("bots", self.bot_id), self.item["name"], "channel", channel=self.item["id"], titled=True)

    def handle(self, text, files, sound):
        from .tasks import tasks
        chat = self.chat()
        waiting = approvals.pending_for(chat["id"])
        word = re.sub(r"[^\w]", "", text.lower())
        if waiting and word in ("yes", "y", "ja", "ok", "okay", "allow", "si", "oui", "always", "immer", "no", "n", "nein", "deny", "non", "stop"):
            answer = "always" if word in ("always", "immer") else "deny" if word in ("no", "n", "nein", "deny", "non", "stop") else "once"
            approvals.answer(waiting[0]["id"], answer)
            return
        if word in ("stop", "stopp") and tasks.running(chat["id"]):
            tasks.stop(chat["id"])
            self.deliver("Stopped.")
            return
        self.typing()

        def done(run, state, answer, reason):
            if state == "completed" and answer:
                self.answer(answer, run_files(run), sound)
            elif state == "failed":
                self.deliver(f"Something went wrong: {reason}")
        run, waits = tasks.send(chat["id"], text, files, kind="channel", on_done=done)
        while tasks.running(chat["id"]) is run and self.live:
            self.typing()
            time.sleep(4)

    def answer(self, text, files, sound):
        if sound:
            try:
                from .voice import voice
                bot = store.get("bots", self.bot_id)
                self.deliver("", [str(voice.record(text, bot.get("voice"), bot.get("voice_speed") or 1))], voice=True)
                if files:
                    self.deliver("", files)
                return
            except Exception:
                trace("channel")
        self.deliver(text, files)

    def typing(self):
        pass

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


def run_files(run):
    rows = store.messages(run.chat_id)
    last = next((row for row in reversed(rows) if row["role"] == "assistant"), {})
    return [path for path in last.get("files", []) if isinstance(path, str) and Path(path).is_file() and Path(path).stat().st_size < 45 << 20][:6]


class Telegram(Channel):
    @property
    def base(self):
        return (self.secret.get("server") or "https://api.telegram.org").rstrip("/")

    def api(self, method, timeout=35, **values):
        answer = net.request(f"{self.base}/bot{self.secret['token']}/{method}", "POST", data=values, timeout=timeout)
        return answer.get("result")

    def connect(self):
        me = self.api("getMe")
        if me.get("username") and me["username"] != self.item.get("user"):
            self.item = bots.add_part(self.bot_id, "channels", {**self.owner(), "user": me["username"]})
        self.tell("online" if self.owner().get("owner") else "pairing")
        place = f"telegram:{self.item['id']}"
        offset = int(marks.get(place) or 0)
        while self.live:
            for update in self.api("getUpdates", offset=offset, timeout=25, allowed_updates=["message"]) or []:
                offset = update["update_id"] + 1
                marks.set(place, offset)
                message = update.get("message") or {}
                if message.get("chat", {}).get("type") != "private":
                    continue
                files, sound = [], False
                for kind in ("document", "voice", "audio", "video", "video_note"):
                    if message.get(kind):
                        files.append(self.load(message[kind]["file_id"], message[kind].get("file_name") or f"{kind}{ {'voice': '.ogg', 'audio': '.mp3', 'video': '.mp4', 'video_note': '.mp4'}.get(kind, '')}"))
                        sound = sound or kind == "voice"
                if message.get("photo"):
                    files.append(self.load(message["photo"][-1]["file_id"], "photo.jpg"))
                sender = message.get("from", {})
                text = message.get("text") or message.get("caption") or ""
                if sound and not text:
                    from .voice import voice
                    try:
                        text = voice.transcribe_file(files[-1])
                        files = files[:-1]
                    except Exception as error:
                        text = f"(voice message that could not be understood: {error})"
                self.incoming(sender.get("id"), sender.get("first_name", ""), text, message["chat"]["id"], [path for path in files if path], sound)

    def load(self, identity, name):
        info = self.api("getFile", file_id=identity)
        data, _ = net.request(f"{self.base}/file/bot{self.secret['token']}/{info['file_path']}", raw=True, timeout=90, limit=60 << 20)
        return self.save(name.replace(" ", ""), data)

    def typing(self):
        place = self.owner().get("place")
        if place:
            try:
                self.api("sendChatAction", 10, chat_id=place, action="typing")
            except OSError:
                pass

    def deliver(self, text, files=(), place=None, voice=False):
        place = place or self.owner().get("place")
        if not place:
            raise ValueError("Telegram is not paired yet")
        for part in self.pieces(text, 4000):
            self.api("sendMessage", chat_id=place, text=part)
        for path in files:
            path = Path(path)
            kind = "voice" if voice else "photo" if documents.is_image(path) and path.stat().st_size < 9 << 20 else "document"
            net.multipart(f"{self.base}/bot{self.secret['token']}/send{kind.capitalize()}", {"chat_id": place}, {kind: (path.name, path.read_bytes(), mimetypes.guess_type(path.name)[0] or "application/octet-stream")})


class Discord(Channel):
    API = "https://discord.com/api/v10"

    def head(self):
        return {"Authorization": f"Bot {self.secret['token']}", "User-Agent": "DiscordBot (https://github.com, 1.0)"}

    def connect(self):
        address = net.request(f"{self.API}/gateway/bot", None, self.head())["url"]
        link = WebSocket(address + "/?v=10&encoding=json")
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
            link.send(json.dumps({"op": 2, "d": {"token": self.secret["token"], "intents": 1 << 12, "properties": {"os": "linux", "browser": "atlas", "device": "atlas"}}}))
            while self.live:
                event = json.loads(link.receive())
                self.count = event.get("s") or self.count
                if event["op"] == 7 or event["op"] == 9:
                    raise Closed("Reconnect")
                if event.get("t") == "READY":
                    self.me = event["d"]["user"]["id"]
                    self.tell("online" if self.owner().get("owner") else "pairing")
                if event.get("t") == "MESSAGE_CREATE" and not event["d"].get("guild_id"):
                    data = event["d"]
                    if data["author"].get("bot") or data["author"]["id"] == self.me:
                        continue
                    files = [self.save(item["filename"], net.request(item["url"], raw=True, limit=60 << 20)[0]) for item in data.get("attachments", [])]
                    self.incoming(data["author"]["id"], data["author"].get("global_name") or data["author"]["username"], data.get("content", ""), data["channel_id"], files, any(documents.is_sound(path) for path in files) and not data.get("content"))
        finally:
            link.close()

    def typing(self):
        place = self.owner().get("place")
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
            net.multipart(f"{self.API}/channels/{place}/messages", {}, {"files[0]": (path.name, path.read_bytes(), mimetypes.guess_type(path.name)[0] or "application/octet-stream")}, self.head())


class Slack(Channel):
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
        try:
            while self.live:
                event = json.loads(link.receive())
                if event.get("envelope_id"):
                    link.send(json.dumps({"envelope_id": event["envelope_id"]}))
                if event.get("type") == "disconnect":
                    return
                data = (event.get("payload") or {}).get("event") or {}
                if data.get("type") == "message" and data.get("channel_type") == "im" and not data.get("bot_id") and data.get("user") != self.me and data.get("subtype") in (None, "file_share"):
                    files = [self.save(item["name"], net.request(item["url_private"], None, {"Authorization": f"Bearer {self.secret['token']}"}, raw=True, limit=60 << 20)[0]) for item in data.get("files", [])]
                    self.incoming(data["user"], "", data.get("text", ""), data["channel"], files)
        finally:
            link.close()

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
    def api(self, method, path, data=None, timeout=45, query=None):
        return net.request(f"{self.secret['url'].rstrip('/')}/_matrix/client/v3{path}" + ("?" + urllib.parse.urlencode(query) if query else ""), method, {"Authorization": f"Bearer {self.secret['token']}"}, data, timeout=timeout)

    def connect(self):
        me = self.api("GET", "/account/whoami")["user_id"]
        mark = self.api("GET", "/sync", query={"timeout": 0})["next_batch"]
        self.tell("online" if self.owner().get("owner") else "pairing")
        while self.live:
            answer = self.api("GET", "/sync", query={"timeout": 25000, "since": mark})
            mark = answer["next_batch"]
            rooms = answer.get("rooms", {})
            for room in rooms.get("invite", {}):
                self.api("POST", f"/rooms/{urllib.parse.quote(room)}/join", {})
            for room, content in rooms.get("join", {}).items():
                for event in content.get("timeline", {}).get("events", []):
                    if event.get("type") == "m.room.message" and event["sender"] != me and event["content"].get("msgtype") in ("m.text", "m.notice"):
                        self.incoming(event["sender"], event["sender"].split(":")[0].lstrip("@"), event["content"].get("body", ""), room)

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
            send({"msgtype": "m.image" if kind.startswith("image") else "m.audio" if voice else "m.file", "body": path.name, "url": answer["content_uri"], "info": {"mimetype": kind}})


class Email(Channel):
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
                found = box.uid("search", None, f'(UNSEEN FROM "{re.sub(chr(34), "", self.secret["owner"])}")')[1]
                for identity in (found[0] or b"").split():
                    data = box.uid("fetch", identity, "(BODY.PEEK[])")[1]
                    if not data or not data[0]:
                        continue
                    message = email.message_from_bytes(data[0][1])
                    subject = connectors.decode(message["Subject"])
                    if self.item["code"].lower() not in subject.lower():
                        continue
                    box.uid("store", identity, "+FLAGS", "(\\Seen)")
                    if email.utils.parseaddr(connectors.decode(message["From"]))[1].lower() != self.secret["owner"].lower():
                        continue
                    text, _ = connectors.body_of(message)
                    text = re.split(r"\n\s*(?:On .+wrote:|Am .+schrieb.*:|-{3,} ?Original)|\n>", text)[0].strip()
                    files = [self.save(connectors.decode(part.get_filename()), part.get_payload(decode=True) or b"") for part in message.walk() if part.get_filename()]
                    self.subject = subject
                    background(self.handle, text, files, False, name="mail")
            finally:
                box.logout()
            for _ in range(120):
                if not self.live:
                    return
                time.sleep(0.5)

    subject = ""

    def deliver(self, text, files=(), place=None, voice=False):
        subject = self.subject or f"[{self.item['code']}] Message from {(store.get('bots', self.bot_id) or {}).get('name', 'ATLAS')}"
        subject = subject if subject.lower().startswith("re:") or not self.subject else "Re: " + subject
        connectors.mail(self.secret, "send", {"to": self.secret["owner"], "subject": subject, "body": text or "See the attachment.", "attachment": files[0] if files else None})
        for path in files[1:]:
            connectors.mail(self.secret, "send", {"to": self.secret["owner"], "subject": subject, "body": "", "attachment": path})


class Website(Channel):
    READ = r"""(() => { const box = document.querySelector('[role=log],[role=main],main') || document.body; return box ? box.innerText.slice(-9000) : ''; })()"""
    BOX = r"""(() => { const all = [...document.querySelectorAll('textarea,[contenteditable=true],[role=textbox],input[type=text]')].filter(e => { const b = e.getBoundingClientRect(); return b.width > 60 && b.height > 8 && !/search|suche|buscar|recherche/i.test((e.ariaLabel || '') + (e.placeholder || '') + (e.title || '')); }); const e = all.sort((a, b) => b.getBoundingClientRect().bottom - a.getBoundingClientRect().bottom)[0]; if (!e) return 'none'; e.focus(); return 'ok'; })()"""

    def page(self, audio=None):
        from .browser import browsers
        page = browsers.get(self.bot_id, audio)
        with page_lock(self.bot_id):
            here = page.driver.run("location.href") or ""
            if urllib.parse.urlsplit(here).netloc != urllib.parse.urlsplit(self.item["url"]).netloc:
                page.open(self.item["url"])
                time.sleep(4)
        return page

    def connect(self):
        from .browser import BrowserError
        from .tasks import tasks
        if not self.owner().get("owner"):
            self.item = bots.add_part(self.bot_id, "channels", {**self.owner(), "owner": "page", "place": "page"})
        known = None
        try:
            while self.live:
                if not tasks.of_bot(self.bot_id):
                    page = self.page()
                    lines = [line.strip() for line in (page.driver.run(self.READ) or "").splitlines() if line.strip()]
                    self.tell("online")
                    if known is not None:
                        fresh = [line for line in lines if line not in known and not re.fullmatch(r"[\d:.\sAPMapm]+", line)]
                        mine = getattr(self, "sent", [])
                        fresh = [line for line in fresh if not any(line in text or text in line for text in mine)]
                        if fresh and len(" ".join(fresh)) > 1:
                            self.news("\n".join(fresh[-12:]), lines)
                    known = set(lines) | (known or set() if len(known or ()) < 3000 else set())
                for _ in range(16):
                    if not self.live:
                        return
                    time.sleep(0.5)
        except BrowserError as error:
            raise ValueError(str(error)) from error

    def news(self, fresh, lines):
        background(self.handle, f"{fresh}", [], False, name="website-message")

    def deliver(self, text, files=(), place=None, voice=False):
        page = self.page()
        self.sent = (getattr(self, "sent", []) + [line.strip() for line in text.splitlines() if line.strip()])[-80:]
        with page_lock(self.bot_id):
            if text:
                if page.driver.run(self.BOX) != "ok":
                    raise ValueError("No message field was found on the page. Is the bot signed in there?")
                page.driver.keys(re.sub(r"\s*\n\s*", " ", text)[:3000])
                page.driver.keys(page.driver.ENTER)
        if files:
            raise ValueError("Files cannot be sent automatically on this website. Use the browser tools and browser_act with upload")


LOCKS = {}


def page_lock(bot_id):
    return LOCKS.setdefault(bot_id, threading.RLock())


CLASSES = {"telegram": Telegram, "discord": Discord, "slack": Slack, "matrix": Matrix, "email": Email, "website": Website}


class Channels:
    def __init__(self):
        self.items = {}
        bus.on("approval", self.approval)

    def open(self, bot_id, item):
        self.close(item["id"])
        channel = self.items[item["id"]] = CLASSES[item["kind"]](bot_id, item)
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
        if values.get("url") and not re.match(r"https?://", values["url"]):
            values["url"] = "https://" + values["url"]
        item = {"kind": kind, "name": values.get("name") or info["name"], "url": values.get("url", ""), "code": "atlas-" + "".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(6))}
        item = bots.add_part(bot_id, "channels", item, values)
        self.open(bot_id, item)
        return item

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

    def approval(self, event):
        view = event["approval"]
        chat = store.get("chats", view["chat_id"]) or {}
        channel = self.items.get(chat.get("channel"))
        if channel:
            detail = f"\n{view['detail'][:600]}" if view["detail"] else ""
            choices = "Answer yes or no." if view["money"] or view["forced"] else "Answer yes, always or no."
            background(channel.deliver, f"May I do this? {view['summary']}{detail}\n{choices}")

    def close_all(self):
        for key in list(self.items):
            self.close(key)


channels = Channels()
