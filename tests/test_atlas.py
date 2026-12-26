import io
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]
PLACE = Path(tempfile.mkdtemp(prefix="atlas-test-"))
os.environ["ATLAS_DATA"] = str(PLACE / "data")

import stand_in
from PIL import Image
from atlas import agent, api, bots, brain, catalog, channels, desktop, documents, hub, jobs, lab, log, main, net, network, paths, permissions, planner, plugins, routines, runtime, sound, steps, tools
from atlas.bus import bus
from atlas.permissions import approvals
from atlas.errors import explain
from atlas.store import JsonFile, Store, loads, settings, store
from atlas.tasks import tasks


def setUpModule():
    main.begin()
    hub.add_external("stand-in", stand_in.start(), model="stand-in")


def tearDownModule():
    main.finish()
    shutil.rmtree(PLACE)


def wait(check, seconds=12):
    limit = time.time() + seconds
    while time.time() < limit:
        if check():
            return True
        time.sleep(0.02)
    return False


def quiet():
    return wait(lambda: not tasks.runs and not tasks.keepers)


class Base(unittest.TestCase):
    def setUp(self):
        quiet()
        stand_in.script.clear()
        self.bot = bots.create("Susan", preset="full")

    def script(self, *steps):
        stand_in.script[:] = steps

    def state(self, task):
        return store.get("tasks", task["id"])["state"]

    def reach(self, task, state, seconds=25):
        self.assertTrue(wait(lambda: self.state(task) == state, seconds), f"{self.state(task)} instead of {state}")
        quiet()


class TaskTests(Base):
    def test_completes_and_reports(self):
        target = PLACE / "a.txt"
        chat = tasks.new_chat(self.bot)
        self.script({"calls": [("write_file", {"path": str(target), "content": "hi"})]}, {"text": "Finished the file."})
        self.reach(tasks.start(self.bot, "Write", "write a.txt", origin=chat["id"]), "completed")
        self.assertEqual(target.read_text(), "hi")
        self.assertTrue(any("Finished" in row["content"] for row in store.messages(chat["id"])))

    def test_stop_and_resume(self):
        self.script({"text": "word " * 200, "slow": 0.02})
        task = tasks.start(self.bot, "Long", "long")
        time.sleep(0.4)
        tasks.stop(task_id=task["id"])
        self.reach(task, "stopped")
        tasks.tick()
        self.assertEqual(self.state(task), "stopped")
        self.script({"text": "Complete."})
        tasks.resume(task["id"])
        self.reach(task, "completed")

    def test_failure_gives_reason_and_recovers(self):
        self.script({"status": 500, "text": "model crashed"})
        task = tasks.start(self.bot, "Fails", "x")
        self.reach(task, "failed")
        self.assertIn("model crashed", store.get("tasks", task["id"])["reason"])
        store.change("tasks", task["id"], retry_at=0)
        tasks.tick()
        self.reach(task, "completed")

    def test_unexpected_end_is_marked_as_failed(self):
        task = tasks.create(self.bot, tasks.new_chat(self.bot)["id"], "Cut", "cut")
        tasks.recover()
        self.assertEqual(self.state(task), "failed")
        self.assertIn("ended unexpectedly", store.get("tasks", task["id"])["reason"])
        store.change("tasks", task["id"], state="completed")

    def test_full_context_continues_in_new_chat(self):
        store.change("models", "engine__stand-in", context=6000)
        self.script(*[{"calls": [("run_command", {"command": f"echo {place} {'y' * 3000}"})]} for place in range(8)], {"text": "Handover"}, {"text": "Finished."})
        task = tasks.start(self.bot, "Big", "big job")
        self.reach(task, "completed")
        store.change("models", "engine__stand-in", context=32768)
        self.assertNotEqual(store.get("tasks", task["id"])["chat_id"], task["chat_id"])
        self.assertTrue(brain.of_bot(self.bot["id"]).find("Handover Big"))

    def test_steering(self):
        chat = tasks.new_chat(self.bot)
        self.script({"text": "a " * 40, "slow": 0.02}, {"text": "Going back."})
        tasks.send(chat["id"], "count")
        time.sleep(0.3)
        tasks.send(chat["id"], "go back")
        self.assertTrue(wait(lambda: any("Going back" in row["content"] for row in store.messages(chat["id"]))))


class PermissionTests(Base):
    def ask(self, command, answer):
        asked = []
        handler = lambda event: (asked.append(event["approval"]), approvals.answer(event["approval"]["id"], answer))
        bus.on("approval", handler)
        self.script({"calls": [("run_command", {"command": command})]}, {"text": "ok"})
        task = tasks.start(self.bot, "Ask", "ask")
        self.reach(task, "completed")
        bus.handlers["approval"].remove(handler)
        return asked, [row for row in store.messages(task["chat_id"]) if row["role"] == "tool"][0]

    def test_asks_and_accepts_no(self):
        bots.update(self.bot["id"], {"permissions": permissions.preset("balanced")})
        asked, row = self.ask("echo hi", "deny")
        self.assertEqual(len(asked), 1)
        self.assertFalse(row["ok"])

    def test_dangerous_commands_always_ask(self):
        asked, row = self.ask("sudo rm -rf /nothing", "deny")
        self.assertTrue(asked[0]["forced"])

    def test_payments_are_off(self):
        run = agent.Run(tasks.new_chat(self.bot), self.bot)
        with self.assertRaises(permissions.Denied):
            permissions.require(run, "browser", "Click Buy now", money=True)
        self.assertTrue(permissions.is_payment("Buy now"))
        self.assertTrue(permissions.is_payment("4111 1111 1111 1111"))
        self.assertFalse(permissions.is_payment("Read about frogs"))

    def test_private_files_are_closed(self):
        run = agent.Run(tasks.new_chat(self.bot), self.bot)
        with self.assertRaises(permissions.Denied):
            tools.call(tools.REGISTRY["read_file"], run, {"path": str(PLACE / "data" / "secrets.json")})


class BrainTests(Base):
    def test_memory_off_is_separate(self):
        chat = tasks.new_chat(self.bot, memory=False)
        self.script({"calls": [("remember", {"section": "About you", "title": "Drink", "content": "likes tea"})]}, {"text": "ok"})
        tasks.send(chat["id"], "I like tea")
        self.assertTrue(wait(lambda: brain.of_chat(chat).find("Drink")))
        self.assertIsNone(brain.of_bot(self.bot["id"]).find("Drink"))

    def test_memory_on_again(self):
        home = brain.of_bot(self.bot["id"])
        chat = tasks.new_chat(self.bot, memory=False)
        home.save("Knowledge", "Kettle", "The kettle is red")
        brain.of_chat(chat).save("Knowledge", "Lamp", "The lamp is green")
        brain.of_chat(chat).save("Knowledge", "Kettle", "The kettle is loud")
        self.assertFalse(brain.recall_relevant(brain.of_chat(chat), "kettle red").count("is red"))
        chat = api.ACTIONS["chat.update"](chat_id=chat["id"], memory=True)
        self.assertIn("green", brain.recall_relevant(brain.of_chat(chat), "lamp"))
        other = tasks.new_chat(self.bot)
        self.assertNotIn("green", brain.recall_relevant(brain.of_chat(other), "lamp"))
        self.assertEqual([item["notes"] for item in brain.separate(self.bot["id"])], [2])
        self.assertEqual(brain.join(chat), 2)
        self.assertIn("green", brain.recall_relevant(brain.of_chat(other), "lamp"))
        self.assertEqual(home.find("Kettle")["body"], "The kettle is red\nThe kettle is loud")
        self.assertEqual(brain.separate(self.bot["id"]), [])

    def test_tips_are_shared_without_memory(self):
        found = {"title": "Tea", "user_facts": ["drinks green tea"], "lessons": [], "tips": [{"title": "Rename photos", "text": "Sort them by date first, then rename them in one go."}, {"title": "Ask Susan", "text": "Susan knows how the printer in the hall works."}], "skill": {"title": "", "steps": ""}}
        chat = tasks.new_chat(self.bot, memory=False)
        kept, agent.engine.chat = agent.engine.chat, lambda *values, **named: {"text": json.dumps(found)}
        try:
            store.add_message(chat["id"], {"role": "user", "content": "hello"})
            agent.reflect(agent.Run(chat, self.bot))
        finally:
            agent.engine.chat = kept
        self.assertTrue(brain.shared().find("Rename photos"))
        self.assertIsNone(brain.shared().find("Ask Susan"))
        self.assertIn("green tea", brain.of_chat(chat).find("What I learned about my user")["body"])
        self.assertIsNone(brain.of_bot(self.bot["id"]).find("What I learned about my user"))

    def picture(self, name, colour, size=(300, 200)):
        from PIL import Image, ImageDraw
        path = paths.UPLOADS / name
        image = Image.new("RGB", size, colour)
        ImageDraw.Draw(image).rectangle((20, 20, 120, 120), fill="white")
        image.save(path)
        return path

    def test_pictures_in_notes(self):
        home = brain.of_bot(self.bot["id"])
        key = f"bot:{self.bot['id']}"
        self.picture("mine.png", "red")
        note = api.ACTIONS["brain.save"](key=key, section="Pictures", title="Red app", body="The mail program", upload="mine.png")
        shown = home.picture(home.get(note))
        self.assertTrue(shown.is_file())
        again, other = paths.UPLOADS / "again.jpg", self.picture("other.png", "blue")
        self.picture("again.png", "red").rename(again)
        with Image.open(again) as image:
            image.resize((600, 400)).save(again, "JPEG", quality=70)
        self.assertIn("Red app", agent.user_row(home, "what is this", [again])["extra"])
        self.assertNotIn("Red app", agent.user_row(home, "what is this", [other])["extra"])
        self.assertIn("Red app", agent.core_memory(home))
        note = api.ACTIONS["brain.save"](key=key, section="Pictures", title="Red program", body="The mail program", id=note)
        self.assertEqual(home.picture(home.get(note)), shown)
        packed = home.pack()
        home.delete(note)
        self.assertFalse(shown.exists())
        home.unpack(packed)
        self.assertTrue(home.picture(home.find("Red program")).is_file())
        whole = brain.of_bot(bots.load(bots.export(self.bot["id"], True))["id"])
        self.assertTrue(whole.picture(whole.find("Red program")).is_file())
        self.assertNotIn("pictures", " ".join(zipfile.ZipFile(io.BytesIO(bots.export(self.bot["id"]))).namelist()))
        paths.UPLOADS.joinpath("bad.png").write_bytes(b"nothing")
        with self.assertRaises(ValueError):
            api.ACTIONS["brain.save"](key=key, section="Pictures", title="Bad", body="", upload="bad.png")
        self.assertIsNone(home.find("Bad"))

    def test_bot_keeps_pictures(self):
        model = store.all("models")[0]["id"]
        store.change("models", model, vision=True)
        try:
            chat = tasks.new_chat(self.bot, memory=False)
            run = agent.Run(chat, self.bot)
            first = self.picture("icon.png", "green")
            store.add_message(chat["id"], {"role": "user", "content": "this is my editor", "images": [str(first)]})
            tools.call(tools.REGISTRY["remember_picture"], run, {"title": "Editor", "content": "White square", "right": 500, "bottom": 500})
            from PIL import Image
            with Image.open(run.brain.picture(run.brain.find("Editor"))) as image:
                self.assertEqual(image.size, (150, 100))
            self.assertEqual(len(tools.call(tools.REGISTRY["recall"], run, {"query": "editor"})["images"]), 1)
            self.assertEqual(brain.of_bot(self.bot["id"]).search("editor"), [])
            found = {"title": "Editor", "user_facts": [], "lessons": [], "tips": [], "skill": {"title": "", "steps": ""}, "pictures": [{"number": 1, "title": "Green window", "text": "The editor"}, {"number": 9, "title": "Nothing", "text": "x"}]}
            kept, agent.engine.chat = agent.engine.chat, lambda *values, **named: {"text": json.dumps(found)}
            try:
                agent.reflect(run)
                agent.reflect(run)
            finally:
                agent.engine.chat = kept
            self.assertEqual(sorted(note["title"] for note in run.brain.notes() if note["image"]), ["Editor", "Green window"])
            brain.join(chat)
            home = brain.of_bot(self.bot["id"])
            self.assertTrue(home.picture(home.find("Green window")).is_file())
        finally:
            store.change("models", model, vision=False)

    def test_own_sections(self):
        key = f"bot:{self.bot['id']}"
        api.ACTIONS["brain.save"](key=key, section="Recipes / sweet", title="Cake", body="Two eggs")
        seen = api.ACTIONS["brain.notes"](key=key)
        self.assertEqual(seen["own"], ["Recipes sweet"])
        run = agent.Run(tasks.new_chat(self.bot), self.bot)
        self.assertIn("Recipes sweet", json.dumps(tools.REGISTRY["remember"].schema(run)))
        tools.call(tools.REGISTRY["remember"], run, {"section": "recipes sweet", "title": "Pie", "content": "Three apples"})
        self.assertEqual(run.brain.find("Pie")["section"], "Recipes sweet")
        tools.call(tools.REGISTRY["remember"], run, {"section": "Nonsense", "title": "Else", "content": "Something"})
        self.assertEqual(run.brain.find("Else")["section"], "Knowledge")
        self.assertIn("eggs", brain.recall_relevant(run.brain, "cake eggs"))

    def test_bots_cannot_open_other_notes(self):
        other = bots.create("Jonas", preset="full")
        note = brain.of_bot(other["id"]).folder / brain.of_bot(other["id"]).save("Knowledge", "Garden", "The gate code is blue")
        run = agent.Run(tasks.new_chat(self.bot), self.bot)
        for name, values in (("read_file", {"path": str(note)}), ("write_file", {"path": str(note), "content": "x"}), ("list_files", {"path": str(paths.BOTS)}), ("find_files", {"folder": str(paths.DATA), "text": "gate code"}), ("delete_file", {"path": str(note)}), ("run_command", {"command": f"cat '{note}'"}), ("run_command", {"command": "ls", "folder": str(note.parent)})):
            with self.assertRaises(permissions.Denied, msg=name):
                tools.call(tools.REGISTRY[name], run, values)
        self.assertNotIn("gate code", tools.call(tools.REGISTRY["find_files"], run, {"folder": str(PLACE), "text": "gate code"}))
        self.assertEqual(run.brain.search("gate code"), [])
        paths.WORKSPACE.joinpath("a.txt").write_text("free")
        self.assertIn("free", tools.call(tools.REGISTRY["read_file"], run, {"path": str(paths.WORKSPACE / "a.txt")}))

    def test_shared_brain_stays_impersonal(self):
        for text in ("Mail someone@example.com", "Look in /home/somebody/notes", "Ask Susan", "password: abc123"):
            with self.assertRaises(ValueError):
                brain.share("Skills", "Tip", text)
        self.assertTrue(brain.share("Skills", "Rename many files", "Use a loop in the terminal."))

    def test_search_backup_and_import(self):
        home = brain.of_bot(self.bot["id"])
        home.save("Skills", "Brew tea", "Boil water first")
        self.assertEqual(home.search("boiling water")[0]["title"], "Brew tea")
        packed, saved = home.pack(), brain.backup(home)
        home.delete(home.find("Brew tea")["id"])
        home.unpack(packed)
        self.assertTrue(home.find("Brew tea"))
        home.delete(home.find("Brew tea")["id"])
        brain.restore(home, saved)
        self.assertTrue(home.find("Brew tea"))
        with self.assertRaises(ValueError):
            home.get("../../secrets.json")

    def test_exported_bot_has_no_personal_notes(self):
        home = brain.of_bot(self.bot["id"])
        home.save("Skills", "Brew tea", "Boil water")
        home.save("About you", "Drink", "Likes tea")
        copy = brain.of_bot(bots.load(bots.export(self.bot["id"]))["id"])
        self.assertTrue(copy.find("Brew tea"))
        self.assertIsNone(copy.find("Drink"))


class DesktopTests(Base):
    def tearDown(self):
        settings.set("desktop", False)
        desktop.desktop.screen = None

    def test_switched_off(self):
        run = agent.Run(tasks.new_chat(self.bot), self.bot)
        names = lambda: {item.name for item in tools.offered(run)}
        self.assertFalse({"screen_look", "desktop_act"} & names())
        self.assertIn("open_app", names())
        self.assertIn("switched off", agent.system_prompt(run))
        with self.assertRaises(desktop.DesktopError):
            desktop.desktop.shot()
        with self.assertRaises(desktop.DesktopError):
            tools.call(tools.REGISTRY["screen_look"], run, {"mode": "elements"})
        settings.set("desktop", True)
        self.assertTrue({"screen_look", "desktop_act"} <= names())

    def test_a_stop_from_outside_asks_first(self):
        class Screen:
            width, height, position, closed = 100, 100, (0, 0), False

            def place(self, x, y):
                raise desktop.Ended("ended")

            def close(self):
                Screen.closed = True
        settings.set("desktop", True)
        kept = permissions.approvals.ask
        for answer in ("no", "once"):
            asked = []
            desktop.desktop.screen = Screen()
            permissions.approvals.ask = lambda run, group, summary, *rest: asked.append(summary) or answer
            try:
                run = agent.Run(tasks.new_chat(self.bot), self.bot)
                move = lambda: tools.call(tools.REGISTRY["desktop_act"], run, {"action": "move", "x": 500, "y": 500})
                if answer == "no":
                    self.assertRaises(permissions.Denied, move)
                else:
                    self.assertIn("allows it again", move())
            finally:
                permissions.approvals.ask = kept
            self.assertEqual(len(asked), 1)
            self.assertTrue(Screen.closed)
            self.assertIsNone(desktop.desktop.screen)


class RoutineTests(Base):
    def test_routine_from_chat_runs(self):
        self.script({"calls": [("schedule_routine", {"title": "News", "instructions": "send news", "kind": "daily", "time": "7:00"})]}, {"text": "saved"})
        tasks.send(tasks.new_chat(self.bot)["id"], "every day at 7")
        mine = lambda: store.all("routines", "bot_id=?", (self.bot["id"],))
        self.assertTrue(wait(mine))
        quiet()
        routine = mine()[0]
        self.assertEqual(routine["text"], "Every day at 07:00")
        store.change("routines", routine["id"], next_run=time.time() - 1)
        routines.tick()
        self.assertTrue(wait(lambda: any(task.get("routine") == routine["id"] and task["state"] == "completed" for task in store.all("tasks"))))

    def test_times(self):
        start = time.mktime((2026, 1, 30, 12, 0, 0, 0, 0, -1))
        day = lambda plan: time.localtime(routines.following(routines.clean(plan), start))[:5]
        self.assertEqual(day({"kind": "daily", "time": "7:30 pm"}), (2026, 1, 30, 19, 30))
        self.assertEqual(day({"kind": "weekly", "time": "08:00", "days": ["monday"]}), (2026, 2, 2, 8, 0))
        self.assertEqual(day({"kind": "monthly", "time": "08:00", "day": 31}), (2026, 1, 31, 8, 0))


class RecoveryTests(Base):
    def cut(self, state, command, call="call-old"):
        chat = tasks.new_chat(self.bot, kind="task")
        task = tasks.create(self.bot, chat["id"], "Append", "append a line")
        store.add_message(chat["id"], {"role": "user", "content": "append a line"})
        store.add_message(chat["id"], {"role": "assistant", "content": "", "calls": [{"id": call, "name": "run_command", "arguments": json.dumps({"command": command})}]})
        self.summary = self.see(command)
        store.put("steps", {"task_id": task["id"], "state": state, "time": time.time(), "call_id": call, "money": False, "result": "ok" if state == "done" else "", **self.summary})
        tasks.recover()
        return task

    def see(self, command):
        class Seen(Exception):
            pass
        found = {}
        kept = steps.begin

        def spy(run, group, summary, detail="", money=False):
            found.update(group=group, summary=summary, detail=detail)
            raise Seen()
        steps.begin = spy
        try:
            self.script({"calls": [("run_command", {"command": command})]}, {"text": "x"})
            self.reach(tasks.start(self.bot, "Look", "look"), "completed")
        finally:
            steps.begin = kept
        return found

    def told(self, task):
        return "\n".join(str(row.get("content")) for row in store.messages(store.get("tasks", task["id"])["chat_id"]))

    def test_finished_step_is_not_repeated(self):
        target = PLACE / "once.txt"
        target.write_text("line\n")
        command = f"echo line >> {target}"
        task = self.cut("done", command)
        self.script({"calls": [("run_command", {"command": command})]}, {"text": "Everything is there."})
        tasks.resume(task["id"])
        self.reach(task, "completed")
        self.assertEqual(target.read_text(), "line\n")
        self.assertIn("already done", self.told(task))

    def test_unclear_step_is_checked_first(self):
        target = PLACE / "unsure.txt"
        command = f"echo line >> {target}"
        task = self.cut("begun", command)
        self.script({"calls": [("run_command", {"command": command})]}, {"calls": [("run_command", {"command": command})]}, {"text": "Done."})
        tasks.resume(task["id"])
        self.reach(task, "completed")
        self.assertEqual(target.read_text(), "line\n")
        self.assertIn("may have happened or not", self.told(task))

    def test_running_program_is_not_started_twice(self):
        step = {"pid": os.getpid(), "born": steps.born(os.getpid())}
        self.assertTrue(steps.still_running(step))
        self.assertFalse(steps.still_running({**step, "born": "1"}))

    def test_work_without_interruption_may_repeat(self):
        target = PLACE / "twice.txt"
        call = {"calls": [("run_command", {"command": f"echo line >> {target}"})]}
        self.script(call, call, {"text": "Done."})
        self.reach(tasks.start(self.bot, "Twice", "twice"), "completed")
        self.assertEqual(target.read_text(), "line\nline\n")

    def test_damaged_database_is_repaired(self):
        kept, paths.DATA = paths.DATA, PLACE / "repair"
        backups, paths.BACKUPS = paths.BACKUPS, PLACE / "repair/backups"
        try:
            paths.BACKUPS.mkdir(parents=True)
            place = Store()
            place.open()
            place.put("bots", {"id": "old", "name": "Old"})
            place.backup()
            place.close()
            (paths.DATA / "atlas.db").write_bytes(b"broken" * 5000)
            place.open()
            self.assertEqual(place.repaired, "backup")
            self.assertEqual(place.get("bots", "old")["name"], "Old")
            self.assertTrue(list(paths.BACKUPS.glob("damaged-*/atlas.db")))
            place.close()
            file = JsonFile("some.json")
            file.set("one", 1)
            file.set("two", 2)
            file.path.write_text("{broken")
            file.load()
            self.assertTrue(file.repaired)
            self.assertEqual(file.get("one"), 1)
        finally:
            paths.DATA, paths.BACKUPS = kept, backups


class ModelTests(Base):
    def setUp(self):
        super().setUp()
        self.kept = hub.files, net.fetch, runtime.ensure_llama, hub.gguf.inspect, runtime.newest
        self.version = "one"
        self.fail = False
        hub.files = lambda repo: {"quants": [{"id": "Tiny-Q4_K_M.gguf", "quant": "Q4_K_M", "size": 3, "files": [{"file": "Tiny-Q4_K_M.gguf", "size": 3, "sha256": self.version}]}], "vision": {"file": "mmproj-F16.gguf", "size": 4, "sha256": "same"}}
        self.fetched = []

        def fetch(url, target, size=0, sha256="", progress=None, cancel=None):
            self.fetched.append(url)
            if self.fail:
                raise urllib.error.URLError(ConnectionRefusedError())
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(self.version if size == 3 else "eyes")
            return target
        net.fetch = fetch
        runtime.ensure_llama = lambda job: None
        runtime.newest = lambda: runtime.LLAMA[1]
        hub.gguf.inspect = lambda path: {"kind": "model", "layers": 2, "size": 3, "tools": True, "thinking": False, "arch": "tiny", "context": 4096}

    def tearDown(self):
        hub.files, net.fetch, runtime.ensure_llama, hub.gguf.inspect, runtime.newest = self.kept

    def finish(self, job):
        self.assertTrue(wait(lambda: job.state != "running"))
        return job.state

    def test_download_update_and_delete(self):
        key = hub.model_id("maker/Tiny-GGUF", "Tiny-Q4_K_M.gguf")
        self.assertEqual(self.finish(hub.download("maker/Tiny-GGUF", "Tiny-Q4_K_M.gguf")), "done")
        self.assertEqual([item["state"] for item in hub.check_updates()["models"] if item["id"] == key], ["current"])
        self.version = "two"
        self.assertEqual([item["state"] for item in hub.check_updates()["models"] if item["id"] == key], ["new"])
        self.assertEqual(store.get("models", key)["update"], 3)
        self.fetched.clear()
        self.fail = True
        job = hub.update(key)
        self.assertEqual(self.finish(job), "failed")
        self.assertEqual(Path(store.get("models", key)["path"]).read_text(), "one")
        self.assertIn(job.key, loads.everything())
        self.fail = False
        self.assertEqual(self.finish(jobs.jobs.again(job.key)), "done")
        self.assertEqual(Path(store.get("models", key)["path"]).read_text(), "two")
        self.assertTrue(Path(store.get("models", key)["eyes"]).exists())
        self.assertFalse(any("mmproj" in url for url in self.fetched))
        self.assertEqual(store.get("models", key)["update"], 0)
        self.assertNotIn(job.key, loads.everything())
        api.ACTIONS["model.remove"](id=key)
        self.assertFalse((paths.MODELS / key).exists())
        self.assertIsNone(store.get("models", key))

    def test_paused_download_is_known_after_a_restart(self):
        self.fail = True
        job = hub.download("maker/Other-GGUF", "Tiny-Q4_K_M.gguf")
        self.assertEqual(self.finish(job), "failed")
        jobs.jobs.items.clear()
        hub.restore()
        self.assertEqual(jobs.jobs.items[job.key].state, "stopped")
        jobs.jobs.remove(job.key)
        self.assertNotIn(job.key, loads.everything())

    def test_interrupted_swap_heals(self):
        (paths.MODELS / "swap.old").mkdir()
        hub.heal()
        self.assertTrue((paths.MODELS / "swap").is_dir())
        shutil.rmtree(paths.MODELS / "swap")


class ServerTests(unittest.TestCase):
    def call(self, path, data=None, **headers):
        head = {"X-Atlas": "1", "Cookie": f"atlas{main.server.port}={main.server.token}", **{key.replace("_", "-"): value for key, value in headers.items()}}
        request = urllib.request.Request(f"http://127.0.0.1:{main.server.port}{path}", json.dumps(data).encode() if data is not None else None, head)
        try:
            with urllib.request.urlopen(request, timeout=20) as answer:
                return answer.status, answer.read()
        except urllib.error.HTTPError as error:
            return error.code, error.read()

    def test_only_the_window_gets_in(self):
        self.assertEqual(self.call("/api/state", {})[0], 200)
        for headers in ({"Cookie": ""}, {"Host": "example.com"}, {"Origin": "http://example.com"}, {"X_Atlas": ""}):
            self.assertEqual(self.call("/api/state", {}, **headers)[0], 403)

    def test_files_outside_stay_closed(self):
        for path in ("/../atlas/api.py", "/assets/..%2f..%2fatlas/api.py", "/media?path=/etc/passwd"):
            self.assertEqual(self.call(path)[0], 404)

    def test_interface_files_exist(self):
        for path in ("/", "/style.css", "/views.css", "/js/app.js", "/assets/icon.svg"):
            self.assertEqual(self.call(path)[0], 200)


class OtherTests(Base):
    def test_documents(self):
        target = PLACE / "text.docx"
        with zipfile.ZipFile(target, "w") as box:
            box.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Hello</w:t></w:r></w:p></w:body></w:document>')
        self.assertIn("Hello", documents.extract(target))

    def test_plugins_start_switched_off(self):
        target = PLACE / "dice.zip"
        with zipfile.ZipFile(target, "w") as box:
            box.writestr("dice/plugin.json", '{"name": "Dice"}')
            box.writestr("dice/main.py", 'from atlas.tools import tool\n\n\n@tool("roll_dice", "Roll", {})\ndef roll(run):\n    return "4"\n')
        plugins.install(target.read_bytes())
        self.assertNotIn("roll_dice", tools.REGISTRY)
        settings.set("plugins", True)
        plugins.enable("dice", True)
        self.assertIn("roll_dice", tools.REGISTRY)
        plugins.remove("dice")
        self.assertNotIn("roll_dice", tools.REGISTRY)

    def test_lab_is_encrypted_and_needs_consent(self):
        host, guest = lab.Lab(), lab.Lab()
        guest.folder = PLACE / "lab-other"
        host.create("Frogs")
        port, key, secret, places = lab.unpack(host.code)
        guest.join(lab.pack(port, key, secret, ["127.0.0.1"]))
        self.assertTrue(wait(lambda: host.waiting))
        self.assertEqual(guest.role, "asking")
        host.accept(next(iter(host.waiting)), True)
        self.assertTrue(wait(lambda: guest.role == "guest"))
        guest.say("hello")
        self.assertTrue(wait(lambda: any(row["text"] == "hello" for row in host.messages)))
        host.leave()
        self.assertTrue(wait(lambda: not guest.live))
        with self.assertRaises(lab.LabError):
            guest.join(lab.pack(port, key, secret, ["127.0.0.1"]))

    def lab_pair(self):
        host, guest = lab.Lab(), lab.Lab()
        host.folder, guest.folder = PLACE / "lab-host", PLACE / "lab-guest"
        host.create("Frogs")
        self.addCleanup(host.leave)
        self.enter_lab(host, guest)
        return host, guest

    def enter_lab(self, host, guest):
        port, key, secret, places = lab.unpack(host.code)
        guest.join(lab.pack(port, key, secret, ["127.0.0.1"]))
        self.assertTrue(wait(lambda: host.waiting))
        host.accept(next(iter(host.waiting)), True)
        self.assertTrue(wait(lambda: guest.role == "guest" and guest.people))

    def test_lab_second_brains_are_shared_and_personal_bots_stay_untouched(self):
        home = brain.of_bot(self.bot["id"])
        home.save("Knowledge", "Frogs", "Frogs breathe through their skin.")
        home.save("About you", "Secret", "The user likes tea.")
        before = (store.get("bots", self.bot["id"]), home.pack()[-200:], [note["id"] for note in home.notes()])
        host, guest = self.lab_pair()
        theirs = guest.add_bot(self.bot["id"], memories="copy")
        self.assertTrue(wait(lambda: host.count(theirs) == 1))
        self.assertEqual([note["title"] for note in host.brain(theirs).notes()], ["Frogs"])
        mine = host.add_bot(name="Toad", persona="Calm")
        drawing = io.BytesIO()
        Image.new("RGB", (300, 200), "green").save(drawing, "PNG")
        host.brain(mine).save("Ideas", "Pond", "Build a pond.", image=drawing.getvalue())
        self.assertTrue(wait(lambda: mine in guest.bots and guest.count(mine) == 1))
        self.assertTrue(guest.brain(mine).view()[0]["picture"])
        self.assertIn("Note of Toad", guest.recall(theirs, "pond"))
        guest.edit_bot(theirs, "Other name", persona="Loud")
        note = guest.brain(theirs).save("Knowledge", "New", "Written in the lab.")
        self.assertEqual(guest.brain(theirs).get(note)["body"], "Written in the lab.")
        self.assertEqual(before[0], store.get("bots", self.bot["id"]))
        self.assertEqual(before[2], [note["id"] for note in home.notes()])
        copied = guest.brain(mine).pack()
        self.assertEqual(brain.read_pack(copied)[0][1], "Pond")
        self.assertEqual(guest.brain(theirs).unpack(copied, True), 1)
        self.assertTrue(wait(lambda: [note["title"] for note in host.brain(theirs).notes()] == ["Pond"] and guest.count(theirs) == 1))
        host.leave()
        self.assertTrue(wait(lambda: not guest.live))
        self.assertEqual(len(guest.view()["kept"]["bots"]), 2)
        self.assertTrue(guest.brain(mine).pack())
        with self.assertRaises(lab.LabError):
            guest.brain(mine).save("Ideas", "Late", "Too late")
        guest.forget()
        self.assertIsNone(guest.view()["kept"])

    def test_lab_rights_are_checked_by_the_host(self):
        host, guest = self.lab_pair()
        mine, theirs = host.add_bot(name="Toad"), guest.add_bot(name="Newt")
        self.assertTrue(wait(lambda: mine in guest.bots))
        change = lambda: guest.edit_bot(mine, "Changed")
        write = lambda: guest.brain(mine).save("Ideas", "One", "Two")
        for action in (change, write, lambda: guest.drop_bot(mine), lambda: guest.do({"kind": "note.save", "bot": mine, "title": "x", "body": "y", "section": "Ideas", "learned": True})):
            with self.assertRaises(lab.LabError):
                action()
        with self.assertRaises(lab.LabError):
            guest.allow({"bots": True})
        host.allow({"own": True, "bots": True, "brains": False}, guest.id)
        change()
        self.assertEqual(host.bots[mine]["name"], "Changed")
        with self.assertRaises(lab.LabError):
            write()
        host.allow({"own": False, "bots": False, "brains": True})
        write()
        self.assertEqual(host.count(mine), 1)
        for action in (change, lambda: guest.add_bot(name="Another"), lambda: guest.edit_bot(theirs, "Mine")):
            with self.assertRaises(lab.LabError):
                action()
        for path in ("../../escape.md", "/tmp/escape.md", "index.json"):
            with self.assertRaises(lab.LabError):
                guest.do({"kind": "note.delete", "bot": mine, "note_id": path})
        with self.assertRaises(ValueError):
            guest.mirror({"kind": "file", "bot": mine, "path": "../escape.md", "text": "x", "image": "", "data": ""})
        host.edit_bot(theirs, "Renamed by host")
        guest.wire.close()
        self.assertTrue(wait(lambda: not guest.live and not host.guests))
        self.assertTrue(host.view()["bots"][1]["away"])
        self.enter_lab(host, guest)
        self.assertEqual(host.bots[theirs]["owner"], guest.id)
        self.assertTrue(guest.rights(guest.id)["brains"])
        guest.drop_bot(theirs)
        self.assertNotIn(theirs, host.bots)

    def test_lab_bots_learn_from_the_chat(self):
        host, guest = self.lab_pair()
        theirs = guest.add_bot(name="Newt")
        stand_in.notes[:] = [{"section": "Ideas", "title": "Night pond", "text": "Lights around the pond help at night."}]
        self.addCleanup(stand_in.notes.clear)
        pause, lab.PAUSE = lab.PAUSE, 0.2
        self.addCleanup(setattr, lab, "PAUSE", pause)
        self.script({"text": "Put lights around the pond."})
        host.say("Newt, any idea for the pond?")
        self.assertTrue(wait(lambda: any(row["bot"] == theirs for row in host.messages)))
        self.assertTrue(wait(lambda: host.count(theirs) == 1))
        self.assertEqual(host.brain(theirs).notes()[0]["by"], "Newt")
        self.assertTrue(wait(lambda: not guest.learning))
        self.assertEqual(host.count(theirs), 1)

    def test_lab_has_to_be_switched_on(self):
        self.assertFalse(settings.get("lab"))
        with self.assertRaises(ValueError):
            api.ACTIONS["lab.create"](name="Frogs")
        api.ACTIONS["settings.set"](lab=True)
        self.assertIsNotNone(api.ACTIONS["lab"]())
        api.ACTIONS["settings.set"](lab=False)

    def test_every_app_has_an_icon(self):
        listed = (paths.UI / "js" / "core.js").read_text().split('new Set("')[1].split('"')[0].split()
        for item in listed:
            self.assertTrue((paths.UI / "icons" / f"{item}.svg").is_file(), item)
        for item in catalog.APPS + channels.KINDS:
            self.assertIn(item["id"], listed)

    def test_missing_speaker_falls_back(self):
        kept, sound.speakers = sound.speakers, lambda: [{"id": "desk", "name": "Desk"}]
        try:
            settings.set("speaker", "desk")
            self.assertEqual(sound.chosen("speaker"), "desk")
            settings.set("speaker", "unplugged")
            self.assertIsNone(sound.chosen("speaker"))
        finally:
            sound.speakers = kept
            settings.set("speaker", "")

    def test_errors_are_readable(self):
        self.assertIn("disk is full", explain(OSError(28, "No space left on device")))
        self.assertIn("sign-in", explain(urllib.error.HTTPError("https://api.telegram.org/x", 401, "", {}, None)))
        kept, network._state["online"], network._state["checked"] = network._state["online"], False, time.time()
        self.assertIn("offline", explain(urllib.error.URLError(ConnectionRefusedError())))
        network._state["online"] = kept
        self.assertRegex(explain(KeyError("x")), r"number [0-9A-F]{4} under Settings")
        self.assertIn("KeyError", log.read(True))

    def test_log_keeps_no_secrets(self):
        log.log("test", "address https://api.telegram.org/bot123456789:AAabcdefghijklmnopqrstuvwxyz012345/x token=abcdef123456")
        text = log.read()
        self.assertNotIn("AAabcdefghijkl", text)
        self.assertNotIn("abcdef123456", text)

    def test_internet_overview(self):
        view = api.ACTIONS["network"]()
        self.assertEqual({item["need"] for item in view["features"]}, {"never", "once", "always", "network"})

    def test_planner_uses_the_graphics_card(self):
        self.assertIn("does not fit", planner.describe(None))


if __name__ == "__main__":
    unittest.main()
