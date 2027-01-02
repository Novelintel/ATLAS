import base64
import email.utils
import http.server
import json
import re
import socket
import ssl
import tempfile
import threading
import time
import urllib.parse
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

BOT, MINE = "+15550001111", "+15552223333"


def papers():
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    now = datetime.now(timezone.utc)
    paper = x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(7).not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=2)).sign(key, hashes.SHA256())
    with tempfile.NamedTemporaryFile(suffix=".pem", delete=False) as file:
        file.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()) + paper.public_bytes(serialization.Encoding.PEM))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(file.name)
    Path(file.name).unlink()
    return context


def letter(sender, subject, text="Hello", key="", files=()):
    mail = EmailMessage()
    mail["From"], mail["To"], mail["Subject"], mail["Date"] = sender, "bot@example.com", subject, "Fri, 01 Jan 2027 10:00:00 +0000"
    mail["Message-ID"] = key or f"<{time.time_ns()}@example.com>"
    mail.set_content(text)
    for name, data in files:
        mail.add_attachment(data, maintype="application", subtype="octet-stream", filename=name)
    return mail.as_bytes()


class Post:
    def __init__(self, idles=True, glued=False):
        self.idles, self.glued = idles, glued
        self.mails, self.valid, self.next = {}, 11, 1
        self.seen, self.log, self.wrong, self.idling, self.open = set(), [], [], set(), set()
        self.lock = threading.RLock()
        self.refuse = False
        self.context = papers()
        self.line = socket.create_server(("127.0.0.1", 0))
        self.port = self.line.getsockname()[1]
        threading.Thread(target=self.accept, daemon=True).start()

    def put(self, data):
        with self.lock:
            number, self.next = self.next, self.next + 1
            self.mails[number] = data
            for link in list(self.idling):
                try:
                    link.sendall(f"* {len(self.mails)} EXISTS\r\n".encode())
                except OSError:
                    self.idling.discard(link)
            return number

    def close(self):
        self.line.close()
        self.cut()

    def cut(self):
        for link in list(self.open):
            try:
                link.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def accept(self):
        while True:
            try:
                raw = self.line.accept()[0]
            except OSError:
                return
            threading.Thread(target=self.serve, args=(raw,), daemon=True).start()

    def serve(self, raw):
        try:
            with self.context.wrap_socket(raw, server_side=True) as link:
                self.open.add(link)
                try:
                    self.talk(link, link.makefile("rb"))
                finally:
                    self.open.discard(link)
                    self.idling.discard(link)
        except OSError:
            pass

    def talk(self, link, lines):
        say = lambda text: link.sendall(text.encode() + b"\r\n")
        say("* OK ready")
        state = "new"
        known = 0
        for line in lines:
            tag, _, rest = line.decode().strip().partition(" ")
            word = rest.split(" ")[0].upper()
            self.log.append(rest)
            if word == "CAPABILITY":
                say("* CAPABILITY IMAP4rev1" + (" IDLE" if self.idles else ""))
                say(f"{tag} OK done")
            elif word == "LOGIN":
                good = not self.refuse and rest.split(" ", 1)[1] == 'bot@example.com "right"'
                state = "in" if good else state
                say(f"{tag} {'OK in' if good else 'NO [AUTHENTICATIONFAILED] Invalid credentials'}")
            elif word == "LOGOUT":
                say("* BYE")
                say(f"{tag} OK bye")
                return
            elif state == "new":
                self.wrong.append(f"{rest} without login")
                say(f"{tag} BAD login first")
            elif word in ("SELECT", "EXAMINE"):
                state, known = "box", len(self.mails)
                say(f"* {known} EXISTS")
                say(f"* OK [UIDVALIDITY {self.valid}] fine")
                say(f"* OK [UIDNEXT {self.next}] fine")
                say(f"{tag} OK [{'READ-ONLY' if word == 'EXAMINE' else 'READ-WRITE'}] done")
                writable = word == "SELECT"
            elif word == "NOOP":
                say(f"* {len(self.mails)} EXISTS")
                say(f"{tag} OK done")
            elif word == "IDLE":
                if not self.idles:
                    say(f"{tag} BAD unknown")
                    continue
                with self.lock:
                    fresh = f"* {len(self.mails)} EXISTS\r\n" if len(self.mails) != known else ""
                    if self.glued:
                        link.sendall(b"+ idling\r\n" + fresh.encode())
                    else:
                        say("+ idling")
                        if fresh:
                            link.sendall(fresh.encode())
                    self.idling.add(link)
                if lines.readline().strip() != b"DONE":
                    self.wrong.append("IDLE without DONE")
                with self.lock:
                    self.idling.discard(link)
                    known = len(self.mails)
                say(f"{tag} OK idle done")
            elif rest.upper().startswith("UID SEARCH"):
                rule = rest[11:]
                found = [number for number, data in sorted(self.mails.items()) if self.fits(rule, number, data)]
                say("* SEARCH" + "".join(f" {number}" for number in found))
                known = len(self.mails)
                say(f"{tag} OK done")
            elif rest.upper().startswith("UID FETCH"):
                number = int(rest.split(" ")[2])
                if "PEEK" not in rest:
                    self.wrong.append("read without PEEK")
                if number in self.mails:
                    data = self.mails[number]
                    if "[HEADER]" in rest:
                        data = re.split(rb"\r?\n\r?\n", data)[0] + b"\r\n\r\n"
                    if "HEADER.FIELDS" in rest:
                        data = b"".join(row + b"\n" for row in data.split(b"\n\n")[0].split(b"\n") if row.split(b":")[0].upper() in (b"FROM", b"SUBJECT", b"DATE", b"MESSAGE-ID")) + b"\n"
                    link.sendall(f"* 1 FETCH (UID {number} BODY[] {{{len(data)}}}\r\n".encode() + data + b")\r\n")
                say(f"{tag} OK done")
            elif rest.upper().startswith("UID STORE"):
                if not writable:
                    self.wrong.append("changed a mail")
                self.seen.add(int(rest.split(" ")[2]))
                say(f"{tag} OK done")
            else:
                self.wrong.append(rest)
                say(f"{tag} BAD unknown")

    def fits(self, rule, number, data):
        if rule == "ALL":
            return True
        if rule == "UID *":
            return number == max(self.mails)
        span = re.fullmatch(r"UID (\d+):\*", rule)
        if span:
            return number >= int(span.group(1)) or number == max(self.mails)
        sender = re.fullmatch(r'\(UNSEEN FROM "(.+)"\)', rule)
        if sender:
            return number not in self.seen and sender.group(1).lower().encode() in data.split(b"\n\n")[0].lower()
        self.wrong.append(rule)
        return False


class Web:
    def __init__(self):
        self.wrong, self.sent, self.calls = [], [], []
        self.rows, self.files, self.states, self.broken = [], {}, {}, []
        self.private, self.known = False, {MINE}
        self.history, self.forgotten = [], False
        world = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *values):
                pass

            def reply(self, code, data, kind="application/json", **heads):
                data = data if isinstance(data, bytes) else json.dumps(data).encode()
                self.send_response(code)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(data)))
                for name, value in heads.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                world.take(self, b"")

            def do_POST(self):
                world.take(self, self.rfile.read(int(self.headers.get("Content-Length") or 0)))

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.away = f"http://localhost:{self.server.server_port}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def take(self, call, body):
        path, _, query = call.path.partition("?")
        query = dict(urllib.parse.parse_qsl(query, keep_blank_values=True))
        self.calls.append((call.command, path, query))
        part = path.split("/")[1]
        if part == "stored":
            if call.headers.get("Authorization") or call.headers.get("sb-api-secret-key"):
                self.wrong.append("a key went to another server")
            return call.reply(200, self.files[path.split("/")[2]], "application/octet-stream")
        target = {"2010-04-01": self.twilio, "api": self.bubbles if path.startswith("/api/v1/") else self.sendblue, "gmail": self.gmail}.get(part)
        if not target:
            self.wrong.append(path)
            return call.reply(404, {})
        target(call, path, query, body)

    def twilio(self, call, path, query, body):
        if call.headers.get("Authorization") != "Basic " + base64.b64encode(b"AC1:right").decode():
            return call.reply(401, {"code": 20003, "message": "Authenticate"})
        rest = path.removeprefix("/2010-04-01/Accounts/AC1")
        if rest == "/IncomingPhoneNumbers.json":
            return call.reply(200, {"incoming_phone_numbers": [{"phone_number": BOT}] if query["PhoneNumber"] == BOT else []})
        if rest == "/Messages.json" and call.command == "GET":
            if set(query) | {"From"} != {"To", "From", "DateSent>", "PageSize"} or not re.fullmatch(r"\d{4}-\d\d-\d\d", query["DateSent>"]):
                self.wrong.append(str(query))
            return call.reply(200, {"messages": [row for row in reversed(self.rows) if row["to"] == query["To"] and row["from"] == query.get("From", row["from"])][:int(query["PageSize"])]})
        if rest == "/Messages.json":
            form = dict(urllib.parse.parse_qsl(body.decode(), strict_parsing=True))
            if set(form) - {"SmartEncoded"} != {"To", "From", "Body"} or len(form["Body"]) > 1600:
                self.wrong.append(str(form))
                return call.reply(400, {"code": 21617, "message": "The concatenated message body exceeds the 1600 character limit"})
            if self.broken:
                return call.reply(400, self.broken.pop())
            self.sent.append(form)
            return call.reply(201, {"sid": f"SMout{len(self.sent)}", "status": "queued"})
        media = re.fullmatch(r"/Messages/(\w+)/Media(?:\.json|/(\w+))", rest)
        if media and media.group(2):
            return call.reply(307, b"", Location=f"{self.away}/stored/{media.group(2)}")
        if media:
            return call.reply(200, {"media_list": [{"sid": "ME1", "content_type": "image/jpeg"}]})
        one = re.fullmatch(r"/Messages/(\w+)\.json", rest)
        if one:
            return call.reply(200, {"sid": one.group(1), **self.states.get(one.group(1), {"status": "sent"})})
        self.wrong.append(rest)
        call.reply(404, {})

    def sms(self, text, sender=MINE, media=0, status="received", old=0):
        self.rows.append({"sid": f"SM{len(self.rows)}", "body": text, "from": sender, "to": BOT, "direction": "inbound", "status": status, "num_media": str(media), "date_created": email.utils.format_datetime(datetime.now(timezone.utc) - timedelta(seconds=old))})
        return self.rows[-1]

    def sendblue(self, call, path, query, body):
        if (call.headers.get("sb-api-key-id"), call.headers.get("sb-api-secret-key")) != ("key", "right"):
            return call.reply(401, {"message": "Unauthorized"})
        if path == "/api/v2/messages" and call.command == "GET":
            if query.get("is_outbound") != "false" or query.get("message_type") not in ("message", "group") or not re.fullmatch(r"[\d-]{10}T[\d:]{8}Z", query["created_at_gte"]):
                self.wrong.append(str(query))
            return call.reply(200, {"data": [row for row in reversed(self.rows) if row["from_number"] == query.get("from_number", row["from_number"]) and row["sendblue_number"] == query["sendblue_number"]][:int(query["limit"])], "pagination": {"hasMore": False}})
        if path == "/api/upload-file":
            if not call.headers["Content-Type"].startswith("multipart/form-data") or b'name="file"; filename=' not in body:
                self.wrong.append("upload")
            self.files["up"] = body
            return call.reply(201, {"status": "OK", "media_url": "https://storage.example/up_" + re.search(rb'filename="([^"]+)"', body)[1].decode(), "mediaObjectId": "up"})
        values = json.loads(body)
        if path == "/api/send-typing-indicator":
            self.sent.append({"typing": True})
            return call.reply(200, {"status": "QUEUED", "status_code": 200})
        if path == "/api/send-message":
            if values["number"] not in self.known or values["from_number"] != BOT or not (values.get("content") or values.get("media_url")):
                self.wrong.append(str(values))
            if self.broken:
                return call.reply(400, self.broken.pop())
            self.sent.append(values)
            return call.reply(202, {"status": "QUEUED", "message_handle": f"out{len(self.sent)}"})
        self.wrong.append(path)
        call.reply(404, {})

    def blue(self, text, **more):
        self.rows.append({"message_handle": f"H{len(self.rows)}", "content": text, "from_number": MINE, "sendblue_number": BOT, "is_outbound": False, "service": "iMessage", "media_url": "", "group_id": "", "message_type": "message", "status": "RECEIVED", **more})

    def bubbles(self, call, path, query, body):
        if query.get("password") != "right":
            return call.reply(401, {"status": 401, "message": "You are not authorized to access this resource", "error": {"type": "Authentication Error", "message": "Missing server password!"}})
        rest = path.removeprefix("/api/v1")
        good = lambda data: call.reply(200, {"status": 200, "message": "Success", "data": data})
        bad = lambda text: call.reply(400, {"status": 400, "message": "You've made a bad request!", "error": {"type": "Validation Error", "message": text}})
        if rest == "/server/info":
            return good({"os_version": "15.1", "server_version": "1.9.9", "private_api": self.private, "helper_connected": self.private})
        if rest.startswith("/attachment/"):
            return call.reply(200, self.files[rest.split("/")[2]], "image/jpeg")
        if rest == "/message/attachment":
            fields = {key.decode(): value.decode() for key, value in re.findall(rb'name="(\w+)"\r\n\r\n([^\r]*)\r\n', body)}
            if not {"chatGuid", "tempGuid", "name", "method"} <= set(fields) or b'name="attachment"; filename=' not in body or "/" in fields["name"]:
                self.wrong.append(str(fields))
                return bad("The attachment is missing")
            self.sent.append(fields)
            return good({"guid": "x"})
        values = json.loads(body)
        if rest == "/message/query":
            if not isinstance(values["with"], list) or values["sort"] not in ("ASC", "DESC") or not 1 <= values["limit"] <= 1000 or not isinstance(values["after"], int):
                self.wrong.append(str(values))
            return good([row for row in reversed(self.rows) if row["dateCreated"] > values["after"]][:values["limit"]])
        if rest == "/message/text":
            if values["method"] not in ("apple-script", "private-api") or not values["tempGuid"] or not values["message"] or values["chatGuid"].count(";") != 2:
                self.wrong.append(str(values))
                return bad("The chat is missing")
            if self.broken:
                return call.reply(500, self.broken.pop())
            self.sent.append(values)
            return good({"guid": "y", "isFromMe": True})
        if rest.endswith("/typing"):
            self.sent.append({"typing": urllib.parse.unquote(rest.split("/")[2])})
            return good(None)
        self.wrong.append(rest)
        call.reply(404, {})

    def bubble(self, text, sender=MINE, chat="", service="iMessage", **more):
        self.rows.append({"guid": f"G{len(self.rows)}", "text": text, "handle": {"address": sender, "service": service}, "isFromMe": False, "itemType": 0, "associatedMessageGuid": None, "attachments": [], "chats": [{"guid": chat or f"{service};-;{sender}"}], "dateCreated": int(time.time() * 1000), **more})

    def gmail(self, call, path, query, body):
        if call.headers.get("Authorization") != "Bearer right":
            return call.reply(401, {"error": {"code": 401, "message": "Invalid Credentials"}})
        rest = path.removeprefix("/gmail")
        if rest == "/profile":
            return call.reply(200, {"emailAddress": "bot@example.com", "historyId": str(100 + len(self.history))})
        if rest == "/history":
            if query.get("labelId") != "INBOX" or query.get("historyTypes") != "messageAdded":
                self.wrong.append(str(query))
            if self.forgotten:
                self.forgotten = False
                return call.reply(404, {"error": {"code": 404, "message": "Requested entity was not found."}})
            start, place = int(query["startHistoryId"]) - 100, int(query.get("pageToken") or 0)
            rows = self.history[start:]
            answer = {"historyId": str(100 + len(self.history))}
            if rows:
                answer["history"] = [{"id": str(start + place), "messagesAdded": [{"message": {"id": rows[place][0], "labelIds": rows[place][1]}}]}]
                if place + 1 < len(rows):
                    answer["nextPageToken"] = str(place + 1)
            return call.reply(200, answer)
        if rest == "/messages/send":
            return call.reply(200, {"id": "sentbybot", "labelIds": ["SENT"]})
        found = next((row for row in self.history if rest == f"/messages/{row[0]}"), None)
        if not found or found[2] is None:
            return call.reply(404, {"error": {"code": 404, "message": "Requested entity was not found."}})
        if "metadataHeaders=Message-ID" not in call.path or query.get("format") != "metadata":
            self.wrong.append(call.path)
        call.reply(200, {"id": found[0], "payload": {"headers": [{"name": name, "value": value} for name, value in found[2].items()]}})
