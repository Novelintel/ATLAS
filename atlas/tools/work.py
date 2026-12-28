import time

from .. import routines, steps
from ..bus import bus
from ..channels import channels
from ..events import KINDS
from ..paths import sensitive
from ..permissions import require
from ..store import settings, store
from . import choice, number, tool
from .files import locate, short


def ago(moment):
    seconds = max(0, time.time() - moment)
    for size, name in ((86400, "day"), (3600, "hour"), (60, "minute")):
        if seconds >= size:
            count = int(seconds // size)
            return f"{count} {name}{'s' if count > 1 else ''} ago"
    return "just now"


@tool("start_task", "Start a longer job in the background while you keep talking with your user. The result is reported here automatically. Put everything needed into the instructions, also if you should call or message your user at the end.", {
    "title": "Short title", "instructions": "Complete instructions", "minutes?": number("Only if your user wants you to keep working for a certain time", 1, 2880),
}, None, lambda a: f"starting the task {a.get('title', '')}", lambda run: run.kind != "task")
def start_task(run, title, instructions, minutes=0):
    from ..tasks import tasks
    steps.check(run, "tasks", f"Start the task '{title}'", instructions)
    steps.begin(run, "tasks", f"Start the task '{title}'", instructions)
    task = tasks.start(run.bot, title, instructions, until=time.time() + int(minutes) * 60 if minutes else 0, origin=run.chat_id, channel=run.channel)
    return f"The task is running in the background (id {task['id'][:6]}). You will get the report when it is done. Do not wait for it"


@tool("manage_task", "See or control your background tasks. Use steer to give a running task a correction such as 'go back one step'.", {"action": choice("What to do", "list", "steer", "stop", "resume"), "id?": "First characters of the task id. Leave empty for the newest", "message?": "Text for steer"}, None, lambda a: {"steer": "redirecting a task", "stop": "stopping a task"}.get(a.get("action"), "checking tasks"))
def manage_task(run, action, id="", message=""):
    from ..tasks import tasks
    mine = store.all("tasks", "bot_id=?", (run.bot["id"],), "updated desc", 15)
    mine = [task for task in mine if task["id"] != run.task_id]
    if action == "list":
        return "\n".join(f"{task['id'][:6]} {task['state']}: {task['title']} {('- ' + task['activity']) if task.get('activity') else ''} ({ago(task['started'])})" for task in mine) or "No tasks yet"
    chosen = next((task for task in mine if task["id"].startswith(id) or task["title"].lower() == id.lower()), None) if id else next((task for task in mine if task["state"] in ("running", "waiting")), mine[0] if mine else None)
    if not chosen:
        raise ValueError("There is no such task. Use list to see your tasks")
    if action == "stop":
        tasks.stop(task_id=chosen["id"])
        return f"Stopped {chosen['title']}"
    if action == "resume":
        tasks.resume(chosen["id"])
        return f"Resumed {chosen['title']}"
    if not message:
        raise ValueError("Give the message for the task")
    if chosen["state"] in ("running", "waiting"):
        tasks.send(chosen["chat_id"], message)
        return f"The running task '{chosen['title']}' got your message"
    tasks.send(chosen["chat_id"], message, kind="task")
    return f"The task '{chosen['title']}' was not running and continues now with your message"


@tool("schedule_routine", "Create a routine in your profile that you carry out automatically at certain times or when something happens. For example a new PDF in a folder, a low battery or a connected USB stick are events.", {
    "title": "Short title", "instructions": "What to do each time, complete", "kind": choice("How often. daily is every day of the week. weekly is on the days given in days, also for Monday to Friday. event is whenever something happens", "once", "daily", "weekly", "monthly", "interval", "event"), "time?": "Time like 07:30 for daily, weekly and monthly",
    "days?": {"type": "array", "items": {"type": "string"}, "description": "For weekly: weekdays in English, such as saturday, or monday-friday"}, "day?": number("Day of the month", 1, 31), "minutes?": number("Minutes between runs for interval", 1), "at?": "For once, in the words of your user: friday 18:00, tomorrow 9:00, in 10 minutes, or a date like 2026-01-31 18:00",
    "event?": choice("For kind event: file means a new file arrives in folder, battery means it falls to level, drive means a USB stick is connected, online means the internet is back, start means ATLAS starts", *KINDS), "folder?": "Folder to watch for the event file", "name?": "File names for the event file, such as *.pdf. Empty for every file", "level?": number("Percent for the event battery", 5, 95),
}, "routines", lambda a: f"scheduling {a.get('title', '')}")
def schedule_routine(run, title, instructions, kind, time="", days=None, day=1, minutes=0, at="", event="", folder="", name="", level=20):
    days = [item for item in days or [] if str(item).strip()]
    chosen = routines.weekdays(days) if days and kind not in ("weekly", "event") else []
    if 0 < len(chosen) < 7 and not at:
        if kind == "daily":
            kind = "weekly"
        elif kind == "once" and len(chosen) == 1:
            at = routines.DAYS[chosen[0]]
        else:
            raise ValueError("Weekdays only work with the kind weekly and a time. Use it, or leave days out and tell your user that this routine does not look at weekdays")
    plan = routines.clean({"kind": kind, "time": time, "days": days, "day": day, "minutes": minutes, "at": at, "event": event, "folder": folder, "name": name, "level": level})
    require(run, "routines", f"Add the routine '{title}'", f"{routines.describe(plan)}\n{instructions}")
    item = routines.save(run.bot["id"], title, instructions, plan, channel=run.channel)
    return f"The routine is saved in your profile: {item['text']}{', also on Saturday and Sunday' if plan['kind'] == 'daily' else ''}"


@tool("manage_routines", "List, delete, pause or start your routines.", {"action": choice("What to do", "list", "delete", "pause", "start"), "title?": "Title of the routine"}, "routines", lambda a: "looking at routines")
def manage_routines(run, action, title=""):
    mine = store.all("routines", "bot_id=?", (run.bot["id"],))
    if action == "list":
        return "\n".join(f"{item['title']}: {item['text']}{'' if item['enabled'] else ' (paused)'}" for item in mine) or "No routines yet"
    chosen = next((item for item in mine if item["title"].lower() == title.lower()), None) or next((item for item in mine if title and title.lower() in item["title"].lower()), None)
    if not chosen:
        raise ValueError("No routine with this title")
    require(run, "routines", f"{action.capitalize()} the routine '{chosen['title']}'")
    if action == "delete":
        routines.remove(chosen["id"])
    else:
        routines.toggle(chosen["id"], action == "start")
    return "Done"


@tool("message_user", "Send your user a message or file over one of your messaging apps, for example when a job is done.", {"channel": "Name or id of the messaging app", "text": "Message", "file?": "Path of a file to send"}, "messages", lambda a: f"writing to you on {a.get('channel', 'a messaging app')}", lambda run: bool((store.get("bots", run.bot["id"]) or {}).get("channels")))
def message_user(run, channel, text, file=""):
    bot = store.get("bots", run.bot["id"])
    link = channels.find(bot, channel)
    if not link:
        raise ValueError("Unknown messaging app. Yours: " + ", ".join(item["name"] for item in bot.get("channels", [])))
    target = locate(run, file) if file else None
    if target and not target.is_file():
        raise ValueError("This file does not exist")
    require(run, "messages", f"Send a message on {link.item['name']}", text)
    if target:
        require(run, "files_read", f"Send {short(target)}", forced=sensitive(target))
    link.deliver(text, [str(target)] if target else [])
    run.told = run.told or link.item["id"] == run.channel
    return f"Sent on {link.item['name']}"


@tool("call_user", "Call your user and talk with them live. Without a channel it rings in ATLAS on this computer. With a chat website it starts a real voice call there. On Discord it invites them into a voice channel and talks there. In other messaging apps it sends a voice message.", {"reason": "The first sentences you say when they pick up", "channel?": "Name or id of the messaging app"}, "messages", lambda a: "calling you", lambda run: run.kind != "call")
def call_user(run, reason, channel=""):
    from ..call import calls
    from ..voice import voice
    bot = store.get("bots", run.bot["id"])
    require(run, "messages", f"Call you{' on ' + channel if channel else ''}", reason)
    voice.check()
    task = store.get("tasks", run.task_id) if run.task_id else None
    talk = (task or {}).get("origin")
    if not talk or not store.get("chats", talk):
        from ..tasks import tasks
        talk = tasks.new_chat(bot, f"Call: {reason[:40]}", "chat", titled=True)["id"]
    if not channel or channel.lower() == "atlas":
        return calls.ring(bot, talk, reason, run.cancel)
    link = channels.find(bot, channel)
    if not link:
        raise ValueError("Unknown messaging app. Yours: " + ", ".join(item["name"] for item in bot.get("channels", [])))
    kind = link.item["kind"]
    if kind == "website":
        return link.calls.dial(talk, reason, run.cancel)
    if kind == "discord" and link.owner().get("calls"):
        return link.rooms.ring(talk, reason, run.cancel)
    if kind in ("slack", "email", "matrix"):
        link.deliver(reason)
        return "This app does not offer calls for bots, so you sent the text as a message instead"
    link.deliver("", [str(voice.record(reason, bot.get("voice"), bot.get("voice_speed") or 1))], voice=True)
    if kind == "discord":
        return "You sent a voice message in your own voice, because calls are off for Discord. Tell your user that they can switch them on in your profile under Messaging"
    return f"{link.item['name']} does not offer live calls for bots, so you sent a voice message in your own voice instead"


@tool("join_call", "Connect your voice to a call in any app on this computer, for example Discord or Telegram Desktop. First open the app and choose 'ATLAS call microphone' as its microphone and 'ATLAS call speaker' as its speaker, then use this and join or accept the call there.", {"app": "Name of the app", "first?": "First sentence you say"}, "messages", lambda a: f"joining a call in {a.get('app', 'an app')}", lambda run: run.kind != "call" and bool(settings.get("call_bridge")))
def join_call(run, app, first=""):
    from ..call import calls, lines
    require(run, "messages", f"Talk in a call in {app}", first)
    task = store.get("tasks", run.task_id) if run.task_id else None
    talk = (task or {}).get("origin") or run.chat_id
    calls.start(talk, first, lines.device(), place=app[:40])
    return "Your voice is connected. Everything said in the app reaches you now and the conversation runs by itself"


@tool("show_steps", "Switch on that your user can watch: the file manager and programs open visibly for every step. Use it when they ask to see, follow or be shown what you do. Switch it off when they no longer want it.", {"on": {"type": "boolean", "description": "true to show every step, false to work quickly in the background"}}, None, lambda a: "showing every step" if a.get("on", True) else "working in the background again", lambda run: run.kind != "call")
def show_steps(run, on=True):
    store.change("chats", run.chat_id, watch=bool(on))
    bus.emit("chats")
    if not on:
        return "You work quickly in the background again"
    return "Your user can watch now. Use the file tools instead of the terminal, they open the file manager at the right place by themselves. Start programs with open_app"


@tool("hang_up", "End the live call after your last sentence was spoken.", {}, None, lambda a: "hanging up", lambda run: run.kind == "call")
def hang_up(run):
    from ..call import calls
    if calls.current:
        calls.current.hang_up()
    return "The call ends after your goodbye"


@tool("wait", "Wait for some time, for example until a download is finished.", {"seconds": number("Seconds", 1, 3600)}, None, lambda a: f"waiting {a.get('seconds', '')} seconds")
def wait(run, seconds):
    run.cancel.wait(min(3600, int(seconds)))
    return "Waited"
