import base64
import mimetypes
import re
import threading
import time
import urllib.parse
from pathlib import Path

BEGIN = ("Browser.downloadWillBegin", "browsingContext.downloadWillBegin")
MOVE = ("Browser.downloadProgress", "browsingContext.downloadEnd")
HALF = (".part", ".crdownload", ".tmp")

FIND = r"""
(async () => {
  const all = root => { let f = root.querySelector('[data-atlas="REF"]'); if (f) return f; for (const e of root.querySelectorAll('*')) if (e.shadowRoot) { f = all(e.shadowRoot); if (f) return f; } return null; };
  const area = e => { const b = e.getBoundingClientRect(); return b.width * b.height; };
  const seen = e => area(e) > 400 && getComputedStyle(e).visibility !== 'hidden' && (e.currentSrc || e.src);
  const largest = root => [...root.querySelectorAll('img')].filter(seen).sort((a, b) => area(b) - area(a))[0];
  let picture = null, url = '';
  if (REF) {
    const e = all(document);
    if (!e) return JSON.stringify({missing: true});
    picture = e.matches('img') ? e : largest(e);
    if (!picture) url = e.href || '';
  } else picture = largest(document);
  if (picture) url = picture.currentSrc || picture.src;
  if (!url) return JSON.stringify({none: true});
  const found = {url, name: picture ? picture.alt || document.title : (all(document)?.innerText || ''), picture: Boolean(picture), wide: picture ? picture.naturalWidth : 0, high: picture ? picture.naturalHeight : 0};
  if (url.startsWith('data:')) return JSON.stringify({...found, data: url.slice(0, 40000000)});
  try {
    const answer = await fetch(url, {credentials: 'include', signal: AbortSignal.timeout(20000)});
    const blob = answer.ok ? await answer.blob() : null;
    if (blob && blob.size && blob.size < 25000000) found.data = await new Promise((done, stop) => { const r = new FileReader(); r.onload = () => done(r.result); r.onerror = stop; r.readAsDataURL(blob); });
  } catch (_) {}
  return JSON.stringify(found);
})()
"""


def named(text):
    name = re.sub(r"[\x00-\x1f/\\]+", " ", str(text)).strip(" .")
    return name[-120:] or "download"


def free(folder, name):
    target, count = Path(folder) / name, 1
    while target.exists():
        target, count = Path(folder) / f"{Path(name).stem} ({count}){Path(name).suffix}", count + 1
    return target


def split(data):
    head, _, body = data.partition(",")
    kind = head[5:].split(";")[0].lower()
    return kind, base64.b64decode(body) if head.endswith(";base64") else urllib.parse.unquote_to_bytes(body)


def ending(kind, content):
    for mark, found in ((b"\x89PNG", ".png"), (b"\xff\xd8\xff", ".jpg"), (b"GIF8", ".gif"), (b"%PDF", ".pdf")):
        if content.startswith(mark):
            return found
    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return ".webp"
    if content[4:12] in (b"ftypavif", b"ftypavis"):
        return ".avif"
    return {"image/svg+xml": ".svg"}.get(kind) or mimetypes.guess_extension(kind) or ""


def store(folder, found, kind, content):
    if found["picture"] and (content.lstrip()[:200].lower().startswith((b"<!doctype html", b"<html")) or kind.startswith("text/")):
        raise ValueError("The website did not hand out this picture. Open the picture itself or choose another one")
    address = "" if found["url"].startswith(("data:", "blob:")) else Path(urllib.parse.unquote(urllib.parse.urlsplit(found["url"]).path)).name
    right = ending(kind, content)
    label = Path(address).stem if re.search(r"[^\W\d_]{3}", Path(address).stem) else " ".join(found["name"].split())[:60] or Path(address).stem
    suffix = right or Path(address).suffix[:10]
    target = free(folder, named(label or "picture") + suffix)
    target.write_bytes(content)
    return target


class Loads:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.lock = threading.Lock()
        self.items = {}

    def heard(self, message):
        method, facts = message.get("method"), message.get("params") or {}
        key = facts.get("guid") or facts.get("navigation") or facts.get("url")
        with self.lock:
            if method in BEGIN:
                self.items[key] = {"name": named(facts.get("suggestedFilename") or "download"), "state": "running", "path": "", "at": time.time(), "done": 0, "total": 0, "told": "", "guid": facts.get("guid") or ""}
                for old in list(self.items)[:-30]:
                    self.items.pop(old)
            elif method in MOVE and key in self.items:
                item = self.items[key]
                item.update(done=facts.get("receivedBytes") or 0, total=facts.get("totalBytes") or 0)
                state = str(facts.get("state") or facts.get("status"))
                if state.startswith("complete"):
                    item.update(state="done", path=self.settled(item, facts))
                elif state.startswith("cancel"):
                    item["state"] = "stopped"

    def settled(self, item, facts):
        raw = self.folder / item["guid"] if item["guid"] else None
        if raw and raw.is_file():
            target = free(self.folder, item["name"])
            try:
                return str(raw.rename(target))
            except OSError:
                return str(raw)
        return facts.get("filePath") or facts.get("filepath") or str(self.guess(item) or self.folder / item["name"])

    def guess(self, item):
        stem, suffix = Path(item["name"]).stem, Path(item["name"]).suffix
        try:
            files = [(entry.stat(), entry) for entry in self.folder.iterdir() if entry.name.startswith(stem)]
        except OSError:
            return None
        files = [(facts.st_mtime, facts.st_size, entry) for facts, entry in files if facts.st_mtime >= item["at"] - 2]
        if any(entry.suffix in HALF for *_, entry in files):
            return None
        found = [(moment, entry) for moment, size, entry in files if entry.suffix == suffix and size]
        return max(found)[1] if found else None

    def running(self):
        with self.lock:
            for item in self.items.values():
                if item["state"] == "running" and not item["done"] and not item["guid"]:
                    found = self.guess(item)
                    if found:
                        item.update(state="done", path=str(found))
            return [item for item in self.items.values() if item["state"] == "running"]

    def begun(self, since):
        with self.lock:
            return any(item["at"] >= since for item in self.items.values())

    def wait(self, cancel, since, start=0, finish=20):
        until = since + start
        while not self.begun(since) and time.time() < until:
            cancel.wait(0.2)
        until = time.time() + finish
        while self.running() and time.time() < until:
            cancel.wait(0.3)

    def news(self):
        self.running()
        lines = []
        with self.lock:
            for item in self.items.values():
                if item["told"] == "done" or item["told"] == item["state"] == "stopped":
                    continue
                if item["state"] == "done":
                    lines.append(f"Downloaded: {item['path']}\nThe download worked. To send the file into the chat use show_file with this path.")
                elif item["state"] == "stopped":
                    lines.append(f"The download of {item['name']} was stopped before it was complete.")
                else:
                    part = f", {round(100 * item['done'] / item['total'])}% so far" if item["total"] else ""
                    lines.append(f"The download of {item['name']} has started and is still running{part}. Do not click again. Use wait, then read the page to hear when it is complete.")
                item["told"] = item["state"]
        return "\n".join(lines)
