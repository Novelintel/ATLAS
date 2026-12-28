import json
import re
import time
import urllib.parse

from .. import net, paths, saving, sight
from ..browser import BrowserError, browsers
from ..channels import page_lock
from ..errors import explain
from ..permissions import Denied, is_payment, require
from ..store import new_id, store, vault
from . import choice, number, tool
from .files import locate, short
from .web import FACE, MOST, public

LOAD = r"download|save|export|herunterladen|speichern|descargar|guardar|télécharger|enregistrer|scarica|salva|baixar|opslaan|pobierz|indir|ladda ner|скачать|下载|ダウンロード"


def page_text(run, page, start=0, visible=False):
    news = page.loads.news()
    look = page.look(int(start or 0), visible=visible)
    start = look["from"]
    sight.mark(run, "page", name=look["title"], address=look["url"], picture="")
    items = "\n".join(look["items"]) or "nothing to click"
    more = f"\n[the text continues, use browser_act with action read and start={int(start or 0) + 5000}]" if look["length"] > int(start or 0) + 5000 else ""
    place = f"scrolled {round(100 * look['top'] / max(1, look['height'] - look['view']))}%" if look["height"] > look["view"] + 40 else "whole page visible"
    return f"{news}{chr(10) * 2 if news else ''}{look['title']}\n{look['url']} ({place})\n\nElements:\n{items}\n\nText:\n{look['text']}{more}"


def saved(run, page, element):
    found = page.find(element or 0)
    if found.get("missing"):
        raise BrowserError(f"There is no element [{element}] anymore. Look at the page again")
    if found.get("none"):
        raise BrowserError("There is no picture or file here. Take a screenshot to see the page")
    require(run, "browser", f"Save a {'picture' if found['picture'] else 'file'} from {site(page.driver.run('location.href'))}")
    if found.get("data"):
        kind, content = saving.split(found["data"])
    elif found["url"].startswith(("http://", "https://")):
        try:
            content, headers = net.request(found["url"], None, FACE, raw=True, timeout=60, limit=MOST, allowed=public)
        except OSError as error:
            raise BrowserError(f"The file could not be saved: {explain(error)}. Click the download button of the page instead") from error
        kind = headers.get_content_type()
        if len(content) >= MOST:
            raise BrowserError("This file is too large to save this way. Click the download button of the page instead")
    else:
        raise BrowserError("The website does not hand out this file. Click the download button of the page instead")
    target = saving.store(page.loads.folder, found, kind, content)
    size = f", {found['wide']} x {found['high']} pixels" if found["wide"] else ""
    return f"Saved: {target}{size}\nTo send the file into the chat use show_file with this path."


def site(address):
    return urllib.parse.urlsplit(address).netloc or address


@tool("browser_open", "Open a web page in your own real browser window. You stay signed in there. Returns numbered elements and the text.", {"url": "Address"}, "browser", lambda a: f"opening {site(a.get('url', ''))}")
def browser_open(run, url):
    require(run, "browser", f"Open {url} in the browser", money=is_payment(url))
    page = browsers.get(run.bot["id"], browsers.audio.get(run.bot["id"]))
    with page_lock(run.bot["id"]):
        sight.mark(run, "page", name="", address=url, picture="")
        page.catch()
        begun = time.time()
        try:
            page.open(url)
        except BrowserError:
            page.loads.wait(run.cancel, begun, 2)
            if not page.loads.begun(begun):
                raise
        page.loads.wait(run.cancel, begun)
        return page_text(run, page)


@tool("browser_act", "Do something on the open web page. Use the element numbers from the last look. To send a picture or file, for example for a reverse image search, use upload on the file field or directly on the upload button. Never click such a button, it opens a window you cannot use. To download a picture use save: with the number of a picture or link, or without a number for the largest picture on the page. Other downloads start with a click and go to the Downloads folder by themselves, the result tells you the path.", {
    "action": choice("What to do", "click", "type", "press", "scroll", "back", "read", "screenshot", "upload", "save"), "element?": number("Element number for click, type, upload and save", 1),
    "text?": "Text to type, option to choose, key to press (enter, tab, escape), up or down for scroll, file path for upload", "submit?": {"type": "boolean", "description": "Press enter after typing"}, "start?": number("Text position for read", 0),
}, "browser", lambda a: {"click": "clicking on the page", "type": "typing on the page", "read": "reading the page", "scroll": "scrolling the page", "screenshot": "looking at the page", "save": "saving a file from the page"}.get(a.get("action"), "using the browser"))
def browser_act(run, action, element=None, text="", submit=False, start=0):
    if not browsers.running(run.bot["id"]):
        raise BrowserError("No page is open. Use browser_open first")
    page = browsers.get(run.bot["id"], browsers.audio.get(run.bot["id"]))
    with page_lock(run.bot["id"]):
        if action in ("click", "type", "upload") and not element:
            raise ValueError("Give the element number")
        if action == "click":
            spot = page.point(element)
            address = page.driver.run("location.href")
            money = is_payment(spot["name"]) and spot["tag"] not in ("a",) or is_payment(address) and (spot["type"] == "submit" or spot["tag"] == "button")
            require(run, "browser", f"Click '{spot['name'][:60] or spot['tag']}' on {site(address)}", money=money)
            page.catch()
            begun = time.time()
            page.click(element)
            page.loads.wait(run.cancel, begun, 5 if re.search(LOAD, spot["name"], re.I) else 0)
        elif action == "type":
            spot = page.point(element)
            if spot["type"] == "password":
                raise Denied("Passwords are never typed by you. Use browser_login with one of your accounts, or ask your user to sign in in the browser window")
            require(run, "browser", f"Type on {site(page.driver.run('location.href'))}", text, money=is_payment(spot["field"], text) and any(mark in spot["field"].lower() for mark in ("card", "cc-", "cvc", "cvv", "iban")) or is_payment("" if len(text) < 13 else text) and any(char.isdigit() for char in text))
            page.type(element, text, submit)
        elif action == "press":
            address = page.driver.run("location.href")
            require(run, "browser", f"Press {text}", money=text.lower() == "enter" and is_payment(address))
            page.press(text or "enter")
        elif action == "scroll":
            page.scroll(text or "down")
            return page_text(run, page, start, not start)
        elif action == "back":
            page.back()
        elif action == "save":
            return saved(run, page, element)
        elif action == "upload":
            target = locate(run, text)
            require(run, "browser", f"Upload {target.name} to {site(page.driver.run('location.href'))}")
            require(run, "files_read", f"Upload {short(target)}", forced=paths.sensitive(target))
            page.upload(element, str(target))
            return f"{target.name} was handed to the page. If nothing happened, press the search or send button there.\n" + page_text(run, page, start)
        elif action == "screenshot":
            shot = paths.MEDIA / f"screen-page-{new_id()}.png"
            shot.write_bytes(page.shot())
            paths.thin("screen-*", 150)
            sight.mark(run, "page", picture=str(shot))
            return {"text": "Screenshot of the page", "images": [str(shot)]}
        return page_text(run, page, start)


@tool("browser_login", "Sign in on a website with one of your own accounts. The password is filled in for you and never shown.", {"account": "Id or name of the account", "user_element?": number("Element number of the user name field", 1), "password_element?": number("Element number of the password field", 1)}, "accounts", lambda a: "signing in", lambda run: bool((store.get("bots", run.bot["id"]) or {}).get("accounts")))
def browser_login(run, account, user_element=None, password_element=None):
    bot = store.get("bots", run.bot["id"])
    wanted = account.lower()
    item = next((entry for entry in bot.get("accounts", []) if wanted in (entry["id"], entry["name"].lower(), entry.get("user", "").lower())), None)
    if not item:
        raise ValueError("Unknown account. Yours: " + ", ".join(entry["name"] for entry in bot.get("accounts", [])))
    require(run, "accounts", f"Sign in at {site(item.get('url') or item['name'])} as {item.get('user')}")
    page = browsers.get(run.bot["id"], browsers.audio.get(run.bot["id"]))
    with page_lock(run.bot["id"]):
        if item.get("url") and not user_element and not password_element:
            here = page.driver.run("location.href") or ""
            if home(here) != home(item["url"]):
                page.open(item["url"])
        here = page.driver.run("location.href") or ""
        if item.get("url") and home(here) != home(item["url"]) and not trusted(here, item["url"]):
            raise Denied(f"This page ({site(here)}) does not belong to the address of the account ({site(item['url'])})")
        secret = (vault.get(f"accounts:{item['id']}") or {}).get("password", "")
        fields = json.loads(page.driver.run("""(() => { const seen = e => { const b = e.getBoundingClientRect(); return b.width > 5 && b.height > 5; }; const all = [...document.querySelectorAll('input')].filter(seen); const p = all.find(e => e.type === 'password'); const u = all.find(e => ['email','text','tel'].includes(e.type) && /user|mail|login|name|identifier|phone|konto/i.test(e.name + e.id + e.autocomplete + e.placeholder + (e.ariaLabel || ''))) || all.find(e => ['email','text'].includes(e.type)); if (u && !u.dataset.atlas) u.dataset.atlas = 9001; if (p && !p.dataset.atlas) p.dataset.atlas = 9002; return JSON.stringify({user: u ? +u.dataset.atlas : 0, password: p ? +p.dataset.atlas : 0}); })()"""))
        user_field, password_field = user_element or fields["user"], password_element or fields["password"]
        if not user_field and not password_field:
            return "No sign-in form was found here. You may already be signed in.\n" + page_text(run, page)
        if user_field:
            page.type(user_field, item.get("user", ""), submit=not password_field)
        if password_field:
            if not secret:
                raise ValueError("No password is saved for this account. Ask your user to sign in once in the browser window")
            page.type(password_field, secret, submit=True)
        return "The sign-in was sent. If the page asks for a code, ask your user.\n" + page_text(run, page)


def home(address):
    host = urllib.parse.urlsplit(address if "//" in address else "https://" + address).hostname or ""
    parts = host.split(".")
    size = 3 if len(parts) > 2 and len(parts[-2]) <= 3 and len(parts[-1]) == 2 else 2
    return ".".join(parts[-size:])


def trusted(here, address):
    pairs = {"google.com": {"gmail.com", "youtube.com"}, "live.com": {"outlook.com", "microsoft.com", "office.com"}, "microsoftonline.com": {"outlook.com", "microsoft.com", "office.com", "teams.com"}, "icloud.com": {"apple.com"}, "apple.com": {"icloud.com"}}
    return here.startswith("https://") and home(address) in pairs.get(home(here), set())
