import difflib
import json
import math
import os
import re
import resource
import shutil
import signal
import sqlite3
import stat
import subprocess
import sys
import threading
import time
import unicodedata
from pathlib import Path

from . import documents, paths, process, runtime
from .brain import STOP
from .bus import bus
from .log import background, log
from .store import settings

FORMAT = 1
PAPERS = {".pdf", ".docx", ".docm", ".odt", ".rtf", ".doc", ".xlsx", ".xlsm", ".xls", ".ods", ".pptx", ".ppt", ".odp", ".epub", ".eml"}
SITES = {".html", ".htm", ".xhtml"}
PLAIN = set(".txt .md .markdown .rst .org .tex .bib .csv .tsv .json .xml .yaml .yml .toml .ini .conf .srt .vtt .ics .vcf .py .js .ts .jsx .tsx .java .c .h .cpp .hpp .cs .go .rs .rb .php .swift .kt .lua .r .sql .sh .css .scss .vue .ipynb .gd".split())
MOST_FILES, MOST_PASSAGES, MOST_TEXT = 100000, 3000, 2_000_000
SIZES = {".xlsx": 12 << 20, ".xlsm": 12 << 20, ".xls": 12 << 20, ".ods": 12 << 20}
ENDINGS = (("ing", 4), ("ies", 4), ("ern", 4), ("ers", 4), ("en", 4), ("er", 4), ("es", 4), ("ed", 4), ("em", 4), ("e", 4), ("s", 4), ("n", 5), ("y", 5))
SCHEMA = """
create table if not exists files(id integer primary key, path text unique, size integer, stamp integer, first integer, last integer, problem text);
create virtual table if not exists passages using fts5(text, title, place unindexed, line unindexed, file unindexed, tokenize = 'unicode61 remove_diacritics 2');
create virtual table if not exists terms using fts5vocab(passages, 'row');
"""


def place():
    return paths.DATA / "library.db"


def fold(text):
    return "".join(char for char in unicodedata.normalize("NFD", text.lower()) if not unicodedata.combining(char))


def stem(word):
    if word.isdigit():
        return word
    return next((word[:-len(ending)] for ending, rest in ENDINGS if word.endswith(ending) and len(word) - len(ending) >= rest), word)


def pieces(text, kind="line"):
    found, held, size = [], [], 0
    page, heading, sheet, row, lead = 1, "", "", "", ""
    start = 1

    def where():
        if kind == "page":
            return f"page {page}"
        if kind == "sheet":
            return f"sheet {sheet}" + (f", row {row}" if row else "")
        return heading if kind in ("slide", "heading") and heading else f"line {start}"

    def close(spot, keep=True):
        nonlocal held, size
        body = "\n".join(held).strip()
        if len(re.findall(r"\w", body)) > 2:
            found.append({"text": (lead + "\n" if kind == "sheet" and lead and lead not in body else "") + body, "place": spot, "line": start, "heading": heading})
        tail = held[-1] if keep and held and 0 < len(held[-1]) < 220 else ""
        held, size = [tail] if tail else [], len(tail)

    spot = where()
    for number, raw in enumerate(text.splitlines(keepends=True), 1):
        ended = raw.endswith("\f")
        line = re.sub(r"[ \t]{3,}", "  ", raw.rstrip())
        mark = re.match(r"(#{1,6}) +(.+)", line) if kind != "page" else None
        if mark and (kind != "sheet" or mark.group(1) == "##"):
            close(spot, False)
            title = re.sub(r"[*_`]+", "", mark.group(2)).strip()
            heading = title.split(":")[0] if kind == "slide" else title[:70]
            if kind == "sheet":
                sheet, row, lead = title, "", ""
            start, spot = number, where()
        if kind == "sheet":
            cells = re.match(r"\| (\d+) \|(.*)", line)
            if cells:
                row = cells.group(1)
                lead = lead or line[:400]
        for part in [line] if len(line) <= 1400 else re.findall(r".{1,1200}(?:\s|$)|.{1200}", line):
            if not held or size == 0:
                start, spot = number, where()
            if size + len(part) > 1400 and size > 200:
                close(spot)
                start, spot = number, where()
            held.append(part)
            size += len(part) + 1
        if size > 900 and not line.strip():
            close(spot, False)
        if ended:
            close(spot, False)
            page += 1
        if len(found) >= MOST_PASSAGES:
            return found
    close(spot, False)
    return found


def read(path):
    path = Path(path)
    ending = path.suffix.lower()
    if path.stat().st_size > SIZES.get(ending, 80 << 20):
        raise ValueError("Too large")
    if ending in PAPERS:
        kind = {".pdf": "page", ".xlsx": "sheet", ".xlsm": "sheet", ".xls": "sheet", ".pptx": "slide", ".ppt": "slide"}.get(ending, "heading")
        return pieces(documents.extract(path), kind)
    with open(path, "rb") as handle:
        data = handle.read(MOST_TEXT)
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = data.decode("utf-16", "replace")
    elif b"\0" in data[:4000]:
        raise ValueError("Not a text file")
    else:
        text = data.decode("utf-8", "replace")
    if ending in SITES:
        title, body = documents.web(text)
        return pieces(f"# {title}\n{body}" if title else body, "heading")
    return pieces(text, "heading" if ending in (".md", ".markdown", ".org") else "line")


def connect(path=None):
    db = sqlite3.connect(path or place(), isolation_level=None, timeout=20)
    db.execute("pragma journal_mode=wal")
    db.execute("pragma synchronous=off")
    if db.execute("pragma user_version").fetchone()[0] != FORMAT:
        for name in ("terms", "passages", "files"):
            db.execute(f"drop table if exists {name}")
        db.execute(f"pragma user_version={FORMAT}")
    db.executescript(SCHEMA)
    os.chmod(path or place(), 0o600)
    return db


def walk(folders):
    found = {}
    for folder in folders:
        for root, inner, names in os.walk(folder):
            inner[:] = sorted(name for name in inner if not name.startswith(".") and name not in paths.SKIP and not paths.closed(os.path.join(root, name)))
            for name in names:
                if name.startswith((".", "~$")) or os.path.splitext(name)[1].lower() not in PAPERS | SITES | PLAIN:
                    continue
                path = os.path.join(root, name)
                try:
                    info = os.stat(path)
                except OSError:
                    continue
                if stat.S_ISREG(info.st_mode) and info.st_size and not paths.sensitive(path):
                    found[path] = (info.st_size, info.st_mtime_ns)
                if len(found) >= MOST_FILES:
                    return found
    return found


def drop(db, path):
    row = db.execute("select first,last from files where path=?", (path,)).fetchone()
    if row:
        if row[1] >= row[0]:
            db.execute("delete from passages where rowid between ? and ?", row)
        db.execute("delete from files where path=?", (path,))


def put(db, path, info, parts, problem):
    first = db.execute("select coalesce(max(last),0)+1 from files").fetchone()[0]
    db.execute("begin")
    drop(db, path)
    key = db.execute("insert into files(path,size,stamp,first,last,problem) values(?,?,?,?,?,?)", (path, *info, first, first + len(parts) - 1, problem)).lastrowid
    spot = Path(path)
    name = " ".join(re.split(r"[_\-.]+", f"{spot.stem} {spot.parent.name}"))
    db.executemany("insert into passages(rowid,text,title,place,line,file) values(?,?,?,?,?,?)", [(first + at, part["text"], f"{name} {part['heading']}", part["place"], part["line"], key) for at, part in enumerate(parts)])
    db.execute("commit")


def late(*_):
    raise TimeoutError("Reading took too long")


def build():
    try:
        os.sched_setscheduler(0, os.SCHED_IDLE, os.sched_param(0))
    except OSError:
        os.nice(15)
    resource.setrlimit(resource.RLIMIT_DATA, (3 << 30, resource.getrlimit(resource.RLIMIT_DATA)[1]))
    signal.signal(signal.SIGALRM, late)
    from .office import preview
    preview.PROFILE = "library"
    folders = json.loads(sys.stdin.readline())
    db = connect()
    found = walk(folders)
    known = {path: (size, stamp) for path, size, stamp in db.execute("select path,size,stamp from files")}
    away = [folder for folder in folders if not os.path.isdir(folder)]
    for path in known:
        if path not in found and not any(path.startswith(folder + "/") for folder in away):
            drop(db, path)
    fresh = sorted((path for path, info in found.items() if known.get(path) != info), key=lambda path: (os.path.splitext(path)[1].lower() in documents.OLD, -found[path][1]))
    told, note = 0, ""
    for done, path in enumerate(fresh):
        if time.time() - told > 0.5:
            told = time.time()
            print(json.dumps({"done": done, "total": len(fresh), "name": os.path.basename(path)}), flush=True)
            if shutil.disk_usage(paths.DATA).free < 3 << 30 or place().stat().st_size > 8 << 30:
                note = "There is not enough free space for more files"
                break
        parts, problem = [], None
        signal.alarm(100)
        try:
            parts = read(path)
            problem = None if parts else "No text"
        except documents.Scanned:
            problem = "Scanned pages without text"
        except FileNotFoundError:
            continue
        except MemoryError:
            problem = "Too large"
        except Exception as error:
            problem = str(error)[:200] or type(error).__name__
        finally:
            signal.alarm(0)
        put(db, path, found[path], parts, problem)
    if len(fresh) > 300:
        db.execute("insert into passages(passages) values('optimize')")
    db.close()
    print(json.dumps({"done": len(fresh), "total": len(fresh), "note": note, "finished": True}), flush=True)


def near(folder):
    return os.path.normpath(os.path.expanduser(str(folder).strip()))


class Library:
    def __init__(self):
        self.lock = threading.RLock()
        self.worker = None
        self.now = {}
        self.checked = 0
        self.born = time.time()
        self.problem = ""

    def folders(self):
        return list(settings.get("library") or [])

    def reading(self):
        return bool(self.worker and self.worker.poll() is None)

    def view(self):
        view = {"folders": [], "files": 0, "passages": 0, "problems": 0, "size": 0, "checked": self.checked, "problem": self.problem, "running": self.reading(), **{key: self.now.get(key, 0) for key in ("done", "total")}, "name": self.now.get("name", "")}
        counts = {}
        if self.folders() and place().exists():
            try:
                with self.open() as db:
                    view["files"], view["problems"], view["passages"] = db.execute("select count(*), coalesce(sum(problem is not null),0), coalesce(sum(last-first+1),0) from files").fetchone()
                    counts = {folder: db.execute("select count(*) from files where substr(path,1,?)=?", (len(folder) + 1, folder + "/")).fetchone()[0] for folder in self.folders()}
                view["size"] = sum(path.stat().st_size for path in paths.DATA.glob("library.db*"))
            except (sqlite3.Error, OSError):
                pass
        view["folders"] = [{"path": folder, "files": counts.get(folder, 0), "away": not os.path.isdir(folder)} for folder in self.folders()]
        return view

    def open(self):
        return Closing(sqlite3.connect(f"{place().as_uri()}?mode=ro", uri=True, timeout=5))

    def add(self, folder):
        folder = near(folder)
        if not os.path.isdir(folder):
            raise ValueError("This folder does not exist")
        if paths.closed(folder) or folder == "/":
            raise ValueError("This folder cannot be searched")
        kept = self.folders()
        if any(folder == item or folder.startswith(item + "/") for item in kept):
            raise ValueError("This folder is already part of your files")
        settings.set("library", [item for item in kept if not item.startswith(folder + "/")] + [folder])
        self.start(True)

    def remove(self, folder):
        settings.set("library", [item for item in self.folders() if item != folder])
        self.start(True)

    def start(self, again=False):
        with self.lock:
            if self.reading():
                if not again:
                    return
                self.close()
            self.now, self.problem = {}, ""
            if not self.folders():
                self.forget()
                bus.emit("library")
                return
            self.checked = time.time()
            code = "import sys; sys.path.insert(0, sys.argv[1]); from atlas.library import build; build()"
            env = {**runtime.clean_environment(), "ATLAS_DATA": str(paths.DATA)}
            self.worker = process.spawn([sys.executable, "-B", "-c", code, str(paths.ROOT)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
            self.worker.stdin.write(json.dumps(self.folders()) + "\n")
            self.worker.stdin.close()
            background(self.follow, self.worker, name="library")

    def follow(self, worker):
        bus.emit("library")
        for line in worker.stdout:
            try:
                self.now = json.loads(line)
            except ValueError:
                continue
            self.problem = self.now.get("note", "")
            bus.emit("library")
        trouble = worker.stderr.read().strip()
        worker.wait()
        if worker is not self.worker:
            return
        if worker.returncode > 0:
            log("library", trouble[-600:])
            if "malformed" in trouble or "not a database" in trouble:
                self.forget()
                self.checked = 0
            self.problem = "This system cannot search in texts, because its SQLite has no FTS5" if "fts5" in trouble else "Reading the files stopped because of an error"
        bus.emit("library")

    def forget(self):
        for path in paths.DATA.glob("library.db*"):
            path.unlink(missing_ok=True)

    def tick(self):
        if self.folders() and not self.reading() and time.time() - self.born > 25 and time.time() - self.checked > 600:
            self.start()

    def fresh(self, patience=3):
        if not self.reading() and time.time() - self.checked > 45:
            self.start()
        limit = time.time() + patience
        while self.reading() and time.time() < limit:
            time.sleep(0.05)

    def close(self):
        worker, self.worker = self.worker, None
        if worker and worker.poll() is None:
            worker.terminate()
            try:
                worker.wait(5)
            except subprocess.TimeoutExpired:
                worker.kill()
                worker.wait()

    def problems(self):
        if not place().exists():
            return []
        with self.open() as db:
            return [{"path": path, "problem": problem} for path, problem in db.execute("select path,problem from files where problem is not null order by path limit 300")]

    def forms(self, db, text):
        total = db.execute("select coalesce(sum(last-first+1),0) from files").fetchone()[0]
        words = [word for word in dict.fromkeys(re.findall(r"[^\W_]+", fold(text))) if len(word) > 1 or word.isdigit()][:20]
        found, common = [], []
        for word in words:
            exact = (db.execute("select doc from terms where term=?", (word,)).fetchone() or (0,))[0]
            root = stem(word)
            like = [word]
            begins = [] if word.isdigit() else db.execute("select term,doc from terms where term>=? and term<? order by doc desc limit 12", (root, root + "\U0010ffff")).fetchall()
            if len(root) >= 5 and not (begins and total > 400000):
                like += [row[0] for row in db.execute("select term from terms where term like ? and substr(term,1,?)<>? order by doc desc limit 10", (f"%{root}%", len(root), root))]
            if not exact and not begins and len(like) == 1 and len(word) >= 4 and not word.isdigit():
                pool = [row[0] for row in db.execute("select term from terms where term>=? and term<? and length(term) between ? and ?", (word[0], word[0] + "\U0010ffff", len(word) - 2, len(word) + 2))]
                like += difflib.get_close_matches(word, pool, 4, 0.78)
            count = max([exact] + [doc for _, doc in begins])
            item = {"word": word, "root": None if word.isdigit() or len(root) < 3 else root, "like": like, "weight": math.log(1 + (total + 1) / (count + 1))}
            (common if word in STOP or total > 60 and exact > total * 0.3 else found).append(item)
        return found or common

    def search(self, text, folder="", most=8, size=7500):
        if not self.folders():
            raise ValueError("No folders were chosen yet")
        if not place().exists():
            return []
        with self.open() as db:
            try:
                wanted = self.forms(db, text)
                if not wanted:
                    return []
                query = " OR ".join(f'"{term}"' for item in wanted for term in item["like"]) + "".join(f' OR "{item["root"]}"*' for item in wanted if item["root"])
                inside = near(folder) if folder else ""
                rows = db.execute("select passages.rowid, bm25(passages, 1.0, 3.0), passages.text, passages.title, place, line, files.path from passages join files on files.id=passages.file where passages match ? order by bm25(passages, 1.0, 3.0) limit ?", (query, 400 if inside else 120)).fetchall()
            except sqlite3.OperationalError as error:
                log("library", str(error))
                return []
        whole = sum(item["weight"] for item in wanted) or 1
        rated = []
        for key, score, body, title, spot, line, path in rows:
            if inside and not (path == inside or path.startswith(inside + "/")):
                continue
            text = fold(f"{title}\n{body}")
            share = sum(item["weight"] for item in wanted if (item["root"] or item["word"]) in text or any(term in text for term in item["like"])) / whole
            rated.append((-score * (0.25 + 0.75 * share * share), key, body, spot, line, path))
        rated.sort(key=lambda item: -item[0])
        found, used, seen, count = [], 0, set(), {}
        only = len({item[5] for item in rated}) == 1
        for score, key, body, spot, line, path in rated:
            if body in seen or count.get(path, 0) >= (6 if only else 3) or score < rated[0][0] * 0.12 or not os.path.isfile(path):
                continue
            if found and used + len(body) > size:
                break
            seen.add(body)
            count[path] = count.get(path, 0) + 1
            used += len(body)
            found.append({"path": path, "name": os.path.basename(path), "place": spot, "line": line, "text": body, "words": [item["root"] or item["word"] for item in wanted]})
            if len(found) >= most:
                break
        return found


class Closing:
    def __init__(self, db):
        self.db = db

    def __enter__(self):
        return self.db

    def __exit__(self, *_):
        self.db.close()


library = Library()
