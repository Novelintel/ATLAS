import re
import shutil
import threading
import time

from . import agent, brain
from .bus import bus
from .library import fold
from .permissions import approvals
from .store import new_id, settings, store

HELLO = r"(?:(?:hey|hi|hello|ok|okay|so|and|now|please|hallo|hola|salut|ciao|also|und|bitte)\W+)*"
JOIN = r"(?:and|und|y|et|e|or|oder|while|then)\b"


class Round:
    def __init__(self, chat_id, queue, text):
        self.chat_id, self.queue, self.text = chat_id, queue, text
        self.rows, self.runs = [], []
        self.brief, self.aloud = None, False


def spots(text, members, mark):
    found = []
    for bot in members:
        name = re.escape(" ".join(fold(bot["name"]).split()))
        match = re.search(rf"(?<![\w@]){mark}{name}(?![\w-])(?!['’]s\b)", text)
        if match:
            found.append((match.start(), match.end(), bot["id"]))
    return sorted(found)


def follows(text, bot):
    name = re.escape(" ".join(fold(bot["name"]).split()))
    return re.search(rf"[.!?;:]\W+{HELLO}{name}(?!['’]s\b)\W+\w|(?:,|\b{JOIN})\s+{name}\s+(?!{JOIN})\w", text)


def addressed(text, members):
    text = " ".join("; ".join(line for line in fold(text).splitlines() if line.strip()).split())
    marked = spots(text, members, "@")
    if marked:
        return [bot for _, _, bot in marked]
    found = spots(text, members, "")
    reach, first = re.match(rf"\W*{HELLO}", text).end(), []
    for start, end, bot in found:
        if not re.fullmatch(r"(?:\W|and|und|y|et|e|with|or)*", text[reach:start]):
            break
        first.append(bot)
        reach = end
    if first:
        later = [(match.start(), bot["id"]) for bot in members if bot["id"] not in first and (match := follows(text, bot))]
        return first + [bot for _, bot in sorted(later)]
    return [bot for _, _, bot in found] or [bot["id"] for bot in members]


class Groups:
    def __init__(self):
        self.lock = threading.RLock()
        self.rounds, self.lines = {}, {}

    def listing(self):
        return store.all("teams")

    def get(self, team_id):
        team = store.get("teams", team_id or "")
        if not team:
            raise ValueError("This group does not exist anymore")
        return team

    def members(self, team):
        return [bot for bot in (store.get("bots", bot_id) for bot_id in team["members"]) if bot]

    def clean(self, values):
        changes = {}
        if "name" in values:
            changes["name"] = " ".join(str(values["name"]).split())[:40]
            if not changes["name"]:
                raise ValueError("Give your group a name")
        if "members" in values:
            changes["members"] = [bot_id for bot_id in dict.fromkeys(values["members"]) if store.get("bots", bot_id)][:12]
            if len(changes["members"]) < 2:
                raise ValueError("A group needs at least two bots")
            names = [fold(bot["name"]) for bot in self.members(changes)]
            if len(set(names)) < len(names):
                raise ValueError("Two bots in this group have the same name. Rename one first, so that you can call each by its name")
        if "about" in values:
            changes["about"] = str(values["about"]).strip()[:600]
        if "parallel" in values:
            changes["parallel"] = bool(values["parallel"])
        return changes

    def create(self, name, members, about=""):
        team = store.put("teams", {"id": new_id(), "about": "", **self.clean({"name": name, "members": members, "about": about})})
        home = brain.of_team(team)
        if settings.get("user_name"):
            home.save("About you", "Our user", f"- Name: {settings.get('user_name')}", quiet=True)
        self.new_chat(team)
        bus.emit("groups")
        return team

    def update(self, team_id, values):
        self.get(team_id)
        team = store.change("teams", team_id, **self.clean(values))
        bus.emit("groups")
        return team

    def new_chat(self, team, **extra):
        chat = store.put("chats", {"bot_id": team["id"], "group": team["id"], "title": "New chat", "archived": 0, "updated": time.time(), "memory": True, "effort": "", "thinking": True, "kind": "group", **extra})
        bus.emit("chats")
        return chat

    def chat_of(self, team_id):
        team = store.get("teams", team_id or "")
        if not team:
            return None
        return next((chat for chat in store.all("chats", "bot_id=? and archived=0", (team_id,), "updated desc") if not chat.get("next")), None) or self.new_chat(team)

    def left(self, bot_id):
        for team in self.listing():
            if bot_id in team["members"]:
                store.change("teams", team["id"], members=[item for item in team["members"] if item != bot_id])
                bus.emit("groups")

    def remove(self, team_id):
        from .tasks import tasks
        team = self.get(team_id)
        mine = [chat for chat in store.all("chats") if chat.get("group") == team_id]
        for chat in mine:
            tasks.stop(chat["id"])
        limit = time.time() + 5
        while any(tasks.running(chat["id"]) for chat in mine) and time.time() < limit:
            time.sleep(0.05)
        store.delete("teams", "id=?", (team_id,))
        if (settings.get("briefing") or {}).get("id") == team_id:
            settings.set("briefing", None)
        for chat in mine:
            store.delete("messages", "chat_id=?", (chat["id"],))
            store.delete("tasks", "chat_id=?", (chat["id"],))
            store.delete("chats", "id=?", (chat["id"],))
            brain.drop_chat(chat)
        for item in store.all("routines"):
            if item.get("group") == team_id:
                store.change("routines", item["id"], group=None)
        folder = brain.TeamBrain(team).folder
        if folder.is_dir():
            brain.backup(brain.TeamBrain(team))
            shutil.rmtree(folder)
        for name in ("groups", "chats", "tasks"):
            bus.emit(name)

    def say(self, chat, text, files=(), hidden=False, lately=None):
        from .tasks import tasks
        members = self.members(self.get(chat["group"]))
        if not members:
            raise ValueError("This group has no bots anymore. Add some in its profile")
        wanted = addressed(text, members)
        home = brain.of_chat(chat)
        row = agent.user_row(home, text, files, hidden, lately)
        if len(wanted) < len(members):
            row["to"] = wanted
        if text and not hidden:
            home.log(f"Message in the group: {' '.join(text.split())[:200]}")
        while True:
            with self.lock:
                turn, run = self.rounds.get(chat["id"]), tasks.running(chat["id"])
                if turn and run and not run.cancel.is_set():
                    waiting = approvals.pending_for(chat["id"])
                    turn.text = text
                    turn.rows.append(row) if run.bot["id"] not in wanted else run.steer(row)
                    turn.queue += [bot_id for bot_id in wanted if bot_id != run.bot["id"] and bot_id not in turn.queue]
                    bus.emit("queued", chat_id=chat["id"], text=text)
                    return run, bool(waiting)
                if not turn and not run:
                    turn = self.rounds[chat["id"]] = Round(chat["id"], list(wanted), text)
                    self.write(chat["id"], [row])
                    return self.next(turn), False
            time.sleep(0.02)

    def brief(self, chat, facts, aloud):
        with self.lock:
            turn = self.rounds[chat["id"]] = Round(chat["id"], [bot["id"] for bot in self.members(self.get(chat["group"]))], "")
            turn.brief, turn.aloud = facts, aloud
            self.next(turn)

    def write(self, chat_id, rows):
        for row in rows:
            bus.emit("message", chat_id=chat_id, message=store.add_message(chat_id, row))

    def moved(self, old, new):
        with self.lock:
            turn = self.rounds.pop(old, None)
            if turn:
                turn.chat_id = new
                self.rounds[new] = turn

    def next(self, turn):
        from .tasks import tasks
        while turn.queue:
            bot, chat = store.get("bots", turn.queue.pop(0)), store.get("chats", turn.chat_id)
            if not bot or not chat:
                continue
            after = [other["name"] for other in (store.get("bots", bot_id) for bot_id in turn.queue) if other]
            said = f"[{bot['name']}, now you answer. " + (f"After you: {', '.join(after)}." if after else "The others are not writing now.")
            if (store.get("teams", chat["group"]) or {}).get("parallel") and not turn.brief:
                said += " You all work at the same time here. If there is something to do, first say in one short sentence which part you take, then start with your tools."
            said += "]"
            own = brain.recall_relevant(brain.of_bot(bot["id"]), turn.text, 2500, bot["id"], common=False) if turn.text else ""
            if turn.brief:
                said += "\n\n" + turn.brief(bot, brain.of_chat(chat, bot["id"]), not turn.runs)
            row = {"role": "user", "hidden": True, "who": bot["id"], "content": said, "extra": f"[Notes from your own Second Brain that may help. Ignore them if they do not fit]\n{own}" if own else ""}
            try:
                run = tasks.fresh(chat, bot, row, "chat", turn=turn, aloud=turn.aloud)
            except ValueError as error:
                self.write(chat["id"], [{"role": "error", "content": str(error), "who": bot["id"]}])
                continue
            turn.runs.append(run)
            return run
        self.rounds.pop(turn.chat_id, None)
        return None

    def over(self, run, state, late):
        from .tasks import tasks
        turn = run.round
        with self.lock:
            if state == "stopped" or tasks.closing:
                turn.queue.clear()
            if late and state != "failed" and run.bot["id"] not in turn.queue:
                turn.queue.insert(0, run.bot["id"])
            self.write(turn.chat_id, late + turn.rows)
            turn.rows = []
            if tasks.closing:
                turn.queue.clear()
            return bool(self.next(turn))

    def hand_over(self, run, text):
        from . import past
        from .tasks import tasks
        chat = store.get("chats", run.chat_id)
        asked = next((row for row in reversed(store.messages(chat["id"])) if row["role"] == "user" and not row.get("hidden") and run.bot["id"] in row.get("to", [run.bot["id"]])), {})
        if text:
            run.add({"role": "assistant", "content": text})
        wish = asked.get("content") or "Look at the attached files"
        others = [bot["name"] for bot in self.members(self.get(run.group)) if bot["id"] != run.bot["id"] and bot["id"] in asked.get("to", [bot["id"]])]
        about = f"[This was written in the group so far]\n{past.told(run, [chat], '', (), 0, 6000)}"
        if others:
            about += f"\n\n[{' and '.join(others)} got the same message and take the other parts at the same time. You are {run.bot['name']}: do only your own part and report only about it]"
        task = tasks.start(run.bot, " ".join(wish.split())[:90], wish, origin=chat["id"], files=[item["path"] for item in asked.get("files") or []], about=about)
        run.add({"role": "note", "content": f"{run.bot['name']} works on this in the background. The result comes here.", "link": task["chat_id"]})

    def blocks(self, other, run):
        if approvals.pending_for(other.chat_id):
            return False
        if not (store.get("teams", run.group) or {}).get("parallel"):
            return True
        kinds = [(store.get("models", each.model) or {}).get("kind") for each in (other, run)]
        return other.model != run.model and "external" not in kinds

    def wait(self, run):
        if run.kind != "task" or not run.group:
            return
        with self.lock:
            line = self.lines.setdefault(run.group, [])
            line.append(run)
        told = False
        while any(self.blocks(other, run) for other in line[:line.index(run)]):
            if not told:
                told = True
                run.show("thinking", "waiting for the other work of the group")
                run.update_task(activity="waiting for the other work of the group")
            run.cancel.wait(0.4)

    def done(self, run):
        with self.lock:
            line = self.lines.get(run.group) or []
            if run in line:
                line.remove(run)

    def rows(self, run, rows):
        names = {bot["id"]: bot["name"] for bot in store.all("bots")}
        found = []
        for row in rows:
            who = row.get("who")
            if row["role"] == "user" and row.get("to") and run.bot["id"] not in row["to"]:
                row = {**row, "content": f"[To {' and '.join(names.get(bot_id, 'someone') for bot_id in row['to'])}]\n{row.get('content') or ''}"}
            elif row["role"] == "note" and who and row.get("link"):
                row = {"role": "user", "hidden": True, "content": f"[ATLAS: {row['content']}]"}
            elif who and who != run.bot["id"]:
                if row["role"] != "assistant" or not row.get("content") and not row.get("files"):
                    continue
                files = f"\n[Files: {', '.join(map(str, row['files']))}]" if row.get("files") else ""
                row = {"role": "user", "hidden": True, "content": f"[{names.get(who, 'A former member')} wrote in the group]\n{row.get('content') or ''}{files}"}
            found.append(row)
        return found

    def prompt(self, run):
        team = store.get("teams", run.group)
        if not team:
            return ""
        others = [bot["name"] + (f" ({bot['bio']})" if bot.get("bio") else "") for bot in self.members(team) if bot["id"] != run.bot["id"]]
        lines = [f"## Your group\nYou are in the group \"{team['name']}\" with {', '.join(others) or 'nobody else'} and your user." + (f" What the group is for: {team['about']}" if team.get("about") else "")]
        if run.kind != "task":
            lines.append(f"You answer one after another in one chat. What others wrote starts with their name in brackets. You are {run.bot['name']}: speak only for yourself, never write for the others and do not put your name in front. Do not repeat what somebody already said or did. Build on it, correct it or add your part. If you have nothing to add, say so in a few words. Your user calls the others by name, you cannot call them.")
        else:
            lines.append("With read_chats you can read what was written in the group." + (" The others may work at the same time. Do only your own part, and look at a shared file again before you change it." if team.get("parallel") else ""))
        lines.append("The group shares one Second Brain. Everyone reads and edits all notes there. Your name is put in front of your notes by itself. Skills and lessons carry no name, because they belong to everyone.")
        return "\n".join(lines)


groups = Groups()
