import base64
import html
import ipaddress
import mimetypes
import re
import socket
import tempfile
import time
import urllib.error
import urllib.parse
from pathlib import Path

from .. import code, documents, net, paths
from ..errors import explain
from ..log import log
from ..permissions import require, rule
from ..store import new_id, settings, store
from . import tool

FACE = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0", "Accept": "text/html,application/xhtml+xml,*/*;q=0.8", "Accept-Language": "en;q=0.9"}
OFFICE = "application/vnd.openxmlformats-officedocument."
OPEN = "application/vnd.oasis.opendocument."
PAPERS = {
    "application/pdf": ".pdf", OFFICE + "wordprocessingml.document": ".docx", OFFICE + "spreadsheetml.sheet": ".xlsx", OFFICE + "presentationml.presentation": ".pptx", OPEN + "text": ".odt", OPEN + "spreadsheet": ".ods", OPEN + "presentation": ".odp",
    "application/msword": ".doc", "application/vnd.ms-excel": ".xls", "application/vnd.ms-powerpoint": ".ppt", "application/epub+zip": ".epub", "message/rfc822": ".eml",
}
MOST, PART, PAUSE, FRESH = 40 << 20, 9000, 300, 1800
kept, resting = {}, {}


class Busy(Exception):
    pass


def public(url):
    host = urllib.parse.urlsplit(url).hostname or ""
    for info in socket.getaddrinfo(host, None):
        address = ipaddress.ip_address(info[4][0].split("%")[0])
        if address.is_private or address.is_loopback or address.is_link_local:
            return False
    return True


def words(value):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<style.*?</style>|<[^>]+>", "", value, flags=re.S))).strip()


def answers(url, block, title, about, form=None):
    page = net.request(url, None, FACE, form=form, raw=True, timeout=15)[0].decode("utf-8", "replace")
    if "anomaly-modal" in page:
        raise Busy
    for part in re.split(block, page)[1:]:
        link, text = re.search(title, part, re.S), re.search(about, part, re.S)
        if link:
            yield words(link.group(2)), html.unescape(link.group(1)), words(text.group(1)) if text else ""


def value_in(address, key):
    return urllib.parse.parse_qs(urllib.parse.urlsplit(address).query).get(key, [""])[0]


def duckduckgo(query):
    for title, address, about in answers("https://html.duckduckgo.com/html/", 'class="result results_links', r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', r'class="result__snippet"[^>]*>(.*?)</a>', {"q": query}):
        address = value_in(address, "uddg") or address
        if "duckduckgo.com/y.js" not in address:
            yield title, address, about


def startpage(query):
    return answers("https://www.startpage.com/do/search?" + urllib.parse.urlencode({"q": query}), '<a class="result-title', r'href="([^"]+)"[^>]*>(.*?)</a>', r'<p class="description[^>]*>(.*?)</p>')


def bing(query):
    wanted = set(re.findall(r"[^\W_]{3,}", query.lower()))
    for title, address, about in answers("https://www.bing.com/search?" + urllib.parse.urlencode({"q": query}), '<li class="b_algo"', r'<h2[^>]*><a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', r"<p[^>]*>(.*?)</p>"):
        packed = value_in(address, "u")
        if packed.startswith("a1"):
            address = base64.urlsafe_b64decode(packed[2:] + "=" * (-len(packed[2:]) % 4)).decode("utf-8", "replace")
        text = f"{title} {address} {about}".lower()
        if sum(word in text for word in wanted) * 2 > len(wanted):
            yield title, address, about


def wikipedia(query):
    answer = net.request("https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode({"action": "query", "list": "search", "srsearch": query, "format": "json", "srlimit": 5}), timeout=15)
    for item in answer.get("query", {}).get("search", []):
        yield item["title"], "https://en.wikipedia.org/wiki/" + urllib.parse.quote(item["title"].replace(" ", "_")), words(item["snippet"])


def own(query, place):
    try:
        answer = net.request(f"{place.rstrip('/')}/search?" + urllib.parse.urlencode({"q": query, "format": "json"}), timeout=20)
    except urllib.error.HTTPError as error:
        if error.code == 403:
            raise ValueError("Your search page does not answer programs. Add json to the formats under search in its settings.yml") from error
        raise
    if not isinstance(answer.get("results"), list):
        raise ValueError("This address is not a SearXNG search page")
    return [(item.get("title") or item["url"], item["url"], words(item.get("content") or "")) for item in answer["results"] if item.get("url")]


def search(query, count=8):
    query, place = " ".join(query.split()), settings.get("search_page")
    if place:
        try:
            return own(query, place)[:count]
        except OSError as error:
            raise ValueError(explain(error, place)) from error
    held = kept.get(query.lower())
    if held and time.time() - held[0] < FRESH:
        return held[1][:count]
    found, problem = {}, None
    for source in (duckduckgo, startpage, bing, wikipedia):
        if resting.get(source, 0) > time.time():
            continue
        try:
            for title, address, about in source(query):
                if address.startswith("http"):
                    found.setdefault(address, (title, address, about))
        except Busy:
            resting[source] = time.time() + PAUSE
        except urllib.error.HTTPError as error:
            problem = error
            if error.code in (403, 429, 503):
                resting[source] = time.time() + PAUSE
        except OSError as error:
            problem = error
        except (ValueError, KeyError) as error:
            log("search", f"{source.__name__}: {error}")
        if len(found) > 2:
            break
    if found:
        for old in list(kept)[:-100]:
            kept.pop(old, None)
        kept[query.lower()] = (time.time(), list(found.values()))
    elif problem:
        raise ValueError(explain(problem)) from problem
    return list(found.values())[:count]


@tool("web_search", "Search the internet.", {"query": "Search words"}, "web", lambda a: f"searching the web for {a.get('query', '')}")
def web_search(run, query):
    require(run, "web", f"Search the web for {query}")
    found = search(query)
    if found:
        return "\n\n".join(f"{title}\n{link}\n{about}" for title, link, about in found)
    bot = store.get("bots", run.bot["id"]) or run.bot
    more = "" if rule(bot, "browser") == "deny" else f" You can also search like a person: use browser_open with https://duckduckgo.com/?{urllib.parse.urlencode({'q': query})}"
    return f"Nothing was found. Try other words.{more}"


def opened(url, inside=False):
    content, headers = net.request(url, None, FACE, raw=True, timeout=25, limit=MOST, allowed=None if inside else public)
    kind, name = headers.get_content_type(), headers.get_filename() or urllib.parse.unquote(urllib.parse.urlsplit(url).path)
    ending = Path(name).suffix.lower()
    if len(content) >= MOST:
        raise ValueError("This file is too large to read here. Download it first")
    if kind.startswith("image/") and "svg" not in kind:
        target = paths.MEDIA / f"screen-page-{new_id()}{ending if ending in documents.IMAGES else mimetypes.guess_extension(kind) or '.png'}"
        target.write_bytes(content)
        paths.thin("screen-*", 150)
        return Path(name).name or url, "This address is a picture", [str(target)]
    paper = PAPERS.get(kind) or (ending if ending in PAPERS.values() and "html" not in kind else "")
    if paper:
        with tempfile.TemporaryDirectory(prefix="atlas-") as folder:
            target = Path(folder) / f"page{paper}"
            target.write_bytes(content)
            return Path(name).name or url, documents.extract(target), []
    if not code.plain(content):
        raise ValueError(f"This address is a file ({kind}) and not a page. Download it to use it")
    mark = re.search(rb"<meta[^>]+charset=[\"']?([\w-]+)", content[:4096], re.I)
    page = code.written(content, headers.get_content_charset() or mark and mark.group(1).decode())
    if "html" not in kind and not page.lstrip()[:200].lower().startswith(("<!doctype html", "<html")):
        return url, page, []
    reader = documents.Reader(url)
    reader.feed(page)
    text = reader.text()
    if len(text) < 200 and len(page) > 2000:
        text += "\n[This page shows little without its scripts. Open it with browser_open to see everything]"
    return reader.title.strip(), text, []


@tool("read_webpage", "Read the text of a web page, or of a document such as a PDF or Word file on the web.", {"url": "Address", "start?": {"type": "integer", "description": "Character to start at"}}, "web", lambda a: f"reading {urllib.parse.urlsplit(a.get('url', '')).netloc or a.get('url', '')}")
def read_webpage(run, url, start=0):
    url = url.strip()
    if not re.match(r"https?://", url):
        url = "https://" + url
    try:
        inside = not public(url)
        require(run, "web", f"Read {url}", forced=inside)
        title, text, images = opened(url, inside)
    except OSError as error:
        raise ValueError(f"{explain(error)}. If the page blocks this, open it with browser_open") from error
    start = max(0, int(start or 0))
    more = f"\n[continue with start={start + PART}, {len(text)} characters in total]" if len(text) > start + PART else ""
    text = f"{title}\n{url}\n\n{text[start:start + PART]}{more}"
    return {"text": text, "images": images} if images else text
