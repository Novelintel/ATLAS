import threading
import time

from . import agent, brain, diary, steps, tools, undo
from .browser import browsers
from .bus import bus
from .desktop import desktop
from .engine import EngineError, Stopped
from .errors import explain
from .groups import groups
from .log import background, log, trace
from .permissions import approvals
from .store import settings, store

BACKOFF = (10, 30, 60, 180, 600, 1800)


class Tasks:
    def __init__(self):
        self.lock = threading.RLock()
        self.runs = {}
        self.keepers = {}
        self.closing = False
        self.grants = {}

    def create(self, bot, chat_id, title, instructions, background=True, until=0, origin=None, routine=None, part=False):
        task = store.put("tasks", {
            "bot_id": bot["id"], "chat_id": chat_id, "state": "running", "updated": time.time(), "title": " ".join(title.split())[:90], "instructions": instructions, "activity": "starting",
            "started": time.time(), "finished": 0, "reason": "", "background": background, "until": until, "origin": origin, "routine": routine, "tries": 0, "steps": 0, "by_user": False, **({"part": True} if part else {}),
        })
        bus.emit("task", task=task)
        return task

    def update(self, task_id, **changes):
        changes["updated"] = time.time()
        task = store.change("tasks", task_id, **changes)
        if task:
            bus.emit("task", task=task)
        return task

    def moved(self, old, new, run):
        with self.lock:
            if self.runs.get(old) is run:
                del self.runs[old]
            self.runs[new] = run
        groups.moved(old, new)

    def newest(self, chat_id):
        chat = store.get("chats", chat_id)
        seen = set()
        while chat and chat.get("next") and chat["next"] not in seen:
            seen.add(chat["next"])
            following = store.get("chats", chat["next"])
            if not following:
                break
            chat = following
        return chat

    def running(self, chat_id):
        return self.runs.get(chat_id)

    def of_bot(self, bot_id):
        return [run for run in self.runs.values() if run.bot["id"] == bot_id]

    def new_chat(self, bot, title="New chat", kind="chat", **extra):
        chat = store.put("chats", {"bot_id": bot["id"], "title": title, "archived": 0, "updated": time.time(), "memory": True, "effort": bot.get("effort") or "medium", "thinking": True, "kind": kind, **extra})
        bus.emit("chats")
        return chat

    def send(self, chat_id, text, files=(), kind=None, speak=None, hidden=False, on_done=None, extra=""):
        chat = self.newest(chat_id)
        if not chat:
            raise ValueError("This chat does not exist anymore")
        chat_id = chat["id"]
        bot = store.get("bots", chat["bot_id"])
        keeper = self.keepers.pop(chat_id, None)
        if keeper:
            keeper.cancel.set("new message")
        if chat.get("kind") == "group":
            return groups.say(chat, text, files, hidden, lately=self.lately(chat, brain.of_chat(chat), hidden))
        home = brain.of_chat(chat)
        row = agent.user_row(home, text, files, hidden, self.lately(chat, home, hidden), chat["bot_id"])
        if extra:
            row["extra"] += f"\n\n{extra}"
        if text and not hidden:
            home.log(f"{self.source(chat, kind)}: {' '.join(text.split())[:200]}")
        with self.lock:
            run = self.runs.get(chat_id)
            if run and not run.cancel.is_set():
                waiting = approvals.pending_for(chat_id)
                run.steer(row)
                bus.emit("queued", chat_id=chat_id, text=text)
                return run, bool(waiting)
        while self.runs.get(chat_id):
            time.sleep(0.02)
        return self.fresh(chat, bot, row, kind or chat.get("kind") or "chat", speak=speak, on_done=on_done), False

    def fresh(self, chat, bot, row, kind, **more):
        earlier = []
        for task in store.all("tasks", "chat_id=? and bot_id=? and state='failed'", (chat["id"], bot["id"])):
            earlier += steps.load(task["id"])
            self.repair(chat["id"])
            self.update(task["id"], state="stopped", by_user=True, reason="You went on in the chat")
        return self.launch(chat, bot, row, kind, earlier=earlier, **more)

    def source(self, chat, kind=None):
        if kind == "call" or chat.get("kind") == "call":
            return "Said in a call"
        bot = store.get("bots", chat["bot_id"]) or {}
        name = next((item["name"] for item in bot.get("channels", []) if item["id"] == chat.get("channel")), "")
        return f"Message on {name}" if name else "Message in ATLAS"

    def lately(self, chat, home, hidden=False):
        rows = store.messages(chat["id"])
        if hidden or rows and time.time() - rows[-1].get("created", 0) < 1800:
            return None
        return brain.lately(home)

    def launch(self, chat, bot, row=None, kind="chat", task=None, speak=None, on_done=None, earlier=(), turn=None, aloud=False, hold=False):
        run = agent.Run(chat, bot, kind, task, speak)
        run.round, run.aloud, run.hold = turn, aloud, hold
        run.earlier = list(earlier)
        run.granted = self.grants.setdefault(chat["id"], set())
        with self.lock:
            if self.runs.get(chat["id"]):
                raise ValueError("This chat is already busy")
            self.runs[chat["id"]] = run
        if row:
            run.add(row)
        background(self.body, run, on_done, name=f"run-{bot['name']}")
        return run

    def body(self, run, on_done=None):
        state, reason, answer = "completed", "", ""
        run.show("thinking", "")
        try:
            groups.wait(run)
            answer = run.round.stay(run) if run.hold else run.work()
        except Stopped as stop:
            state = "stopped"
            reason = {"closed": "ATLAS was closed", "interrupted": "You interrupted"}.get(str(stop), "You stopped it")
        except EngineError as error:
            state, reason = "failed", str(error)
        except Exception as error:
            trace("run")
            state, reason = "failed", explain(error)
        groups.done(run)
        browsers.rest(run.bot["id"])
        desktop.leave(run)
        live = run.live
        if live and live["text"].strip() and state != "completed":
            run.add({"role": "assistant", "content": live["text"].strip(), "cut": True})
        run.live = None
        self.settle(run, state, reason, answer)
        self.changed(run)
        with self.lock:
            for key in [key for key, value in self.runs.items() if value is run]:
                del self.runs[key]
            late, run.inbox = run.inbox, []
        run.show("idle", "")
        if on_done:
            try:
                on_done(run, state, answer, reason)
            except Exception:
                trace("run")
        if run.aloud and state == "completed":
            from .briefing import briefing
            briefing.read(run, answer)
        if run.round:
            if groups.over(run, state, late, answer):
                return
            late, answer = [], run.round.last if run.round.team else answer
        if late and state != "failed" and not self.closing:
            chat = store.get("chats", run.chat_id)
            for row in late[:-1]:
                store.add_message(run.chat_id, row)
            self.launch(chat, run.bot, late[-1], run.kind, speak=run.speak, on_done=on_done)
            return
        if state == "completed" and not self.closing:
            run.cancel = agent.Cancel()
            self.keepers[run.chat_id] = run
            try:
                team = run.round.runs if run.round else [run]
                if len(answer) + run.used_tools * 100 > 40 or len(team) > 1:
                    agent.reflect(run)
                for each in team:
                    if each.skills:
                        each.cancel = run.cancel
                        agent.improve(each)
            except (Stopped, EngineError):
                pass
            finally:
                if self.keepers.get(run.chat_id) is run:
                    del self.keepers[run.chat_id]

    def changed(self, run):
        found = undo.of_turn(run.turn)
        if found:
            chat = store.get("chats", run.chat_id)
            task = store.get("tasks", run.task_id) if run.task_id else None
            origin = (self.newest((task or {}).get("origin")) or {}).get("id")
            for place in {run.chat_id if chat else None, origin} - {None}:
                row = store.add_message(place, {"role": "changes", "content": "", "turn": run.turn, "count": len(found), **({"who": run.bot["id"]} if run.group else {})})
                bus.emit("message", chat_id=place, message=row)

    def given_up(self, task):
        return not settings.get("auto_resume") or task.get("tries", 0) > len(BACKOFF)

    def settle(self, run, state, reason, answer, last=False):
        task = store.get("tasks", run.task_id) if run.task_id else None
        if state == "failed":
            run.add({"role": "error", "content": reason})
        if not task or state == "completed" and run.round and run.round.team and not last:
            return
        tries = task.get("tries", 0)
        if run.used_tools > 2:
            tries = 0
        changes = {"state": state, "reason": reason, "activity": "", "finished": time.time(), "by_user": state == "stopped", "result": (answer or "")[:1200]}
        if state == "failed":
            changes["tries"] = tries + 1
            changes["retry_at"] = time.time() + BACKOFF[min(tries, len(BACKOFF) - 1)]
        task = self.update(task["id"], **changes)
        try:
            run.progress(True)
            run.brain.log({"completed": f"Completed: {task['title']}", "failed": f"Failed: {task['title']} ({reason})", "stopped": f"Stopped: {task['title']} ({reason})"}[state])
            if state == "completed" and task.get("instructions"):
                run.noted = diary.add(run.brain, task["title"])
            elif state == "failed" and (tries >= len(BACKOFF) or not settings.get("auto_resume")):
                diary.add(run.brain, f"Could not finish: {task['title']} ({reason})")
        except OSError:
            trace("task")
        if state == "completed":
            bus.emit("finished", task=task, bot=run.bot, text=answer, told=run.told)
        elif state == "failed":
            bus.emit("failed", task=task, bot=run.bot, text=reason, told=run.told)
        origin = (self.newest(task.get("origin")) or {}).get("id")
        if origin and state in ("completed", "failed"):
            text = answer if state == "completed" else f"I could not finish it: {reason}"
            row = store.add_message(origin, {"role": "assistant", "content": text, "about": task["title"], "task_id": task["id"], "files": run.files[-12:], **({"who": run.bot["id"]} if run.group else {})})
            bus.emit("message", chat_id=origin, message=row)
            bus.emit("report", chat_id=origin, task=task, text=text, state=state)
        if origin and run.group and run.kind == "task":
            groups.reported(task, answer, state)

    def start(self, bot, title, instructions, until=0, origin=None, routine=None, channel=None, files=(), about="", again=None, part=False):
        source = store.get("chats", origin) if origin else None
        before = store.get("tasks", again) if again else None
        chat = self.newest(before["chat_id"]) if before and before["state"] not in ("running", "waiting") else None
        if chat and self.running(chat["id"]):
            chat = None
        old = bool(chat)
        chat = chat or self.new_chat(bot, title[:60], "task", titled=True, memory=source.get("memory", True) if source else True, watch=bool(source and source.get("watch")), folder=source.get("folder", "") if source else "", brain_id=(source.get("brain_id") or source["id"]) if source else None, model=source.get("model") if source else None, channel=channel, **{key: source[key] for key in ("group", "guest") if source and source.get(key)})
        if old:
            task = self.update(again, state="running", title=" ".join(title.split())[:90], instructions=instructions, activity="starting", started=time.time(), finished=0, reason="", tries=0, by_user=False, origin=origin)
        else:
            task = self.create(bot, chat["id"], title, instructions, True, until, origin, routine, part)
        extra = f"\n\nWork on this until {time.strftime('%A %H:%M', time.localtime(until))}." if until else ""
        row = agent.user_row(brain.of_chat(chat, bot["id"]), instructions + extra, files, lately="", who=bot["id"])
        if about:
            row["extra"] += f"\n\n{about}"
        self.launch(chat, bot, row, "task", task)
        return task

    def stop(self, chat_id=None, task_id=None, reason="stopped"):
        task = store.get("tasks", task_id) if task_id else None
        place, limit = chat_id or (task or {}).get("chat_id"), time.time() + 3
        while place in groups.rounds and not self.runs.get(place) and time.time() < limit:
            time.sleep(0.02)
        run = self.runs.get(place)
        if run:
            run.cancel.set(reason)
            return True
        if task and task["state"] in ("running", "waiting", "failed"):
            self.update(task_id, state="stopped", reason="You stopped it", by_user=True, finished=time.time())
        return False

    def resume(self, task_id, automatic=False):
        with groups.lock, self.lock:
            return self.pick_up(task_id, automatic)

    def pick_up(self, task_id, automatic):
        task = store.get("tasks", task_id)
        if not task or task["state"] in ("running", "waiting", "completed"):
            return task
        chat, bot = store.get("chats", task["chat_id"]), store.get("bots", task["bot_id"])
        if not chat or not bot:
            raise ValueError("The chat of this task was deleted")
        if self.runs.get(chat["id"]) or chat["id"] in groups.rounds:
            raise ValueError("This chat is busy at the moment")
        cause = task.get("reason") or "an interruption"
        known, earlier = steps.summary(task_id)
        self.repair(chat["id"])
        task = self.update(task_id, state="running", activity="picking up where it stopped", reason="", finished=0, tries=task.get("tries", 0) if automatic else 0)
        note = f"Your work was interrupted ({cause}). The steps above are already done. Check the current state shortly and continue until the task is finished: {task.get('instructions') or task['title']}" + (f"\n\n{known}" if known else "")
        store.add_message(chat["id"], {"role": "note", "content": "Resumed automatically" if automatic else "Resumed"})
        if (chat.get("crew") or {}).get("task") == task_id:
            groups.back(chat, task, cause, known, earlier)
            return task
        self.launch(chat, bot, {"role": "user", "content": note, "hidden": True}, "task" if task.get("background") else "chat" if chat.get("kind") == "group" else chat.get("kind") or "chat", task, on_done=self.answerer(chat), earlier=earlier)
        return task

    def answerer(self, chat):
        from .channels import channels
        channel = channels.items.get(chat.get("channel")) if chat.get("kind") == "channel" else None
        return (lambda run, state, answer, reason: channel.finish(run.chat_id, state, answer, reason) if state == "completed" else None) if channel else None

    def repair(self, chat_id):
        rows = store.messages(chat_id)
        answered = {row.get("call_id") for row in rows if row["role"] == "tool"}
        known = {step["call_id"]: step for task in store.all("tasks", "chat_id=?", (chat_id,)) for step in store.all("steps", "task_id=?", (task["id"],)) if step.get("call_id")}
        for row in rows:
            for call in row.get("calls") or []:
                if call["id"] not in answered:
                    step = known.get(call["id"])
                    if step and step["state"] == "done":
                        text = f"This step was finished before the interruption. {step.get('result') or ''}".strip()
                    elif step:
                        text = "Interrupted in the middle, it is unknown whether this step was finished"
                    else:
                        text = "Interrupted before this step did anything"
                    store.add_message(chat_id, {"role": "tool", "call_id": call["id"], "name": call["name"], "ok": bool(step and step["state"] == "done"), "content": text, "label": tools.label(call["name"], {})})

    def replace(self, task, title):
        if task["state"] == "failed" and not task.get("by_user"):
            self.update(task["id"], state="stopped", by_user=True, reason=f"Replaced by the next run of {title}")

    def recover(self):
        steps.clean()
        found = 0
        for task in store.all("tasks", "state in ('running','waiting')"):
            self.update(task["id"], state="failed", reason="ATLAS ended unexpectedly while the task was running", by_user=False, retry_at=time.time() + 8, finished=time.time())
            log("tasks", f"found interrupted task {task['title']}")
            found += 1
        return found

    def tick(self):
        if self.closing or not settings.get("auto_resume"):
            return
        now = time.time()
        for task in store.all("tasks", "state='failed'"):
            if task.get("by_user") or task.get("tries", 0) > len(BACKOFF) or task.get("retry_at", 0) > now or now - task["updated"] > 86400 * 2:
                continue
            if self.runs.get(task["chat_id"]) or task["chat_id"] in groups.rounds:
                continue
            try:
                self.resume(task["id"], automatic=True)
            except ValueError as error:
                self.update(task["id"], tries=99, reason=str(error))

    def close(self):
        self.closing = True
        for run in list(self.runs.values()) + list(self.keepers.values()):
            run.cancel.set("closed")
        limit = time.time() + 5
        while self.runs and time.time() < limit:
            time.sleep(0.05)


tasks = Tasks()
