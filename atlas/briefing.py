import threading
import time
from datetime import date

from . import agent, brain, diary, system
from .bus import bus
from .groups import groups
from .log import background, log, trace
from .store import marks, settings, store
from .tasks import tasks
from .voice import status, voice

GAP = 600


class Briefing:
    def __init__(self):
        self.lock = threading.RLock()
        self.items, self.reading = [], False
        self.fresh, self.last = True, 0

    def plan(self):
        plan = settings.get("briefing") or {}
        return plan if store.get("teams" if plan.get("kind") == "group" else "bots", plan.get("id") or "") else {}

    def mine(self, run):
        plan = self.plan()
        return bool(plan) and plan["id"] == (run.group if plan["kind"] == "group" else "" if run.group else run.bot["id"])

    def change(self, kind, identity, on=True, startup=False, aloud=False, wish=""):
        plan = self.plan()
        if not on:
            if plan.get("id") == identity:
                settings.set("briefing", None)
        else:
            if kind not in ("bot", "group") or not store.get("teams" if kind == "group" else "bots", identity):
                raise ValueError("This does not exist anymore")
            if startup and not (plan.get("id") == identity and plan.get("startup")):
                marks.set("briefed", None)
                self.fresh = False
            settings.set("briefing", {"kind": kind, "id": identity, "startup": bool(startup), "voice": bool(aloud), "wish": str(wish).strip()[:600]})
        from .api import public_settings
        bus.emit("settings", settings=public_settings())
        return self.plan()

    def facts(self, bot, home, team=None, aloud=False, first=True):
        plan, today = self.plan(), date.today().isoformat()
        sign, days = f"{bot['name']}: ", diary.read(home)
        mine = lambda lines: [line for line in lines if not team or line[8:].startswith(sign)]
        last = next((day for day in sorted(days, reverse=True) if day and day < today and mine(days[day])), "")
        started = time.mktime(date.today().timetuple())
        own = store.all("tasks", "bot_id=? and updated>?", (bot["id"], started - 3 * 86400), "updated desc", 60)
        open_tasks = [f"- {task['title']}: {'failed, ' + (task.get('reason') or '') if task['state'] == 'failed' else task.get('activity') or task['state']}" for task in own if task["state"] in ("failed", "waiting", "running")][:8]
        plans = [f"- {time.strftime('%H:%M', time.localtime(item['next_run']))} {item['title']}" for item in store.all("routines", "bot_id=? and enabled=1 and next_run<?", (bot["id"], started + 86400), "next_run")][:12]
        parts = [f"[{time.strftime('%A, %d %B %Y, %H:%M')}. It is time for the daily briefing of your user. ATLAS collected this about you:]"]
        parts.append(f"What you did last, on {date.fromisoformat(last).strftime('%A, %d %B')}{' (yesterday)' if (date.today() - date.fromisoformat(last)).days == 1 else ''}:\n" + "\n".join(mine(days[last])) if last else "There is no earlier work of you in your daily summary.")
        done = mine(days.get(today, []))
        parts += ["Already done today:\n" + "\n".join(done)] if done else []
        parts.append("Your routines for the rest of today:\n" + ("\n".join(plans) or "none"))
        parts.append("Open tasks:\n" + ("\n".join(open_tasks) or "none"))
        if plan.get("wish"):
            parts.append(f"Your user also wants this in the briefing. {'Use your tools for it if needed' if first else 'If somebody above has told it already, leave it out completely. Otherwise use your tools for it if it fits your job in the group'}:\n{plan['wish']}")
        how = "Your answer is read aloud, so use a few natural spoken sentences without lists and markdown" if aloud else "Keep it short and easy to read"
        opening = "Start with one short greeting" if first else "The others were before you, so start without a greeting and never repeat what they said"
        parts.append(f"[Now give your user the briefing{' about your own part' if team else ''}. {how}. {opening}. Say only what is written above or what your tools showed you, and do not check or redo the work above. If there is nothing to tell, say that in one sentence.]")
        return "\n\n".join(parts)

    def start(self, aloud=False):
        plan = self.plan()
        if not plan:
            raise ValueError("Switch on the daily briefing first")
        if not store.all("models"):
            raise ValueError("Download a model first")
        aloud = aloud and status()["ready"]
        title = f"Daily briefing, {time.strftime('%d %B')}"
        for chat in store.all("chats", "bot_id=? and archived=0", (plan["id"],)):
            if chat.get("briefing") and not chat.get("next") and not tasks.running(chat["id"]) and not any(row["role"] == "user" and not row.get("hidden") for row in store.messages(chat["id"])):
                store.change("chats", chat["id"], archived=1)
        if plan["kind"] == "group":
            chat = groups.new_chat(groups.get(plan["id"]), title=title, titled=True, briefing=True)
            groups.brief(chat, lambda bot, home, first: self.facts(bot, home, groups.get(plan["id"]), aloud, first), aloud)
        else:
            bot = store.get("bots", plan["id"])
            chat = tasks.new_chat(bot, title, titled=True, briefing=True)
            tasks.launch(chat, bot, {"role": "user", "hidden": True, "content": self.facts(bot, brain.of_chat(chat), None, aloud)}, "chat", aloud=aloud)
        return chat

    def read(self, run, text):
        if not text.strip() or not status()["ready"]:
            return
        row = next((row for row in reversed(store.messages(run.chat_id)) if row["role"] == "assistant" and row.get("content")), {})
        with self.lock:
            self.items.append((text, run.bot["id"], row.get("id", "")))
            if not self.reading:
                self.reading = True
                background(self.speak, name="briefing")

    def speak(self):
        while True:
            with self.lock:
                if not self.items:
                    self.reading = False
                    return
                text, bot_id, key = self.items.pop(0)
            bot = store.get("bots", bot_id) or {}
            reader = voice.read_aloud(text, bot.get("voice") or settings.get("voice"), float(bot.get("voice_speed") or 1), key)
            while reader.playing:
                time.sleep(0.1)
            if not reader.live:
                with self.lock:
                    self.items.clear()

    def tick(self):
        now, before = time.time(), self.last
        self.last = now
        if before and now - before > GAP:
            self.fresh = True
        plan = settings.get("briefing") or {}
        if not plan.get("startup") or marks.get("briefed") == time.strftime("%Y-%m-%d"):
            return
        if system.locked():
            self.fresh = True
            return
        if not self.fresh or time.localtime(now).tm_hour < 4 or not self.plan() or not store.all("models"):
            return
        self.fresh = False
        marks.set("briefed", time.strftime("%Y-%m-%d"))
        background(self.greet, bool(plan.get("voice")), name="briefing")

    def greet(self, aloud):
        try:
            aloud = aloud and status()["ready"]
            chat = self.start(aloud)
            settings.set("last_chat", chat["id"])
            settings.set("last_bot", chat["bot_id"])
            if not aloud:
                if system.window:
                    system.window.show()
                bus.emit("goto", chat_id=chat["id"])
            log("briefing", "the daily briefing was started")
        except Exception:
            trace("briefing")


briefing = Briefing()
