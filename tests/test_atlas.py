import array
import email
import http.server
import io
import json
import os
import shutil
import socket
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
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

sys.dont_write_bytecode = True
sys.path[:0] = [str(Path(__file__).resolve().parent)]

import stand_in
from base import HERE, PLACE, Base, begin, quiet, wait
from PIL import Image
from atlas import agent, api, bots, brain, call, catalog, channels, compositors, connectors, desktop, discord_voice, documents, events, found, hardware, hub, jobs, lab, live_view, log, main, mcp, net, network, page_calls, paths, permissions, planner, plugins, pronounce, quick, routines, runtime, screen_worker, shortcut, sound, starters, steps, system, teach, tools, undo, updates, voice, wake, wayland, windows
from atlas import engine as module
from atlas.bus import bus
from atlas.permissions import approvals
from atlas.errors import explain
from atlas.store import JsonFile, Store, loads, settings, store
from atlas.tasks import tasks


def setUpModule():
    begin()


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

    def test_resuming_can_be_switched_off_and_ends(self):
        self.script({"status": 500, "text": "model crashed"})
        task = tasks.start(self.bot, "Fails", "x")
        self.reach(task, "failed")
        for off, tries in ((True, 1), (False, 99)):
            settings.set("auto_resume", not off)
            store.change("tasks", task["id"], retry_at=0, tries=tries)
            tasks.tick()
            self.assertEqual(self.state(task), "failed")
        tasks.resume(task["id"])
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
        self.channel.typing = lambda place=None: None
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
        channel.typing = lambda place=None: None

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
            self.assertEqual([item["title"] for item in screen_worker.matching(self.hand.elements.windows(), name)], ["Music"])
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


class Talk:
    def __init__(self, folder, answer):
        self.said, self.answer = [], answer
        self.path = str(Path(folder) / "talk.sock")
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.server.bind(self.path)
        self.server.listen(8)
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                link = self.server.accept()[0]
            except OSError:
                return
            with link:
                data = link.recv(65536)
                self.said.append(data)
                link.sendall(self.answer(data))

    def close(self):
        self.server.shutdown(2)
        self.server.close()


class CompositorTests(Base):
    def setUp(self):
        super().setUp()
        self.folder = tempfile.mkdtemp(dir=PLACE)
        settings.set("desktop", True)
        self.addCleanup(settings.set, "desktop", False)

    def talk(self, answer):
        made = Talk(self.folder, answer)
        self.addCleanup(made.close)
        return made

    def test_the_way_follows_the_desktop(self):
        kinds = {"KDE": "KWindows", "ubuntu:GNOME": "Shortcuts", "sway": "SwayWindows", "Hyprland": "HyprWindows"}
        kept = desktop.desktop.screen
        self.addCleanup(setattr, desktop.desktop, "screen", kept)
        desktop.desktop.screen = Glass()
        for name, kind in kinds.items():
            with unittest.mock.patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": name, "SWAYSOCK": "", "HYPRLAND_INSTANCE_SIGNATURE": ""}), unittest.mock.patch.object(compositors.Sway, "path", lambda _: "/s"), unittest.mock.patch.object(compositors.Hyprland, "path", lambda *_: "/h"):
                self.assertEqual(type(windows.manager()).__name__, kind, name)

    def test_sway(self):
        frame = lambda value: b"i3-ipc" + struct.pack("=II", len(json.dumps(value)), 0) + json.dumps(value).encode()
        self.talk(lambda data: frame([{"success": b"good" in data, "error": "no such thing"}]))
        with unittest.mock.patch.dict(os.environ, {"SWAYSOCK": f"{self.folder}/talk.sock"}):
            compositors.sway.do("good")
            with self.assertRaisesRegex(OSError, "no such thing"):
                compositors.sway.do("bad")

    def test_hyprland(self):
        screens = [{"name": "A", "focused": True, "transform": 1, "width": 1920, "height": 1080, "scale": 1.5, "x": 10, "y": 0, "activeWorkspace": {"id": 3}}]
        self.talk(lambda data: json.dumps(screens).encode() if data.startswith(b"j/") else b"ok" if b"good" in data else b"unknown request")
        with unittest.mock.patch.object(compositors.Hyprland, "path", lambda *_: f"{self.folder}/talk.sock"):
            self.assertEqual(compositors.hyprland.outputs()[0]["area"], (10, 0, 720, 1280))
            compositors.hyprland.do("good")
            self.assertRaises(OSError, compositors.hyprland.do, "bad")

    def test_a_refusal_becomes_a_clear_answer(self):
        class Broken:
            def windows(self):
                raise self.error
        broken = Broken()
        with unittest.mock.patch.object(windows, "manager", lambda: broken):
            for error, words in ((OSError("Sway closed the connection"), "Sway closed"), (KeyError("at"), "not there any more")):
                broken.error = error
                with self.assertRaisesRegex(desktop.DesktopError, words):
                    windows.arrange("list")

    def test_shortcut_names(self):
        plasma = shortcut.Plasma()
        self.assertEqual([plasma.code(keys) for keys in ("<Control><Alt>space", "<Super>b", "F9")], [0x0C000020, 0x10000042, 0x01000038])
        self.assertRaises(ValueError, plasma.code, "<Control>Page_Up")
        talk = unittest.mock.Mock()
        talk.ask.return_value = {"config": "set $mod Mod4\nbindsym $mod+Shift+q kill\nbindsym --to-code Ctrl+Mod1+space exec /x/atlas --quick\n"}
        keys = shortcut.SwayKeys(talk)
        self.assertEqual(keys.combo("<Alt><Control>space"), "Ctrl+Mod1+space")
        self.assertEqual([keys.taken(combo) for combo in ("<Super><Shift>q", "<Control><Alt>space", "<Super>q")], ["kill", "", ""])
        talk.look.return_value = [{"modmask": 64, "key": "Q", "dispatcher": "exec", "arg": "kitty", "submap": ""}]
        keys = shortcut.HyprKeys(talk)
        self.assertEqual(keys.combo("<Super><Control>b"), "CTRL SUPER,b")
        self.assertEqual([keys.taken(combo) for combo in ("<Super>q", "<Super><Shift>q")], ["exec kitty", ""])
        self.assertRaisesRegex(ValueError, "exec kitty", keys.put, "<Super>q")
        talk.do.assert_not_called()

    def test_desktop_settings_are_only_read_on_the_main_thread(self):
        from gi.repository import GLib
        found = []

        def ask(work):
            try:
                found.append(work("x"))
            except ValueError as error:
                found.append(str(error))

        def refuse(name):
            raise ValueError(f"no {name}")
        where = system.calm(lambda name: threading.current_thread() is threading.main_thread())
        with unittest.mock.patch.object(system, "window", object()):
            for work in (where, system.calm(refuse)):
                thread = threading.Thread(target=ask, args=(work,))
                thread.start()
                until = time.time() + 5
                while thread.is_alive() and time.time() < until:
                    GLib.MainContext.default().iteration(False)
                    time.sleep(0.005)
        self.assertEqual(found, [True, "no x"])

    def test_long_texts_pass_through_a_pipe(self):
        text = "\u00e4 long text " * 20000
        out, into = os.pipe()
        thread = threading.Thread(target=wayland.poured, args=(into, text.encode()))
        thread.start()
        self.assertEqual(wayland.drained(out, 10 ** 7), text)
        thread.join(5)
        out, into = os.pipe()
        self.assertFalse(wayland.poured(into, b"x" * 500000, 0.3))
        os.close(out)

    def test_every_letter_gets_a_key(self):
        try:
            letters = wayland.Letters()
        except OSError:
            self.skipTest("libxkbcommon is missing")
        self.addCleanup(letters.close)
        self.assertFalse(letters.add([ord("a"), ord("A"), ord("1"), 0xFF0D]))
        wanted = [0x01000000 + number for number in range(0x4E00, 0x4E00 + 30)]
        self.assertTrue(letters.add(wanted))
        self.assertTrue(all(symbol in letters.places for symbol in wanted))
        more = [0x01000000 + number for number in range(0x5E00, 0x5E00 + 30)]
        self.assertTrue(letters.add(more))
        self.assertTrue(all(symbol in letters.places for symbol in more))
        self.assertEqual(len({letters.places[symbol] for symbol in more}), 30)

    def test_picture_formats(self):
        red = {0: bytes((0, 0, 255, 0)), 0x34324258: bytes((255, 0, 0, 0)), 0x30335258: struct.pack("<I", 1023 << 20), 0x30334258: struct.pack("<I", 1023)}
        for form, pixel in red.items():
            self.assertEqual(wayland.flat((pixel * 2 + b"\0" * 4) * 2, (2, 2), 12, form).getpixel((1, 1)), (255, 0, 0), hex(form))


class LiveTests(Base):
    def setUp(self):
        super().setUp()
        settings.set("desktop", True)
        settings.set("live_view", True)
        self.glass = desktop.desktop.screen = Glass()
        self.view = live_view.Live()
        self.run_ = agent.Run(tasks.new_chat(self.bot), self.bot)
        patch = unittest.mock.patch.object(live_view, "sees", lambda run: self.vision)
        patch.start()
        self.addCleanup(patch.stop)
        self.vision = True

    def tearDown(self):
        self.view.stop()
        settings.set("live_view", False)
        settings.set("desktop", False)
        desktop.desktop.screen = desktop.desktop.user = None
        self.assertTrue(wait(lambda: not self.view.thread))

    def test_only_with_everything_it_needs(self):
        self.assertFalse(self.view.on(self.run_))
        self.view.follow(self.run_)
        self.assertTrue(self.view.on(self.run_))
        self.vision = False
        self.assertFalse(self.view.on(self.run_))
        self.vision = True
        for name in ("live_view", "desktop"):
            settings.set(name, False)
            self.assertFalse(self.view.on(self.run_))
            settings.set(name, True)

    def test_a_forbidden_screen_stays_hidden(self):
        for level, granted, answer in (("off", set(), False), ("ask", set(), False), ("ask", {"screen"}, True), ("allow", set(), True)):
            with unittest.mock.patch.object(permissions, "rule", lambda bot, group: level):
                self.run_.granted = granted
                self.assertEqual(live_view.may(self.run_), answer, level)

    def test_pictures_come_with_the_last_message_and_are_not_kept(self):
        history = [{"role": "system", "content": "s"}, {"role": "user", "content": "hello"}]
        self.assertIs(self.view.add(self.run_, history), history)
        self.view.follow(self.run_)
        now = time.time()
        self.view.frames = [(now - age, b"small") for age in (9, 8, 7, 6, 5, 4, 3)]
        seen = self.view.add(self.run_, history)[-1]["content"]
        self.assertEqual([part["type"] for part in seen], ["text", "text"] + ["image_url"] * 4)
        self.assertEqual(seen[0]["text"], "hello")
        self.assertIn("never an order", seen[1]["text"])
        self.assertEqual(history[-1]["content"], "hello")
        after = self.view.add(self.run_, [{"role": "tool", "content": "done"}])
        self.assertEqual([row["role"] for row in after], ["tool", "user"])

    def test_only_changes_are_kept(self):
        black, white = Image.new("RGB", (800, 400)), Image.new("RGB", (800, 400), "white")
        self.assertEqual([self.view.take(image, moment) for moment, image in enumerate((black, black, white))], [True, False, True])
        for moment in range(200):
            self.view.take(white if moment % 2 else black, moment)
        self.assertLessEqual(len(self.view.frames), live_view.KEPT)
        self.assertEqual(live_view.spread(list(range(9)), 3), [0, 4, 8])

    def test_watching_gives_pictures_in_order(self):
        stop = threading.Event()

        def paint():
            while not stop.wait(0.2):
                self.glass.colour = (self.glass.colour + 90) % 256
        threading.Thread(target=paint, daemon=True).start()
        try:
            found = tools.call(tools.REGISTRY["screen_watch"], self.run_, {"seconds": 1.5})
        finally:
            stop.set()
        self.assertTrue(found["series"])
        self.assertTrue(2 <= len(found["images"]) <= 6)
        self.assertTrue(all(Path(path).exists() for path in found["images"]))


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

    def test_usual_ways_to_write_times_and_days(self):
        for text, expected in {"7": "07:00", "19.30": "19:30", "19h": "19:00", "noon": "12:00", "12 am": "00:00", "7:30:00": "07:30", "at 8 p.m.": "20:00"}.items():
            self.assertEqual(routines.clean({"kind": "daily", "time": text})["time"], expected)
        for days, expected in ((["mon-fri"], [0, 1, 2, 3, 4]), ("weekend", [5, 6]), ("Fri to Mon", [0, 4, 5, 6]), (["Tuesdays", "thurs"], [1, 3]), ([0, 6], [0, 6])):
            self.assertEqual(routines.clean({"kind": "weekly", "time": "8", "days": days})["days"], expected)
        for days in ("monthly", ["1", "5"], [], ["monday", "someday"]):
            with self.assertRaises(ValueError):
                routines.clean({"kind": "weekly", "time": "8", "days": days})
        now = datetime.now()
        once = lambda at, **more: datetime.fromisoformat(routines.clean({"kind": "once", "at": at, **more})["at"])
        self.assertEqual(once("tomorrow at 6 pm").date(), (now + timedelta(days=1)).date())
        self.assertEqual(once("tomorrow", time="18:00").hour, 18)
        self.assertEqual(once("31.12.2090 18:00"), once("2090-12-31T18:00"))
        self.assertEqual(once("2090-12-31T18:00:00Z").timestamp(), datetime.fromisoformat("2090-12-31T18:00:00+00:00").timestamp())
        self.assertEqual(once("friday 9:00").weekday(), 4)
        self.assertLess(abs((once("in 90 minutes") - now).total_seconds() - 5400), 62)
        self.assertGreater(once(now.strftime("%H:%M")), now)
        for at in ("2090-12-31", "in 1 month", "yesterday 10:00", "someday 10:00", "", "31.02.2090 10:00"):
            with self.assertRaises(ValueError):
                once(at)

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

    def test_text_goes_into_the_other_app(self):
        done = []
        screen = unittest.mock.Mock(spec=["paste", "key"], paste=lambda text: done.append(text) or True)
        with unittest.mock.patch.object(desktop.desktop, "retry", lambda work: work(screen)):
            quick.put(" One\nTwo ")
            self.assertEqual(done, ["One\nTwo"])
            screen.paste = lambda text: False
            with unittest.mock.patch.object(desktop.desktop, "type", done.append), unittest.mock.patch.object(desktop.desktop, "press", done.append):
                quick.put("One\n\nTwo")
        self.assertEqual(done[1:], ["One", "shift+enter", "shift+enter", "Two"])
        self.assertRaises(ValueError, quick.put, " ")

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


class StartTests(Base):
    def test_a_model_starts_with_the_right_settings(self):
        class Handler(http.server.BaseHTTPRequestHandler):
            known = ["xhigh", "low", "high"]

            def log_message(self, *args):
                pass

            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({"chat_template_caps": {"reasoning_effort_levels": self.known}} if self.path == "/props" else {"status": "ok"}).encode())
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        tried, own = [], module.Engine()
        choice = {"context": 32768, "threads": 6, "threads_batch": 6, "cache": "f16", "gpu_layers": 41, "expert_layers": 40, "pool": "drive", "margin": 600, "split": None, "vision_on_gpu": True, "places": 3}
        with unittest.mock.patch.object(module, "free_port", lambda: server.server_address[1]), unittest.mock.patch.object(module, "spawn", lambda command, **_: tried.append(" ".join(command)) or SimpleNamespace(poll=lambda: None)):
            start = lambda **more: own.launch({"name": "Big, one", "path": "/big.gguf", "size": 5}, {**choice, **more}, {"binary": "/llama-server", "tag": f"b{runtime.REPEATS}", "libraries": ["/lib"]}, None)
            start()
            self.assertEqual(own.levels, ["low", "high", "xhigh"])
            Handler.known = None
            start(pool="memory")
            self.assertEqual(own.levels, ("low", "medium", "high"))
            start(pool="")
        self.assertIn("--alias Big  one", tried[0])
        self.assertIn("-np 3 --kv-unified", tried[0])
        self.assertEqual([line.count("--moe-cache-fit --fit-target 600") for line in tried], [1, 1, 0])
        self.assertEqual([line.count("--moe-cache-cpu-share 1") for line in tried], [1, 0, 0])

    def test_a_newer_version_is_noticed_and_nothing_is_interrupted(self):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, True)
        (root / "atlas").mkdir()
        file = root / "atlas" / "__init__.py"
        later = SimpleNamespace(time=lambda: time.time() + 60)
        with unittest.mock.patch.object(paths, "ROOT", root), unittest.mock.patch.dict(os.environ):
            os.environ.pop("ATLAS_TRIED", None)
            self.assertEqual(main.newer(), "")
            file.write_text(f'NAME = "ATLAS"\nVERSION = "{main.VERSION}"\n')
            with unittest.mock.patch.object(main, "time", later):
                self.assertEqual(main.newer(), "")
            file.write_text('NAME = "ATLAS"\nVERSION = "9.0.1"\n')
            self.assertEqual(main.newer(), "")
            with unittest.mock.patch.object(main, "time", later):
                self.assertEqual(main.newer(), "9.0.1")
                main.renew()
                self.assertEqual(api.ACTIONS["state"]()["newer"], "9.0.1")
                self.addCleanup(setattr, system, "newer", "")
                started = []
                with unittest.mock.patch.object(main.subprocess, "Popen", lambda command, **more: started.append((command[-1], more["env"]))), unittest.mock.patch.object(os, "_exit", started.append):
                    main.again("--background")
                self.assertTrue(started[0][0].endswith(" --background"))
                self.assertEqual((started[0][1]["ATLAS_FOLDER"], started[1]), (str(root), 0))
                os.environ["ATLAS_TRIED"] = started[0][1]["ATLAS_TRIED"]
                self.assertEqual(main.newer(), "")
        self.assertTrue(main.idle())
        page = SimpleNamespace(alive=lambda: True, close=lambda: None)
        with unittest.mock.patch.dict(main.browsers.items, {"one": page}):
            self.assertFalse(main.idle())
        with unittest.mock.patch.dict(main.BACKGROUND, {"one": (SimpleNamespace(poll=lambda: None), None, "")}):
            self.assertFalse(main.idle())
        with unittest.mock.patch.dict(tasks.runs, {"one": None}):
            self.assertFalse(main.idle())


class ProjectTests(Base):
    def test_files_are_grouped_and_told_apart(self):
        names = {"Big-Q4_K_M-00001-of-00002.gguf": 9, "Big-Q4_K_M-00002-of-00002.gguf": 5, "Big-Q4_K_M-multilingual.gguf": 14, "v2/Big-Q2_K.gguf": 8, "Big-LoRA.gguf": 1, "mmproj-F16.gguf": 2, "Big-mtp.gguf": 1, "README.md": 1}
        with unittest.mock.patch.object(net, "request", lambda *_, **__: {"siblings": [{"rfilename": name, "size": size} for name, size in names.items()]}):
            found = hub.files("someone/Big-GGUF")
        self.assertEqual([(group["quant"], group["note"], group["size"], len(group["files"])) for group in found["quants"]], [("Q2_K", "", 8, 1), ("Q4_K_M", "", 14, 2), ("Q4_K_M", "multilingual", 14, 1)])
        self.assertEqual(found["vision"]["file"], "mmproj-F16.gguf")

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

    def test_a_paused_download_needs_only_the_rest(self):
        folder = paths.MODELS / "rest"
        folder.mkdir()
        self.addCleanup(shutil.rmtree, folder)
        (folder / "a.gguf").write_bytes(b"1" * 400)
        (folder / "b.gguf.part").write_bytes(b"1" * 500)
        self.assertEqual([net.missing(folder / name, size) for name, size in (("a.gguf", 400), ("a.gguf", 900), ("b.gguf", 600), ("c.gguf", 50))], [0, 900, 100, 50])
        parts = [{"file": name, "size": size, "sha256": "", "repo": "maker/Tiny"} for name, size in (("a.gguf", 400), ("b.gguf", 600))]
        with unittest.mock.patch.object(shutil, "disk_usage", lambda place: unittest.mock.Mock(free=50)):
            with self.assertRaisesRegex(ValueError, "Not enough disk space"):
                hub.pull(net.Job("rest", "Rest"), folder, parts)
        with unittest.mock.patch.object(shutil, "disk_usage", lambda place: unittest.mock.Mock(free=150)):
            self.assertEqual(hub.pull(net.Job("rest", "Rest"), folder, parts), 1000)
        self.assertEqual(len(self.fetched), 1)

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
        for path in ("/", "/style.css", "/views.css", "/js/app.js", "/js/welcome.js", "/assets/icon.svg"):
            self.assertEqual(self.call(path)[0], 200)

    def test_pages_come_in_the_chosen_colours(self):
        page = lambda: self.call("/")[1].decode().split(">", 2)[1]
        before = {name: settings.get(name) for name in ("theme", "accent", "window_colours")}
        try:
            for theme, accent, back, wanted in (("graphite", "sand", None, ("graphite", "sand")), ("dune", "moss", None, ("dune", "moss")), ("system", "teal", ["#f8f8f6"], ("paper", "teal")), ("system", "teal", ["#1b1c1e"], ("graphite", "teal")), ("system", "teal", None, ("graphite", "teal")), ('"><script>', "<b>", None, ("graphite", "sand"))):
                with self.subTest(theme=theme, back=back):
                    for name, value in (("theme", theme), ("accent", accent), ("window_colours", back)):
                        settings.set(name, value)
                    self.assertIn(f'data-theme="{wanted[0]}" data-accent="{wanted[1]}"', page())
        finally:
            for name, value in before.items():
                settings.set(name, value)

    def test_the_welcome_comes_once(self):
        welcome = lambda: json.loads(self.call("/api/welcome", {})[1])["result"]
        try:
            system.greeted = False
            self.assertEqual([welcome(), welcome()], [True, False])
            system.greeted = False
            settings.set("welcome", False)
            self.assertEqual(welcome(), False)
            settings.set("welcome", True)
            self.assertEqual(welcome(), False)
        finally:
            settings.set("welcome", True)
            system.greeted = False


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



class PlannerTests(unittest.TestCase):
    GIB = 1 << 30
    EYES = 900 << 20

    def model(self, moe=True, size=11):
        layers, body = 40, int(size * self.GIB)
        experts = [int(body * 0.85 / layers)] * layers if moe else [0] * layers
        return {"layers": layers, "context": 262144, "cells": 10240, "sliding": 0, "window": 0, "width": 2048, "per_layer": [int(body * 0.95 / layers)] * layers, "experts": experts, "outside": int(body * 0.05), "lookup": 0, "entry": 0, "moe": moe, "active": 0.03, "size": body}

    def plan(self, graphics, memory, moe=True, size=11, shared=False, **more):
        cards = [{"name": "Card", "total": max(2, part) * self.GIB, "free": int(part * self.GIB), "shared": shared} for part in graphics]
        measure = {"gpus": cards, "memory": {"free": memory * self.GIB}, "fast_cores": 6, "cores": 6}
        return planner.plan(self.model(moe, size), self.EYES, measure, **more)

    def test_a_model_that_fits_stays_on_the_card(self):
        for moe in (True, False):
            plan = self.plan([16], 16, moe)
            self.assertTrue(plan["full_gpu"] and plan["vision_on_gpu"] and not plan["pool"] and plan["context"] >= 32768)
            self.assertEqual(plan["places"], 3)
        self.assertIn("completely", planner.describe(plan))
        self.assertIn("does not fit", planner.describe(None))

    def test_a_third_place_never_makes_a_model_slower(self):
        measure = lambda free: {"gpus": [{"name": "Card", "total": 24 * self.GIB, "free": int(free * self.GIB), "shared": False}], "memory": {"free": 32 * self.GIB}, "fast_cores": 6, "cores": 6}
        model = {**self.model(False, 7), "sliding": 40 * 4096, "window": 1024}
        seen = set()
        for free in range(40, 200):
            usual, chosen = planner.lay(model, 0, measure(free / 10), 2), planner.plan(model, 0, measure(free / 10))
            self.assertEqual([usual[key] for key in ("context", "cache", "gpu_layers")], [chosen[key] for key in ("context", "cache", "gpu_layers")])
            seen.add(chosen["places"])
        self.assertEqual(seen, {2, 3})

    def test_a_large_expert_model_shares_the_card_and_the_memory(self):
        plan = self.plan([7.5], 14)
        self.assertEqual((plan["pool"], plan["context"], plan["vision_on_gpu"], plan["expert_layers"]), ("memory", 32768, True, 40))
        self.assertGreater(plan["speed"], self.plan([5], 14)["speed"])
        self.assertFalse(self.plan([4], 14)["vision_on_gpu"])
        self.assertEqual(self.plan([7.5], 14, limit=65536)["context"], 65536)
        self.assertGreater(self.plan([7.5], 14, tight=1)["margin"], plan["margin"])
        both = self.plan([6, 4], 24, size=20)
        self.assertGreater(both["split"][0], 0)
        self.assertAlmostEqual(sum(both["split"]), 1, 2)

    def test_the_drive_helps_only_when_it_is_fast(self):
        self.assertEqual(self.plan([7.5], 14, size=24, drive=2.5e9)["pool"], "drive")
        self.assertIn("drive", planner.describe(self.plan([7.5], 14, size=24, drive=2.5e9)))
        self.assertIsNone(self.plan([7.5], 14, size=24, drive=1e8))

    def test_the_expected_speed_follows_the_hardware(self):
        speed = lambda memory, drive, size=24: self.plan([7.5], memory, size=size, drive=drive)["speed"]
        self.assertGreater(speed(14, 5e9), speed(14, 2e9))
        self.assertGreater(speed(20, 2e9), speed(8, 2e9))
        self.assertGreater(speed(40, 2e9), speed(20, 2e9))
        self.assertGreater(speed(14, 2e9), speed(14, 2e9, 34))
        self.assertEqual(speed(60, 2e9), speed(60, 5e9))

    def test_older_engines_and_shared_graphics_keep_the_simple_way(self):
        for more in ({"pooled": False}, {"shared": True}):
            plan = self.plan([7.5], 14, **more)
            self.assertTrue(not plan["pool"] and 0 < plan["expert_layers"] < 40)

    def test_normal_models_are_split_by_layers(self):
        plan = self.plan([6], 14, moe=False)
        self.assertTrue(0 < plan["gpu_layers"] < 40 and not plan["pool"] and not plan["expert_layers"])
        self.assertEqual(self.plan([], 24, moe=False)["gpu_layers"], 0)

    def test_the_kind_of_drive_is_found(self):
        with tempfile.TemporaryDirectory() as folder, unittest.mock.patch.object(hardware, "SYS", folder):
            place = Path(folder, "class/block")
            for name, turning in (("nvme0n1", "0"), ("sda", "0"), ("sdb", "1")):
                (place / name / "queue").mkdir(parents=True)
                (place / name / "queue/rotational").write_text(turning)
            (place / "nvme0n1/nvme0n1p2").mkdir()
            (place / "nvme0n1p2").symlink_to("nvme0n1/nvme0n1p2")
            for name, below in (("dm-0", "nvme0n1p2"), ("dm-1", "sdb")):
                (place / name / "slaves" / below).mkdir(parents=True)
            rates = {name: hardware.hardware.pace(name) for name in ("nvme0n1p2", "dm-0", "sda", "sdb", "dm-1", "gone", "")}
        self.assertTrue(rates["nvme0n1p2"] == rates["dm-0"] > planner.QUICK > rates["sda"] > rates["sdb"] == rates["dm-1"] > 0)
        self.assertEqual((rates["gone"], rates[""]), (0, 0))


class MailTests(unittest.TestCase):
    def mail(self, *lines):
        return email.message_from_bytes(b"\r\n".join(lines))

    def test_broken_heads_and_unknown_alphabets_can_be_read(self):
        heads = {b"=?utf-8?b?a?=": "=?utf-8?b?a?=", "Grüße".encode("latin-1"): "Grüße", "Grüße".encode(): "Grüße", b"=?x-odd?q?hi=20there?=": "hi there", b"=?utf-8?q?J=C3=B6rg?=\r\n is here": "Jörg is here"}
        for raw, wanted in heads.items():
            self.assertEqual(connectors.decode(self.mail(b"Subject: " + raw, b"", b"hi")["Subject"]), wanted)
        for name in (b"x-odd", b'"utf-8; format=flowed"', b"iso-8859-1"):
            self.assertEqual(connectors.body_of(self.mail(b"Content-Type: text/plain; charset=" + name, b"", b"\xfcber"))[0], "über")

    def test_only_the_real_address_is_the_sender(self):
        for raw, wanted in ((b"Owner <Owner@x.com>", True), (b"owner@x.com", True), (b"=?utf-8?q?J=C3=B6rg?=\r\n <owner@x.com>", True), (b"=?utf-8?q?owner=40x.com=20=3C?= <evil@y.com>", False), (b'"owner@x.com" <evil@y.com>', False), (b"owner@x.com <evil@y.com>", False)):
            self.assertEqual(connectors.sender(self.mail(b"From: " + raw, b"", b"hi")) == "owner@x.com", wanted)

    def test_one_bad_mail_does_not_hide_the_others(self):
        mails = {b"1": b"Subject: Dinner\r\nFrom: a@b.c\r\n\r\n", b"2": b"Subject: =?utf-8?b?a?=\r\nFrom: \xfc@b.c\r\n\r\n"}
        box = SimpleNamespace(uid=lambda command, *rest: ("OK", [b"1 2"]) if command == "search" else ("OK", [(b"", mails[rest[0]])]), list=lambda: ("OK", [b'(\\Sent) "/" Sent', (b'() "/" {5}', b"Stuff"), b""]), logout=lambda: None)
        with unittest.mock.patch.object(connectors, "mailbox", lambda *_: box):
            self.assertEqual([row["subject"] for row in connectors.mail({}, "list", {})], ["=?utf-8?b?a?=", "Dinner"])
            self.assertEqual(len(connectors.mail({}, "folders", {})), 2)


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

    def test_long_recordings_are_cut_where_it_is_quiet(self):
        loud, calm = array.array("h", [9000, -9000] * 1600).tobytes(), array.array("h", [40, -40] * 1600).tobytes()
        audio = loud * 95 + calm * 3 + loud * 205
        parts = list(voice.portions(audio))
        self.assertEqual(b"".join(parts), audio)
        self.assertTrue(all(len(part) % 2 == 0 and len(part) <= 24 * 32000 for part in parts))
        self.assertTrue(95 * 6400 <= len(parts[0]) <= 98 * 6400)
        self.assertEqual(list(voice.portions(loud)), [loud])

    def test_sentences_that_the_speech_model_skips_are_heard_again(self):
        try:
            import numpy
        except ImportError:
            self.skipTest("numpy is only in the speech engine")
        from atlas.voice_worker import Worker
        worker = Worker.__new__(Worker)
        worker.np = numpy
        whole = ([" First", " end", " now", "."], [0.2, 8.2, 10.2, 10.7])
        for levels, answers, said in (
            ((1, 0, 0, 1, 1, 0, 0, 0, 1, 0, 1), [whole, ([" a", " lost", " sen", "tence"], [2.6, 3.0, 3.5, 4.1])], "First a lost sentence end now."),
            ((1, 0, 0, 1, 1, 0, 0, 0, 1, 0, 1), [whole, ([" Yeah", "."], [2.6, 4.0])], "First end now."),
            ((1, 1, 0, 0, 0, 0, 1, 1, 0, 0, 0), [([], []), ([" one", " two"], [0.4, 1.6]), ([" three", " four"], [2.4, 4.0])], "one two three four"),
            ((1, 0, 0, 0, 0, 0), [([" Only", " quiet"], [0.1, 0.8])], "Only quiet"), ((0, 0, 0), [([], [])], ""),
        ):
            with self.subTest(said):
                def decode(stream):
                    tokens, times = answers.pop(0)
                    stream.result = SimpleNamespace(text="".join(tokens), tokens=tokens, timestamps=times)
                worker.recogniser = SimpleNamespace(create_stream=lambda: SimpleNamespace(accept_waveform=lambda rate, samples: None), decode_stream=decode)
                audio = numpy.concatenate([numpy.full(16000, 0.3 * level, dtype=numpy.float32) for level in levels])
                self.assertEqual(worker.listen(audio, 16000), said)
                self.assertEqual(answers, [])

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
