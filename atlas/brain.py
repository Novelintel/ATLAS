import functools
import io
import json
import math
import os
import re
import shutil
import sqlite3
import threading
import time
import zipfile
from collections import Counter
from pathlib import Path

from . import paths
from .bus import bus
from .log import trace
from .store import new_id, settings, store

PERSONAL = ("About me", "About you", "Skills", "Knowledge", "Lessons", "Tasks", "Progress", "Logs", "Pictures")
SHARED = ("Skills", "Tips", "Lessons", "Knowledge")
TEAM = PERSONAL[1:]
UNSIGNED = ("About you", "Skills", "Tips", "Lessons", "Logs")
STOP = set("the a an and or of to in on at is are was were be been it this that for with as by from i you he she we they my your me do does did have has had not no so if then than can will just what when where who how about into out up down over".split())


def words(text):
    found = []
    for word in re.findall(r"\w+", text.lower()):
        if len(word) < 2 or word in STOP:
            continue
        for ending in ("ing", "ies", "ed", "es", "s"):
            if word.endswith(ending) and len(word) - len(ending) >= 3:
                word = word[: -len(ending)]
                break
        found.append(word)
    return found


def shrink(source, box=None):
    from PIL import Image, ImageOps
    try:
        with Image.open(io.BytesIO(source) if isinstance(source, bytes) else source) as picture:
            picture = ImageOps.exif_transpose(picture)
            if box:
                left, top, right, bottom = (max(0, min(1000, float(side))) / 1000 for side in box)
                size = picture.size
                if (right - left) * size[0] < 8 or (bottom - top) * size[1] < 8:
                    raise ValueError("The part of the picture is too small")
                picture = picture.crop((round(left * size[0]), round(top * size[1]), round(right * size[0]), round(bottom * size[1])))
            picture = picture.convert("RGBA")
            plain = Image.new("RGB", picture.size, "white")
            plain.paste(picture, mask=picture.getchannel("A"))
    except (OSError, SyntaxError, Image.DecompressionBombError) as error:
        raise ValueError("This picture could not be read") from error
    plain.thumbnail((1024, 1024))
    small = max(plain.size) <= 256
    output = io.BytesIO()
    plain.save(output, "PNG" if small else "JPEG", **({} if small else {"quality": 86}))
    return output.getvalue(), ".png" if small else ".jpg"


@functools.lru_cache(maxsize=2000)
def look_of(path, stamp):
    from PIL import Image
    with Image.open(path) as picture:
        shape = picture.width / picture.height
        return shape, picture.convert("RGB").resize((16, 16), Image.Resampling.BOX).tobytes()


def alike(one, two):
    try:
        (shape, first), (other, second) = (look_of(str(path), os.stat(path).st_mtime_ns) for path in (one, two))
    except (OSError, ValueError, SyntaxError):
        return False
    return 0.93 < shape / other < 1.07 and sum(abs(a - b) for a, b in zip(first, second)) / len(first) < 7


def parse(text):
    head = {}
    body = text
    if text.startswith("---\n"):
        end = text.find("\n---", 4)
        if end > 0:
            for line in text[4:end].splitlines():
                key, _, value = line.partition(":")
                head[key.strip()] = value.strip()
            body = text[end + 4:].lstrip("\n")
    return head, body


class Brain:
    cache = {}
    used = {}
    lock = threading.RLock()

    def __init__(self, key, folder, sections=PERSONAL, name=""):
        self.key, self.folder, self.sections, self.name, self.sides, self.bot = key, Path(folder), sections, name, [], None

    def prepare(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        return self

    def read_file(self, path):
        stamp = path.stat().st_mtime_ns
        kept = self.cache.get(str(path))
        if kept and kept[0] == stamp:
            return kept[1]
        head, body = parse(path.read_text("utf-8", "replace"))
        relative = str(path.relative_to(self.folder))
        note = {
            "id": relative, "title": head.get("title") or path.stem.replace("-", " "), "section": head.get("section") or relative.split("/")[0], "body": body.rstrip("\n"),
            "updated": float(head.get("updated") or path.stat().st_mtime), "created": float(head.get("created") or path.stat().st_mtime), "by": head.get("by", ""), "image": head.get("image", ""), "files": head.get("files", ""),
        }
        note["terms"] = Counter(words(note["title"]) * 3 + words(body[:20000]))
        self.cache[str(path)] = (stamp, note)
        return note

    def notes(self):
        if not self.folder.exists():
            return []
        found = []
        with self.lock:
            for path in self.folder.rglob("*.md"):
                try:
                    found.append(self.read_file(path))
                except (OSError, ValueError):
                    continue
        order = {name: place for place, name in enumerate(self.sections)}
        found.sort(key=lambda note: (order.get(note["section"], 99), "" if note["section"] in order else note["section"].lower(), -note["updated"]))
        return found

    def view(self):
        used = self.usage()
        return [{**{key: value for key, value in note.items() if key != "terms"}, "picture": str(self.picture(note) or ""), "files": str(self.files(note) or ""), "read": 0, "reader": "", "writer": "", **used.get(note["id"], {})} for note in self.notes()]

    def usage(self):
        path = self.folder / "usage.json"
        try:
            stamp = path.stat().st_mtime_ns
            kept = self.used.get(str(path))
            if not kept or kept[0] != stamp:
                found = json.loads(path.read_text("utf-8"))
                kept = self.used[str(path)] = (stamp, {str(name): {key: item[key] for key, kind in (("read", (int, float)), ("reader", str), ("writer", str)) if isinstance(item.get(key), kind)} for name, item in found.items() if isinstance(item, dict)})
            return kept[1]
        except (OSError, ValueError, AttributeError):
            return {}

    def use(self, changes, gone=()):
        with self.lock:
            now = {name: dict(item) for name, item in self.usage().items() if name not in gone and (self.folder / name).is_file()}
            for name, item in changes.items():
                now[name] = {**now.get(name, {}), **item}
            path = self.folder / "usage.json"
            temporary = path.with_suffix(".new")
            try:
                temporary.write_text(json.dumps(now), "utf-8")
                os.replace(temporary, path)
            except OSError:
                trace("usage")

    def was_read(self, notes, who=""):
        names = list(dict.fromkeys(note["id"] for note in notes))
        if names:
            now = round(time.time(), 1)
            self.use({name: {"read": now, "reader": who} for name in names})
            bus.emit("brain_read", brain=self.key, notes=names, time=now, reader=who)

    def picture(self, note):
        name = Path(note.get("image") or "").name
        path = self.folder / "pictures" / name
        return path if name and path.is_file() else None

    def files(self, note):
        name = Path(note.get("files") or "").name
        folder = paths.WORKSPACE / "skills" / name
        return folder if name and folder.is_dir() else None

    def known(self, path):
        return next((note for layer in self.layers() for note in layer.notes() if note["image"] and layer.picture(note) and alike(path, layer.picture(note))), None)

    def get(self, note_id):
        path = paths.inside(self.folder, note_id)
        return self.read_file(path) if path.is_file() else None

    def find(self, title, section=None):
        wanted = title.strip().lower()
        for note in self.notes():
            if note["title"].lower() == wanted and (not section or note["section"] == section):
                return note
        return None

    def all_sections(self):
        return list(dict.fromkeys([*self.sections, *(note["section"] for note in self.notes())]))

    def section(self, name, new=False):
        wanted = " ".join(re.sub(r"[^\w\-. ]+", " ", str(name or "")).split())[:40].strip(" .-")
        for known in self.all_sections():
            if known.lower() == wanted.lower():
                return known
        if new and wanted:
            return wanted
        return "Knowledge" if "Knowledge" in self.sections else self.sections[0]

    def save(self, section, title, body, note_id=None, by="", quiet=False, new=False, image=None, files=None, writer="", times=None):
        section = self.section(section, new)
        title = re.sub(r"\s+", " ", str(title)).strip()[:120] or "Note"
        body = str(body).strip()
        now = time.time()
        fresh = shrink(image) if image else None
        with self.lock:
            created, kept, held = now, "", ""
            old = paths.inside(self.folder, note_id) if note_id else None
            if old and old.is_file():
                created, kept, held = (self.read_file(old)[key] for key in ("created", "image", "files"))
            else:
                same = self.find(title, section)
                if same:
                    old = self.folder / same["id"]
                    created, kept, held = same["created"], same["image"], same["files"]
            shown = kept if image is None else ""
            if fresh:
                shown = new_id() + fresh[1]
                (self.folder / "pictures").mkdir(parents=True, exist_ok=True)
                (self.folder / "pictures" / shown).write_bytes(fresh[0])
            target = self.folder / (section if section in self.sections else paths.safe_name(section, "Own")) / (paths.safe_name(title, "note") + ".md")
            if target != old and target.exists():
                target = paths.unique(target)
            target.parent.mkdir(parents=True, exist_ok=True)
            created, now = times or (created, now)
            temporary = target.with_suffix(".tmp")
            files = held if files is None else files
            extra = (f"image: {shown}\n" if shown else "") + (f"files: {files}\n" if files else "")
            temporary.write_text(f"---\ntitle: {title}\nsection: {section}\ncreated: {created}\nupdated: {now}\nby: {by}\n{extra}---\n\n{body}\n", "utf-8")
            os.replace(temporary, target)
            name, before = str(target.relative_to(self.folder)), str(old.relative_to(self.folder)) if old else ""
            moved = self.usage().get(before, {}) if before and old != target else {}
            if old and old != target and old.is_file():
                old.unlink()
            if moved or writer or self.usage().get(name, {}).get("writer"):
                self.use({name: {**moved, "writer": writer}}, (before,) if moved else ())
            if kept != shown:
                self.drop_picture(kept)
            if held != files:
                self.drop_files(held)
        if not quiet:
            bus.emit("brain", brain=self.key)
        return str(target.relative_to(self.folder))

    def drop_picture(self, name):
        path = self.picture({"image": name})
        if path and not any(note["image"] == name for note in self.notes()):
            path.unlink()

    def drop_files(self, name):
        folder = self.files({"files": name})
        if folder:
            shutil.rmtree(folder, ignore_errors=True)

    def append(self, section, title, line, by="", keep=400):
        with self.lock:
            note = self.find(title, self.section(section))
            lines = note["body"].splitlines() if note else []
            if line in lines:
                return note["id"]
            return self.save(section, title, "\n".join((lines + [line])[-keep:]), note["id"] if note else None, by)

    def delete(self, note_id):
        with self.lock:
            path = paths.inside(self.folder, note_id)
            if path.is_file():
                note = self.read_file(path)
                path.unlink()
                self.drop_picture(note["image"])
                self.drop_files(note["files"])
                if note["id"] in self.usage():
                    self.use({}, (note["id"],))
        bus.emit("brain", brain=self.key)

    def search(self, query, limit=8, sections=None, notes=None):
        wanted = set(words(query))
        if not wanted:
            return []
        pool = [note for note in (notes if notes is not None else self.notes()) if not sections or note["section"] in sections]
        if not pool:
            return []
        average = sum(sum(note["terms"].values()) for note in pool) / len(pool) or 1
        weight = {}
        for word in wanted:
            holders = sum(1 for note in pool if word in note["terms"])
            weight[word] = math.log(1 + (len(pool) - holders + 0.5) / (holders + 0.5))
        rated = []
        for note in pool:
            length = sum(note["terms"].values())
            score = 0
            for word in wanted:
                count = note["terms"].get(word, 0)
                if count:
                    score += weight[word] * count * 2.2 / (count + 1.2 * (0.25 + 0.75 * length / average))
            if score > 0:
                rated.append((score, note))
        rated.sort(key=lambda item: -item[0])
        return [{**{key: value for key, value in note.items() if key != "terms"}, "score": round(score, 3)} for score, note in rated[:limit]]

    def log(self, line):
        day = time.strftime("%Y-%m-%d")
        self.append("Logs", day, f"- {time.strftime('%H:%M')} {line}", keep=300)

    def pack(self, files=False):
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as box:
            box.writestr("brain.json", json.dumps({"format": "atlas-brain", "version": 1, "name": self.name, "exported": time.time()}))
            for path in sorted(self.folder.rglob("*.md")):
                box.write(path, "notes/" + str(path.relative_to(self.folder)))
            for path in sorted((self.folder / "pictures").glob("*.*")):
                box.write(path, "pictures/" + path.name, zipfile.ZIP_STORED)
            for note in self.notes() if files else ():
                pack_files(box, self.files(note))
        return output.getvalue()

    def unpack(self, data, replace=False):
        prepared = read_pack(data, True)
        with self.lock:
            if replace:
                backup(self)
                for path in self.folder.rglob("*.md"):
                    path.unlink()
                shutil.rmtree(self.folder / "pictures", ignore_errors=True)
            for section, title, body, image, files, times in prepared:
                self.save(section, title, body, quiet=True, new=True, image=image, files=files, times=times if replace else None)
        bus.emit("brain", brain=self.key)
        return len(prepared)

    def layers(self):
        return [self] + self.sides


class Shelf(Brain):
    def notes(self):
        return [note for note in super().notes() if note["section"] == "Skills" and note["by"] != "bot"]


class TeamBrain(Brain):
    def __init__(self, team, bot=None):
        super().__init__(f"group:{team['id']}", paths.inside(paths.GROUPS, paths.safe_name(team["id"])), TEAM, team["name"])
        self.bot = bot

    def section(self, name, new=False):
        return "About me" if self.bot and str(name).lower() == "about me" else super().section(name, new)

    def signed(self, title):
        sign = f"{self.bot['name']}: "
        return title if title.lower().startswith(sign.lower()) else sign + title

    def find(self, title, section=None):
        if section == "About me" and self.bot:
            return of_bot(self.bot["id"]).find(title, section)
        return super().find(title, section) or (super().find(self.signed(title), section) if self.bot else None)

    def save(self, section, title, body, note_id=None, by="", **more):
        section = self.section(section, more.get("new"))
        if self.bot and section == "About me":
            return of_bot(self.bot["id"]).save(section, title, body, by=by, **more)
        if self.bot and section not in UNSIGNED:
            title = " ".join(str(title).split())
            kept = (self.get(note_id) if note_id else None) or self.find(title, section)
            title = title if kept and kept["title"] == title else kept["title"] if kept and kept["title"] == self.signed(title) else self.signed(title)
        return super().save(section, title, body, note_id, by, **{**({"writer": self.bot["id"]} if self.bot else {}), **more})

    def log(self, line):
        super().log(self.signed(line) if self.bot else line)


def read_pack(data, files=False):
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as box:
            names = [name for name in box.namelist() if name.endswith(".md")]
            if not names:
                raise ValueError("No notes were found in this file")
            prepared = []
            for name in names:
                if box.getinfo(name).file_size > 5_000_000:
                    raise ValueError("A note in this file is too large")
                head, body = parse(box.read(name).decode("utf-8", "replace"))
                inner = name.removeprefix("notes/")
                prepared.append((head.get("section") or inner.split("/")[0], head.get("title") or Path(inner).stem, body, packed_picture(box, head), *([packed_files(box, head), packed_times(head)] if files else [])))
            return prepared
    except zipfile.BadZipFile as error:
        raise ValueError("This file is not a Second Brain") from error


def packed_picture(box, head, folder="pictures/"):
    name = folder + Path(head.get("image") or "").name
    if name == folder or name not in box.namelist() or box.getinfo(name).file_size > 8_000_000:
        return None
    data = box.read(name)
    try:
        shrink(data)
    except ValueError:
        return None
    return data


def packed_times(head):
    try:
        created, updated = float(head.get("created") or 0), float(head.get("updated") or 0)
    except ValueError:
        return None
    return (created, updated) if 0 < created <= updated <= time.time() + 60 else None


def pack_files(box, folder):
    for path in sorted(folder.rglob("*")) if folder else ():
        if path.is_file():
            box.write(path, f"files/{folder.name}/{path.relative_to(folder)}")


def packed_files(box, head):
    old = Path(head.get("files") or "").name
    if not old:
        return None
    names = [name for name in box.namelist() if name.startswith(f"files/{old}/") and not name.endswith("/")]
    if not names:
        return old if (paths.WORKSPACE / "skills" / old).is_dir() else None
    if sum(box.getinfo(name).file_size for name in names) > 60_000_000:
        return None
    fresh = new_id()
    for name in names:
        target = paths.inside(paths.WORKSPACE / "skills" / fresh, name.split("/", 2)[2])
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(box.read(name))
    return fresh


def shared():
    return Brain("shared", paths.SHARED_BRAIN, SHARED, "Shared").prepare()


def of_bot(bot_id, kind=Brain):
    bot = store.get("bots", bot_id)
    return kind(f"bot:{bot_id}", paths.inside(paths.BOTS, paths.safe_name(bot_id), "brain"), PERSONAL, bot["name"] if bot else "Bot").prepare()


def of_team(team, bot=None):
    home = TeamBrain(team, bot).prepare()
    home.sides = [of_bot(bot["id"])] if bot else []
    return home


def home_of(chat, bot_id=None):
    team, bot = store.get("teams", chat.get("group") or ""), store.get("bots", bot_id or chat["bot_id"])
    if team:
        return of_team(team, bot)
    home = of_bot(bot_id or chat["bot_id"])
    home.sides = [of_team(team) for team in store.all("teams") if bot and bot["id"] in team["members"]]
    return home


def of_chat(chat, bot_id=None):
    if chat.get("guest") or not chat.get("memory", True):
        own = own_of(chat).prepare()
        own.sides = [of_bot(bot_id or chat["bot_id"], Shelf)] if chat.get("guest") else []
        return own
    home, own = home_of(chat, bot_id), own_of(chat)
    if own.folder.is_dir():
        home.sides.insert(0, own)
    return home


def own_of(chat):
    bot = store.get("bots", chat["bot_id"]) or store.get("teams", chat["bot_id"])
    root = chat.get("brain_id") or chat["id"]
    return Brain(f"chat:{root}", paths.inside(paths.CHAT_BRAINS, paths.safe_name(root)), PERSONAL, bot["name"] if bot else "Bot")


def separate(bot_id):
    found = {}
    for chat in store.all("chats", "bot_id=?", (bot_id,)):
        own = own_of(chat)
        count = len(own.notes())
        if count and own.key not in found:
            found[own.key] = {"key": own.key, "chat_id": chat["id"], "title": chat["title"] or "New chat", "notes": count, "memory": chat.get("memory", True)}
    return list(found.values())


def join(chat):
    own, home = own_of(chat), home_of({**chat, "memory": True})
    notes = own.notes()
    if not notes:
        return 0
    backup(home)
    backup(own)
    with Brain.lock:
        for note in notes:
            same = home.find(note["title"], note["section"])
            lines = same["body"].splitlines() if same else []
            home.save(note["section"], note["title"], "\n".join(lines + [line for line in note["body"].splitlines() if not line.strip() or line not in lines]), by=note["by"], quiet=True, new=True, image=own.picture(note) if not (same and same["image"]) else None, files=note["files"] if not (same and same["files"]) and note["files"] else None)
        shutil.rmtree(own.folder)
    bus.emit("brain", brain=home.key)
    bus.emit("brain", brain=own.key)
    return len(notes)


def open_brain(key):
    if key == "shared":
        return shared()
    kind, _, identity = key.partition(":")
    if kind == "bot" and store.get("bots", identity):
        return of_bot(identity)
    if kind == "chat":
        chat = store.get("chats", identity)
        if chat:
            return of_chat({**chat, "memory": False})
    if kind == "group" and store.get("teams", identity):
        return of_team(store.get("teams", identity))
    if kind == "lab":
        from .lab import lab
        return lab.brain(identity)
    raise ValueError("This Second Brain does not exist")


def seed(bot, user_name=""):
    brain = of_bot(bot["id"])
    brain.save("About me", "Who I am", f"My name is {bot['name']}. I live in ATLAS on this computer and help my user.", quiet=True)
    facts = [f"- Name: {user_name}"] if user_name else []
    if settings.get("user_bio"):
        facts.append(f"- {settings.get('user_bio')}")
    brain.save("About you", "My user", "\n".join(facts) or "I am still getting to know my user.", quiet=True)


def private_terms():
    terms = {Path.home().name, str(Path.home()), os.uname().nodename}
    for part in re.split(r"\s+", settings.get("user_name") or ""):
        terms.add(part)
    for bot in store.all("bots"):
        terms.add(bot["name"])
        for account in bot.get("accounts", []):
            terms.add(account.get("user", ""))
    generic = {"user", "home", "atlas", "admin", "linux", "ubuntu", "assistant", "research", "school", "work", "bot", "helper"}
    return {term for term in terms if len(term) > 2 and term.lower() not in generic}


def personal_reason(text):
    if re.search(r"[\w.+-]+@[\w-]+\.\w{2,}", text):
        return "an email address"
    if re.search(r"(?<!\w)\+?\d[\d ()/-]{8,}\d(?!\w)", text):
        return "a phone or account number"
    if re.search(r"/home/(?!user\b)\w+|/Users/\w+", text):
        return "a personal folder"
    if re.search(r"(?i)\b(password|passwd|token|secret|api key)\b\s*[:=]\s*\S+", text):
        return "a password or key"
    if re.search(r"\b(sk|ghp|xox[bp]|glpat|AKIA)[-_A-Za-z0-9]{12,}", text):
        return "a password or key"
    for term in private_terms():
        if re.search(rf"(?<!\w){re.escape(term)}(?!\w)", text, re.I):
            return "a personal name"
    return ""


def share(section, title, body, who=""):
    reason = personal_reason(f"{title}\n{body}")
    if reason:
        raise ValueError(f"The shared Second Brain must stay impersonal, but this contains {reason}. Rewrite it in general words")
    return shared().save(section, title, body, writer=who)


def recall_relevant(home, query, budget=4500, who="", common=True):
    parts, used, read = [], 0, {}
    own = sorted(((layer, note) for layer in home.layers() for note in layer.search(query, 5, [name for name in layer.all_sections() if name not in ("About me", "About you", "Logs")])), key=lambda item: -item[1]["score"])[:5]
    everyone = shared()
    for source, layer, note, cap in [("", layer, note, 1300) for layer, note in own] + [("Shared ", everyone, note, 800) for note in (everyone.search(query, 2) if common else ())]:
        if note["score"] < 0.6:
            continue
        text = "It may fit. If so, read it with use_skill before you start" if note["section"] == "Skills" else note["body"][:cap] + (" […]" if len(note["body"]) > cap else "")
        block = f"{source}{note['section']}: {note['title']}\n{text}"
        if used + len(block) <= budget:
            used += len(block)
            parts.append(block)
            if note["section"] != "Skills":
                read.setdefault(layer.key, (layer, []))[1].append(note)
    for layer, notes in read.values():
        layer.was_read(notes, who)
    return "\n\n".join(parts)


def lately(home, count=14, days=3):
    first = time.strftime("%Y-%m-%d", time.localtime(time.time() - (days - 1) * 86400))
    lines = []
    for layer in home.layers():
        for note in layer.notes():
            if note["section"] == "Logs" and re.fullmatch(r"\d{4}-\d\d-\d\d", note["title"]) and note["title"] >= first:
                lines += [f"{note['title']} {line[2:]}" for line in note["body"].splitlines() if line.startswith("- ") and "Problem while" not in line]
    return "\n".join(line[:190] for line in sorted(set(lines))[-count:])


def backup(brain):
    folder = paths.BACKUPS / paths.safe_name(brain.key.replace(":", "-"))
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{time.strftime('%Y-%m-%d-%H%M%S')}.atlasbrain"
    target.write_bytes(brain.pack())
    for old in sorted(folder.glob("*.atlasbrain"))[:-14]:
        old.unlink()
    return target.name


def backups(brain):
    folder = paths.BACKUPS / paths.safe_name(brain.key.replace(":", "-"))
    return [{"name": path.name, "size": path.stat().st_size, "time": path.stat().st_mtime} for path in sorted(folder.glob("*.atlasbrain"), reverse=True)] if folder.exists() else []


def restore(brain, name):
    path = paths.inside(paths.BACKUPS, paths.safe_name(brain.key.replace(":", "-")), name)
    return brain.unpack(path.read_bytes(), replace=True)


def daily_backup():
    today = time.strftime("%Y-%m-%d")
    if settings.get("last_backup") == today:
        return
    try:
        for brain in [shared()] + [of_bot(bot["id"]) for bot in store.all("bots")] + [of_team(team) for team in store.all("teams")]:
            if brain.notes():
                backup(brain)
        store.backup()
        settings.set("last_backup", today)
    except (OSError, sqlite3.Error):
        trace("backup")


def drop_chat(chat):
    root = chat.get("brain_id") or chat["id"]
    folder = paths.CHAT_BRAINS / paths.safe_name(root)
    if folder.is_dir() and not store.all("chats", "id!=? and (id=? or data like ?)", (chat["id"], root, f'%"brain_id": "{root}"%')):
        shutil.rmtree(folder)
