import io
import json
import os
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
import unittest.mock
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
from atlas import agent, api, bots, brain, call, catalog, channels, desktop, discord_voice, documents, events, found, hub, jobs, lab, log, main, mcp, net, network, page_calls, paths, permissions, planner, plugins, pronounce, quick, routines, runtime, shortcut, sound, starters, steps, teach, tools, undo, updates, voice, wake, windows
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
        old = store.get("chats", task["chat_id"])
        new = store.get("chats", old["next"])
        self.assertEqual(new["from"], old["id"])
        self.assertEqual(tasks.newest(old["id"])["id"], store.get("tasks", task["id"])["chat_id"])
        self.assertIn("big job", new["goal"])

    def test_new_chat_is_announced_with_its_run(self):
        events = []
        bus.on("continued", events.append)
        bus.on("run", events.append)
        store.change("models", "engine__stand-in", context=6000)
        self.script(*[{"calls": [("run_command", {"command": f"echo {place} {'y' * 3000}"})]} for place in range(6)])
        chat = tasks.new_chat(self.bot, watch=True)
        tasks.send(chat["id"], "keep going")
        self.assertTrue(wait(lambda: any(event["type"] == "continued" for event in events)))
        quiet()
        store.change("models", "engine__stand-in", context=32768)
        place = next(place for place, event in enumerate(events) if event["type"] == "continued")
        moved = events[place]
        self.assertEqual((moved["chat_id"], moved["run"]["chat_id"]), (chat["id"], moved["chat"]["id"]))
        self.assertEqual(events[place + 1]["chat_id"], moved["chat"]["id"])
        self.assertTrue(moved["chat"]["watch"])
        run, _ = tasks.send(chat["id"], "one more")
        self.assertEqual(run.chat_id, tasks.newest(chat["id"])["id"])
        for kind in ("continued", "run"):
            bus.handlers[kind].remove(events.append)

    def test_steering(self):
        chat = tasks.new_chat(self.bot)
        self.script({"text": "a " * 40, "slow": 0.02}, {"text": "Going back."})
        tasks.send(chat["id"], "count")
        time.sleep(0.3)
        tasks.send(chat["id"], "go back")
        self.assertTrue(wait(lambda: any("Going back" in row["content"] for row in store.messages(chat["id"]))))


class ReachTests(Base):
    def setUp(self):
        super().setUp()
        self.item = bots.add_part(self.bot["id"], "channels", {"kind": "discord", "name": "Discord", "code": "atlas-x", "url": "", "owner": "7", "place": "70"}, {"token": "x"})
        self.channel = channels.CLASSES["discord"](self.bot["id"], self.item)
        self.sent = []
        self.channel.deliver = lambda text, files=(), place=None, voice=False: self.sent.append(text)
        self.channel.typing = lambda: None
        channels.channels.items[self.item["id"]] = self.channel

    def tearDown(self):
        channels.channels.items.pop(self.item["id"], None)

    def test_missed_messages_are_answered_once(self):
        from atlas.store import marks
        rows = [{"id": "12", "content": "and the second", "author": {"id": "7"}}, {"id": "11", "content": "the first", "author": {"id": "7"}}, {"id": "13", "content": "stranger", "author": {"id": "8"}}]
        marks.set(f"discord:{self.item['id']}", "10")
        old, net.request = net.request, lambda url, *args, **named: rows if "after=10" in url else []
        try:
            self.script({"text": "Got both."})
            self.channel.missed()
            self.assertTrue(wait(lambda: self.sent == ["Got both."]), self.sent)
            self.channel.missed()
        finally:
            net.request = old
        quiet()
        asked = [row["content"] for chat in store.all("chats", "bot_id=?", (self.bot["id"],)) for row in store.messages(chat["id"]) if row["role"] == "user"]
        self.assertEqual(asked, ["the first\nand the second"])
        self.assertFalse(self.channel.fresh({"id": "12"}))

    def test_background_task_reports_to_the_messenger(self):
        self.script({"calls": [("start_task", {"title": "Count", "instructions": "count files"})]}, {"text": "I am on it."}, {"calls": [("run_command", {"command": "true"})]}, {"text": "Counted, 5 files."})
        self.channel.handle("count my files", [], False)
        self.assertTrue(wait(lambda: any("Counted" in text for text in self.sent) and len(self.sent) > 1), self.sent)
        quiet()
        self.assertEqual(sum("Counted" in text for text in self.sent), 1)

    def test_messages_at_the_same_moment_all_arrive(self):
        self.script({"text": "slow answer " * 12, "slow": 0.02}, {"text": "Second."}, {"text": "Third."}, {"text": "Fourth."})
        threads = [threading.Thread(target=self.channel.handle, args=(f"message {place}", [], False)) for place in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(15)
        quiet()
        chats = store.all("chats", "bot_id=?", (self.bot["id"],))
        self.assertEqual(len(chats), 1)
        self.assertEqual(sorted(row["content"] for row in store.messages(chats[0]["id"]) if row["role"] == "user"), [f"message {place}" for place in range(4)])

    def test_progress_message_does_not_replace_the_report(self):
        self.script({"calls": [("message_user", {"channel": "Discord", "text": "Halfway"})]}, {"calls": [("run_command", {"command": "true"})]}, {"text": "Final result."})
        self.reach(tasks.start(self.bot, "Long", "work", channel=self.item["id"]), "completed")
        self.assertTrue(wait(lambda: self.sent == ["Halfway", "Final result."]), self.sent)
        self.sent.clear()
        self.script({"calls": [("message_user", {"channel": "Discord", "text": "All results"})]}, {"text": "Reported."})
        self.reach(tasks.start(self.bot, "Short", "work", channel=self.item["id"]), "completed")
        time.sleep(0.2)
        self.assertEqual(self.sent, ["All results"])

    def test_failure_is_told_once_and_the_result_follows(self):
        self.script({"status": 500, "text": "broken"})
        task = tasks.start(self.bot, "Shaky", "work", channel=self.item["id"])
        self.reach(task, "failed")
        self.script({"status": 500, "text": "broken"})
        store.change("tasks", task["id"], retry_at=0)
        tasks.tick()
        self.reach(task, "failed")
        self.script({"text": "It worked."})
        store.change("tasks", task["id"], retry_at=0)
        tasks.tick()
        self.reach(task, "completed")
        self.assertTrue(wait(lambda: self.sent[-1:] in (["It worked."], ["All done."])), self.sent)
        self.assertEqual(sum("went wrong" in text for text in self.sent), 1)

    def test_telegram_waits_for_messages_instead_of_asking_nonstop(self):
        item = bots.add_part(self.bot["id"], "channels", {"kind": "telegram", "name": "Telegram", "code": "atlas-y", "url": ""}, {"token": "x"})
        channel, asked = channels.CLASSES["telegram"](self.bot["id"], item), []

        def answer(url, *args, data=None, **named):
            asked.append((url.rsplit("/", 1)[-1], data, named.get("timeout")))
            if url.endswith("getUpdates"):
                channel.live = False
            return {"result": {"username": "fred"} if url.endswith("getMe") else []}
        old, net.request = net.request, answer
        try:
            channel.connect()
        finally:
            net.request = old
        name, values, patience = asked[-1]
        self.assertEqual((name, values["timeout"]), ("getUpdates", 25))
        self.assertGreater(patience, 25)

    def talk(self, kind, events, answers):
        item = bots.add_part(self.bot["id"], "channels", {"kind": kind, "name": kind.capitalize(), "code": "atlas-z", "url": ""}, {"token": "x", "app": "y"})
        channel, sent = channels.CLASSES[kind](self.bot["id"], item), []
        channel.deliver = lambda text, files=(), place=None, voice=False: sent.append(text)
        channel.typing = lambda: None

        class Socket:
            def __init__(self, url):
                self.sock = self

            def settimeout(self, seconds):
                pass

            def fileno(self):
                return -1

            def send(self, text):
                pass

            def close(self):
                pass

            def receive(self):
                if events:
                    return json.dumps(events.pop(0))
                wait(lambda: len(sent) > 1)
                quiet()
                channel.live = False
                raise channels.Closed("end")
        old = net.request, channels.WebSocket
        net.request, channels.WebSocket = answers, Socket
        try:
            with self.assertRaises(channels.Closed):
                channel.connect()
        finally:
            net.request, channels.WebSocket = old
        return sent

    def test_discord_connection(self):
        def message(number, text):
            return {"op": 0, "t": "MESSAGE_CREATE", "d": {"id": number, "content": text, "channel_id": "9", "author": {"id": "7", "username": "sam"}}}
        events = [{"op": 10, "d": {"heartbeat_interval": 40000}}, {"op": 0, "t": "READY", "d": {"user": {"id": "1"}}}, message("21", "atlas-z"), message("22", "hello"), message("22", "hello")]
        sent = self.talk("discord", events, lambda url, *args, **named: {"url": "wss://x"})
        self.assertIn("connected now", sent[0])
        self.assertEqual(sent[1:], ["All done."])

    def test_slack_connection(self):
        def message(moment, text):
            return {"envelope_id": moment, "payload": {"event": {"type": "message", "channel_type": "im", "user": "U7", "text": text, "channel": "D1", "ts": moment}}}
        sent = self.talk("slack", [message("1700.1", "atlas-z"), message("1700.2", "hello"), message("1700.2", "hello")], lambda url, *args, **named: {"ok": True, "url": "wss://x", "user_id": "U1"})
        self.assertIn("connected now", sent[0])
        self.assertEqual(sent[1:], ["All done."])

    def test_unreachable_chat_does_not_block_the_connection(self):
        from atlas.store import marks

        def refuse(*args, **named):
            raise urllib.error.HTTPError("x", 403, "no", {}, None)
        marks.set(f"discord:{self.item['id']}", "10")
        old, net.request = net.request, refuse
        try:
            self.channel.missed()
        finally:
            net.request = old

    def test_everything_is_logged_and_known_elsewhere(self):
        self.channel.handle("water the plants tomorrow", [], False)
        quiet()
        log = brain.lately(brain.of_bot(self.bot["id"]))
        self.assertIn("Message on Discord: water the plants tomorrow", log)
        chat = tasks.new_chat(self.bot)
        tasks.send(chat["id"], "What did I ask before?")
        quiet()
        first = next(row for row in store.messages(chat["id"]) if row["role"] == "user")
        self.assertIn("water the plants tomorrow", first["extra"])
        apart = tasks.new_chat(self.bot, memory=False)
        tasks.send(apart["id"], "And here?")
        quiet()
        self.assertNotIn("water the plants", store.messages(apart["id"])[0]["extra"])

    def test_yes_answers_a_question_of_a_background_task(self):
        bots.update(self.bot["id"], {"permissions": {**self.bot["permissions"], "terminal": "ask"}})
        self.script({"calls": [("run_command", {"command": "true"})]}, {"text": "Allowed and done."})
        task = tasks.start(store.get("bots", self.bot["id"]), "Ask", "run it", channel=self.item["id"])
        self.assertTrue(wait(lambda: approvals.view()))
        self.channel.handle("yes", [], False)
        self.reach(task, "completed")


class WatchTests(Base):
    def go(self, chat, name, **values):
        self.script({"calls": [(name, values)]}, {"text": "Done."})
        tasks.send(chat["id"], "do it")
        quiet()
        return next(row for row in reversed(store.messages(chat["id"])) if row["role"] == "tool")

    def test_move_and_rename(self):
        folder = PLACE / "moving"
        (folder / "sub").mkdir(parents=True)
        (folder / "one.txt").write_text("1")
        (folder / "taken.txt").write_text("2")
        chat = tasks.new_chat(self.bot)
        self.assertTrue(self.go(chat, "move_file", path=str(folder / "one.txt"), to="two.txt")["ok"])
        self.assertTrue((folder / "two.txt").exists())
        refused = self.go(chat, "move_file", path=str(folder / "two.txt"), to="taken.txt")
        self.assertFalse(refused["ok"])
        self.assertEqual((folder / "taken.txt").read_text(), "2")
        self.assertTrue(self.go(chat, "move_file", path=str(folder / "two.txt"), to=str(folder / "sub"))["ok"])
        self.assertTrue((folder / "sub" / "two.txt").exists())
        self.assertFalse(self.go(chat, "move_file", path=str(folder), to=str(folder / "sub"))["ok"])
        self.assertTrue(self.go(chat, "move_file", path=str(folder / "sub"), to="renamed")["ok"])
        self.assertTrue((folder / "renamed" / "two.txt").exists())

    def test_steps_are_only_shown_when_wanted(self):
        from atlas import system
        shown, old, pause = [], (system.reveal, system.launch), agent.Cancel.wait
        agent.Cancel.wait = lambda cancel, seconds=None: False
        system.reveal, system.launch = lambda path: shown.append(Path(path).name), lambda path: shown.append(f"open {Path(path).name}")
        try:
            chat = tasks.new_chat(self.bot)
            (PLACE / "seen.txt").write_text("a")
            self.go(chat, "move_file", path=str(PLACE / "seen.txt"), to="seen2.txt")
            self.assertEqual(shown, [])
            self.go(chat, "show_steps", on=True)
            self.assertTrue(store.get("chats", chat["id"])["watch"])
            self.go(chat, "move_file", path=str(PLACE / "seen2.txt"), to="seen3.txt")
            self.assertEqual(shown, ["seen2.txt", "seen3.txt"])
            self.go(chat, "write_file", path=str(PLACE / "seen3.txt"), content="b")
            self.assertIn("open seen3.txt", shown)
        finally:
            system.reveal, system.launch = old
            agent.Cancel.wait = pause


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
        desktop.desktop.screen = desktop.desktop.user = None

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
                move = lambda: tools.call(tools.REGISTRY["desktop_act"], run, {"action": "hover", "x": 500, "y": 500})
                if answer == "no":
                    self.assertRaises(permissions.Denied, move)
                else:
                    self.assertIn("allows it again", move())
            finally:
                permissions.approvals.ask = kept
                desktop.desktop.leave(run)
            self.assertEqual(len(asked), 1)
            self.assertTrue(Screen.closed)
            self.assertIsNone(desktop.desktop.screen)


class Glass:
    width = height = 1001

    def __init__(self, reacts=True):
        self.position, self.way, self.pressed, self.reacts = (0, 0), [], [], reacts
        self.colour = 0

    def image(self):
        return Image.new("RGB", (60, 60), (self.colour, 0, 0))

    def place(self, x, y):
        self.position = (x, y)
        self.way.append((round(x), round(y)))

    def button(self, name, down):
        self.pressed.append((name, down))
        self.colour += 60 if self.reacts and down else 0

    def key(self, symbol, down):
        self.pressed.append((symbol, down))

    def close(self):
        pass


class Reader:
    def __init__(self, titles):
        self.items = [{"app": app, "title": title, "active": index == 0, "node": title} for index, (app, title) in enumerate(titles)]

    def windows(self):
        return [dict(item) for item in self.items]

    def describe(self, wanted="", limit=0):
        return "Elements"

    def size(self, node):
        return 500, 400


class HandTests(Base):
    def setUp(self):
        super().setUp()
        settings.set("desktop", True)
        self.hand = desktop.desktop
        self.glass = self.hand.screen = Glass()
        self.kept, self.hand.elements = self.hand.elements, Reader([("editor", "Letter"), ("files", "Music")])
        self.run_ = agent.Run(tasks.new_chat(self.bot), self.bot)

    def tearDown(self):
        settings.set("desktop", False)
        self.hand.screen = self.hand.user = None
        self.hand.elements = self.kept

    def act(self, **args):
        return tools.call(tools.REGISTRY["desktop_act"], self.run_, args)

    def test_pointer_takes_the_straight_way_once(self):
        self.act(action="click", x=500, y=500)
        self.assertTrue(all(x == y for x, y in self.glass.way))
        self.assertEqual(self.glass.way, sorted(self.glass.way))
        self.assertLessEqual(len(self.glass.way), 18)
        self.glass.way.clear()
        self.act(action="click", x=500, y=500)
        self.assertEqual(self.glass.way, [(500, 500)])

    def test_says_when_nothing_happened(self):
        self.assertNotIn("Nothing on the screen", self.act(action="click", x=10, y=10))
        self.glass.reacts = False
        self.assertIn("Nothing on the screen changed. If", self.act(action="click", x=10, y=10))
        self.assertIn("Do not try this again", self.act(action="click", x=10, y=10))
        self.assertNotIn("Do not try this again", self.act(action="click", x=90, y=90))

    def test_keys(self):
        ctrl, down, enter = (desktop.KEYS[name] for name in ("ctrl", "down", "enter"))
        self.assertEqual(desktop.combos_of("down, down, enter"), ["down", "down", "enter"])
        self.assertEqual(desktop.combos_of("down down enter"), ["down", "down", "enter"])
        self.assertEqual(desktop.combos_of("Ctrl + Shift + T"), ["Ctrl+Shift+T"])
        self.assertEqual(desktop.combos_of("ctrl+,"), ["ctrl+,"])
        self.assertEqual(desktop.symbols_of("ctrl++"), [ctrl, ord("+")])
        self.assertEqual(desktop.symbols_of("Page_Down"), desktop.symbols_of("pgdn"))
        self.assertRaises(desktop.DesktopError, self.act, action="key", text="down, nonsense")
        self.assertEqual(self.glass.pressed, [])
        self.act(action="key", text="down, enter", amount=2)
        self.assertEqual([symbol for symbol, pressed in self.glass.pressed if pressed], [down, down, enter, enter])
        self.glass.pressed.clear()
        self.act(action="click", x=5, y=5, hold="ctrl")
        self.assertEqual(self.glass.pressed, [(ctrl, True), ("left", True), ("left", False), (ctrl, False)])

    def test_drag_through_points(self):
        self.act(action="drag", x=0, y=0, path="100,0 100,100")
        self.assertIn((100, 0), self.glass.way)
        self.assertEqual(self.glass.way[-1], (100, 100))
        self.assertEqual(self.glass.pressed, [("left", True), ("left", False)])
        self.assertRaises(ValueError, self.act, action="drag", x=1, y=1)

    def test_enlarged_picture_keeps_the_edges(self):
        whole = Image.new("RGB", (1000, 1000), "white")
        whole.paste("red", (200, 300, 210, 310))
        part = desktop.magnified(whole, (205, 305), 100)
        self.assertGreater(part.width, 900)
        self.assertEqual(part.getpixel((68 + round((205 - 155) / 100 * (part.width - 68)), 34 + round((305 - 255) / 100 * (part.height - 34)))), (255, 0, 0))

    def test_one_bot_at_a_time(self):
        other = agent.Run(tasks.new_chat(self.bot), self.bot)
        self.hand.turn(self.run_)
        self.assertRaises(desktop.DesktopError, self.hand.turn, other, 0)
        self.hand.leave(self.run_)
        self.hand.turn(other, 0)
        other.cancel.set()
        self.hand.turn(self.run_, 0)

    def test_blinking_cursor_is_no_change(self):
        one, two, three = (Image.new("RGB", (100, 100)) for _ in range(3))
        two.paste("white", (10, 10, 12, 30))
        three.paste("white", (10, 10, 30, 30))
        self.assertFalse(desktop.differs(one, two))
        self.assertTrue(desktop.differs(one, three))

    def test_windows(self):
        self.assertEqual([windows.readable(text) for text in ("<Super><Shift>Page_Up", "<Alt>F8", "<Primary><Super>d", "<Super>KP_4", "XF86Keyboard")], ["super+shift+pageup", "alt+f8", "ctrl+super+d", "", ""])
        self.assertIn("files - Music", windows.arrange("list"))
        for name in ("files - Music", "music", "Files", "files - Music (in front)"):
            self.assertEqual([item["title"] for item in desktop.matching(self.hand.elements.windows(), name)], ["Music"])
        self.assertRaises(ValueError, tools.call, tools.REGISTRY["window_act"], self.run_, {"action": "maximize"})
        for wrong in ({"window": "nothing like it"}, {"left": 500, "right": 400}, {}):
            self.assertRaises(desktop.DesktopError, windows.arrange, "place", **wrong)
        kept, windows.shortcut = windows.shortcut, lambda name: {"begin-move": "alt+f7", "begin-resize": "alt+f8"}.get(name, "")
        try:
            self.glass.way.clear()
            answer = windows.arrange("place", "letter", 100, 200, 600, 599)
            self.assertIn("50% of the width and 40% of the height", answer)
            self.assertEqual(self.glass.way[0], (350, 400))
            self.assertEqual({self.glass.way[1][0], self.glass.way[2][1], self.glass.way[3][0], self.glass.way[4][1]}, {100, 200, 600, 599})
            self.glass.way.clear()
            windows.arrange("place", right=900)
            self.assertEqual([x for x, _ in self.glass.way], [900])
        finally:
            windows.shortcut = kept


class ChatWebsiteTests(Base):
    def setUp(self):
        super().setUp()
        self.item = bots.add_part(self.bot["id"], "channels", {"kind": "website", "name": "Chat", "code": "atlas-w", "url": "https://chat.example"}, {"url": "https://chat.example"})
        self.channel = channels.Website(self.bot["id"], self.item)
        self.got, self.text = [], ""
        self.channel.handle = lambda text, *rest: self.got.append(text)
        self.channel.page = lambda audio=None: self
        self.driver = self

    def run(self, code=None):
        return self.text if isinstance(code, str) else super().run(code)

    def see(self, text):
        self.text = text
        self.known = self.channel.look(self.known)
        time.sleep(0.05)
        found, self.got[:] = list(self.got), []
        return found

    def test_only_new_messages_count(self):
        self.known = set()
        start = "Alex\nGood morning\nHow are you\nType a message"
        self.assertEqual(self.see(start), [])
        self.assertEqual(self.see(start.replace("Type", "5\nyes\n10:42 AM\nSeen\nType")), ["5\nyes"])
        self.assertEqual(self.see(start.replace("Type", "5\nyes\n10:42 AM\nSeen\nyes\nType")), ["yes"])
        self.assertEqual(self.see(start.replace("Type", "5\nyes\n10:42 AM\nyes\nSeen\nType")), [])
        self.channel.sent = ["This is my own answer"]
        self.assertEqual(self.see(start.replace("Type", "yes\nThis is my own answer\nType")), [])
        self.assertEqual(self.see("Somebody else\nA very different talk\nwith other lines\nand more"), [])
        self.known = set(self.channel.shown)
        self.assertEqual(self.see("Somebody else\nA very different talk\nwith other lines\nand more\nHello bot"), ["Hello bot"])
        self.text = None
        self.channel.look(self.known)
        self.assertEqual(self.channel.state, "waiting")

    def test_named_messengers_are_websites(self):
        for kind in ("whatsapp", "messenger", "instagram", "teams", "messages", "telegram-account"):
            info = next(item for item in channels.KINDS if item["id"] == kind)
            self.assertEqual((info["as"], info["fields"]), ("website", []))
        kept, channels.Channels.open = channels.Channels.open, lambda *values: None
        try:
            item = channels.channels.add(self.bot["id"], "whatsapp", {})
        finally:
            channels.Channels.open = kept
        self.assertEqual((item["kind"], item["name"], item["url"]), ("website", "WhatsApp", "https://web.whatsapp.com"))


class AutoCallTests(Base):
    def setUp(self):
        super().setUp()
        self.item = bots.add_part(self.bot["id"], "channels", {"kind": "discord", "name": "Discord", "code": "x", "url": "", "owner": "7", "place": "70", "calls": True}, {"token": "x"})
        self.channel = channels.CLASSES["discord"](self.bot["id"], self.item)
        self.channel.me, self.channel.gate = "1", unittest.mock.Mock()
        self.told, self.joined = [], []
        self.channel.deliver = lambda text, files=(), place=None, voice=False: self.told.append(text)
        self.rooms = self.channel.rooms
        self.rooms.join = lambda place, chat, opening: self.joined.append((place, opening))
        self.rooms.event("GUILD_CREATE", {"id": "4", "channels": [{"id": "50", "type": 2, "name": "Talk", "position": 1}, {"id": "51", "type": 2, "name": "Work", "position": 0}, {"id": "52", "type": 0, "name": "chat"}], "voice_states": []})

    def move(self, user, room, robot=False):
        self.rooms.event("VOICE_STATE_UPDATE", {"guild_id": "4", "user_id": user, "channel_id": room, "member": {"user": {"id": user, "bot": robot}}})
        time.sleep(0.05)

    def test_bot_joins_its_owner_once_and_only_alone(self):
        self.move("8", "50")
        self.assertEqual(self.joined, [])
        self.move("7", "50")
        self.assertEqual(self.joined, [])
        self.move("8", None)
        self.move("7", "50")
        self.assertEqual(self.joined, [(("4", "50"), "Hello!")])
        self.move("7", None)
        self.move("9", "51", True)
        self.move("7", "51")
        self.assertEqual(len(self.joined), 2)

    def test_only_the_chosen_voice_channel_counts(self):
        bots.add_part(self.bot["id"], "channels", {**self.item, "room": "work"})
        self.move("7", "50")
        self.assertEqual(self.joined, [])
        self.move("7", "51")
        self.assertEqual(self.joined, [(("4", "51"), "Hello!")])

    def test_calling_the_user_waits_in_front_of_the_channel(self):
        self.channel.member = lambda guild: True
        cancel, answers = unittest.mock.Mock(), []
        thread = threading.Thread(target=lambda: answers.append(self.rooms.ring("c1", "The search is done.", cancel, 5)))
        thread.start()
        self.assertTrue(wait(lambda: self.told))
        self.assertIn("discord.com/channels/4/51", self.told[0])
        self.move("8", "51")
        self.move("7", "51")
        thread.join(5)
        self.assertEqual(self.joined, [(("4", "51"), "The search is done.")])
        self.assertIn("picked up", answers[0])
        self.move("7", None)
        self.assertIn("did not pick up", self.rooms.ring("c1", "Again.", cancel, 0.3))
        self.assertTrue(self.rooms.wish)

    def test_a_refused_call_is_explained(self):
        def refuse(*values):
            raise sound.VoiceError("I am on another call right now")
        self.rooms.join = refuse
        self.move("7", "50")
        self.assertTrue(wait(lambda: self.told))
        self.assertIn("another call", self.told[0])

    def test_sound_is_encrypted_and_stretched(self):
        key = bytes(range(32))
        self.assertEqual(discord_voice.narrow(key, bytes.fromhex("000000090000004a0000000031415927")).hex(), "82413b4227b27bfed30e42508a877d73a0f9e4d58a74a853c12ec41326d3ecdc")
        for mode in discord_voice.MODES:
            one, two = discord_voice.Cipher(mode, key), discord_voice.Cipher(mode, key)
            head = struct.pack(">BBHII", 0x90, 0x78, 1, 2, 3) + b"\xbe\xde\0\1"
            packet = one.seal(head, b"ABCDsound")
            self.assertNotIn(b"sound", packet)
            self.assertEqual(two.open(packet), b"sound")
        wide, last = discord_voice.widen(struct.pack("<882h", *range(882)), -1)
        values = struct.unpack("<960h", wide)
        self.assertEqual((last, values[0], sorted(values) == list(values), values[-1]), (881, -1, True, 880))

    def test_the_caller_is_checked_by_name(self):
        self.assertTrue(page_calls.same("Alex  Miller", "Incoming call\nalex miller\nDecline"))
        for name, text in (("", "anybody"), ("Alex", "Alexander calls"), ("Alex Miller", "Alex")):
            self.assertFalse(page_calls.same(name, text))

    def test_call_buttons_are_recognised(self):
        def fits(words, text):
            return bool(channels.re.search(words, text, channels.re.I))
        for words, good, bad in (
            (page_calls.ACCEPT, ("Accept", "Answer call", "Annehmen", "accept-call", "Aceptar", "Répondre"), ("Accept my apology for yesterday is not it"[7:], "Unanswered", "Settings")),
            (page_calls.DECLINE, ("Decline", "Ablehnen", "Rechazar", "reject_call"), ("Declined offers"[3:], "Send")),
            (page_calls.CALL, ("Voice call", "Start voice call", "Call", "Anrufen", "audio-call"), ("Calls", "Callum", "Recall")),
            (page_calls.HANG, ("End call", "Hang up", "Leave", "Auflegen", "Colgar"), ("Ending soon", "Send")),
        ):
            for text in good:
                self.assertTrue(fits(words, text), text)
            for text in bad:
                self.assertFalse(fits(words, text), text)

    def test_calls_need_a_name_and_a_fitting_app(self):
        place = bots.add_part(self.bot["id"], "channels", {"kind": "website", "name": "Chat", "code": "y", "url": "https://chat.example"})
        mail = bots.add_part(self.bot["id"], "channels", {"kind": "email", "name": "Email", "code": "z", "url": ""})
        with unittest.mock.patch.object(channels.voice, "check"), unittest.mock.patch.object(channels.Channels, "open") as opened, unittest.mock.patch.object(main.lines, "tick"):
            for item, values in ((place, {}), (mail, {"caller": "Alex"})):
                with self.assertRaises(ValueError):
                    channels.channels.let_call(self.bot["id"], item["id"], True, values)
            opened.assert_not_called()
            self.assertIsNone(channels.channels.sound_of(self.bot["id"]))
            channels.channels.let_call(self.bot["id"], place["id"], True, {"caller": " Alex Miller "})
            kept = next(item for item in bots.get(self.bot["id"])["channels"] if item["id"] == place["id"])
            self.assertEqual((kept["calls"], kept["caller"]), (True, "Alex Miller"))
            self.assertEqual(channels.channels.sound_of(self.bot["id"]), sound.Bridge.ENV)
            channels.channels.let_call(self.bot["id"], place["id"], False, {})
            self.assertIsNone(channels.channels.sound_of(self.bot["id"]))

    def test_a_goodbye_ends_the_call(self):
        for text in ("Okay thank you, that is all. Bye!", "You can hang up now.", "Danke, tschüss!", "Great, talk to you later.", "Hasta luego.", "Bye bye."):
            self.assertTrue(call.goodbye(text), text)
        for text in ("Please don't hang up.", "How do you say goodbye?", "Buy a present for Ann", "Tell the team we meet later", "Translate this and say goodbye", "What did Bob say when he said bye to them in the long mail from last week please"):
            self.assertFalse(call.goodbye(text), text)

    def test_call_lines_on_a_page_are_not_messages(self):
        for line in ("Voice call", "Missed voice call at 10:42", "Sprachanruf", "12 secs", "0:17 x", "Llamada perdida"):
            self.assertTrue(channels.re.fullmatch(channels.CALLED, line), line)
        for line in ("Find me a good laptop", "12 laptops please"):
            self.assertFalse(channels.re.fullmatch(channels.CALLED, line), line)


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


    def happen(self, plan):
        item = routines.save(self.bot["id"], "React", "say what happened", {"kind": "event", **plan})
        watcher = events.Events()
        return item, watcher, lambda: store.all("tasks", "bot_id=?", (self.bot["id"],))

    def test_new_file_starts_a_routine_once(self):
        folder = PLACE / f"inbox-{self.bot['id']}"
        folder.mkdir()
        (folder / "old.pdf").write_text("old")
        item, watcher, started = self.happen({"event": "file", "folder": str(folder), "name": "pdf"})
        self.assertIn("*.pdf", item["text"])
        self.script({"text": "sorted"})
        watcher.tick()
        (folder / "new.pdf").write_text("new")
        (folder / "photo.jpg").write_text("other kind")
        (folder / "big.pdf").write_text("half")
        (folder / "big.pdf.part").write_text("half")
        watcher.tick()
        self.assertFalse(started())
        watcher.tick()
        watcher.tick()
        self.assertEqual(len(started()), 1)
        self.assertIn("new.pdf", started()[0]["instructions"])
        self.assertNotIn("photo", started()[0]["instructions"])
        self.assertNotIn("big.pdf", started()[0]["instructions"])
        quiet()

    def test_own_files_do_not_start_a_routine(self):
        folder = PLACE / f"own-{self.bot['id']}"
        folder.mkdir()
        _, watcher, started = self.happen({"event": "file", "folder": str(folder)})
        watcher.tick()
        (folder / "mine.txt").write_text("made by the bot")
        watcher.own(folder / "mine.txt", self.bot["id"])
        for _ in range(3):
            watcher.tick()
        self.assertFalse(started())

    def test_battery_drive_and_internet(self):
        with unittest.mock.patch.object(events, "battery", lambda: level), unittest.mock.patch.object(events, "drives", lambda: set(places)), unittest.mock.patch.object(network, "online", lambda: online):
            level, places, online = (50, True), ["/media/a"], False
            for plan in ({"event": "battery", "level": 20}, {"event": "drive"}, {"event": "online"}, {"event": "start"}):
                routines.save(self.bot["id"], plan["event"], "react", {"kind": "event", **plan})
            watcher = events.Events()
            said = []
            with unittest.mock.patch.object(routines, "run", lambda item, happened="": said.append((item["title"], happened))):
                watcher.tick()
                self.assertEqual([title for title, _ in said], ["start"])
                level, places, online = (19, True), ["/media/a", "/media/b"], True
                watcher.tick()
                watcher.tick()
            self.assertEqual(sorted(title for title, _ in said), ["battery", "drive", "online", "start"])
            self.assertIn("/media/b", dict(said)["drive"])
        for item in store.all("routines", "bot_id=?", (self.bot["id"],)):
            routines.remove(item["id"])

    def test_too_many_events_pause_the_routine(self):
        item, watcher, _ = self.happen({"event": "start"})
        state = {"waiting": ["again"], "times": [time.time()] * events.LIMIT, "sizes": {}}
        watcher.run(item, state)
        self.assertFalse(store.get("routines", item["id"])["enabled"])


class UndoTests(Base):
    def setUp(self):
        super().setUp()
        self.place = PLACE / f"undo-{self.bot['id']}"
        self.place.mkdir()
        self.trash = self.place / "data" / "Trash"
        for part in ("files", "info"):
            (self.trash / part).mkdir(parents=True)
        for change in (unittest.mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(self.place / "data")}), unittest.mock.patch.object(undo, "to_trash", self.throw)):
            change.start()
            self.addCleanup(change.stop)

    def throw(self, path):
        shutil.move(str(path), self.trash / "files" / path.name)
        (self.trash / "info" / f"{path.name}.trashinfo").write_text(f"[Trash Info]\nPath={path}\n")

    def work(self, *calls):
        self.script({"calls": list(calls)}, {"text": "done"})
        chat = tasks.new_chat(self.bot)
        tasks.send(chat["id"], "go")
        self.assertTrue(wait(lambda: any(row["role"] == "changes" for row in store.messages(chat["id"]))))
        quiet()
        return next(row["turn"] for row in store.messages(chat["id"]) if row["role"] == "changes")

    def test_everything_comes_back(self):
        letter, old, gone = self.place / "letter.txt", self.place / "old.txt", self.place / "gone.txt"
        for file in (letter, old, gone):
            file.write_text(file.stem)
        turn = self.work(
            ("write_file", {"path": str(letter), "content": "changed"}), ("edit_file", {"path": str(letter), "old": "changed", "new": "changed twice"}),
            ("write_file", {"path": str(self.place / "new" / "deep.txt"), "content": "x"}), ("move_file", {"path": str(old), "to": str(self.place / "sorted" / "fresh.txt")}), ("delete_file", {"path": str(gone)}))
        self.assertEqual(letter.read_text(), "changed twice")
        self.assertFalse(old.exists() or gone.exists())
        result = undo.back_all(undo.of_turn(turn))
        self.assertEqual((len(result["done"]), result["problems"], result["asks"]), (5, [], []))
        self.assertEqual([file.read_text() for file in (letter, old, gone)], ["letter", "old", "gone"])
        self.assertFalse((self.place / "new").exists() or (self.place / "sorted").exists())
        self.assertEqual(undo.back_all(undo.of_turn(turn))["done"], [])

    def test_newer_work_is_not_lost(self):
        letter = self.place / "letter.txt"
        letter.write_text("first")
        turn = self.work(("write_file", {"path": str(letter), "content": "by the bot"}))
        letter.write_text("by the user")
        self.assertEqual(len(undo.back_all(undo.of_turn(turn))["asks"]), 1)
        self.assertEqual(letter.read_text(), "by the user")
        undo.back_all(undo.of_turn(turn), force=True)
        self.assertEqual(letter.read_text(), "first")
        self.assertEqual((self.trash / "files" / "letter.txt").read_text(), "by the user")

    def test_works_where_there_is_no_trash(self):
        turn = self.work(("write_file", {"path": str(self.place / "new.txt"), "content": "x"}))
        with unittest.mock.patch.object(undo, "to_trash", side_effect=ValueError("no trash here")):
            self.assertEqual(len(undo.back_all(undo.of_turn(turn))["done"]), 1)
        self.assertFalse((self.place / "new.txt").exists())
        self.assertTrue(any(file.name.startswith("aside-") for file in undo.folder().iterdir()))
        undo.clean()
        self.assertTrue(any(file.name.startswith("aside-") for file in undo.folder().iterdir()))

    def test_bot_can_take_back_its_own_work(self):
        self.work(("write_file", {"path": str(self.place / "new.txt"), "content": "x"}))
        self.script({"calls": [("undo_changes", {"what": "last"})]}, {"text": "undone"})
        tasks.send(tasks.new_chat(self.bot)["id"], "undo that")
        self.assertTrue(wait(lambda: not (self.place / "new.txt").exists()))
        quiet()


SERVER = """
import json, sys
TOOLS = [{"name": "add", "description": "Add two numbers", "inputSchema": {"type": "object", "properties": {"a": {"type": "number"}, "b": {"type": "number"}}, "required": ["a", "b"]}, "annotations": {"readOnlyHint": True}}, {"name": "send", "description": "Send a letter", "inputSchema": {"type": "object"}}]
for line in sys.stdin:
    message = json.loads(line)
    method, params = message.get("method"), message.get("params") or {}
    if "id" not in message:
        continue
    if method == "initialize":
        result = {"protocolVersion": params["protocolVersion"], "capabilities": {"tools": {}}, "serverInfo": {"name": "Test"}}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    else:
        if params["name"] == "add" and params["arguments"]["a"] == 666:
            sys.exit(3)
        result = {"content": [{"type": "text", "text": str(params["arguments"].get("a", 0) + params["arguments"].get("b", 0)) if params["name"] == "add" else "sent"}]}
    print(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}), flush=True)
"""


class ServerToolTests(Base):
    def setUp(self):
        super().setUp()
        self.file = PLACE / "mcp-server.py"
        self.file.write_text(SERVER)
        self.values = {"target": f'"{sys.executable}" -B "{self.file}"', "name": "Numbers"}
        self.addCleanup(mcp.servers.close)

    def test_setup_is_read(self):
        found = mcp.read_setup({"target": json.dumps({"mcpServers": {"files": {"command": "npx", "args": ["-y", "a b"], "env": {"KEY": "1"}}}}), "env": "OTHER=2"})
        self.assertEqual((found["command"], found["env"], found["name"]), (["npx", "-y", "a b"], {"KEY": "1", "OTHER": "2"}, "files"))
        self.assertEqual(mcp.read_setup({"target": "https://example.com/mcp", "key": "abc"})["headers"], {"Authorization": "Bearer abc"})
        for wrong in ({"target": "{"}, {"target": ""}, {"target": "x", "env": "A"}):
            self.assertRaises(ValueError, mcp.read_setup, wrong)

    def test_tools_are_used_and_changes_ask(self):
        bots.update(self.bot["id"], {"permissions": permissions.preset("balanced")})
        api.ACTIONS["app.connect"](bot_id=self.bot["id"], app="mcp", values=self.values)
        asked = []
        handler = lambda event: (asked.append(event["approval"]), approvals.answer(event["approval"]["id"], "once"))
        bus.on("approval", handler)
        self.script({"calls": [("app_info", {"app": "Numbers"})]}, {"calls": [("app_action", {"app": "Numbers", "action": "add", "params": {"a": 2, "b": 3}})]}, {"calls": [("app_action", {"app": "Numbers", "action": "send", "params": {}})]}, {"text": "done"})
        task = tasks.start(self.bot, "Count", "count")
        self.reach(task, "completed")
        bus.handlers["approval"].remove(handler)
        rows = [row["content"] for row in store.messages(task["chat_id"]) if row["role"] == "tool"]
        self.assertIn("add", rows[0])
        self.assertIn("5", rows[1])
        self.assertIn("sent", rows[2])
        self.assertEqual(len(asked), 1)

    def test_crashed_server_starts_again(self):
        link = {"id": "numbers", "name": "Numbers"}
        self.assertRaises(ValueError, mcp.act, link, self.values, "add", {"a": 666})
        self.assertEqual(mcp.act(link, self.values, "add", {"a": 1, "b": 1})[0], "2")


class NearbyTests(Base):
    def test_starters_are_complete(self):
        self.assertEqual(len(starters.view()), 8)
        for item in starters.view():
            made = bots.create(item["name"], preset=item["preset"], starter=item["id"])
            self.assertTrue(made["persona"] and item["about"] and item["ideas"], item["id"])
            store.delete("bots", "id=?", (made["id"],))

    def test_quick_questions_stay_in_one_chat(self):
        self.script({"text": "Four."}, {"text": "Six."})
        first = quick.ask(self.bot["id"], "2 + 2?")
        self.assertTrue(quiet())
        self.assertEqual(quick.ask(self.bot["id"], "and 2 more?")["id"], first["id"])
        self.assertTrue(quiet())
        self.assertIn("Six.", [row["content"] for row in store.messages(first["id"])])
        settings.set("desktop", False)
        self.assertRaises(ValueError, quick.ask, self.bot["id"], "what is this?", True)
        self.assertRaises(ValueError, quick.ask, self.bot["id"], "  ")

    def test_shortcuts(self):
        self.assertEqual(shortcut.simple("<Primary><Alt>Space"), shortcut.simple("<Alt><Control>space"))
        for wrong in ("a", "<Shift>a", "rm -rf", "<Control>a; x"):
            self.assertRaises(ValueError, shortcut.put, wrong)
        self.assertTrue(shortcut.command().endswith(" --quick"))

    def test_wake_words(self):
        self.assertEqual([wake.plain(name) for name in ("Fred", "Jos\u00e9", "M\u00fcller 2", "\u4e2d")][:2], ["FRED", "JOSE"])
        known = {wake.GAP + "HE": -1.0, "Y": -1.0, wake.GAP + "F": -1.0, "RE": -1.0, "D": -1.0, wake.GAP: -3.0, "F": -3.0, "R": -3.0, "E": -3.0, "H": -3.0}
        names, text = wake.keywords([{"id": "1", "name": "Fred"}, {"id": "2", "name": "\u4e2d"}], known)
        self.assertEqual(names, {"FRED": "1"})
        self.assertIn("@FRED", text)

    def test_taught_steps(self):
        place = PLACE / "lesson"
        (place / "in").mkdir(parents=True)
        for name in ("a.txt", "b.txt", "in/c.txt"):
            (place / name).write_text(name)
        before = teach.scan([str(place)])
        (place / "sorted").mkdir()
        (place / "a.txt").rename(place / "sorted" / "a.txt")
        (place / "b.txt").rename(place / "in" / "new name.txt")
        (place / "in" / "c.txt").unlink()
        text = "\n".join(teach.compare(before, teach.scan([str(place)])))
        for part in ("Create the folder", "a.txt into the folder", "call it new name.txt", "Delete"):
            self.assertIn(part, text)
        self.assertEqual(teach.save(self.bot["id"], " Sort  letters ", "1. Open the folder\n\n2. Move the letters", "new letters"), "Sort letters")
        note = next(note for note in brain.of_bot(self.bot["id"]).notes() if note["title"] == "Sort letters")
        self.assertEqual(note["section"], "Skills")
        self.assertRaises(ValueError, teach.save, self.bot["id"], "", "x")

    def test_installers_hold_the_program_only(self):
        place = PLACE / "release"
        script = HERE.parent / "assets" / "pack.py"
        if not script.exists():
            self.skipTest("The packer is only in the source folder")
        subprocess.run([sys.executable, "-B", str(script), str(place)], check=True, capture_output=True)
        subprocess.run([sys.executable, "-B", str(script), str(PLACE / "release-again")], check=True, capture_output=True)
        for name in ("ATLAS.run", "ATLAS.deb"):
            self.assertEqual((place / name).read_bytes(), (PLACE / "release-again" / name).read_bytes())
        body = (place / "ATLAS.run").read_bytes()
        with tarfile.open(fileobj=io.BytesIO(body[body.index(b"\x1f\x8b\x08"):])) as archive:
            names = archive.getnames()
        self.assertIn("ATLAS/atlas/main.py", names)
        self.assertIn("ATLAS/ui/quick.html", names)
        self.assertFalse([name for name in names if "__pycache__" in name or name.endswith((".db", ".log")) or "/tests" in name or ".git" in name])
        home = PLACE / "someone"
        home.mkdir()
        env = {key: value for key, value in os.environ.items() if key not in ("DISPLAY", "WAYLAND_DISPLAY", "XDG_DATA_HOME", "XDG_CONFIG_HOME")}
        for _ in range(2):
            subprocess.run(["sh", str(place / "ATLAS.run")], env={**env, "HOME": str(home)}, check=True, capture_output=True, stdin=subprocess.DEVNULL)
        app = home / ".local/share/ATLAS/app"
        self.assertEqual((home / ".local/share/ATLAS/folder").read_text().strip(), str(app.resolve()))
        self.assertTrue((app / "atlas.py").exists() and (home / ".local/bin/atlas").exists())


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


class FoundTests(Base):
    def test_models_of_other_apps_are_found(self):
        def text(value):
            return struct.pack("<Q", len(value)) + value.encode()

        def model(arch, kind="model"):
            pairs = [("general.architecture", arch), ("general.type", kind), ("tokenizer.chat_template", "{{ tools }}")]
            head = b"GGUF" + struct.pack("<IQQ", 3, 1, len(pairs) + 1)
            head += b"".join(text(key) + struct.pack("<I", 8) + text(value) for key, value in pairs) + text(f"{arch}.block_count") + struct.pack("<II", 4, 2)
            return head + text("blk.0.attn.weight") + struct.pack("<IQIQ", 1, 4, 0, 0) + bytes(512)
        home = PLACE / "home"
        studio, store_of_ollama = home / ".lmstudio/models/a/b", home / ".ollama/models"
        for folder in (studio, store_of_ollama / "blobs", store_of_ollama / "manifests/registry.ollama.ai/library/tiny", home / "Downloads"):
            folder.mkdir(parents=True)
        (studio / "Nice-4B-Q4.gguf").write_bytes(model("qwen3"))
        (studio / "mmproj-Nice.gguf").write_bytes(model("clip", "mmproj"))
        (store_of_ollama / "blobs/sha256-1").write_bytes(model("llama"))
        (store_of_ollama / "manifests/registry.ollama.ai/library/tiny/latest").write_text(json.dumps({"layers": [{"mediaType": "application/vnd.ollama.image.model", "digest": "sha256:1"}]}))
        (home / "Downloads/broken.gguf").write_bytes(b"GGUF123")
        (home / "Downloads/words.gguf").write_bytes(model("bert"))
        before = {key: os.environ.get(key) for key in ("HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME")}
        for key in before:
            os.environ.pop(key, None)
        os.environ["HOME"] = str(home)
        old = found.running, found.understands, runtime.llama_installed
        found.running, found.understands, runtime.llama_installed = lambda: [], lambda arch: True, lambda: {"flavour": "cpu"}
        try:
            seen = {item["name"]: item for item in found.look(True)}
            self.assertEqual(set(seen), {"Nice-4B-Q4", "tiny:latest"})
            self.assertTrue(seen["Nice-4B-Q4"]["eyes"].endswith("mmproj-Nice.gguf"))
            made = found.use(seen["tiny:latest"]["id"])
            self.assertEqual((made["name"], made["own"]), ("tiny:latest", False))
            self.assertEqual([item["name"] for item in found.look()], ["Nice-4B-Q4"])
            hub.remove(made["id"])
            self.assertTrue((store_of_ollama / "blobs/sha256-1").exists())
        finally:
            found.running, found.understands, runtime.llama_installed = old
            for key, value in before.items():
                os.environ.pop(key, None) if value is None else os.environ.__setitem__(key, value)

    def test_old_parts_are_noticed(self):
        old = runtime.llama_installed, runtime.speech_version, runtime.diffusion_version
        runtime.llama_installed, runtime.speech_version, runtime.diffusion_version = lambda: {"flavour": "cpu", "tag": "b1000"}, lambda: "1.0", lambda: runtime.DIFFUSION[1]
        try:
            states = {item["id"]: item["state"] for item in updates.parts()}
            self.assertEqual(states, {"engine": "old", "image": "ok", "speech": "old"})
            self.assertEqual(updates.waiting(), 2)
        finally:
            runtime.llama_installed, runtime.speech_version, runtime.diffusion_version = old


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
            self.assertIn(item["id"].removesuffix("-account"), listed)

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


class ScreenReaderTests(unittest.TestCase):
    HELPER = """
import json, os, sys, time
print(json.dumps({"ok": True}), flush=True)
for line in sys.stdin:
    name, values = json.loads(line)
    if values and values[0] == "die": os._exit(3)
    if values and values[0] == "wait": time.sleep(9)
    print(json.dumps({"ok": name != "press", "value": [os.getpid()], "error": "There is no element"}), flush=True)
"""

    def setUp(self):
        self.reader = None
        starter = desktop.spawn
        patch = unittest.mock.patch.object(desktop, "spawn", lambda command, **options: starter([sys.executable, "-B", "-c", self.HELPER], **options))
        patch.start()
        self.addCleanup(patch.stop)
        self.reader = desktop.Elements()
        self.addCleanup(self.reader.close)

    def test_main_program_never_loads_the_accessibility_library(self):
        for file in (paths.ROOT / "atlas").rglob("*.py"):
            if file.name not in ("screen_worker.py", "teach_worker.py"):
                self.assertNotIn('"Atspi"', file.read_text("utf-8"), file.name)

    def test_a_crash_only_ends_the_helper(self):
        first = self.reader.windows()
        with self.assertRaises(desktop.DesktopError):
            self.reader.fill("die", "text")
        with self.assertRaises(desktop.DesktopError):
            self.reader.name(1)
        self.assertNotEqual(self.reader.windows(), first)
        self.reader.process.kill()
        self.assertTrue(self.reader.describe(""))
        with self.assertRaises(desktop.DesktopError):
            self.reader.press(1)
        self.assertTrue(self.reader.windows())

    def test_a_frozen_program_does_not_block(self):
        self.reader.PATIENCE = 0.5
        with self.assertRaises(desktop.DesktopError):
            self.reader.focus("wait")
        self.reader.PATIENCE = 20
        self.assertTrue(self.reader.windows())


class VoiceTests(unittest.TestCase):
    def setUp(self):
        self.home = paths.RUNTIME / "voice"
        self.home.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)

    def fill(self, pack):
        for part in (voice.VOICE_PACK, *voice.PACKS[pack]["parts"]):
            target = voice.place(part)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.mkdir(exist_ok=True) if part.get("folder") else target.write_text("x")

    def test_every_voice_is_complete(self):
        known = {item["id"]: item for item in voice.VOICES}
        self.assertEqual(len(known), len(voice.VOICES))
        for item in voice.VOICES:
            if voice.PACKS[item["pack"]]["parts"]:
                near = known[item["extra"]["near"]]
                self.assertEqual((near["pack"], near["kind"]), ("natural", item["kind"]))
                self.assertTrue((paths.ASSETS / "voices" / f"{item['id']}.ogg").stat().st_size > 5000)
        for name in ("clara", "nora", "mira", "elin", "vera", "theo", "bruno", "emil", "jonas", "oskar"):
            self.assertEqual(known[name]["pack"], "natural")

    def test_a_missing_pack_or_another_language_uses_a_natural_voice(self):
        with unittest.mock.patch.object(runtime, "speech_ready", return_value=True):
            self.assertEqual(voice.chosen("grace", "en")["id"], "clara")
            self.fill("lifelike")
            self.assertEqual(voice.chosen("grace", "en")["id"], "grace")
            self.assertEqual(voice.chosen("grace", "de")["id"], "clara")
            self.assertEqual(voice.chosen("rivet", "de")["id"], "rivet")
            self.assertEqual(voice.chosen("gone", "en")["id"], "clara")

    def test_removing_a_pack_leaves_the_others(self):
        with unittest.mock.patch.object(runtime, "speech_ready", return_value=True):
            self.fill("classic")
            self.fill("lifelike")
            api.ACTIONS["voice.pack"](id="lifelike", on=False)
            self.assertEqual({item["id"]: item["ready"] for item in voice.packs()}, {"robot": True, "classic": True, "natural": True, "lifelike": False})
            self.assertFalse((self.home / "kokoro-multi-lang-v1_0").exists())
            api.ACTIONS["voice.pack"](id="classic", on=False)
            self.assertEqual([item.name for item in self.home.iterdir()], [voice.VOICE_PACK["folder"]])
            for name in ("natural", "robot", "other"):
                with self.assertRaises((sound.VoiceError, ValueError)):
                    api.ACTIONS["voice.pack"](id=name, on=False)

    def test_numbers_and_signs_become_words(self):
        for text, said in (
            ("It costs $5.50 on 2026-12-27 at 9:30 am.", "It costs five dollars and fifty cents on December twenty seventh twenty twenty six at nine thirty AM."),
            ("8 GB, 45% and 1,250 files", "eight gigabytes, forty five percent and one thousand two hundred and fifty files"),
            ("-5 °C, version 1.3.0, the 3rd, 10-12 people", "minus five degrees celsius, version one point three point zero, the third, ten to twelve people"),
            ("In 1905 and 2005 at 14:00", "In nineteen oh five and two thousand five at fourteen o'clock"), ("3.14 & 0151 23456789012345678", "three point one four and zero one five one " + pronounce.digits("23456789012345678")),
        ):
            self.assertEqual(" ".join(pronounce.written(text).split()), said)

    def test_unknown_words_are_spoken_too(self):
        words = PLACE / "words.txt"
        words.write_text("# list\nopen || ˈ oʊ p ə n\nnovel || n ˈ ɑː v ə l\nintel || ˈ ɪ n t ɛ l\ndoor || d ˈ oː ɹ\nthe door || x\n", "utf-8")
        reader = pronounce.Reader(words)
        self.assertEqual(reader.read("Open the door!"), ["ˈoʊpən ðə dˈoːɹ!"])
        self.assertEqual(reader.say("Novelintel"), "nˈɑːvəl ˈɪntɛl")
        self.assertEqual(reader.say("USB"), "jˈuː ˈɛs bˈiː")
        for name in ("Zorblax", "Qwen", "Müller", "Xiaomi", "Brzk", "Iris's", "a", "I", "łódź"):
            self.assertTrue(reader.say(name), name)
        self.assertEqual(reader.read("… 🙂"), [])
        self.assertTrue(all(len(line) <= 330 for line in reader.read("open the novel door, " * 200)))
        self.assertEqual(pronounce.Reader(words, "broad").say("door"), "dˈɔː")
        self.assertEqual(pronounce.Reader(words, "gb").read("to open"), ["tʊ ˈoʊpən."])

    def test_effects_keep_length_and_level(self):
        try:
            import numpy
            from atlas import effects
        except ImportError:
            self.skipTest("numpy is only in the speech engine")
        tone = numpy.sin(numpy.arange(24000) * 2 * numpy.pi * 220 / 24000) * 0.3
        for name in ("", *effects.EFFECTS):
            made = numpy.frombuffer(effects.finish(tone, 24000, name), dtype=numpy.int16)
            self.assertEqual(len(made), 44100)
            self.assertTrue(0.03 < numpy.sqrt(numpy.mean((made / 32768) ** 2)) < 0.2, name)
        for size in (0, 1, 50):
            effects.finish(tone[:size], 22050, "machine")


if __name__ == "__main__":
    unittest.main()
