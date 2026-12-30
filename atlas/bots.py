import io
import json
import re
import shutil
import time
import zipfile
from pathlib import Path

from . import brain, paths, permissions, routines, starters
from .bus import bus
from .store import new_id, settings, store, vault

PERSONA = ("personality", "goals", "skills", "knowledge", "context", "style")
COLOURS = ("clay", "moss", "slate", "plum", "sand", "teal", "brick", "ink")


def create(name, **values):
    name = re.sub(r"\s+", " ", str(name)).strip()[:40]
    if not name:
        raise ValueError("Give your bot a name")
    count = len(store.all("bots"))
    ready = starters.BY_ID.get(values.get("starter")) or {}
    bot = {
        "id": new_id(), "name": name, "position": count, "bio": values.get("bio") or "", "avatar": "", "colour": values.get("colour") or ready.get("colour") or COLOURS[count % len(COLOURS)],
        "voice": values.get("voice") or ready.get("voice") or settings.get("voice"), "voice_speed": 1.0, "model": values.get("model") or "",
        "persona": {key: (values.get("persona") or ready.get("persona") or {}).get(key, "") for key in PERSONA}, "extras": (values.get("extras") or []),
        "permissions": permissions.preset(values.get("preset") or "balanced"), "apps": [], "accounts": [], "channels": [], "starter": ready.get("id", ""),
    }
    store.put("bots", bot)
    brain.seed(bot, settings.get("user_name"))
    if ready.get("skill"):
        brain.of_bot(bot["id"]).save("Skills", *ready["skill"], by="atlas", quiet=True)
    bus.emit("bots")
    return bot


def listing():
    return store.all("bots", order="position, created")


def get(bot_id):
    bot = store.get("bots", bot_id)
    if not bot:
        raise ValueError("This bot does not exist anymore")
    return bot


def update(bot_id, changes):
    bot = get(bot_id)
    allowed = {"name", "bio", "avatar", "colour", "voice", "voice_speed", "model", "persona", "extras", "permissions", "position", "effort"}
    changes = {key: value for key, value in changes.items() if key in allowed}
    if "name" in changes:
        changes["name"] = re.sub(r"\s+", " ", str(changes["name"])).strip()[:40] or bot["name"]
        for team in store.all("teams"):
            if bot_id in team["members"] and any(other["id"] != bot_id and other["id"] in team["members"] and other["name"].lower() == changes["name"].lower() for other in store.all("bots")):
                raise ValueError(f"Another bot in the group {team['name']} already has this name")
    bot = store.change("bots", bot_id, **changes)
    if "name" in changes:
        home = brain.of_bot(bot_id)
        home.save("About me", "Who I am", re.sub(r"My name is [^.]+\.", lambda _: f"My name is {bot['name']}.", (home.find("Who I am") or {"body": f"My name is {bot['name']}."})["body"]))
    bus.emit("bots")
    return bot


def remove(bot_id):
    bot = get(bot_id)
    for chat in store.all("chats", "bot_id=?", (bot_id,)):
        store.delete("messages", "chat_id=?", (chat["id"],))
        brain.drop_chat(chat)
    for item in store.all("routines", "bot_id=?", (bot_id,)):
        routines.remove(item["id"])
    for table in ("chats", "tasks"):
        store.delete(table, "bot_id=?", (bot_id,))
    for kind in ("apps", "accounts", "channels"):
        for item in bot.get(kind, []):
            vault.set(f"{kind}:{item['id']}", None)
    store.delete("bots", "id=?", (bot_id,))
    from .groups import groups
    groups.left(bot_id)
    if (settings.get("briefing") or {}).get("id") == bot_id:
        settings.set("briefing", None)
    folder = paths.inside(paths.BOTS, paths.safe_name(bot_id))
    if folder.is_dir():
        shutil.rmtree(folder)
    for place in (*Path.home().glob(f"snap/*/common/ATLAS-{paths.safe_name(bot_id)}"), *Path.home().glob(f".var/app/*/data/ATLAS-{paths.safe_name(bot_id)}")):
        shutil.rmtree(place, ignore_errors=True)
    bus.emit("bots")


def add_part(bot_id, kind, item, secret=None):
    bot = get(bot_id)
    item.setdefault("id", new_id())
    item.setdefault("created", time.time())
    kept = bot.get(kind, [])
    parts = [item if part["id"] == item["id"] else part for part in kept] + ([] if any(part["id"] == item["id"] for part in kept) else [item])
    if secret is not None:
        vault.set(f"{kind}:{item['id']}", secret)
    store.change("bots", bot_id, **{kind: parts})
    bus.emit("bots")
    return item


def drop_part(bot_id, kind, identity):
    bot = get(bot_id)
    vault.set(f"{kind}:{identity}", None)
    store.change("bots", bot_id, **{kind: [part for part in bot.get(kind, []) if part["id"] != identity]})
    bus.emit("bots")


def export(bot_id, with_brain=False):
    bot = get(bot_id)
    public = {key: bot.get(key) for key in ("name", "bio", "colour", "voice", "voice_speed", "persona", "extras")}
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as box:
        box.writestr("bot.json", json.dumps({"format": "atlas-bot", "version": 1, "bot": public}, ensure_ascii=False, indent=1))
        if bot.get("avatar"):
            picture = paths.MEDIA / bot["avatar"]
            if picture.is_file():
                box.write(picture, "avatar" + picture.suffix)
        home = brain.of_bot(bot_id)
        for note in home.notes():
            if with_brain or note["section"] == "Skills":
                box.writestr("brain/" + note["id"], (home.folder / note["id"]).read_text("utf-8"))
                if with_brain and home.picture(note):
                    box.write(home.picture(note), "brain/pictures/" + note["image"])
                brain.pack_files(box, home.files(note))
    return output.getvalue()


def load(data):
    with zipfile.ZipFile(io.BytesIO(data)) as box:
        if "bot.json" not in box.namelist() or box.getinfo("bot.json").file_size > 4_000_000:
            raise ValueError("This is not an ATLAS bot file")
        content = json.loads(box.read("bot.json"))
        if content.get("format") != "atlas-bot":
            raise ValueError("This is not an ATLAS bot file")
        source = content["bot"]
        bot = create(source.get("name") or "Imported bot", bio=str(source.get("bio") or ""), colour=source.get("colour"), voice=source.get("voice"), persona=source.get("persona") or {}, extras=source.get("extras") or [], preset="careful")
        for name in box.namelist():
            if name.startswith("avatar.") and box.getinfo(name).file_size < 8_000_000 and name.rsplit(".", 1)[-1].lower() in ("png", "jpg", "jpeg", "webp"):
                target = paths.MEDIA / f"avatar-{bot['id']}.{name.rsplit('.', 1)[-1].lower()}"
                target.write_bytes(box.read(name))
                bot = update(bot["id"], {"avatar": target.name})
        home = brain.of_bot(bot["id"])
        for name in box.namelist():
            if name.startswith("brain/") and name.endswith(".md") and box.getinfo(name).file_size < 2_000_000:
                head, body = brain.parse(box.read(name).decode("utf-8", "replace"))
                home.save(head.get("section") or "Knowledge", head.get("title") or "Note", body, quiet=True, new=True, image=brain.packed_picture(box, head, "brain/pictures/"), files=brain.packed_files(box, head))
    return bot
