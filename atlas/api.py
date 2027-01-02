import os
import re
import time
from pathlib import Path

from PIL import Image, ImageOps

from . import VERSION, agenda, agent, bots, brain, catalog, connectors, found, hub, jobs, log as journal, mcp, network, online, paths, permissions, plugins, power, quick, routines, runtime, shortcut, skills, sound, starters, steps, studio, system, teach, undo, updates, voice as speech
from .briefing import briefing
from .bus import bus
from .app_calls import pickup
from .call import calls, lines
from .channels import KINDS, channels
from .engine import EFFORT, engine
from .groups import groups
from .hardware import hardware
from .lab import lab
from .library import library
from .office import preview
from .permissions import approvals
from .share import key as share_secret, share
from .store import marks, settings, store
from .support import support
from .tasks import tasks
from .voice import dictation, voice
from .wake import install as install_wake, ready as wake_ready, wake

ACTIONS = {}
OPEN_SETTINGS = {
    "theme", "accent", "density", "text_size", "motion", "welcome", "user_name", "user_bio", "notify", "notify_sound", "keep_running", "stay_awake", "start_today", "payments", "auto_resume", "idle_unload", "context_limit", "temperature", "brain_view", "brain_side", "brain_colours", "call_wait",
    "speech_model", "voice", "voice_speed", "echo_cancel", "smooth_mouse", "human_typing", "live_view", "improve", "power_price", "share", "show_browsing", "sidebar", "setup_done", "default_model", "online_limit", "online_standby", "image_model", "video_model", "microphone", "speaker", "hf_token", "last_bot", "last_chat", "browser", "lab", "call_bridge", "wake", "wake_level", "quick_bot",
}


def action(name):
    def wrap(function):
        ACTIONS[name] = function
        return function
    return wrap


def optional(name):
    def wrap(function):
        def guarded(**values):
            if not settings.get("lab"):
                raise ValueError("The lab is switched off. You can switch it on under Settings, Optional features")
            return function(**values)
        ACTIONS[name] = guarded
        return function
    return wrap


def shown(message):
    return {key: value for key, value in message.items() if key not in ("extra", "kept")}


def public_settings():
    values = settings.everything()
    values.pop("desktop_token", None)
    values["hf_token"] = bool(values.get("hf_token"))
    return values


@action("welcome")
def welcome():
    first, system.greeted = not system.greeted, True
    return first and bool(settings.get("welcome"))


@action("state")
def state():
    return {
        "version": VERSION, "newer": system.newer, "home": str(Path.home()), "data": str(paths.DATA), "settings": public_settings(), "bots": bots.listing(), "groups": groups.listing(), "chats": chat_list(), "models": online.listing(), "studio": studio.view(), "jobs": jobs.jobs.view(),
        "engine": engine.view(), "runs": [run.view() for run in list(tasks.runs.values())], "approvals": approvals.view(), "tasks": task_list(), "routines": store.all("routines"), "channels": channels.view(),
        "voice": speech.status(), "voices": speech.voices(), "call": calls.view(), "rings": [item["view"] for item in list(calls.ringing.values())], "apps": [connectors.public(app) for app in catalog.APPS], "app_groups": catalog.GROUPS,
        "kinds": KINDS, "permissions": [{key: group[key] for key in ("id", "name", "about")} for group in permissions.GROUPS], "presets": {name: permissions.preset(name) for name in permissions.PRESETS},
        "effort": [{"id": key, "name": {"unlimited": "No limit"}.get(key, key.capitalize())} for key in EFFORT], "colours": bots.COLOURS, "starters": starters.view(), "plugins": plugins.view(), "window": system.window is not None, "online": network.online(), "engine_info": runtime.engine_view(), "bridge": lines.view(), "teach": teach.teacher.view(), "updates": updates.waiting(),
    }


def chat_list():
    return [{key: value for key, value in chat.items() if key != "crew"} for chat in store.all("chats", order="updated desc", limit=600)]


def task_list():
    return store.all("tasks", order="updated desc", limit=300)


def work_folder(folder):
    if folder and (not Path(folder).is_dir() or paths.closed(folder)):
        raise ValueError("Bots cannot work in this folder")
    return str(folder or "")


def shift_of(value):
    return max(-1, min(2880, int(value or 0)))


@action("chat.new")
def chat_new(bot_id, memory=True, model="", effort="", thinking=True, watch=False, folder="", shift=0):
    extra = {"memory": bool(memory), "thinking": bool(thinking), "watch": bool(watch), "folder": work_folder(folder)}
    if model:
        extra["model"] = model
    if effort in EFFORT:
        extra["effort"] = effort
    if store.get("teams", bot_id):
        return groups.new_chat(groups.get(bot_id), shift=shift_of(shift), **{key: extra[key] for key in ("memory", "watch", "folder")})
    return tasks.new_chat(bots.get(bot_id), **extra)


@action("chat.messages")
def chat_messages(chat_id):
    run = tasks.running(chat_id)
    rows = [shown(row) for row in store.messages(chat_id) if not row.get("hidden")]
    return {"chat": store.get("chats", chat_id), "messages": rows, "run": run.view() if run else None}


@action("chat.send")
def chat_send(chat_id, text="", files=()):
    if not text.strip() and not files:
        raise ValueError("Write a message first")
    checked = [str(paths.inside(paths.UPLOADS, Path(name).name)) for name in files]
    chat = store.get("chats", chat_id)
    if chat and not store.all("models") or chat and chat.get("kind") != "group" and not agent.model_for(bots.get(chat["bot_id"]), chat):
        raise ValueError("Download a model first. You find them under Models")
    tasks.send(chat_id, text.strip(), checked)
    return {"ok": True}


@action("chat.stop")
def chat_stop(chat_id):
    tasks.stop((tasks.newest(chat_id) or {}).get("id") or chat_id)


@action("chat.update")
def chat_update(chat_id, **changes):
    allowed = {key: value for key, value in changes.items() if key in ("title", "archived", "memory", "effort", "thinking", "model", "watch", "folder", "shift")}
    if "folder" in allowed:
        allowed["folder"] = work_folder(allowed["folder"])
    if "title" in allowed:
        allowed["title"] = str(allowed["title"]).strip()[:80] or "Chat"
        allowed["titled"] = True
    if "archived" in allowed:
        allowed["archived"] = 1 if allowed["archived"] else 0
    if (store.get("chats", chat_id) or {}).get("kind") == "group":
        allowed = {key: value for key, value in allowed.items() if key not in ("model", "effort", "thinking")}
        if "shift" in allowed:
            groups.shift(chat_id, shift_of(allowed.pop("shift")))
    allowed.pop("shift", None)
    chat = store.change("chats", chat_id, **allowed)
    run = tasks.running(chat_id)
    if run and "folder" in allowed:
        run.folder = chat["folder"]
        run.cwd = run.folder or str(Path.home())
    if run:
        run.effort = chat.get("effort") or run.effort
        run.thinking = chat.get("thinking", True)
    if "memory" in allowed:
        for item in (run, tasks.keepers.get(chat_id)):
            if item:
                item.brain = brain.of_chat(chat, item.bot["id"])
    if allowed.get("model"):
        engine.warm(allowed["model"])
    bus.emit("chats")
    return chat


@action("chat.rewind")
def chat_rewind(chat_id, message_id):
    if tasks.running(chat_id):
        raise ValueError("Stop the bot first")
    row = store.get("messages", message_id)
    if not row or row["chat_id"] != chat_id or row["role"] != "user":
        raise ValueError("This message does not exist anymore")
    store.delete("messages", "chat_id=? and seq>=?", (chat_id, row["seq"]))
    for task in store.all("tasks", "chat_id=? and state='failed'", (chat_id,)):
        tasks.update(task["id"], state="stopped", by_user=True, reason="You went back in the chat")
    bus.emit("rewound", chat_id=chat_id)
    return {"text": row["content"], "files": row.get("files") or []}


@action("chat.fork")
def chat_fork(chat_id, message_id):
    chat, row = store.get("chats", chat_id), store.get("messages", message_id)
    if not chat or not row or row["chat_id"] != chat_id:
        raise ValueError("This message does not exist anymore")
    kept = {key: chat[key] for key in ("memory", "effort", "thinking", "model", "watch", "folder", "guest") if key in chat}
    title = f"{chat['title'][:70]} (copy)"
    fresh = groups.new_chat(groups.get(chat["bot_id"]), title=title, titled=True, **{key: value for key, value in kept.items() if key not in ("model", "effort")}) if chat.get("kind") == "group" else tasks.new_chat(bots.get(chat["bot_id"]), title, titled=True, **kept)
    for item in store.messages(chat_id):
        if item["seq"] <= row["seq"] and item["role"] != "changes":
            store.add_message(fresh["id"], {key: value for key, value in item.items() if key not in ("id", "chat_id", "seq")})
    tasks.repair(fresh["id"])
    bus.emit("chats")
    return fresh


@action("chat.delete")
def chat_delete(chat_id):
    chat = store.get("chats", chat_id)
    if not chat:
        return
    tasks.stop(chat_id)
    limit = time.time() + 5
    while tasks.running(chat_id) and time.time() < limit:
        time.sleep(0.05)
    store.delete("messages", "chat_id=?", (chat_id,))
    store.delete("tasks", "chat_id=?", (chat_id,))
    store.delete("chats", "id=?", (chat_id,))
    brain.drop_chat(chat)
    bus.emit("chats")
    bus.emit("tasks")


@action("chat.search")
def chat_search(text):
    wanted = f"%{text.strip()}%"
    if len(wanted) < 4:
        return []
    with store.lock:
        rows = store.db.execute("select distinct chat_id from messages where role in ('user','assistant') and json_extract(data,'$.content') like ? limit 60", (wanted,)).fetchall()
        named = store.db.execute("select id from chats where title like ? limit 60", (wanted,)).fetchall()
    return list({row[0] for row in rows} | {row[0] for row in named})


@action("message.read")
def message_read(message_id, text=""):
    row = store.get("messages", message_id)
    if not row:
        return
    chat = store.get("chats", row["chat_id"])
    bot = bots.get(row.get("who") or chat["bot_id"])
    voice.check()
    voice.read_aloud(row["content"], bot.get("voice") or settings.get("voice"), float(bot.get("voice_speed") or 1), message_id)


@action("message.quiet")
def message_quiet():
    voice.stop_reading()


@action("bot.create")
def bot_create(name, bio="", persona=None, voice="", preset="balanced", colour="", model="", starter=""):
    bot = bots.create(name, bio=bio, persona=persona or {}, voice=voice, preset=preset, colour=colour if colour in bots.COLOURS else "", model=model, starter=starter)
    return bot


@action("bot.update")
def bot_update(bot_id, **changes):
    changes.pop("avatar", None)
    return bots.update(bot_id, changes)


@action("bot.delete")
def bot_delete(bot_id):
    bot = bots.get(bot_id)
    for run in tasks.of_bot(bot_id):
        run.cancel.set("stopped")
    limit = time.time() + 5
    while tasks.of_bot(bot_id) and time.time() < limit:
        time.sleep(0.05)
    for item in bot.get("channels", []):
        channels.close(item["id"])
    from .browser import browsers
    browsers.close(bot_id)
    bots.remove(bot_id)
    bus.emit("chats")
    bus.emit("tasks")


def square(upload, name):
    source = paths.inside(paths.UPLOADS, Path(upload).name)
    with Image.open(source) as image:
        image = ImageOps.fit(ImageOps.exif_transpose(image).convert("RGB"), (512, 512))
        target = paths.MEDIA / f"{name}-{int(time.time())}.png"
        image.save(target)
    source.unlink()
    return target.name


@action("bot.avatar")
def bot_avatar(bot_id, upload=""):
    bot = bots.get(bot_id)
    if bot.get("avatar"):
        (paths.MEDIA / Path(bot["avatar"]).name).unlink(missing_ok=True)
    return bots.update(bot_id, {"avatar": square(upload, f"avatar-{bot_id}") if upload else ""})


@action("user.avatar")
def user_avatar(upload=""):
    old = settings.get("user_avatar")
    if old:
        (paths.MEDIA / Path(old).name).unlink(missing_ok=True)
    settings.set("user_avatar", square(upload, "me") if upload else "")
    bus.emit("settings", settings=public_settings())


@action("bot.export")
def bot_export(bot_id, with_brain=False):
    return save_export(f"{bots.get(bot_id)['name']}.atlasbot", bots.export(bot_id, bool(with_brain)))


@action("bot.import")
def bot_import(upload):
    return bots.load(take(upload))


def take(upload):
    source = paths.inside(paths.UPLOADS, Path(upload).name)
    data = source.read_bytes()
    source.unlink()
    return data


def save_export(name, data):
    folder = system.downloads()
    folder.mkdir(parents=True, exist_ok=True)
    stem, _, ending = name.rpartition(".")
    target = paths.unique(folder / f"{paths.safe_name(stem, 'atlas')}.{ending}")
    target.write_bytes(data)
    return {"path": str(target)}


@action("app.connect")
def app_connect(bot_id, app, values):
    return bool(connectors.connect(bot_id, app, values))


@action("app.remove")
def app_remove(bot_id, id):
    mcp.servers.close(id)
    bots.drop_part(bot_id, "apps", id)


@action("account.save")
def account_save(bot_id, name, user, url="", password="", id=""):
    if not name.strip() or not user.strip():
        raise ValueError("Give the name of the service and the user name")
    url = url.strip()
    if url and not re.match(r"https?://", url):
        url = "https://" + url
    item = {"name": name.strip()[:60], "user": user.strip()[:200], "url": url}
    if id:
        item["id"] = id
    return bots.add_part(bot_id, "accounts", item, {"password": password} if password else None)


@action("account.remove")
def account_remove(bot_id, id):
    bots.drop_part(bot_id, "accounts", id)


@action("account.open")
def account_open(bot_id, url):
    from .browser import browsers
    browsers.get(bot_id, browsers.audio.get(bot_id)).open(url)


@action("channel.add")
def channel_add(bot_id, kind, values):
    return channels.add(bot_id, kind, values)


@action("channel.calls")
def channel_calls(bot_id, id, on, values=None):
    channels.let_call(bot_id, id, on, values or {})


@action("channel.trust")
def channel_trust(bot_id, id, values):
    return channels.trust(bot_id, id, values)


@action("channel.remove")
def channel_remove(bot_id, id):
    channels.close(id)
    marks.set(f"people:{id}", None)
    marks.set(f"files:{id}", None)
    marks.set(f"met:{id}", None)
    bots.drop_part(bot_id, "channels", id)


@action("browser.open")
def browser_doors():
    from .browser import TITLES, doors
    return [TITLES[name] for name, _ in doors()]


@action("briefing.set")
def briefing_set(kind, id, on=True, startup=False, voice=False, wish=""):
    return briefing.change(kind, id, bool(on), startup, voice, wish)


@action("briefing.now")
def briefing_now(aloud=False):
    return briefing.start(bool(aloud))


@action("groups")
def groups_view():
    return groups.listing()


@action("group.create")
def group_create(name, members, about="", team=False):
    return groups.create(name, members, about, team)


@action("group.update")
def group_update(group_id, **changes):
    return groups.update(group_id, {key: value for key, value in changes.items() if key in ("name", "members", "about", "parallel", "team", "roles")})


@action("group.delete")
def group_delete(group_id):
    groups.remove(group_id)


@action("routine.save")
def routine_save(bot_id, title, instructions, plan, id=None, enabled=True):
    return routines.save(bot_id, title, instructions, plan, id or None, enabled)


@action("routine.toggle")
def routine_toggle(id, enabled):
    routines.toggle(id, enabled)


@action("routine.remove")
def routine_remove(id):
    routines.remove(id)


@action("routine.run")
def routine_run(id):
    item = store.get("routines", id)
    if not item:
        raise ValueError("This routine does not exist anymore")
    return routines.run(item)


@action("routines")
def routine_list():
    return store.all("routines")


@action("tasks")
def tasks_view():
    return task_list()


@action("chats")
def chats_view():
    return chat_list()


@action("bots")
def bots_view():
    return bots.listing()


@action("task.start")
def task_start(bot_id, title, instructions, minutes=0):
    if not instructions.strip():
        raise ValueError("Describe the task")
    return tasks.start(bots.get(bot_id), title.strip() or instructions[:60], instructions.strip(), until=time.time() + int(minutes) * 60 if minutes else 0)


@action("task.stop")
def task_stop(id):
    tasks.stop(task_id=id)


@action("task.resume")
def task_resume(id):
    return tasks.resume(id)


@action("task.remove")
def task_remove(id):
    task = store.get("tasks", id)
    if task and task["state"] in ("running", "waiting"):
        raise ValueError("Stop the task first")
    store.delete("tasks", "id=?", (id,))
    steps.forget(id)
    bus.emit("tasks")


@action("undo.list")
def undo_list(turn=""):
    return [undo.view(change) for change in (undo.of_turn(turn) if turn else undo.latest())]


@action("undo.back")
def undo_back(turn="", id="", force=False):
    change = store.get("changes", id) if id else None
    return undo.back_all(undo.of_turn(turn) if turn else [change] if change else [], bool(force))


@action("undo.compare")
def undo_compare(turn):
    return undo.compare(turn)


@action("undo.part")
def undo_part(turn, path, number, mark):
    return undo.part(turn, path, number, mark)


@action("undo.again")
def undo_again(token):
    undo.again(token)


@action("brain.notes")
def brain_notes(key):
    place = brain.open_brain(key)
    return {"key": key, "name": place.name, "sections": place.all_sections(), "own": [name for name in place.all_sections() if name not in place.sections], "notes": place.view(), "folder": str(place.folder), **({"lab": True, "editable": lab.writable(place.bot)} if key.startswith("lab:") else {})}


@action("brain.search")
def brain_search(key, text):
    place = brain.open_brain(key)
    wanted = text.strip().lower()
    exact = [note["id"] for note in place.notes() if wanted in note["title"].lower() or wanted in note["body"].lower()]
    return exact + [note["id"] for note in place.search(text, 20) if note["id"] not in exact]


@action("brain.save")
def brain_save(key, section, title, body, id=None, upload="", plain=False):
    return brain.open_brain(key).save(section, title, body, id or None, by="user", new=True, image=take(upload) if upload else b"" if plain else None)


@action("brain.separate")
def brain_separate(bot_id):
    return brain.separate(bot_id)


@action("brain.join")
def brain_join(chat_id):
    chat = store.get("chats", chat_id)
    if not chat:
        raise ValueError("This chat does not exist anymore")
    return brain.join(chat)


@action("brain.delete")
def brain_delete(key, id):
    brain.open_brain(key).delete(id)


@action("brain.export")
def brain_export(key):
    place = brain.open_brain(key)
    return save_export(f"{place.name}-second-brain.atlasbrain", place.pack(True))


@action("brain.import")
def brain_import(key, upload, replace=False):
    return brain.open_brain(key).unpack(take(upload), bool(replace))


@action("brain.backup")
def brain_backup(key):
    return brain.backup(brain.open_brain(key))


@action("brain.backups")
def brain_backups(key):
    return brain.backups(brain.open_brain(key))


@action("brain.restore")
def brain_restore(key, name):
    return brain.restore(brain.open_brain(key), name)


@action("skill.look")
def skill_look(address="", upload=""):
    if upload:
        source = paths.inside(paths.UPLOADS, Path(upload).name)
        try:
            return skills.keep(skills.gather(skills.folder(source), "a file on this computer"))
        finally:
            source.unlink(missing_ok=True)
    return skills.keep(*skills.fetch(address))


@action("skill.add")
def skill_add(token, number, key):
    return skills.add(token, number, key)


@action("skill.history")
def skill_history(key, title):
    return skills.history(key, title)


@action("skill.back")
def skill_back(key, title, number):
    skills.back(key, title, number)


@action("model.recommend")
def model_recommend():
    return hub.recommend()


@action("model.search")
def model_search(text="", sort="trending", limit=40):
    return hub.search(text, sort, min(200, int(limit)))


@action("model.detail")
def model_detail(repo):
    return hub.detail(repo)


@action("model.download")
def model_download(repo, group):
    return hub.download(repo, group).view()


@action("model.check")
def model_check():
    return hub.check_updates()


@action("model.update")
def model_update(id):
    return hub.update(id).view()


@action("engine.update")
def engine_update(latest=True):
    return runtime.renew_engine(bool(latest)).view()


@action("updates")
def updates_view():
    return updates.view()


@action("updates.check")
def updates_check():
    return updates.check()


@action("updates.install")
def updates_install(id):
    return updates.install(id).view()


@action("model.default")
def model_default(id):
    settings.set("default_model", id)
    engine.warm(id)
    bus.emit("models")


@action("model.remove")
def model_remove(id):
    job = jobs.jobs.items.get(f"model:{id}")
    if job and job.state == "running":
        raise ValueError("Stop the download of this model first")
    if engine.model == id and not engine.unload():
        raise ValueError("This model is working at the moment")
    if job:
        jobs.jobs.remove(job.key)
    hub.remove(id)


@action("model.local")
def model_local(path):
    job_needed = not runtime.llama_installed()
    model = hub.add_local(path)
    if job_needed:
        jobs.jobs.start("engine", "Engine", runtime.ensure_llama)
    return model


@action("model.found")
def model_found(again=False):
    return found.look(bool(again))


@action("model.use")
def model_use(id):
    return found.use(id)


@action("model.external")
def model_external(name, url, key="", model="", vision=False):
    if not name.strip():
        raise ValueError("Give the engine a name")
    return hub.add_external(name.strip(), url.strip(), key.strip(), model.strip(), bool(vision))


@action("online")
def online_view():
    return online.shelf.view()


@action("online.models")
def online_models(provider, key=""):
    return online.shelf.offered(provider, key)


@action("online.add")
def online_add(provider, model):
    return online.shelf.add(provider, model)


@action("online.window")
def online_window(id, size):
    online.shelf.window(id, size)


@action("online.forget")
def online_forget(provider):
    online.shelf.forget(provider)


@action("model.unload")
def model_unload():
    return engine.unload()


@action("models")
def models_view():
    return {"models": online.listing(), "studio": studio.view(), "default": settings.get("default_model"), "engine": runtime.engine_view()}


@action("studio.install")
def studio_install(id):
    return studio.install(id).view()


@action("studio.use")
def studio_use(id):
    studio.use(id)


@action("studio.remove")
def studio_remove(id):
    studio.remove(id)


@action("job.stop")
def job_stop(key):
    jobs.jobs.stop(key)


@action("job.again")
def job_again(key):
    return jobs.jobs.again(key).view()


@action("job.remove")
def job_remove(key):
    jobs.jobs.remove(key)


@action("today")
def today():
    return agenda.today()


@action("hardware")
def hardware_view():
    parts = {}
    if engine.alive():
        try:
            parts = {name: int(size) * 1024 for name, size in re.findall(r"(?m)^(Rss\w+):\s+(\d+) kB", Path(f"/proc/{engine.process.pid}/status").read_text())}
        except (OSError, AttributeError):
            pass
    own = parts.get("RssAnon", 0) + parts.get("RssShmem", 0)
    return {**hardware.snapshot(paths.DATA), "power": power.shown.read(), "engine": engine.view(), "engine_memory": own, "engine_ready": parts.get("RssFile", 0)}


@action("approval.answer")
def approval_answer(id, answer):
    if answer not in ("once", "chat", "always", "deny"):
        raise ValueError("Unknown answer")
    return approvals.answer(id, answer)


@action("settings.set")
def settings_set(**values):
    if "autostart" in values:
        system.autostart(bool(values["autostart"]))
        settings.set("autostart", bool(values["autostart"]))
    if "plugins" in values:
        settings.set("plugins", bool(values["plugins"]))
        plugins.load()
    kept = {key: value for key, value in values.items() if key in OPEN_SETTINGS}
    if kept:
        settings.update(kept)
    if "speaker" in kept:
        sound.announce()
    if "speech_model" in kept:
        voice.restart()
    if "share" in kept:
        share.follow()
        if share.problem:
            settings.set("share", False)
            raise ValueError(share.problem)
    if kept.get("lab") is False:
        lab.leave()
    if kept.get("wake") and not wake_ready():
        install_wake()
    if "wake" in kept:
        wake.tick()
    if "call_bridge" in kept:
        try:
            lines.tick(True)
        except sound.VoiceError:
            settings.set("call_bridge", False)
            raise
    bus.emit("settings", settings=public_settings())
    return public_settings()


@action("search.page")
def search_page(address=""):
    from .errors import explain, nearby
    from .tools import web
    address = "".join(address.split()).rstrip("/")
    if address and not re.match(r"https?://", address):
        address = ("http://" if nearby("http://" + address) else "https://") + address
    if address:
        try:
            web.own("weather", address)
        except OSError as error:
            raise ValueError(explain(error, address)) from error
    settings.set("search_page", address)
    bus.emit("settings", settings=public_settings())
    return {"address": address}


@action("share")
def share_view():
    share.follow()
    return share.view()


@action("share.key")
def share_key():
    share_secret(True)
    return share.view()


@action("teach.start")
def teach_start(bot_id, website=""):
    return teach.teacher.start(bot_id, website)


@action("teach.finish")
def teach_finish():
    return teach.teacher.finish()


@action("teach.cancel")
def teach_cancel():
    teach.teacher.cancel()


@action("teach.save")
def teach_save(bot_id, title, steps, when="", now=False):
    title = teach.save(bot_id, title, steps, when)
    if now:
        return tasks.start(bots.get(bot_id), title, f"Do the task '{title}' now, the way your user showed you. You find the steps in your Second Brain under Skills with recall.")
    return True


@action("quick")
def quick_view():
    return {"possible": shortcut.possible(), "command": shortcut.command(), "wake": wake.view(), "window": system.window is not None}


@action("quick.keys")
def quick_keys(on=True, keys=""):
    keys = keys or settings.get("quick_keys")
    if on:
        shortcut.put(keys)
        settings.set("quick_keys", keys)
    else:
        shortcut.drop()
    settings.set("quick", bool(on))
    bus.emit("settings", settings=public_settings())


@action("quick.open")
def quick_open():
    if not system.window:
        raise ValueError("The quick bar needs the ATLAS window. ATLAS is running in the web browser at the moment")
    system.window.bar()


@action("quick.ask")
def quick_ask(bot_id, text="", look=False):
    return quick.ask(bot_id, text, bool(look))


@action("quick.bot")
def quick_chosen():
    return quick.chosen()["id"]


@action("quick.put")
def quick_put(text):
    quick.put(text)


@action("quick.hide")
def quick_hide():
    if system.window:
        system.window.bar_hide()


@action("quick.size")
def quick_size(height):
    if system.window:
        system.window.bar_size(int(height))


@action("quick.show")
def quick_show(chat_id=""):
    if system.window:
        system.window.bar_hide()
        system.window.show()
    if chat_id:
        bus.emit("goto", chat_id=chat_id)


@action("usage")
def usage(days=30):
    return store.usage(int(days))


@action("voice.pack")
def voice_pack(id, on=True):
    if id not in speech.PACKS:
        raise ValueError("This voice pack is not known")
    if on:
        return speech.add_pack(id).view()
    speech.remove_pack(id)


@action("voice.install")
def voice_install():
    return speech.install().view()


@action("voice.status")
def voice_status():
    return speech.status()


@action("voice.microphones")
def voice_microphones():
    return sound.microphones()


@action("voice.speakers")
def voice_speakers():
    return sound.speakers()


@action("voice.try")
def voice_try(id, speed=1.0):
    if id not in [item["id"] for item in speech.voices()]:
        raise ValueError("This voice is not known")
    voice.sample(id, float(speed))


@action("dictation.start")
def dictation_start():
    dictation.start()


@action("dictation.stop")
def dictation_stop(use=True):
    return dictation.stop(bool(use))


@action("call.start")
def call_start(chat_id, elsewhere=False):
    return calls.start(chat_id, device=lines.device(""), place="another app") if elsewhere else calls.start(chat_id)


@action("call.end")
def call_end():
    calls.end()


@action("call.plug")
def call_plug(app):
    calls.plug(app)


@action("appcalls.add")
def app_calls_add(app, bot_id, caller):
    pickup.add(app, bots.get(bot_id)["id"], caller)


@action("appcalls.remove")
def app_calls_remove(id):
    pickup.remove(id)


@action("appcalls.apps")
def app_calls_apps():
    from .desktop import applications
    return [item["name"] for item in applications()]


@action("bridge.back")
def bridge_back():
    lines.give_back()


@action("bridge.test")
def bridge_test():
    return lines.trial()


@action("call.mute")
def call_mute(on):
    calls.mute(on)


@action("call.answer")
def call_answer(id, accept):
    calls.answer(id, bool(accept))


@action("plugin.import")
def plugin_import(upload):
    return plugins.install(take(upload))


@action("plugin.fetch")
def plugin_fetch(url):
    return plugins.fetch(url)


@action("plugin.enable")
def plugin_enable(id, on):
    plugins.enable(id, bool(on))


@action("plugin.remove")
def plugin_remove(id):
    plugins.remove(id)


@action("plugins")
def plugin_list():
    return plugins.view()


@action("open")
def open_file(path, folder=False):
    target = Path(path).expanduser()
    if not target.exists():
        raise ValueError("This file does not exist anymore")
    if folder and target.is_file():
        target = target.parent
    if target.is_file() and os.access(target, os.X_OK):
        target = target.parent
    system.launch(target)


@action("document.preview")
def document_preview(path, first=1, count=1, wide=900):
    target = Path(path)
    if not target.is_file():
        raise ValueError("This file does not exist anymore")
    return preview.show(target, first, min(6, int(count)), max(200, min(1600, int(wide))))


@action("folders")
def folders_view(path=""):
    folder = Path(os.path.normpath(Path(path or "~").expanduser()))
    while not folder.is_dir():
        folder = folder.parent
    try:
        inside = sorted((item.name for item in folder.iterdir() if item.is_dir() and not item.name.startswith(".")), key=str.lower)
    except OSError:
        inside = []
    return {"path": str(folder), "parent": str(folder.parent) if folder != folder.parent else "", "folders": inside[:500]}


@action("library")
def library_view():
    return library.view()


@action("library.add")
def library_add(path):
    library.add(path)


@action("library.remove")
def library_remove(path):
    library.remove(path)


@action("library.check")
def library_check():
    library.start()


@action("library.problems")
def library_problems():
    return library.problems()


@action("library.search")
def library_search(text):
    return library.search(text, most=12, size=20000)


@action("link")
def open_link(url):
    if not re.match(r"(https?|mailto):", url):
        raise ValueError("Only web addresses can be opened")
    system.launch(url)


@action("desktop.allow")
def desktop_allow():
    from .desktop import desktop
    desktop.release()
    settings.set("desktop", True)
    try:
        desktop.shot()
    except Exception:
        settings.set("desktop", False)
        raise
    bus.emit("settings", settings=public_settings())
    return True


@action("desktop.forbid")
def desktop_forbid():
    from .desktop import desktop
    settings.update({"desktop": False, "desktop_token": ""})
    journal.background(desktop.release, name="desktop-release")
    bus.emit("settings", settings=public_settings())
    return True


@action("log")
def log_view(problems=False):
    return journal.read(bool(problems))


@action("notice")
def notice_view():
    found, system.notice = system.notice, {}
    return found


@action("network")
def network_view():
    ready = {"models": any(model["kind"] == "local" for model in store.all("models")), "voice": speech.status()["ready"], "wake": wake_ready(), "studio": any(item["ready"] for item in studio.view())}
    found = network.view()
    return {**found, "features": [{**item, "ready": ready.get(item.get("ready"))} for item in found["features"]]}


@action("window.close")
def window_close(keep=False):
    system.close(bool(keep))


@action("window.restart")
def window_restart():
    system.restart()


@optional("lab")
def lab_view():
    return lab.view()


@optional("lab.create")
def lab_create(name, address=""):
    return lab.create(name, address)


@optional("lab.join")
def lab_join(code):
    return lab.join(code)


@optional("lab.accept")
def lab_accept(id, answer):
    lab.accept(id, answer)


@optional("lab.say")
def lab_say(text):
    lab.say(text)


@optional("lab.bot")
def lab_bot(bot_id="", name="", persona="", bio="", colour="", memories="", upload=""):
    return lab.add_bot(bot_id, name, persona, bio, colour, memories, take(upload) if upload else None)


@optional("lab.edit")
def lab_edit(id, name, bio="", persona="", colour=""):
    lab.edit_bot(id, name, bio, persona, colour)


@optional("lab.allow")
def lab_allow(rights, person=""):
    lab.allow(rights, person)


@optional("lab.forget")
def lab_forget():
    lab.forget()


@optional("lab.drop")
def lab_drop(id):
    lab.drop_bot(id)


@optional("lab.leave")
def lab_leave():
    lab.leave()


@action("support")
def support_view():
    return support.view()


@action("support.ask")
def support_ask(text):
    support.ask(text)
    return {"ok": True}


@action("support.stop")
def support_stop():
    support.stop()


@action("support.clear")
def support_clear():
    support.clear()


@action("support.allow")
def support_allow(key, on):
    support.allow(key, on)
    return support.view()["reads"]


@action("support.read")
def support_read(id):
    return support.read(id)


@action("window.paint")
def window_paint(back, text, line):
    if system.window and all(re.fullmatch(r"#[0-9a-fA-F]{6}", value) for value in (back, text, line)):
        system.window.paint(back, text, line)


@action("seen")
def seen(active):
    system.active = bool(active)
