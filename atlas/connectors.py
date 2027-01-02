import base64
import email
import email.errors
import email.header
import email.message
import email.utils
import hashlib
import http.server
import imaplib
import json
import mimetypes
import re
import secrets
import smtplib
import socket
import sqlite3
import ssl
import threading
import time
import urllib.error
import urllib.parse
from pathlib import Path

from . import bots, catalog, code, mcp, net, system
from .documents import Reader
from .errors import explain, nearby
from .store import vault

SERVERS = {
    "gmail.com": ("imap.gmail.com", "smtp.gmail.com"), "googlemail.com": ("imap.gmail.com", "smtp.gmail.com"), "icloud.com": ("imap.mail.me.com", "smtp.mail.me.com"), "me.com": ("imap.mail.me.com", "smtp.mail.me.com"),
    "gmx.de": ("imap.gmx.net", "mail.gmx.net"), "gmx.net": ("imap.gmx.net", "mail.gmx.net"), "gmx.at": ("imap.gmx.net", "mail.gmx.net"), "web.de": ("imap.web.de", "smtp.web.de"), "yahoo.com": ("imap.mail.yahoo.com", "smtp.mail.yahoo.com"),
    "fastmail.com": ("imap.fastmail.com", "smtp.fastmail.com"), "mailbox.org": ("imap.mailbox.org", "smtp.mailbox.org"), "posteo.de": ("posteo.de", "posteo.de"), "t-online.de": ("secureimap.t-online.de", "securesmtp.t-online.de"), "zoho.com": ("imap.zoho.com", "smtp.zoho.com"),
}


SENT = {}


class AppError(ValueError):
    pass


def own(key, bot_id):
    if key and bot_id:
        SENT[str(key)] = bot_id
        while len(SENT) > 500:
            SENT.pop(next(iter(SENT)))


def public(app):
    return {key: app[key] for key in ("id", "name", "group", "about", "fields", "link", "help")} | {"movable": app.get("movable", False), "base": app["base"] if app.get("movable") else "", "google": app["auth"] == "google"}


def connect(bot_id, app_id, values, progress=None):
    app = catalog.BY_ID[app_id]
    values = {key: str(value).strip() for key, value in values.items() if str(value).strip()}
    for field in app["fields"]:
        if not field.get("optional") and not values.get(field["id"]):
            raise AppError(f"{field['name']} is missing")
    if values.get("url") and not re.match(r"https?://", values["url"]):
        values["url"] = "https://" + values["url"]
    if values.get("url"):
        values["url"] = values["url"].rstrip("/")
    if app["auth"] == "mcp":
        name, tools = mcp.test(values)
        return bots.add_part(bot_id, "apps", {"app": app_id, "name": name, "group": app["group"], "about": tools}, values)
    if app["auth"] == "google":
        values.update(google_sign_in(values["client"], values["secret"], app["scope"]))
    link = {"app": app_id, "name": values.get("name") if app_id == "custom" else app["name"], "group": app["group"]}
    who = test(app, values)
    if who:
        link["who"] = who
    return bots.add_part(bot_id, "apps", link, values)


def test(app, values):
    if app["auth"] == "mail":
        box = mailbox(values)
        box.logout()
        return values["user"]
    if app["auth"] == "sqlite":
        sqlite(values, "tables", {})
        return Path(values["path"]).name
    if not app["test"]:
        return ""
    if app["id"] == "linear":
        answer = send(app, values, "POST", "/graphql", body={"query": "{ viewer { name } }"})
        if answer.get("errors"):
            raise AppError("The key was not accepted")
        return answer["data"]["viewer"]["name"]
    answer = send(app, values, "GET", app["test"])
    if app["id"] == "slack" and not answer.get("ok"):
        raise AppError(f"Slack did not accept the token: {answer.get('error')}")
    if isinstance(answer, dict):
        for key in ("login", "username", "email", "emailAddress", "full_name", "displayName", "name", "handle", "user"):
            if isinstance(answer.get(key), str):
                return answer[key]
    return ""


def build(app, values, path):
    base = app["base"]
    if app.get("movable") and values.get("address"):
        base = values["address"].rstrip("/")
    for key, value in values.items():
        base = base.replace("{" + key + "}", value)
    return path if path.startswith("https://") else base + path


def sign(app, values, headers, url):
    kind, _, rest = app["auth"].partition(":")
    key = values.get("key", "")
    if kind == "bearer":
        headers["Authorization"] = f"Bearer {key}"
    elif kind == "raw":
        headers["Authorization"] = key
    elif kind == "prefix":
        headers["Authorization"] = f"{rest} {key}"
    elif kind == "header":
        headers[rest] = key
    elif kind == "basic":
        user, _, password = rest.rpartition(":")
        name, _plus, ending = user.partition("+")
        user = values.get(name, name) + ending
        headers["Authorization"] = "Basic " + base64.b64encode(f"{user}:{values.get(password, '')}".encode()).decode()
    elif kind == "query":
        pairs = "&".join(f"{part.split('=')[0]}={urllib.parse.quote(values.get(part.split('=')[1], ''))}" for part in rest.split("&"))
        url += ("&" if "?" in url else "?") + pairs
    elif kind == "supabase":
        headers.update({"apikey": key, "Authorization": f"Bearer {key}", "Prefer": "return=representation"})
    elif kind == "custom" and values.get("header") and key:
        headers[values["header"]] = key
    elif kind == "google":
        headers["Authorization"] = f"Bearer {google_token(values)}"
    return url


def send(app, values, method, path, query=None, body=None, form=False):
    url = build(app, values, path)
    if query:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode({key: json.dumps(value) if isinstance(value, (dict, list, bool)) else value for key, value in query.items()})
    headers = dict(app.get("headers") or {})
    url = sign(app, values, headers, url)
    try:
        if form:
            return net.request(url, method, headers, form=flatten(body or {}), timeout=40)
        return net.request(url, method, headers, body if method != "GET" else None, timeout=40, limit=60 << 20)
    except urllib.error.HTTPError as error:
        detail = error.read(1500).decode("utf-8", "replace")
        if error.code in (401, 403):
            raise AppError(f"{app['name']} did not accept the access data ({error.code}). {detail[:300]}") from error
        raise AppError(f"{app['name']} answered with error {error.code}. {detail[:600]}") from error
    except OSError as error:
        raise AppError(explain(error)) from error


def flatten(value, prefix=""):
    found = {}
    for key, inner in (value.items() if isinstance(value, dict) else enumerate(value)):
        name = f"{prefix}[{key}]" if prefix else str(key)
        if isinstance(inner, (dict, list)):
            found.update(flatten(inner, name))
        else:
            found[name] = inner
    return found


def find(bot, identity):
    wanted = str(identity).lower()
    for key in ("id", "name", "app", "who"):
        for link in bot.get("apps", []):
            if wanted == str(link.get(key) or "").lower():
                return link, catalog.BY_ID[link["app"]]
    close = [link for link in bot.get("apps", []) if wanted and link["name"].lower().startswith(wanted)]
    if len(close) == 1:
        return close[0], catalog.BY_ID[close[0]["app"]]
    if any(wanted in (link["id"], link.get("kind"), link["name"].lower()) for link in bot.get("channels", [])):
        raise AppError(f"{identity} is a messenger, not an app. Write to your user there with the tool message_user")
    raise AppError(f"No connected app called {identity}. Connected: " + (", ".join(link["name"] for link in bot.get("apps", [])) or "none"))


def describe(bot, identity, action=""):
    link, app = find(bot, identity)
    if app["auth"] == "mcp":
        return mcp.describe(link, vault.get(f"apps:{link['id']}") or {}, action)
    lines = [f"{item['name']}({item['params']}) - {item['about']}{' [changes something]' if item['write'] else ''}" for item in app["actions"]]
    return f"{link['name']}: {app['about']}\nActions:\n" + "\n".join(lines) + "\nPass params as an object. For Google and most APIs the official field names and formats apply."


def act(bot, identity, name, params):
    link, app = find(bot, identity)
    values = vault.get(f"apps:{link['id']}") or {}
    action = next((item for item in app["actions"] if item["name"] == name), None)
    if not action:
        raise AppError(f"{link['name']} has no action {name}. " + describe(bot, identity))
    params = dict(params or {})
    path = action["path"]
    if path.startswith("mail:"):
        return mail(values, path[5:], params, bot["id"])
    if path.startswith("sqlite:"):
        return sqlite(values, path[7:], params)
    if path == "gmail:send":
        message = compose({"user": "me"}, params)
        del message["From"]
        answer = send(app, values, "POST", "/messages/send", body={"raw": base64.urlsafe_b64encode(message.as_bytes()).decode()})
        own(answer.get("id"), bot["id"])
        return answer
    if path == "gmail:files":
        place = f"/messages/{urllib.parse.quote(str(params['id']), safe='')}"
        found = gmail_files(send(app, values, "GET", place))
        return [(found[number]["filename"], base64.urlsafe_b64decode((found[number]["body"].get("data") or send(app, values, "GET", f"{place}/attachments/{found[number]['body']['attachmentId']}")["data"]) + "==")) for number in wanted([part["filename"] for part in found], params.get("file"))]
    for key in re.findall(r"\{(\w+)\}", path):
        if key not in params:
            raise AppError(f"{key} is missing")
        path = path.replace("{" + key + "}", urllib.parse.quote(str(params.pop(key)), safe="/" if key == "path" else ""))
    if action["method"] in ("GET", "DELETE"):
        answer = send(app, values, action["method"], path, query=params)
    else:
        body = params
        if app["auth"] == "supabase":
            rule = params.pop("filter", None)
            if action["method"] == "PATCH":
                if not rule:
                    raise AppError("A filter such as id=eq.5 is needed")
                path += "?" + urllib.parse.quote(str(rule), safe="=.,&")
            body = params.get("rows", params)
        answer = send(app, values, action["method"], path, body=body, form=action["send"] == "form")
    if link["app"] == "gmail" and name == "read":
        return gmail_text(answer)
    return answer


def gmail_text(answer):
    parts = []

    def walk(part):
        data = (part.get("body") or {}).get("data")
        if data and part.get("mimeType", "").startswith("text/"):
            text = base64.urlsafe_b64decode(data + "==").decode("utf-8", "replace")
            parts.append((part["mimeType"], text))
        for inner in part.get("parts") or []:
            walk(inner)
    walk(answer.get("payload") or {})
    heads = {item["name"]: item["value"] for item in (answer.get("payload") or {}).get("headers", []) if item["name"] in ("From", "To", "Subject", "Date")}
    plain = [text for kind, text in parts if kind == "text/plain"] or [strip(text) for _, text in parts]
    return {**heads, "text": "\n".join(plain)[:12000], "attachments": [part["filename"] for part in gmail_files(answer)]}


def gmail_files(answer):
    found, left = [], [answer.get("payload") or {}]
    while left:
        part = left.pop(0)
        if part.get("filename") and {"data", "attachmentId"} & set(part.get("body") or {}):
            found.append(part)
        left += part.get("parts") or []
    return found


def strip(text):
    reader = Reader("")
    reader.feed(text)
    return reader.text()


def google_sign_in(client, secret, scope):
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    state = secrets.token_urlsafe(16)
    box = {}
    ready = threading.Event()

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            if query.get("state", [""])[0] == state:
                box.update(code=query.get("code", [""])[0], error=query.get("error", [""])[0])
                ready.set()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"<body style='font:18px sans-serif;margin:15vh auto;max-width:26em'>You are connected. You can close this page and return to ATLAS.</body>")

        def log_message(self, *args):
            pass
    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    target = f"http://127.0.0.1:{server.server_port}"
    try:
        address = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode({"client_id": client, "redirect_uri": target, "response_type": "code", "scope": scope, "state": state, "code_challenge": challenge, "code_challenge_method": "S256", "access_type": "offline", "prompt": "consent"})
        system.launch(address)
        if not ready.wait(300):
            raise AppError("Nobody signed in within five minutes")
    finally:
        server.shutdown()
        server.server_close()
    if not box.get("code"):
        raise AppError("Google did not give access: " + (box.get("error") or "cancelled"))
    answer = net.request("https://oauth2.googleapis.com/token", "POST", form={"client_id": client, "client_secret": secret, "code": box["code"], "code_verifier": verifier, "grant_type": "authorization_code", "redirect_uri": target})
    return {"refresh": answer.get("refresh_token", ""), "access": answer["access_token"], "expires": str(time.time() + answer.get("expires_in", 3600))}


FRESH = {}


def google_token(values):
    refresh = values.get("refresh", "")
    token, end = FRESH.get(refresh) or (values.get("access"), float(values.get("expires") or 0))
    if token and end - time.time() > 60:
        return token
    try:
        answer = net.request("https://oauth2.googleapis.com/token", "POST", form={"client_id": values["client"], "client_secret": values["secret"], "refresh_token": refresh, "grant_type": "refresh_token"})
    except urllib.error.HTTPError as error:
        raise AppError("The Google sign-in has expired. Remove the app and connect it again") from error
    FRESH[refresh] = (answer["access_token"], time.time() + answer.get("expires_in", 3600))
    return answer["access_token"]


def server(values, kind):
    chosen = values.get("imap" if kind == 0 else "smtp")
    if chosen:
        return chosen
    domain = values["user"].rsplit("@", 1)[-1].lower()
    if domain in SERVERS:
        return SERVERS[domain][kind]
    return ("imap." if kind == 0 else "smtp.") + domain


def lock(host):
    context = ssl.create_default_context()
    if nearby(f"mail://{host}"):
        context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
    return context


def mailbox(values, folder=None):
    host = server(values, 0)
    try:
        box = imaplib.IMAP4_SSL(host, timeout=25, ssl_context=lock(host))
        box.sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        box.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, 60)
        try:
            box.login(values["user"], values["key"])
        except (imaplib.IMAP4.error, OSError):
            box.shutdown()
            raise
    except imaplib.IMAP4.error as error:
        raise AppError("The mail server did not accept the sign-in. Most providers need an app password") from error
    except ssl.SSLCertVerificationError as error:
        raise AppError(f"{host} could not prove that it is the real mail server, so ATLAS did not sign in") from error
    except OSError as error:
        raise AppError(f"The mail server {host} is not reachable") from error
    if folder is not None:
        box.select(folder, readonly=True)
    return box


def decode(value):
    try:
        parts = email.header.decode_header(value or "")
        text = str(email.header.make_header([(part if isinstance(part, str) else code.written(part, charset), charset and "utf-8") for part, charset in parts]))
    except (email.errors.MessageError, ValueError, LookupError):
        text = str(value)
    return re.sub(r"\s*[\r\n]+\s*", " ", text).strip()


def sender(message):
    line = str(message["From"] or "").strip()
    return (re.findall(r"<([^<>\s]*)>$", line) or [line])[0].lower()


def body_of(message):
    plain, rich, names = "", "", []
    for part in message.walk():
        if part.get_filename():
            names.append(decode(part.get_filename()))
        elif part.get_content_type() in ("text/plain", "text/html"):
            data = code.written(part.get_payload(decode=True) or b"", part.get_content_charset())
            if part.get_content_type() == "text/plain":
                plain += data
            else:
                rich += data
    return (plain.strip() or strip(rich)), names


def enclosed(message):
    return [(decode(part.get_filename()), part.get_payload(0).as_bytes() if part.is_multipart() else part.get_payload(decode=True) or b"") for part in message.walk() if part.get_filename()]


def wanted(names, file):
    if not names:
        raise AppError("This mail has no attachments")
    found = [number for number, name in enumerate(names) if str(file or "").lower() in name.lower()]
    if not found:
        raise AppError(f"This mail has no attachment called {file}. It has: {', '.join(names)}")
    return found


def compose(values, params):
    message = email.message.EmailMessage()
    message["From"] = values["user"]
    message["To"] = params["to"] if isinstance(params["to"], str) else ", ".join(params["to"])
    message["Subject"] = str(params.get("subject") or "").replace("\n", " ")
    message["Date"] = email.utils.formatdate(localtime=True)
    if "@" in values["user"]:
        message["Message-ID"] = email.utils.make_msgid(domain=values["user"].rpartition("@")[2].strip("> ") or None)
    if params.get("machine"):
        message["Auto-Submitted"] = "auto-replied"
    if re.fullmatch(r"<[^<>\s]+>", str(params.get("reply_to") or "")):
        message["In-Reply-To"] = message["References"] = params["reply_to"]
    message.set_content(str(params.get("body") or ""))
    if params.get("attachment"):
        path = Path(params["attachment"]).expanduser()
        kind = (mimetypes.guess_type(path.name)[0] or "application/octet-stream").split("/")
        message.add_attachment(path.read_bytes(), maintype=kind[0], subtype=kind[1], filename=path.name)
    return message


def mail(values, name, params, bot_id=""):
    if name == "send":
        message = compose(values, params)
        own(message["Message-ID"], bot_id)
        host = server(values, 1)
        try:
            try:
                link = smtplib.SMTP_SSL(host, 465, timeout=25, context=lock(host))
            except ssl.SSLCertVerificationError as error:
                raise AppError(f"The mail was not sent. {host} could not prove that it is the real mail server") from error
            except OSError:
                link = smtplib.SMTP(host, 587, timeout=25)
                link.starttls(context=lock(host))
            with link:
                link.login(values["user"], values["key"])
                link.send_message(message)
        except (smtplib.SMTPException, OSError) as error:
            raise AppError(f"The mail was not sent: {error}") from error
        return f"Sent to {message['To']}"
    box = mailbox(values, "INBOX")
    try:
        if name == "folders":
            return [b"".join(line if isinstance(line, tuple) else (line,)).decode("utf-8", "replace") for line in box.list()[1] if line]
        if name in ("read", "files"):
            data = box.uid("fetch", str(int(params["id"])), "(BODY.PEEK[])")[1]
            if not data or not data[0]:
                raise AppError("This mail does not exist")
            message = email.message_from_bytes(data[0][1])
            text, names = body_of(message)
            if name == "files":
                found = enclosed(message)
                return [found[number] for number in wanted(names, params.get("file"))]
            return {"from": decode(message["From"]), "to": decode(message["To"]), "subject": decode(message["Subject"]), "date": decode(message["Date"]), "text": text[:12000], "attachments": names, "message_id": message["Message-ID"]}
        rules = []
        quote = lambda value: '"' + re.sub(r'["\\\r\n]', "", str(value)) + '"'
        if params.get("unread") in (True, "true", "yes"):
            rules.append("UNSEEN")
        if params.get("sender"):
            rules += ["FROM", quote(params["sender"])]
        if params.get("text"):
            rules += ["TEXT", quote(params["text"])]
        if params.get("days"):
            rules += ["SINCE", time.strftime("%d-%b-%Y", time.localtime(time.time() - 86400 * int(params["days"])))]
        line = " ".join(rules or ["ALL"])
        found = box.uid("search", "CHARSET", "UTF-8", line.encode())[1] if not line.isascii() else box.uid("search", None, line)[1]
        ids = (found[0] or b"").split()[-int(params.get("limit") or 15):]
        result = []
        for identity in reversed(ids):
            data = box.uid("fetch", identity, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")[1]
            if data and data[0]:
                message = email.message_from_bytes(data[0][1])
                result.append({"id": identity.decode(), "from": decode(message["From"]), "subject": decode(message["Subject"]), "date": decode(message["Date"])})
        return result
    finally:
        try:
            box.logout()
        except (imaplib.IMAP4.error, OSError):
            pass


def sqlite(values, name, params):
    path = Path(values["path"]).expanduser().resolve()
    if not path.is_file():
        raise AppError("The database file does not exist")
    from .tools.files import guard
    guard(path)
    link = sqlite3.connect(f"{path.as_uri()}?mode={'rw' if name == 'change' else 'ro'}", uri=True, timeout=10)
    try:
        if name == "tables":
            return [{"name": row[0], "definition": row[1]} for row in link.execute("select name, sql from sqlite_master where type in ('table','view')")]
        cursor = link.execute(params["sql"])
        if name == "change":
            link.commit()
            return f"{cursor.rowcount} rows changed"
        heads = [item[0] for item in cursor.description or []]
        return {"columns": heads, "rows": [list(map(str, row)) for row in cursor.fetchmany(200)]}
    except sqlite3.Error as error:
        raise AppError(f"The database reported: {error}") from error
    finally:
        link.close()
