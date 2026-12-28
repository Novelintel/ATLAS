import time

from . import agent, bots, permissions, system
from .log import trace
from .store import settings, store
from .tasks import tasks

REST = 900


def chosen():
    listing = bots.listing()
    if not listing:
        raise ValueError("Create a bot first")
    for key in ("quick_bot", "last_bot"):
        for bot in listing:
            if bot["id"] == settings.get(key):
                return bot
    return listing[0]


def chat_for(bot):
    for chat in store.all("chats", "bot_id=? and archived=0", (bot["id"],), "updated desc", 30):
        if chat.get("quick") and not chat.get("next") and time.time() - chat["updated"] < REST:
            return chat
    return tasks.new_chat(bot, quick=True)


def ask(bot_id, text, look=False, files=()):
    bot = bots.get(bot_id)
    text = text.strip()
    if not text and not look:
        raise ValueError("Write or say something first")
    if not agent.model_for(bot):
        raise ValueError("Download a model first. You find them in ATLAS under Models")
    extra = ""
    files = list(files)
    if look:
        picture, extra = see(bot)
        files.append(picture)
    settings.set("quick_bot", bot["id"])
    chat = chat_for(bot)
    tasks.send(chat["id"], text or "What do you see on my screen?", files, extra=extra)
    return chat


def put(text):
    from .desktop import desktop
    text = text.strip()
    if not text:
        raise ValueError("There is no text yet")
    if system.window:
        system.window.bar_hide()
        time.sleep(0.4)
    desktop.insert(text)


def see(bot):
    from .desktop import desktop
    if not settings.get("desktop"):
        raise ValueError("Switch on seeing the screen first. You find it in ATLAS under Settings, Safety")
    if permissions.rule(bot, "screen") == "deny":
        raise ValueError(f"{bot['name']} may not see the screen. You can change that under Permissions in the profile")
    if system.window:
        system.window.bar_aside(True)
        time.sleep(0.45)
    try:
        picture = str(desktop.shot())
        try:
            words = desktop.reader().describe("", 60)[:3500]
        except Exception:
            trace("quick")
            words = ""
    finally:
        if system.window:
            system.window.bar_aside(False)
    return picture, "[The picture is the screen of your user at this moment. They are asking about it.]" + (f"\n[Text and buttons of the window in front]\n{words}" if words else "")
