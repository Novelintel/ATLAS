import base64
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
import urllib.parse
from pathlib import Path

from . import net, paths, runtime, saving
from .engine import free_port
from .log import background, log
from .process import spawn
from .store import settings, store
from .system import downloads
from .ws import Closed, WebSocket

FIREFOX = ("firefox", "firefox-esr", "librewolf", "waterfox")
CHROMIUM = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "brave-browser", "brave", "microsoft-edge", "vivaldi")
FLATPAK = {"firefox": "org.mozilla.firefox", "librewolf": "io.gitlab.librewolf-community", "chromium": "org.chromium.Chromium", "google-chrome": "com.google.Chrome", "brave-browser": "com.brave.Browser", "microsoft-edge": "com.microsoft.Edge", "vivaldi": "com.vivaldi.Vivaldi"}

VIEW = r"""
  const view = window[Symbol.for('atlas')] ||= {
    job: 0, home: null, host: null, root: null, stop: null,
    clear() {
      this.job += 1;
      if (this.stop) this.stop.abort();
      if (this.host) this.host.remove();
      this.host = this.root = this.stop = null;
    },
    async settle() {
      const home = this.home;
      this.clear();
      this.home = null;
      if (home === null || Math.abs(scrollY - home) < 2) return;
      scrollTo({top: home, behavior: 'instant'});
      await new Promise(done => setTimeout(done, 50));
    },
    node(style, text) {
      if (!this.root) {
        this.host = document.createElement('div');
        this.host.setAttribute('aria-hidden', 'true');
        Object.assign(this.host.style, {all: 'initial', position: 'absolute', left: '0', top: '0', width: '0', height: '0', zIndex: '2147483647', pointerEvents: 'none'});
        this.root = this.host.attachShadow({mode: 'closed'});
        document.documentElement.append(this.host);
      }
      const e = document.createElement('div');
      Object.assign(e.style, {position: 'absolute', boxSizing: 'border-box', pointerEvents: 'none', ...style});
      if (text) e.textContent = text;
      this.root.append(e);
      return e;
    },
    place(b) {
      const o = this.host ? this.host.getBoundingClientRect() : {left: -scrollX, top: -scrollY};
      return {left: b.left - o.left + 'px', top: b.top - o.top + 'px', width: b.width + 'px', height: b.height + 'px'};
    },
    say(text) {
      this.node({position: 'fixed', left: '16px', bottom: '16px', padding: '6px 12px', borderRadius: '8px', background: 'rgba(28,30,34,.92)', color: '#f1f1ee', font: '500 13px/1.4 system-ui,sans-serif', boxShadow: '0 4px 14px rgba(0,0,0,.25)'}, text);
    },
    end(wait) {
      const job = this.job;
      setTimeout(() => { if (this.job === job) this.clear(); }, wait);
    },
    act(e, name, kind) {
      try {
        this.clear();
        this.say(name + (kind === 'type' ? ' is typing' : ' clicks'));
        const b = e.getBoundingClientRect();
        const wide = {left: b.left - 4, top: b.top - 4, width: b.width + 8, height: b.height + 8};
        const frame = this.node({border: '2px solid rgba(214,140,46,.95)', borderRadius: '8px', background: 'rgba(240,180,60,.16)', ...this.place(wide)});
        if (kind === 'click') frame.animate([{transform: 'scale(1.12)', opacity: 0}, {transform: 'none', opacity: 1}], {duration: 160});
        this.end(kind === 'type' ? 2600 : 1400);
      } catch (_) {}
    },
    read(name, start, size) {
      try {
        this.clear();
        const job = this.job;
        const main = document.querySelector('main,article,[role=main]');
        const from = main && main.innerText.length > 400 ? main : document.body;
        const walker = document.createTreeWalker(from, 4), seen = new Set(), blocks = [];
        let passed = 0, total = 0, rounds = 0;
        while (walker.nextNode() && blocks.length < 150 && total < size && rounds++ < 5000) {
          const words = walker.currentNode.data.trim().length;
          if (!words) continue;
          let e = walker.currentNode.parentElement;
          while (e && e !== from && getComputedStyle(e).display.startsWith('inline')) e = e.parentElement;
          if (!e || e === from) continue;
          if (seen.has(e)) { const known = blocks.find(item => item.e === e); if (known) known.words += words; continue; }
          seen.add(e);
          const b = e.getBoundingClientRect();
          if (b.width < 8 || b.height < 6) continue;
          passed += words;
          if (passed <= start) continue;
          total += words;
          if (b.bottom < 0) continue;
          blocks.push({e, words});
        }
        if (!blocks.length) return;
        this.say(name + ' is reading');
        const band = this.node({background: 'rgba(240,180,60,.2)', borderLeft: '3px solid rgba(214,140,46,.95)', borderRadius: '4px', transition: 'left .16s ease,top .16s ease,width .16s ease,height .16s ease'});
        this.stop = new AbortController();
        for (const kind of ['wheel', 'pointerdown', 'keydown', 'touchstart']) addEventListener(kind, () => { if (this.job === job) { this.home = null; this.clear(); } }, {capture: true, passive: true, signal: this.stop.signal});
        const home = this.home = scrollY;
        const pace = Math.min(4, 9000 / Math.max(1, total));
        let at = -1, until = 0, back = false;
        const step = now => {
          if (this.job !== job) return;
          if (back) {
            const left = home - scrollY;
            if (Math.abs(left) < 3) { scrollTo({top: home, behavior: 'instant'}); this.home = null; this.clear(); return; }
            const before = scrollY;
            scrollTo({top: scrollY + (Math.abs(left) < 12 ? left : left * .16), behavior: 'instant'});
            if (scrollY === before) { this.home = null; this.clear(); return; }
            return requestAnimationFrame(step);
          }
          if (now >= until) {
            at += 1;
            if (at >= blocks.length) { back = true; band.style.opacity = '0'; return requestAnimationFrame(step); }
            until = now + Math.max(70, Math.min(900, blocks[at].words * pace));
          }
          const b = blocks[at].e.getBoundingClientRect();
          if (b.width) Object.assign(band.style, this.place({left: b.left - 7, top: b.top - 3, width: b.width + 14, height: Math.min(b.height, innerHeight * 1.5) + 6}));
          const low = b.top + Math.min(b.height, innerHeight * .4);
          if (low > innerHeight * .72) scrollTo({top: scrollY + Math.max(1, (low - innerHeight * .5) * .1), behavior: 'instant'});
          requestAnimationFrame(step);
        };
        requestAnimationFrame(step);
      } catch (_) {}
    }
  };
  await view.settle();
"""

LOOK = r"""
(async () => {VIEW
  const old = document.querySelectorAll('[data-atlas]');
  old.forEach(e => e.removeAttribute('data-atlas'));
  const wanted = 'a[href],button,input,textarea,select,summary,[role=button],[role=link],[role=tab],[role=menuitem],[role=checkbox],[role=radio],[role=switch],[role=option],[role=textbox],[role=combobox],[contenteditable=""],[contenteditable=true],[onclick]';
  const lines = [], seen = new Set(), fields = new Set();
  let count = 0;
  const shown = e => {
    const b = e.getBoundingClientRect();
    if (b.width < 2 || b.height < 2) return false;
    const s = getComputedStyle(e);
    return s.visibility !== 'hidden' && s.display !== 'none' && s.opacity !== '0';
  };
  const clean = t => (t || '').replace(/\s+/g, ' ').trim();
  const visit = root => {
    for (const e of root.querySelectorAll('*')) {
      if (e.shadowRoot) visit(e.shadowRoot);
      if (e.tagName === 'INPUT' && e.type === 'file' && !e.disabled) { fields.add(e); continue; }
      if (count >= LIMIT || !e.matches(wanted) || !shown(e)) continue;
      const b = e.getBoundingClientRect();
      const near = b.bottom > -200 && b.top < innerHeight * 2.2;
      if (!near) continue;
      if (e.type === 'file') { fields.add(e); continue; }
      const tag = e.tagName.toLowerCase();
      let kind = e.getAttribute('role') || (tag === 'a' ? 'link' : tag === 'input' ? (e.type || 'text') : tag);
      let name = clean(e.getAttribute('aria-label') || (e.labels && e.labels[0] && e.labels[0].innerText) || e.innerText || e.placeholder || e.title || e.alt || e.name || (e.querySelector && e.querySelector('img') && e.querySelector('img').alt)).slice(0, 90);
      if (!name && tag === 'a') continue;
      const mark = kind + name + (e.href || '');
      if (tag === 'a' && seen.has(mark)) continue;
      seen.add(mark);
      count += 1;
      e.setAttribute('data-atlas', count);
      let extra = '';
      if ('value' in e && tag !== 'button' && e.type !== 'password' && e.value) extra = ' = "' + clean(String(e.value)).slice(0, 60) + '"';
      if (e.checked) extra += ' (on)';
      if (e.disabled) extra += ' (disabled)';
      if (tag === 'select') extra += ' options: ' + [...e.options].slice(0, 12).map(o => clean(o.text)).join(' | ').slice(0, 200);
      lines.push('[' + count + '] ' + kind + ' ' + name + extra);
    }
  };
  visit(document);
  for (const e of [...fields].slice(0, 8)) {
    count += 1;
    e.setAttribute('data-atlas', count);
    const name = clean(e.getAttribute('aria-label') || (e.labels && e.labels[0] && e.labels[0].innerText) || e.title || e.name || e.id).slice(0, 60);
    lines.push('[' + count + '] file field for upload ' + name + (e.accept ? ' accepts ' + clean(e.accept).slice(0, 60) : '') + (e.files && e.files.length ? ' = "' + e.files[0].name.slice(0, 60) + '"' : ''));
  }
  const main = document.querySelector('main,article,[role=main]');
  let text = main && main.innerText.length > 400 ? main.innerText : (document.body ? document.body.innerText : '');
  text = text.replace(/[ \t]+/g, ' ').replace(/\n\s*\n+/g, '\n').trim();
  let from = START;
  if (VISIBLE && scrollY > 40) {
    for (const e of (main || document.body).querySelectorAll('h1,h2,h3,h4,p,li,td,pre,blockquote,dd,article')) {
      const b = e.getBoundingClientRect();
      if (b.top < 0 || b.top > innerHeight || b.height < 6) continue;
      const line = e.innerText.replace(/[ \t]+/g, ' ').trim().split('\n')[0].slice(0, 80);
      const at = line.length > 11 ? text.indexOf(line) : -1;
      if (at >= 0) { from = at; break; }
    }
  }
  if (NAME) setTimeout(() => view.read(NAME, from, SIZE), 0);
  return JSON.stringify({title: document.title, url: location.href, text: text.slice(from, from + SIZE), from, length: text.length, items: lines, top: Math.round(scrollY), height: document.documentElement.scrollHeight, view: innerHeight, ready: document.readyState});
})()
"""

POINT = r"""
(async () => {VIEW
  const all = root => { let f = root.querySelector('[data-atlas="REF"]'); if (f) return f; for (const e of root.querySelectorAll('*')) if (e.shadowRoot) { f = all(e.shadowRoot); if (f) return f; } return null; };
  const e = all(document);
  if (!e) return JSON.stringify({missing: true});
  e.scrollIntoView({block: 'center', inline: 'center', behavior: 'instant'});
  const b = e.getBoundingClientRect();
  if (NAME && KIND) view.act(e, NAME, KIND);
  const form = e.form;
  return JSON.stringify({x: Math.round(b.left + b.width / 2), y: Math.round(b.top + b.height / 2), tag: e.tagName.toLowerCase(), type: e.type || '', name: (e.getAttribute('aria-label') || e.innerText || e.value || e.placeholder || '').slice(0, 120), field: [e.name, e.id, e.autocomplete, e.placeholder].join(' ').slice(0, 160), form: form ? (form.action || '') + ' ' + [...form.elements].map(i => i.name || '').join(' ').slice(0, 200) : ''});
})()
"""

FOCUS = r"""
(async () => {VIEW
  const all = root => { let f = root.querySelector('[data-atlas="REF"]'); if (f) return f; for (const e of root.querySelectorAll('*')) if (e.shadowRoot) { f = all(e.shadowRoot); if (f) return f; } return null; };
  const e = all(document);
  if (!e) return 'missing';
  e.focus();
  if (NAME) view.act(e, NAME, 'type');
  if (e.tagName === 'SELECT') {
    const wanted = VALUE.toLowerCase();
    const option = [...e.options].find(o => o.text.trim().toLowerCase() === wanted || o.value.toLowerCase() === wanted) || [...e.options].find(o => o.text.toLowerCase().includes(wanted));
    if (!option) return 'no option';
    e.value = option.value;
    e.dispatchEvent(new Event('input', {bubbles: true}));
    e.dispatchEvent(new Event('change', {bubbles: true}));
    return 'chosen';
  }
  if ('value' in e && e.select) { try { e.select(); } catch (_) {} }
  else { const r = document.createRange(); r.selectNodeContents(e); const s = getSelection(); s.removeAllRanges(); s.addRange(r); }
  return 'ready';
})()
"""

FIELD = r"""
(() => {
  const deep = (root, wanted) => { const f = root.querySelector(wanted); if (f) return f; for (const e of root.querySelectorAll('*')) if (e.shadowRoot) { const g = deep(e.shadowRoot, wanted); if (g) return g; } return null; };
  const file = 'input[type=file]:not([disabled])';
  const e = deep(document, '[data-atlas="REF"]');
  if (!e) return null;
  if (e.matches(file)) return e;
  if (e.control && e.control.matches(file)) return e.control;
  for (let at = e; at; at = at.parentNode || at.host) { const f = at.querySelector && deep(at, file); if (f) return f; }
  return null;
})()
"""

CLEAR = "(async () => {VIEW return location.href; })()".replace("VIEW", VIEW)


class BrowserError(Exception):
    pass


def packed(name):
    app = FLATPAK.get(name)
    if not app or shutil.which(name) or not shutil.which("flatpak"):
        return ""
    places = (Path.home() / ".local/share/flatpak/app", Path("/var/lib/flatpak/app"))
    return app if any((place / app / "current").exists() for place in places) else ""


def there(name):
    return bool(shutil.which(name) or packed(name))


def profile_of(name, bot_id):
    label, app = f"ATLAS-{paths.safe_name(bot_id)}", packed(name)
    if app:
        return Path.home() / ".var/app" / app / "data" / label
    if snapped(name):
        return Path.home() / "snap" / name / "common" / label
    return paths.BOTS / paths.safe_name(bot_id) / f"browser-{name}"


def used(bot_id, names):
    found = []
    for name in names:
        try:
            found.append((profile_of(name, bot_id).stat().st_mtime, name))
        except OSError:
            continue
    return max(found)[1] if found else None


def available(bot_id=None):
    order = list(FIREFOX) + list(CHROMIUM)
    chosen = settings.get("browser")
    family = FIREFOX if chosen == "firefox" else CHROMIUM if chosen == "chromium" else ()
    if bot_id:
        known = used(bot_id, [item for item in family or order if there(item)])
        if known:
            return known
    match = next((item for item in family if there(item)), None)
    if match:
        return match
    try:
        name = subprocess.run(["xdg-settings", "get", "default-web-browser"], capture_output=True, text=True, timeout=4).stdout.strip()
        for item in order:
            if (item in name or packed(item) and FLATPAK[item] in name) and there(item):
                return item
    except (OSError, subprocess.SubprocessError):
        pass
    return next((item for item in order if there(item)), None)


def snapped(name):
    location = shutil.which(name) or ""
    if os.path.realpath(location) == "/usr/bin/snap" or location.startswith("/snap/"):
        return True
    try:
        return os.path.isdir(f"/snap/{name}") and "/snap/bin" in Path(location).read_bytes()[:4000].decode("utf-8", "ignore")
    except OSError:
        return False


class Link:
    def __init__(self, url, patience=30):
        self.socket = WebSocket(url, patience)
        self.socket.settimeout(None)
        self.count = 0
        self.lock = threading.Lock()
        self.waiting = {}
        self.events = []
        self.open = True
        self.heard = None
        background(self.pump, name="browser-link")

    def pump(self):
        try:
            while True:
                message = json.loads(self.socket.receive())
                slot = self.waiting.pop(message.get("id"), None)
                if slot:
                    slot[1] = message
                    slot[0].set()
                elif message.get("method"):
                    if self.heard:
                        self.heard(message)
                    self.events.append(message)
                    del self.events[:-60]
        except (OSError, ValueError, Closed):
            pass
        self.open = False
        for slot in list(self.waiting.values()):
            slot[0].set()

    def call(self, method, params=None, timeout=40, **extra):
        with self.lock:
            self.count += 1
            number = self.count
            slot = self.waiting[number] = [threading.Event(), None]
        try:
            self.socket.send(json.dumps({"id": number, "method": method, "params": params or {}, **extra}))
        except OSError as error:
            raise BrowserError("The browser was closed") from error
        if not slot[0].wait(timeout):
            self.waiting.pop(number, None)
            raise BrowserError("The page did not answer in time")
        answer = slot[1]
        if answer is None:
            raise BrowserError("The browser was closed")
        if answer.get("error"):
            detail = answer.get("message") or answer["error"]
            raise BrowserError(str(detail.get("message") if isinstance(detail, dict) else detail)[:300])
        return answer.get("result", {})

    def expect(self, method, work, seconds=3, session=None):
        self.events.clear()
        work()
        limit = time.time() + seconds
        while time.time() < limit:
            found = next((item["params"] for item in list(self.events) if item["method"] == method and item.get("sessionId") == session), None)
            if found:
                return found
            time.sleep(0.05)
        return None

    def close(self):
        self.socket.close()


VOICE = r"""() => {
  if (!window.MediaDevices) return;
  const real = MediaDevices.prototype.getUserMedia;
  MediaDevices.prototype.getUserMedia = async function (wish) {
    if (!wish?.audio) return real.call(this, wish);
    const seek = async () => (await this.enumerateDevices()).find(item => item.kind === 'audioinput' && /ATLAS.call.microphone/.test(item.label));
    let found = await seek();
    if (!found) {
      const probe = await real.call(this, {audio: true});
      found = await seek();
      probe.getTracks().forEach(track => track.stop());
    }
    if (!found) throw new DOMException('The ATLAS microphone is not there', 'NotFoundError');
    return real.call(this, {...wish, audio: {...(wish.audio === true ? {} : wish.audio), deviceId: {exact: found.deviceId}}});
  };
}"""


class Bidi:
    def __init__(self, port):
        self.link = Link(f"ws://127.0.0.1:{port}/session")
        self.link.call("session.new", {"capabilities": {"alwaysMatch": {"unhandledPromptBehavior": {"default": "accept", "file": "dismiss"}}}})
        self.tab = self.tabs()[0]

    def tabs(self):
        return [item["context"] for item in self.link.call("browsingContext.getTree", {"maxDepth": 0})["contexts"]]

    def allow(self, url):
        pass

    def save_to(self, loads):
        self.link.heard = loads.heard
        for event in ("browsingContext.downloadWillBegin", "browsingContext.downloadEnd"):
            try:
                self.link.call("session.subscribe", {"events": [event]})
            except BrowserError:
                pass

    def tie(self):
        self.link.call("script.addPreloadScript", {"functionDeclaration": VOICE})

    def fresh(self):
        self.link.call("browsingContext.create", {"type": "tab"})
        self.newest()

    def turn(self, tab):
        self.known = self.tabs()
        if tab not in self.known:
            return False
        self.tab = tab
        self.link.call("browsingContext.activate", {"context": tab})
        return True

    def newest(self):
        tabs = self.tabs()
        if not tabs:
            self.tab = self.link.call("browsingContext.create", {"type": "tab"})["context"]
        elif self.tab not in tabs or self.known != tabs:
            fresh = [tab for tab in tabs if tab not in getattr(self, "known", tabs)]
            self.tab = fresh[-1] if fresh else self.tab if self.tab in tabs else tabs[-1]
            self.link.call("browsingContext.activate", {"context": self.tab})
        self.known = tabs

    known = ()

    def go(self, url):
        self.newest()
        self.link.call("browsingContext.navigate", {"context": self.tab, "url": url, "wait": "interactive"}, 60)

    def run(self, code):
        answer = self.link.call("script.evaluate", {"expression": code, "target": {"context": self.tab}, "awaitPromise": True})
        if answer.get("type") == "exception":
            raise BrowserError(answer.get("exceptionDetails", {}).get("text", "Script error"))
        return answer.get("result", {}).get("value")

    def click(self, x, y, count=1):
        steps = [{"type": "pointerMove", "x": x, "y": y, "duration": 120}]
        for _ in range(count):
            steps += [{"type": "pointerDown", "button": 0}, {"type": "pause", "duration": 40}, {"type": "pointerUp", "button": 0}]
        self.link.call("input.performActions", {"context": self.tab, "actions": [{"type": "pointer", "id": "mouse", "parameters": {"pointerType": "mouse"}, "actions": steps}]})

    def keys(self, text, delay=0):
        steps = []
        for char in text:
            steps += [{"type": "keyDown", "value": char}, {"type": "keyUp", "value": char}]
            if delay:
                steps.append({"type": "pause", "duration": delay})
        for start in range(0, len(steps), 600):
            self.link.call("input.performActions", {"context": self.tab, "actions": [{"type": "key", "id": "keys", "actions": steps[start:start + 600]}]}, 90)

    def newline(self):
        self.link.call("input.performActions", {"context": self.tab, "actions": [{"type": "key", "id": "keys", "actions": [{"type": "keyDown", "value": "\ue008"}, {"type": "keyDown", "value": self.ENTER}, {"type": "keyUp", "value": self.ENTER}, {"type": "keyUp", "value": "\ue008"}]}]})

    def history(self, delta):
        self.link.call("browsingContext.traverseHistory", {"context": self.tab, "delta": delta})

    def shot(self):
        return base64.b64decode(self.link.call("browsingContext.captureScreenshot", {"context": self.tab})["data"])

    def upload(self, code, path):
        found = self.link.call("script.evaluate", {"expression": code, "target": {"context": self.tab}, "awaitPromise": False}).get("result", {})
        if not found.get("sharedId"):
            return False
        self.link.call("input.setFiles", {"context": self.tab, "element": {"sharedId": found["sharedId"]}, "files": [path]})
        return True

    def choose(self, x, y, path):
        try:
            self.link.call("session.subscribe", {"events": ["input.fileDialogOpened"]})
        except BrowserError:
            return False
        found = self.link.expect("input.fileDialogOpened", lambda: self.click(x, y))
        if not (found or {}).get("element"):
            return False
        self.link.call("input.setFiles", {"context": found["context"], "element": {"sharedId": found["element"]["sharedId"]}, "files": [path]})
        return True

    ENTER, TAB, ESCAPE, DELETE = "\ue007", "\ue004", "\ue00c", "\ue003"


class Cdp:
    def __init__(self, port):
        self.port = port
        self.link = None
        self.tab = None
        self.newest()

    def targets(self):
        return [item for item in net.request(f"http://127.0.0.1:{self.port}/json/list", timeout=5) if item.get("type") == "page" and not item["url"].startswith("devtools")]

    def newest(self):
        targets = self.targets()
        names = [item["id"] for item in targets]
        if not targets:
            targets = [net.request(f"http://127.0.0.1:{self.port}/json/new?about:blank", "PUT", timeout=5)]
        fresh = [item for item in targets if item["id"] not in getattr(self, "known", names)]
        chosen = fresh[-1] if fresh else next((item for item in targets if item["id"] == self.tab), targets[0])
        self.known = names
        self.attach(chosen)

    def fresh(self):
        net.request(f"http://127.0.0.1:{self.port}/json/new?about:blank", "PUT", timeout=5)
        self.newest()

    def turn(self, tab):
        targets = self.targets()
        self.known = [item["id"] for item in targets]
        chosen = next((item for item in targets if item["id"] == tab), None)
        if chosen:
            self.attach(chosen)
        return bool(chosen)

    def attach(self, chosen):
        if chosen["id"] != self.tab or not self.link or not self.link.open:
            if self.link:
                self.link.close()
            self.link = Link(chosen["webSocketDebuggerUrl"])
            self.tab = chosen["id"]
            self.link.call("Page.enable")
            self.link.call("Page.bringToFront")

    root = None

    def tie(self):
        pass

    def whole(self):
        if not self.root or not self.root.open:
            self.root = Link(net.request(f"http://127.0.0.1:{self.port}/json/version", timeout=5)["webSocketDebuggerUrl"])
        return self.root

    def save_to(self, loads):
        if self.root and self.root.open and self.root.heard:
            return
        root = self.whole()
        root.heard = loads.heard
        root.call("Browser.setDownloadBehavior", {"behavior": "allowAndName", "downloadPath": str(loads.folder), "eventsEnabled": True})

    def allow(self, url):
        parts = urllib.parse.urlsplit(url)
        self.whole().call("Browser.grantPermissions", {"origin": f"{parts.scheme}://{parts.netloc}", "permissions": ["audioCapture"]})

    def go(self, url):
        self.newest()
        answer = self.link.call("Page.navigate", {"url": url}, 60)
        if answer.get("errorText"):
            raise BrowserError(answer["errorText"])
        for _ in range(80):
            time.sleep(0.2)
            if self.run("document.readyState") != "loading":
                return

    def run(self, code):
        answer = self.link.call("Runtime.evaluate", {"expression": code, "awaitPromise": True, "returnByValue": True})
        if answer.get("exceptionDetails"):
            raise BrowserError(answer["exceptionDetails"].get("text", "Script error"))
        return answer.get("result", {}).get("value")

    def click(self, x, y, count=1):
        self.link.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
        for number in range(1, count + 1):
            for kind in ("mousePressed", "mouseReleased"):
                self.link.call("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, "button": "left", "clickCount": number})

    def keys(self, text, delay=0):
        special = {self.ENTER: ("Enter", 13, "\r"), self.TAB: ("Tab", 9, ""), self.ESCAPE: ("Escape", 27, ""), self.DELETE: ("Backspace", 8, "")}
        for char in text:
            if char in special or char == "\n":
                name, code, inner = special.get(char, ("Enter", 13, "\r"))
                self.link.call("Input.dispatchKeyEvent", {"type": "keyDown", "key": name, "code": name, "windowsVirtualKeyCode": code, "text": inner})
                self.link.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": name, "code": name, "windowsVirtualKeyCode": code})
            else:
                self.link.call("Input.insertText", {"text": char})
            if delay:
                time.sleep(delay / 1000)

    def newline(self):
        for kind in ("keyDown", "keyUp"):
            self.link.call("Input.dispatchKeyEvent", {"type": kind, "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13, "modifiers": 8, **({"text": "\r"} if kind == "keyDown" else {})})

    def history(self, delta):
        state = self.link.call("Page.getNavigationHistory")
        index = state["currentIndex"] + delta
        if 0 <= index < len(state["entries"]):
            self.link.call("Page.navigateToHistoryEntry", {"entryId": state["entries"][index]["id"]})

    def shot(self):
        return base64.b64decode(self.link.call("Page.captureScreenshot", {"format": "png"})["data"])

    def upload(self, code, path):
        found = self.link.call("Runtime.evaluate", {"expression": code}).get("result", {})
        if not found.get("objectId"):
            return False
        self.link.call("DOM.setFileInputFiles", {"objectId": found["objectId"], "files": [path]})
        return True

    def choose(self, x, y, path):
        self.link.call("Page.setInterceptFileChooserDialog", {"enabled": True})
        try:
            found = self.link.expect("Page.fileChooserOpened", lambda: self.click(x, y))
            if not (found or {}).get("backendNodeId"):
                return False
            self.link.call("DOM.setFileInputFiles", {"backendNodeId": found["backendNodeId"], "files": [path]})
            return True
        finally:
            self.link.call("Page.setInterceptFileChooserDialog", {"enabled": False})

    ENTER, TAB, ESCAPE, DELETE = "\r", "\t", "\x1b", "\x08"


class Tab:
    def __init__(self, root, session):
        self.root, self.session, self.live = root, session, True

    @property
    def open(self):
        return self.live and self.root.open

    def call(self, method, params=None, timeout=40):
        return self.root.call(method, params, timeout, sessionId=self.session)

    def expect(self, method, work, seconds=3):
        return self.root.expect(method, work, seconds, self.session)

    def close(self):
        self.live = False
        try:
            self.root.call("Target.detachFromTarget", {"sessionId": self.session}, 5)
        except BrowserError:
            pass


class Borrowed(Cdp):
    def __init__(self, root):
        self.root, self.link, self.tab = root, None, None

    def targets(self):
        found = self.root.call("Target.getTargets")["targetInfos"]
        return [{**item, "id": item["targetId"]} for item in found if item["type"] == "page" and re.match(r"https?://|file:|data:|about:blank", item["url"])]

    def newest(self):
        targets = self.targets()
        opened = [item for item in targets if item["id"] not in self.known and item.get("openerId") == self.tab]
        self.known = {item["id"] for item in targets}
        chosen = opened[-1] if opened and self.tab else next((item for item in targets if item["id"] == self.tab), None)
        if not chosen:
            raise BrowserError("The tab was closed. Use browser_open again")
        self.attach(chosen)

    known = frozenset()

    def attach(self, chosen):
        if chosen["id"] != self.tab or not self.link or not self.link.open:
            if self.link:
                self.link.close()
            self.link = Tab(self.root, self.root.call("Target.attachToTarget", {"targetId": chosen["id"], "flatten": True})["sessionId"])
            self.tab = chosen["id"]
            self.link.call("Page.enable")
            self.link.call("Page.bringToFront")

    def fresh(self):
        tab = self.root.call("Target.createTarget", {"url": "about:blank"})["targetId"]
        self.known = {item["id"] for item in self.targets()}
        self.attach({"id": tab})

    def front(self):
        targets = self.targets()
        self.known = {item["id"] for item in targets}
        shown = []
        for item in targets[:60]:
            try:
                session = Tab(self.root, self.root.call("Target.attachToTarget", {"targetId": item["id"], "flatten": True}, 5)["sessionId"])
                state = session.call("Runtime.evaluate", {"expression": "document.hasFocus() ? 2 : +!document.hidden", "returnByValue": True}, 3).get("result", {}).get("value")
                session.close()
            except BrowserError:
                continue
            shown.append((state or 0, item))
        best = max(shown, key=lambda pair: pair[0], default=(0, None))
        return best[1] if best[0] else None

    def save_to(self, loads):
        pass


class Browser:
    def __init__(self, bot_id, audio=None):
        self.bot_id = bot_id
        self.name = available(bot_id)
        if not self.name:
            raise BrowserError("No supported browser is installed. Install Firefox, Chromium, Chrome, Brave or Edge")
        self.port = free_port()
        folder = downloads()
        folder.mkdir(parents=True, exist_ok=True)
        self.loads = saving.Loads(folder)
        self.driver = None
        firefox = self.name in FIREFOX
        app = packed(self.name)
        self.profile = profile_of(self.name, bot_id)
        self.profile.mkdir(parents=True, exist_ok=True)
        shutil.rmtree(self.profile / "atlas-upload", ignore_errors=True)
        hidden = os.environ.get("ATLAS_HEADLESS_BROWSER")
        if firefox:
            self.prefs()
            command = [self.name, "--no-remote", "--profile", str(self.profile), "--remote-debugging-port", str(self.port)] + (["--headless"] if hidden else []) + ["about:blank"]
        else:
            command = [self.name, f"--user-data-dir={self.profile}", f"--remote-debugging-port={self.port}", "--no-first-run", "--no-default-browser-check", "--hide-crash-restore-bubble"] + (["--headless=new"] if hidden else []) + ["about:blank"]
        env = runtime.clean_environment()
        env.update(audio or {})
        if app:
            command = ["flatpak", "run", "--die-with-parent", *(f"--env={key}={value}" for key, value in (audio or {}).items()), app, *command[1:]]
        self.process = spawn(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env, start_new_session=True)
        kind = Bidi if firefox else Cdp
        problem = None
        for _ in range(120):
            time.sleep(0.25)
            try:
                self.driver = kind(self.port)
                break
            except (OSError, ValueError, BrowserError, IndexError) as error:
                problem = error
                if self.process.poll() not in (None, 0):
                    break
        if not self.driver:
            self.close()
            log("browser", repr(problem))
            raise BrowserError("The browser could not be started. If it was just updated, restart it once")
        if audio:
            self.driver.tie()
        self.catch()

    def catch(self):
        try:
            self.driver.save_to(self.loads)
        except (BrowserError, OSError, ValueError, KeyError) as error:
            log("browser", f"downloads: {error}")

    def prefs(self):
        values = {
            "browser.shell.checkDefaultBrowser": False, "browser.aboutwelcome.enabled": False, "datareporting.policy.dataSubmissionEnabled": False, "toolkit.telemetry.reportingpolicy.firstRun": False,
            "browser.sessionstore.resume_from_crash": False, "media.navigator.permission.disabled": True, "media.autoplay.default": 0, "browser.startup.homepage_override.mstone": "ignore",
            "termsofuse.bypassNotification": True, "browser.tabs.warnOnClose": False, "signon.rememberSignons": False,
            "browser.download.useDownloadDir": True, "browser.download.folderList": 2, "browser.download.dir": str(self.loads.folder), "browser.download.always_ask_before_handling_new_types": False, "browser.download.alwaysOpenPanel": False,
        }
        (self.profile / "user.js").write_text("".join(f"user_pref({json.dumps(key)}, {json.dumps(value)});\n" for key, value in values.items()))

    def alive(self):
        return self.driver is not None and self.driver.link.open

    def reader(self):
        if not settings.get("show_browsing"):
            return ""
        return (store.get("bots", self.bot_id) or {}).get("name", "ATLAS")

    def fit(self, code, **values):
        values = {"VIEW": VIEW, **values, "NAME": json.dumps(self.reader())}
        return re.sub(r"\b(?:" + "|".join(values) + r")\b", lambda match: str(values[match.group()]), code)

    def look(self, start=0, size=5000, limit=70, visible=False):
        self.driver.newest()
        self.marked = bool(settings.get("show_browsing"))
        raw = None
        for _ in range(3):
            try:
                raw = self.driver.run(self.fit(LOOK, LIMIT=limit, START=start, SIZE=size, VISIBLE="true" if visible else "false"))
                break
            except BrowserError:
                time.sleep(0.6)
        if not raw:
            raise BrowserError("The page could not be read")
        return json.loads(raw)

    def open(self, url):
        if not re.match(r"[a-z]+:", url, re.I):
            url = "https://" + url
        if not re.match(r"https?://|file://|about:blank", url, re.I):
            raise BrowserError("Only web addresses can be opened")
        if self.keep and self.driver.tab == self.keep:
            self.driver.fresh()
        self.driver.go(url)
        time.sleep(0.7)

    def point(self, ref, kind=""):
        spot = json.loads(self.driver.run(self.fit(POINT, REF=int(ref), KIND=json.dumps(kind))))
        if spot.get("missing"):
            raise BrowserError(f"There is no element [{ref}] anymore. Look at the page again")
        return spot

    def click(self, ref, count=1):
        spot = self.point(ref, "click")
        self.driver.click(spot["x"], spot["y"], count)
        time.sleep(0.9)

    marked = False
    keep = None

    def unmark(self):
        if self.marked:
            self.marked = False
            self.driver.run(CLEAR)

    def reachable(self, path):
        if not packed(self.name) and not snapped(self.name):
            return path
        folder = self.profile / "atlas-upload" / str(time.time_ns())
        folder.mkdir(parents=True)
        return shutil.copyfile(path, folder / Path(path).name)

    def upload(self, ref, path):
        path = str(self.reachable(path))
        if not self.driver.upload(FIELD.replace("REF", str(int(ref))), path):
            spot = self.point(ref, "click")
            if not self.driver.choose(spot["x"], spot["y"], path):
                raise BrowserError("This element does not take files. The upload area may be open now, so read the page again and use the file field for upload, or the button that chooses a file")
        time.sleep(1.5)

    def find(self, ref=0):
        return json.loads(self.driver.run(saving.FIND.replace("REF", str(int(ref or 0)))))

    def shot(self):
        self.driver.run(CLEAR)
        return self.driver.shot()

    def type(self, ref, text, submit=False):
        state = self.driver.run(self.fit(FOCUS, REF=int(ref), VALUE=json.dumps(text)))
        if state == "missing":
            raise BrowserError(f"There is no element [{ref}] anymore. Look at the page again")
        if state == "no option":
            raise BrowserError("This choice does not exist in the list")
        if state == "ready":
            self.driver.keys(self.driver.DELETE)
            self.driver.keys(text, 18 if settings.get("human_typing") and len(text) < 300 else 0)
        if submit:
            self.driver.keys(self.driver.ENTER)
            time.sleep(1.2)

    def press(self, key):
        table = {"enter": self.driver.ENTER, "tab": self.driver.TAB, "escape": self.driver.ESCAPE, "backspace": self.driver.DELETE}
        self.driver.keys(table.get(key.lower(), key[:1]))
        time.sleep(0.4)

    def scroll(self, direction):
        amount = {"up": -0.8, "down": 0.8, "top": -99999, "bottom": 99999}.get(direction, 0.8)
        self.driver.run(f"(async () => {{{VIEW} scrollBy({{top: innerHeight * {amount}, behavior: 'instant'}}); }})()")
        time.sleep(0.4)

    def back(self):
        self.driver.history(-1)
        time.sleep(0.9)

    def close(self):
        if self.driver:
            try:
                if isinstance(self.driver, Bidi):
                    self.driver.link.call("browser.close", timeout=5)
                else:
                    self.driver.link.call("Browser.close", timeout=5)
            except (BrowserError, OSError):
                pass
            self.driver.link.close()
            if getattr(self.driver, "root", None):
                self.driver.root.close()
        if self.process.poll() is None:
            try:
                self.process.wait(5)
            except subprocess.TimeoutExpired:
                self.process.terminate()


HOMES = {"google-chrome": "google-chrome", "chromium": "chromium", "brave": "BraveSoftware/Brave-Browser", "microsoft-edge": "microsoft-edge", "vivaldi": "vivaldi"}
TITLES = {"google-chrome": "Chrome", "chromium": "Chromium", "brave": "Brave", "microsoft-edge": "Edge", "vivaldi": "Vivaldi"}


def doors():
    home, found = Path.home(), []
    for name, folder in HOMES.items():
        app = FLATPAK.get(name) or FLATPAK.get(f"{name}-browser")
        for place in (home / ".config" / folder, home / "snap" / name / "current/.config" / folder, home / "snap" / name / "common" / folder, home / ".var/app" / app / "config" / folder):
            try:
                port, path = (place / "DevToolsActivePort").read_text().split("\n")[:2]
                stamp = (place / "DevToolsActivePort").stat().st_mtime
                socket.create_connection(("127.0.0.1", int(port)), 0.5).close()
                found.append((stamp, name, f"ws://127.0.0.1:{int(port)}{path}"))
            except (OSError, ValueError):
                continue
    return [(name, address) for _, name, address in sorted(found, reverse=True)]


class Guest(Browser):
    def __init__(self, bot_id, name, root):
        self.bot_id, self.name, self.title = bot_id, name, TITLES[name]
        self.loads = saving.Loads(downloads())
        self.profile = profile_of(name, bot_id)
        self.driver = Borrowed(root)

    def alive(self):
        return self.driver.root.open

    def tabs(self):
        return [(item["title"] or item["url"], item["url"]) for item in self.driver.targets()]

    def open(self, wanted="", new=False):
        chosen = None if new else self.known(wanted) if wanted else self.driver.front()
        if chosen:
            self.driver.known = {item["id"] for item in self.driver.targets()}
            self.driver.attach(chosen)
            self.driver.link.call("Page.bringToFront")
        elif re.match(r"(https?://|file://)?[^\s/]+(\.[^\s/.]+|:\d+)(/|$|\?)|localhost|file://", wanted, re.I) or wanted == "about:blank":
            self.driver.fresh()
            super().open(wanted)
        elif wanted:
            raise BrowserError(f"No open tab matches '{wanted}', and it is not an address. Open tabs: " + "; ".join(title for title, _ in self.tabs()[:40]))
        else:
            self.driver.fresh()
        time.sleep(0.4)

    def known(self, wanted):
        plain = lambda address: re.sub(r"^https?://(www\.)?|/$", "", address.strip().lower())
        goal, targets = plain(wanted), self.driver.targets()
        for fits in (lambda item: plain(item["url"]) == goal, lambda item: "/" not in goal and "." in goal and re.split(r"[/?#]", plain(item["url"]))[0].endswith(goal), lambda item: "://" not in wanted and "/" not in wanted and goal in item["title"].lower()):
            found = next((item for item in targets if fits(item)), None)
            if found:
                return found
        return None

    def close(self):
        if self.driver.link:
            self.driver.link.close()


class Browsers:
    def __init__(self):
        self.lock = threading.Lock()
        self.items = {}
        self.audio = {}
        self.guests, self.roots, self.knocking = {}, {}, threading.Lock()

    def borrow(self, bot_id, cancel, asks=None, patience=90):
        with self.knocking:
            now = self.guests.get(bot_id)
            if now and now.alive():
                return now
            ready = doors()
            for name, address in ready:
                root = self.roots.get(address)
                if not (root and root.open):
                    root = self.knock(address, TITLES[name], cancel, asks, patience)
                    self.roots[address] = root
                self.guests[bot_id] = Guest(bot_id, name, root)
                return self.guests[bot_id]
        return None

    def knock(self, address, title, cancel, asks, patience):
        box = {}

        def work():
            try:
                box["link"] = Link(address, patience)
                if box.get("late"):
                    box["link"].close()
            except (OSError, Closed) as error:
                box["error"] = error
        thread = background(work, name="browser-knock")
        until, soon = time.time() + patience, time.time() + 1.5
        try:
            while thread.is_alive() and time.time() < until:
                cancel.wait(0.2)
                if asks and time.time() > soon:
                    asks, _ = None, asks(title)
        finally:
            box["late"] = "link" not in box
        if "link" in box:
            return box["link"]
        if isinstance(box.get("error"), Closed):
            raise BrowserError(f"Your user did not allow it in {title}. Do not try again unless they want it")
        raise BrowserError(f"{title} asked whether ATLAS may use it, and nobody pressed Allow there. Only your user can press it. Ask them, then try again")

    def page(self, bot_id):
        guest = self.guests.get(bot_id)
        if guest and guest.alive():
            return guest
        self.guests.pop(bot_id, None)
        return self.items.get(bot_id)

    def leave(self, bot_id):
        guest = self.guests.pop(bot_id, None)
        if guest and guest.alive():
            guest.close()

    def get(self, bot_id, audio=None):
        with self.lock:
            current = self.items.get(bot_id)
            if not audio and not (current and current.alive()):
                from .channels import channels
                audio = channels.sound_of(bot_id)
            if current and current.alive() and (audio is None or self.audio.get(bot_id) == audio):
                return current
            if current:
                current.close()
            self.items[bot_id] = Browser(bot_id, audio)
            self.audio[bot_id] = audio
            return self.items[bot_id]

    def rest(self, bot_id):
        page = self.page(bot_id)
        if not page or not page.marked or not page.alive():
            return

        def work():
            from .channels import page_lock
            with page_lock(bot_id):
                try:
                    page.unmark()
                except (BrowserError, OSError):
                    pass
        background(work, name="browser-rest")

    def running(self, bot_id):
        current = self.items.get(bot_id)
        return bool(current and current.alive())

    def close(self, bot_id=None):
        for key in [bot_id] if bot_id else list(self.guests):
            self.leave(key)
        for root in [] if bot_id else list(self.roots.values()):
            root.close()
        with self.lock:
            for key in [bot_id] if bot_id else list(self.items):
                item = self.items.pop(key, None)
                if item:
                    item.close()


browsers = Browsers()
