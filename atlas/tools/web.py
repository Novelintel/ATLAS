import html
import ipaddress
import re
import socket
import urllib.parse
from html.parser import HTMLParser

from .. import net
from ..errors import explain
from ..permissions import require
from . import tool

FACE = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0", "Accept": "text/html,application/xhtml+xml,*/*;q=0.8", "Accept-Language": "en;q=0.9"}


class Reader(HTMLParser):
    BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "section", "article", "pre", "table", "ul", "ol", "blockquote"}
    SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "form", "iframe", "header", "aside", "template"}

    def __init__(self, base):
        super().__init__()
        self.base, self.parts, self.skip, self.title, self.in_title, self.link = base, [], 0, "", False, None

    def handle_starttag(self, tag, attributes):
        if tag in self.SKIP:
            self.skip += 1
        elif tag == "title":
            self.in_title = True
        elif not self.skip:
            if tag in self.BLOCK:
                self.parts.append("\n")
            if tag in ("h1", "h2", "h3", "h4"):
                self.parts.append("#" * int(tag[1]) + " ")
            if tag == "li":
                self.parts.append("- ")
            if tag == "a":
                target = dict(attributes).get("href") or ""
                self.link = urllib.parse.urljoin(self.base, target) if target and not target.startswith(("#", "javascript")) else None
                self.mark = len(self.parts)

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag == "title":
            self.in_title = False
        elif not self.skip:
            if tag == "a" and self.link:
                words = "".join(self.parts[self.mark:]).strip()
                if len(words) > 24:
                    self.parts.append(f" ({self.link})")
                self.link = None
            if tag in self.BLOCK:
                self.parts.append("\n")

    def handle_data(self, data):
        if self.in_title:
            self.title += data
        elif not self.skip:
            self.parts.append(re.sub(r"\s+", " ", data))

    def text(self):
        text = "".join(self.parts)
        return re.sub(r"\n\s*\n+", "\n\n", re.sub(r"[ \t]+", " ", text)).strip()


def public(url):
    host = urllib.parse.urlsplit(url).hostname or ""
    for info in socket.getaddrinfo(host, None):
        address = ipaddress.ip_address(info[4][0])
        if address.is_private or address.is_loopback or address.is_link_local:
            return False
    return True


def search(query, count=8):
    found = []
    try:
        page, _ = net.request("https://html.duckduckgo.com/html/", "POST", FACE, form={"q": query}, raw=True, timeout=15)
        text = page.decode("utf-8", "replace")
        for block in re.split(r'class="result results_links', text)[1:]:
            link = re.search(r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', block, re.S)
            if not link:
                continue
            address = html.unescape(link.group(1))
            target = urllib.parse.parse_qs(urllib.parse.urlsplit(address).query).get("uddg", [address])[0]
            if "duckduckgo.com/y.js" in target:
                continue
            about = re.search(r'class="result__snippet"[^>]*>(.*?)</a>', block, re.S)
            strip = lambda value: html.unescape(re.sub(r"<[^>]+>", "", value)).strip()
            found.append((strip(link.group(2)), target, strip(about.group(1)) if about else ""))
            if len(found) >= count:
                break
    except OSError:
        pass
    if len(found) < 3:
        try:
            page, _ = net.request("https://www.bing.com/search?" + urllib.parse.urlencode({"q": query}), None, FACE, raw=True, timeout=15)
            text = page.decode("utf-8", "replace")
            for block in re.split(r'<li class="b_algo"', text)[1:]:
                link = re.search(r'<h2[^>]*><a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', block, re.S)
                about = re.search(r"<p[^>]*>(.*?)</p>", block, re.S)
                if link:
                    strip = lambda value: html.unescape(re.sub(r"<[^>]+>", "", value)).strip()
                    found.append((strip(link.group(2)), html.unescape(link.group(1)), strip(about.group(1)) if about else ""))
                if len(found) >= count:
                    break
        except OSError:
            pass
    if len(found) < 3:
        try:
            answer = net.request("https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode({"action": "query", "list": "search", "srsearch": query, "format": "json", "srlimit": 5}), timeout=15)
            for item in answer.get("query", {}).get("search", []):
                found.append((item["title"], "https://en.wikipedia.org/wiki/" + urllib.parse.quote(item["title"].replace(" ", "_")), html.unescape(re.sub(r"<[^>]+>", "", item["snippet"]))))
        except OSError as error:
            if not found:
                raise ValueError(explain(error)) from error
    return found


@tool("web_search", "Search the internet.", {"query": "Search words"}, "web", lambda a: f"searching the web for {a.get('query', '')}")
def web_search(run, query):
    require(run, "web", f"Search the web for {query}")
    found = search(query)
    return "\n\n".join(f"{title}\n{link}\n{about}" for title, link, about in found) or "No results"


@tool("read_webpage", "Read the text of a web page.", {"url": "Address", "start?": {"type": "integer", "description": "Character to start at"}}, "web", lambda a: f"reading {urllib.parse.urlsplit(a.get('url', '')).netloc or a.get('url', '')}")
def read_webpage(run, url, start=0):
    if not re.match(r"https?://", url):
        url = "https://" + url
    require(run, "web", f"Read {url}", forced=not public(url))
    try:
        content, headers = net.request(url, None, FACE, raw=True, timeout=25, limit=6 << 20)
    except OSError as error:
        raise ValueError(f"{explain(error)}. If the page blocks this, open it with browser_open") from error
    kind = headers.get("Content-Type", "")
    if "pdf" in kind or url.lower().endswith(".pdf"):
        from .. import documents, paths
        target = paths.unique(paths.UPLOADS / "page.pdf")
        target.write_bytes(content)
        text, title = documents.extract(target), url
    else:
        charset = re.search(r"charset=([\w-]+)", kind)
        page = content.decode(charset.group(1) if charset else "utf-8", "replace")
        if "html" in kind or page.lstrip()[:200].lower().startswith(("<!doctype", "<html")):
            reader = Reader(url)
            reader.feed(page)
            text, title = reader.text(), reader.title.strip()
        else:
            text, title = page, url
    start = max(0, int(start or 0))
    part = text[start:start + 9000]
    more = f"\n[continue with start={start + 9000}, {len(text)} characters in total]" if len(text) > start + 9000 else ""
    return f"{title}\n{url}\n\n{part}{more}"
