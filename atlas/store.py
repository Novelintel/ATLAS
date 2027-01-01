import json
import os
import secrets
import shutil
import sqlite3
import threading
import time

from . import paths
from .log import log

SCHEMA = """
create table if not exists bots(id text primary key, name text, position integer, created real, data text);
create table if not exists teams(id text primary key, name text, created real, data text);
create table if not exists chats(id text primary key, bot_id text, title text, archived integer default 0, created real, updated real, data text);
create table if not exists messages(id text primary key, chat_id text, seq integer, role text, created real, data text);
create index if not exists messages_chat on messages(chat_id, seq);
create table if not exists tasks(id text primary key, bot_id text, chat_id text, state text, created real, updated real, data text);
create table if not exists routines(id text primary key, bot_id text, enabled integer, next_run real, created real, data text);
create table if not exists models(id text primary key, created real, data text);
create table if not exists steps(id text primary key, task_id text, state text, created real, data text);
create index if not exists steps_task on steps(task_id);
create table if not exists changes(id text primary key, chat_id text, bot_id text, turn text, state text, created real, data text);
create index if not exists changes_turn on changes(turn);
create table if not exists usage(day text, kind text, name text, amount real, primary key(day, kind, name));
"""

COLUMNS = {
    "bots": ("name", "position", "created"),
    "teams": ("name", "created"),
    "chats": ("bot_id", "title", "archived", "created", "updated"),
    "messages": ("chat_id", "seq", "role", "created"),
    "tasks": ("bot_id", "chat_id", "state", "created", "updated"),
    "routines": ("bot_id", "enabled", "next_run", "created"),
    "models": ("created",),
    "steps": ("task_id", "state", "created"),
    "changes": ("chat_id", "bot_id", "turn", "state", "created"),
}


def new_id():
    return secrets.token_hex(8)


class Store:
    def __init__(self):
        self.lock = threading.RLock()
        self.db = None
        self.repaired = ""

    def open(self, check=False):
        self.repaired = ""
        try:
            self.connect()
            if check and self.db.execute("pragma quick_check").fetchone()[0] != "ok":
                raise sqlite3.DatabaseError("quick check failed")
        except sqlite3.OperationalError:
            raise
        except sqlite3.DatabaseError as error:
            log("repair", f"database: {error}")
            self.rescue()

    def connect(self):
        self.db = sqlite3.connect(paths.DATA / "atlas.db", check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("pragma journal_mode=wal")
        self.db.execute("pragma synchronous=full")
        self.db.executescript(SCHEMA)
        os.chmod(paths.DATA / "atlas.db", 0o600)

    def rescue(self):
        if self.db:
            self.db.close()
        place = paths.BACKUPS / f"damaged-{time.strftime('%Y-%m-%d-%H%M%S')}"
        place.mkdir(parents=True, exist_ok=True, mode=0o700)
        for name in ("atlas.db", "atlas.db-wal", "atlas.db-shm"):
            if (paths.DATA / name).exists():
                (paths.DATA / name).replace(place / name)
        self.repaired = "new"
        for copy in sorted((paths.BACKUPS / "database").glob("*.db"), reverse=True):
            try:
                shutil.copyfile(copy, paths.DATA / "atlas.db")
                self.connect()
                if self.db.execute("pragma quick_check").fetchone()[0] == "ok":
                    self.repaired = "backup"
                    break
            except sqlite3.DatabaseError:
                pass
            if self.db:
                self.db.close()
            (paths.DATA / "atlas.db").unlink(missing_ok=True)
        else:
            self.connect()
        saved = 0
        try:
            old = sqlite3.connect(f"{(place / 'atlas.db').as_uri()}?mode=ro", uri=True)
        except sqlite3.Error:
            old = None
        for table in COLUMNS if old else ():
            try:
                rows = old.execute(f"select * from {table}")
                names = [item[0] for item in rows.description]
                for row in rows:
                    self.db.execute(f"insert or replace into {table}({','.join(names)}) values({','.join('?' * len(names))})", row)
                    saved += 1
            except sqlite3.Error as error:
                log("repair", f"{table}: {error}")
        if old:
            old.close()
        log("repair", f"database restored from {self.repaired}, {saved} newer entries saved, damaged file kept in {place.name}")

    def backup(self):
        folder = paths.BACKUPS / "database"
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        target = folder / f"{time.strftime('%Y-%m-%d')}.db"
        fresh = target.with_suffix(".tmp")
        fresh.unlink(missing_ok=True)
        copy = sqlite3.connect(fresh)
        try:
            with self.lock:
                self.db.backup(copy)
        finally:
            copy.close()
        os.chmod(fresh, 0o600)
        fresh.replace(target)
        for old in sorted(folder.glob("*.db"))[:-5]:
            old.unlink()

    def close(self):
        with self.lock:
            if self.db:
                self.db.execute("pragma wal_checkpoint(truncate)")
                self.db.close()
                self.db = None

    def put(self, table, item):
        item.setdefault("id", new_id())
        item.setdefault("created", time.time())
        columns = COLUMNS[table]
        extra = {key: value for key, value in item.items() if key != "id" and key not in columns}
        names = ("id",) + columns + ("data",)
        values = [item["id"]] + [item.get(column) for column in columns] + [json.dumps(extra, ensure_ascii=False)]
        with self.lock:
            self.db.execute(f"insert or replace into {table}({','.join(names)}) values({','.join('?' * len(names))})", values)
        return item

    def _row(self, row):
        item = json.loads(row["data"] or "{}")
        for key in row.keys():
            if key != "data":
                item[key] = row[key]
        return item

    def get(self, table, key):
        with self.lock:
            row = self.db.execute(f"select * from {table} where id=?", (key,)).fetchone()
        return self._row(row) if row else None

    def all(self, table, where="1", args=(), order="created", limit=None):
        query = f"select * from {table} where {where} order by {order}"
        if limit:
            query += f" limit {int(limit)}"
        with self.lock:
            rows = self.db.execute(query, args).fetchall()
        return [self._row(row) for row in rows]

    def change(self, table, key, **changes):
        with self.lock:
            item = self.get(table, key)
            if not item:
                return None
            item.update(changes)
            return self.put(table, item)

    def delete(self, table, where, args=()):
        with self.lock:
            self.db.execute(f"delete from {table} where {where}", args)

    def add_message(self, chat_id, message):
        with self.lock:
            top = self.db.execute("select coalesce(max(seq),0) from messages where chat_id=?", (chat_id,)).fetchone()[0]
            message.update(chat_id=chat_id, seq=top + 1)
            self.put("messages", message)
            self.db.execute("update chats set updated=? where id=?", (time.time(), chat_id))
        return message

    def messages(self, chat_id):
        return self.all("messages", "chat_id=?", (chat_id,), "seq")

    def count(self, kind, name, amount):
        with self.lock:
            self.db.execute(
                "insert into usage(day,kind,name,amount) values(date('now','localtime'),?,?,?) "
                "on conflict(day,kind,name) do update set amount=amount+excluded.amount",
                (kind, name, amount),
            )

    def usage(self, days=30):
        with self.lock:
            rows = self.db.execute("select day,kind,name,amount from usage where day>=date('now','localtime',?) order by day", (f"-{int(days)} day",)).fetchall()
        return [dict(row) for row in rows]


class JsonFile:
    def __init__(self, name, defaults=None):
        self.name = name
        self.defaults = defaults or {}
        self.lock = threading.RLock()
        self.data = {}
        self.repaired = False

    @property
    def path(self):
        return paths.DATA / self.name

    def load(self):
        self.data, self.repaired = {}, False
        spare = self.path.with_name(self.name + ".bak")
        if not self.path.exists() and not spare.exists():
            return
        for path in (self.path, spare):
            try:
                found = json.loads(path.read_text("utf-8"))
                if isinstance(found, dict):
                    self.data = found
                    break
            except (OSError, ValueError) as error:
                log("repair", f"{path.name}: {type(error).__name__}")
                self.repaired = True
        if self.repaired and self.path.exists():
            os.replace(self.path, self.path.with_name(self.name + ".damaged"))
            if self.data:
                self.save()

    def save(self):
        with self.lock:
            temporary = self.path.with_suffix(".tmp")
            descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(self.data, handle, ensure_ascii=False, indent=1)
                handle.flush()
                os.fsync(handle.fileno())
            if self.path.exists():
                os.replace(self.path, self.path.with_name(self.name + ".bak"))
            os.replace(temporary, self.path)

    def get(self, key, fallback=None):
        with self.lock:
            return self.data.get(key, self.defaults.get(key, fallback))

    def set(self, key, value):
        with self.lock:
            if value is None:
                self.data.pop(key, None)
            else:
                self.data[key] = value
            self.save()

    def update(self, values):
        with self.lock:
            self.data.update(values)
            self.save()

    def everything(self):
        with self.lock:
            return {**self.defaults, **self.data}


store = Store()
settings = JsonFile("settings.json", {
    "theme": "graphite",
    "accent": "sand",
    "density": "comfortable",
    "text_size": 15,
    "motion": True,
    "welcome": True,
    "user_name": "",
    "user_bio": "",
    "user_avatar": "",
    "notify": True,
    "notify_sound": True,
    "autostart": False,
    "stay_awake": True,
    "start_today": False,
    "keep_running": False,
    "payments": False,
    "auto_resume": True,
    "idle_unload": 15,
    "context_limit": 0,
    "temperature": None,
    "brain_view": "nebula",
    "brain_side": True,
    "brain_colours": {},
    "call_wait": 0.55,
    "speech_model": "",
    "voice": "clara",
    "voice_speed": 1.0,
    "microphone": "",
    "speaker": "",
    "echo_cancel": True,
    "desktop": False,
    "smooth_mouse": True,
    "live_view": False,
    "library": [],
    "improve": False,
    "power_price": "",
    "search_page": "",
    "share": False,
    "human_typing": True,
    "show_browsing": True,
    "plugins": False,
    "lab": False,
    "wake": False,
    "wake_level": "normal",
    "quick": False,
    "quick_keys": "<Control><Alt>space",
    "quick_bot": "",
    "call_bridge": False,
    "app_calls": [],
    "support_reads": [],
    "sidebar": True,
    "setup_done": False,
    "default_model": "",
    "online_limit": 10,
    "online_standby": True,
    "image_model": "",
    "video_model": "",
})
vault = JsonFile("secrets.json")
marks = JsonFile("marks.json")
loads = JsonFile("downloads.json")
