import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from . import NAME, bots, brain, paths, runtime
from .bus import bus
from .events import PARTS, short
from .log import log, trace
from .process import spawn

LONGEST = 1800
MOST = 200
FOLDERS = ("DOWNLOAD", "DOCUMENTS", "DESKTOP", "PICTURES", "MUSIC", "VIDEOS")
SKIP = {"node_modules", "__pycache__", "venv"}
WATCH = r"""(() => {
  const key = 'atlas-steps';
  if (!window[Symbol.for('atlas-steps')]) {
    window[Symbol.for('atlas-steps')] = true;
    const clean = text => (text || '').replace(/\s+/g, ' ').trim().slice(0, 90);
    const named = node => clean(node.getAttribute('aria-label') || (node.labels && node.labels[0] && node.labels[0].innerText) || node.placeholder || (/^(submit|button|reset)$/.test(node.type) && node.value) || (node.tagName !== 'INPUT' && node.tagName !== 'TEXTAREA' && node.tagName !== 'SELECT' && node.innerText) || node.title || node.alt || node.name);
    const keep = step => { try { sessionStorage.setItem(key, JSON.stringify([...JSON.parse(sessionStorage.getItem(key) || '[]'), step])); } catch { } };
    const secret = node => node.type === 'password' || /^(cc-|one-time|current-pass|new-pass)/.test(node.autocomplete || '');
    let field = null;
    const written = () => {
      const node = field;
      field = null;
      if (!node) return;
      const text = clean(node.isContentEditable ? node.innerText : node.value);
      keep({kind: 'type', name: node.isContentEditable && named(node) === text ? '' : named(node), secret: secret(node), text: secret(node) ? '' : text});
    };
    addEventListener('input', event => {
      const node = event.composedPath()[0];
      if (!node.matches?.('input:not([type=checkbox]):not([type=radio]):not([type=file]):not([type=range]),textarea,[contenteditable],[contenteditable] *')) return;
      const area = node.closest('[contenteditable]') || node;
      if (field && field !== area) written();
      field = area;
    }, true);
    for (const kind of ['focusin', 'pagehide']) addEventListener(kind, event => { if (field && event.composedPath()[0] !== field) written(); }, true);
    addEventListener('click', event => {
      if (!event.isTrusted) return;
      if (field && !field.contains(event.composedPath()[0])) written();
      const node = event.composedPath()[0].closest?.('a,button,[role=button],[role=link],[role=tab],[role=menuitem],[role=option],[role=checkbox],[role=switch],input,select,textarea,summary,label') || event.composedPath()[0];
      if (!node.tagName || node.matches('input:not([type=checkbox]):not([type=radio]):not([type=submit]):not([type=button]),textarea,select,html,body')) return;
      const name = named(node);
      if (name) keep({kind: node.matches('a,[role=link]') ? 'link' : 'click', name});
    }, true);
    addEventListener('change', event => {
      const node = event.composedPath()[0];
      if (node === field) return written();
      if (!node.matches?.('select,input[type=file],input[type=range]')) return;
      if (node.type === 'file') return keep({kind: 'file', name: named(node), text: clean([...node.files].map(file => file.name).join(', '))});
      keep({kind: 'type', name: named(node), text: clean(node.tagName === 'SELECT' ? node.selectedOptions[0]?.innerText : node.value)});
    }, true);
    addEventListener('keydown', event => { if (event.key === 'Enter' && event.isTrusted && event.composedPath()[0].matches?.('input')) { written(); keep({kind: 'enter'}); } }, true);
  }
  let steps = '[]';
  try { steps = sessionStorage.getItem(key) || '[]'; sessionStorage.removeItem(key); } catch { }
  return JSON.stringify({url: location.href, title: document.title, steps: JSON.parse(steps)});
})()"""


def roots():
    found = []
    for name in FOLDERS:
        try:
            place = subprocess.run(["xdg-user-dir", name], capture_output=True, text=True, timeout=5).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            place = ""
        if place and Path(place) != Path.home() and Path(place).is_dir() and place not in found:
            found.append(place)
    return found


def scan(places, limit=30000):
    found = {}
    waiting = [(place, 0) for place in places]
    while waiting and len(found) < limit:
        place, depth = waiting.pop(0)
        try:
            entries = list(os.scandir(place))
        except OSError:
            continue
        if any(entry.name in (".git", "package.json", "pyproject.toml") for entry in entries) and depth:
            continue
        for entry in entries:
            if entry.name.startswith(".") or entry.name.endswith("~") or entry.name.lower().endswith(PARTS) or entry.name in SKIP:
                continue
            try:
                folder = entry.is_dir(follow_symlinks=False)
                info = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            if paths.closed(entry.path):
                continue
            found[entry.path] = (info.st_dev, info.st_ino, folder, 0 if folder else info.st_mtime_ns)
            if folder and depth < 4:
                waiting.append((entry.path, depth + 1))
    return found


def compare(before, after):
    steps = []
    gone, fresh = [path for path in before if path not in after], [path for path in after if path not in before]
    old = {before[path]: path for path in gone}
    moved, used = {}, set()
    for path in sorted(fresh, key=len):
        source = old.get(after[path])
        if source:
            moved[source] = path
            used.add(path)
    for source, target in moved.items():
        parent, new = os.path.split(source)[0], os.path.split(target)[0]
        if moved.get(parent) == new:
            continue
        if parent == new:
            steps.append(f"Rename {short(source)} to {os.path.basename(target)}")
        else:
            steps.append(f"Move {short(source)} into the folder {short(new)}" + (f" and call it {os.path.basename(target)}" if os.path.basename(source) != os.path.basename(target) else ""))
    made = []
    for path in sorted(fresh, key=len):
        if path not in used:
            made.append(f"Create the {'folder' if after[path][2] else 'file'} {short(path)}")
    lost = [path for path in gone if path not in moved]
    dropped = [f"Delete {short(path)}" for path in sorted(lost, key=len) if os.path.dirname(path) not in lost]
    saved = [f"Save changes in {short(path)}" for path in after if path in before and not after[path][2] and after[path][3] != before[path][3]]
    return (made + steps + dropped + saved)[:40]


class Lesson:
    def __init__(self, bot_id, website=""):
        self.bot_id = bot_id
        self.website = website
        self.steps = []
        self.live = True
        self.started = time.time()
        self.lock = threading.Lock()
        self.process = None
        self.opened = 0
        self.address = ""
        self.window = ""
        self.threads = []
        if website:
            from .browser import browsers
            browsers.get(bot_id).open(website)
            self.run(self.page)
        else:
            self.places = roots()
            self.files = scan(self.places)
            self.process = spawn([sys.executable, "-B", str(paths.ROOT / "atlas" / "teach_worker.py"), NAME, "atlas.py", "io.github.atlas.Atlas"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=runtime.clean_environment())
            self.run(self.listen)
            self.run(self.folders)

    def run(self, work):
        def body():
            try:
                work()
            except Exception:
                trace("teach")
        thread = threading.Thread(target=body, daemon=True, name="teach")
        thread.start()
        self.threads.append(thread)

    def add(self, text):
        with self.lock:
            if len(self.steps) >= MOST or self.steps and self.steps[-1] == text:
                return
            self.steps.append(text)
        bus.emit("teach", lesson=self.view())

    def view(self):
        return {"bot_id": self.bot_id, "started": self.started, "count": len(self.steps), "last": self.steps[-1] if self.steps else ""}

    def listen(self):
        with self.process.stdout:
            for line in self.process.stdout:
                try:
                    self.sort(json.loads(line))
                except ValueError:
                    continue

    def sort(self, event):
        kind, app, name = event["kind"], event.get("app", "").removesuffix(".py").rsplit(".", 1)[-1], event.get("name", "")
        if kind == "window":
            self.opened = time.time()
            if f"{app} {name}" != self.window:
                self.window = f"{app} {name}"
                text = f"Go to the window '{name}' ({app})"
                with self.lock:
                    if self.steps and self.steps[-1].startswith("Go to the window "):
                        self.steps.pop()
                self.add(text)
        elif kind == "type":
            place = f"the field '{name}'" if name else "the text"
            text = " ".join(event["text"].split())
            if event["secret"]:
                self.add(f"Enter the password into {place} in {app} (not recorded)")
            elif text:
                self.add(f"Write '{text[:300]}' into {place} in {app}")
        elif kind == "press":
            if event["how"] == "focused" and time.time() - self.opened < 0.7:
                return
            role = event["role"].replace("push ", "")
            if event["how"] in ("checked", "pressed"):
                self.add(f"Switch '{name}' {'on' if event['on'] else 'off'} in {app}")
            elif event["how"] == "selected" or role in ("list item", "table cell", "tree item", "icon"):
                self.add(f"Choose '{name}' in {app}")
            else:
                self.add(f"Press the {role} '{name}' in {app}")

    def folders(self):
        while self.live:
            for _ in range(20):
                if not self.live:
                    break
                time.sleep(0.1)
            now = scan(self.places)
            for step in compare(self.files, now):
                self.add(step)
            self.files = now

    def page(self):
        from .browser import BrowserError, browsers
        failures = 0
        while self.live and failures < 40:
            try:
                driver = browsers.items[self.bot_id].driver
                driver.newest()
                found = json.loads(driver.run(WATCH) or "{}")
                failures = 0
            except (BrowserError, OSError, KeyError, AttributeError, ValueError):
                failures += 1
                time.sleep(0.25)
                continue
            for step in found.get("steps") or []:
                self.website_step(step)
            parts = urlsplit(found.get("url") or "")
            address = f"{parts.scheme}://{parts.netloc}{parts.path}"
            if parts.scheme in ("http", "https") and address != self.address:
                first = not self.address
                self.address = address
                self.add(f"Open {address}" if first else f"The page {address} opens")
            time.sleep(0.2)

    def website_step(self, step):
        name, text = step.get("name") or "", step.get("text") or ""
        place = f"the field '{name}'" if name else "the text field"
        if step["kind"] == "link":
            self.add(f"Click the link '{name}'")
        elif step["kind"] == "click":
            self.add(f"Click '{name}'")
        elif step["kind"] == "file":
            self.add(f"Choose the file {text} for {place}")
        elif step["kind"] == "enter":
            self.add("Press Enter")
        else:
            self.add(f"Enter the secret value into {place} (not recorded)" if step.get("secret") else f"Write '{text}' into {place}" if text else f"Clear {place}")

    def finish(self):
        if self.process:
            try:
                self.process.stdin.close()
                self.process.wait(3)
            except (OSError, subprocess.TimeoutExpired):
                self.process.terminate()
        self.live = False
        for thread in self.threads:
            thread.join(4)
        if self.website and self.address:
            self.website = self.address
        return self.steps


class Teacher:
    def __init__(self):
        self.lesson = None

    def start(self, bot_id, website=""):
        bots.get(bot_id)
        self.cancel()
        website = website.strip()
        if website and "://" not in website:
            website = "https://" + website
        self.lesson = Lesson(bot_id, website)
        log("teach", "recording started")
        bus.emit("teach", lesson=self.lesson.view())
        return self.lesson.view()

    def finish(self):
        lesson, self.lesson = self.lesson, None
        steps = lesson.finish() if lesson else []
        bus.emit("teach", lesson=None)
        return {"bot_id": lesson.bot_id if lesson else "", "steps": steps}

    def cancel(self):
        if self.lesson:
            self.finish()

    def tick(self):
        if self.lesson and time.time() - self.lesson.started > LONGEST:
            bus.emit("toast", text="The recording was stopped after 30 minutes", kind="error")
            self.cancel()

    def view(self):
        return self.lesson.view() if self.lesson else None


def save(bot_id, title, steps, when=""):
    bot = bots.get(bot_id)
    title = " ".join(str(title).split())[:100]
    rows = [" ".join(line.split()) for line in str(steps).splitlines() if line.strip()]
    if not title or not rows:
        raise ValueError("Give the task a name and keep at least one step")
    rows = [line.split(". ", 1)[-1] if line.split(". ", 1)[0].isdigit() else line for line in rows]
    text = "Your user showed you this task once." + (f" Use it when: {' '.join(when.split())}." if when.strip() else "") + "\nReach the same result. Take the most direct way, for example file tools instead of clicking through a file manager. Names, dates and texts can be different this time, so take them from the request and ask if something is missing. Passwords are never written here.\nSteps:\n" + "\n".join(f"{number}. {line}" for number, line in enumerate(rows, 1))
    brain.of_bot(bot["id"]).save("Skills", title, text, by="user")
    return title


teacher = Teacher()
