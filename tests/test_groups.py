import json
import time
import unittest
from datetime import date, timedelta
from types import SimpleNamespace
from unittest import mock

import stand_in
from base import PLACE, Base, begin, quiet, wait
from atlas import agent, api, bots, brain, briefing as morning, diary, routines, system, tools
from atlas.briefing import briefing
from atlas.groups import addressed, groups
from atlas.store import marks, settings, store
from atlas.tasks import tasks
from atlas.tools import work


def setUpModule():
    begin()


class NameTests(unittest.TestCase):
    crew = [{"id": "s", "name": "Susan"}, {"id": "t", "name": "Tom"}, {"id": "a", "name": "Ana María"}]

    def test_who_is_meant(self):
        for text, wanted in (
            ("susan what did you find", "s"), ("What did you find, Susan?", "s"), ("Hey Tom, look at Susan's list", "t"), ("susan what did tom find", "s"), ("What did you all find?", "sta"), ("tomorrow at 9", "sta"),
            ("Tom and Susan, go on", "ts"), ("@tom ask susan later", "t"), ("ana maria please help", "a"), ("Is Susan's list good?", "sta"), ("", "sta"), ("Hallo Susan und Tom, los", "st"), ("ok, and now tom", "t"),
            ("Susan writes about bees. Tom writes about whales.", "st"), ("Susan looks for sources and Tom writes the text", "st"), ("tom draw the pictures, susan make a list, ana maria check it", "tsa"), ("Susan: sources\n- Tom: the text", "st"),
            ("Susan, ask Ana María, Tom and the others", "s"), ("Susan, look at the list. Tom's list is better", "s"), ("Susan, write to tom and ana maria", "s"),
        ):
            self.assertEqual("".join(addressed(text, self.crew)), wanted, text)


class Crew(Base):
    def setUp(self):
        super().setUp()
        for team in groups.listing():
            groups.remove(team["id"])
        settings.set("briefing", None)
        self.tom = bots.create("Tom", preset="full")
        self.addCleanup(bots.remove, self.tom["id"])
        self.team = groups.create("Studio", [self.bot["id"], self.tom["id"]], "Making films")
        self.chat = groups.chat_of(self.team["id"])
        stand_in.seen.clear()

    def said(self, chat=None):
        names = {self.bot["id"]: "Susan", self.tom["id"]: "Tom"}
        return [(names.get(row.get("who")), row["content"]) for row in store.messages((chat or self.chat)["id"]) if row["role"] == "assistant" and row["content"]]

    def ask(self, text):
        tasks.send(self.chat["id"], text)
        self.assertTrue(wait(lambda: not groups.rounds and not tasks.runs))
        quiet()

    def home(self, bot=None):
        return brain.of_team(self.team, bot)


class GroupTests(Crew):
    def test_everybody_answers_in_turn(self):
        self.script({"text": "I found a list."}, {"text": "I add the pictures."})
        self.ask("What do we have?")
        self.assertEqual(self.said(), [("Susan", "I found a list."), ("Tom", "I add the pictures.")])
        second = json.dumps(stand_in.seen[1]["messages"])
        self.assertIn("[Susan wrote in the group]", second)
        self.assertIn("You are in the group", second)
        self.assertNotIn("[Tom wrote in the group]", second)

    def test_only_the_named_one_answers(self):
        self.script({"text": "Here you are."})
        self.ask("tom what did you find")
        self.assertEqual(self.said(), [("Tom", "Here you are.")])
        self.script({"text": "Fine."})
        self.ask("Susan, and you?")
        self.assertIn("[To Tom]", json.dumps(next(item for item in reversed(stand_in.seen) if "tools" in item)["messages"]))

    def test_work_of_others_is_not_shown_as_own(self):
        self.script({"calls": [("run_command", {"command": "echo secret-step"})]}, {"text": "The command worked."}, {"text": "Good."})
        self.ask("Go on")
        self.assertEqual([name for name, _ in self.said()], ["Susan", "Tom"])
        last = [item for item in stand_in.seen if "tools" in item][-1]
        self.assertNotIn("secret-step", json.dumps(last["messages"][1:]))

    def test_stop_ends_the_round(self):
        self.script({"text": "word " * 400, "slow": 0.02}, {"text": "Never"})
        tasks.send(self.chat["id"], "Go on")
        self.assertTrue(wait(lambda: tasks.running(self.chat["id"]) and tasks.running(self.chat["id"]).live and tasks.running(self.chat["id"]).live["text"]))
        tasks.stop(self.chat["id"])
        self.assertTrue(wait(lambda: not groups.rounds and not tasks.runs))
        self.assertEqual([name for name, _ in self.said()], ["Susan"])

    def test_a_failure_does_not_stop_the_others(self):
        self.script({"status": 500, "text": "crashed"}, {"text": "I am here."})
        self.ask("Hello")
        self.assertEqual(self.said(), [("Tom", "I am here.")])

    def test_a_message_while_somebody_works(self):
        self.script({"text": "word " * 60, "slow": 0.02}, {"text": "Tom here."})
        tasks.send(self.chat["id"], "Susan, count")
        self.assertTrue(wait(lambda: tasks.running(self.chat["id"]) and tasks.running(self.chat["id"]).live))
        tasks.send(self.chat["id"], "Tom, are you there?")
        self.assertTrue(wait(lambda: not groups.rounds and not tasks.runs))
        self.assertEqual([name for name, _ in self.said()], ["Susan", "Tom"])
        self.assertEqual([row["content"] for row in store.messages(self.chat["id"]) if row["role"] == "user" and not row.get("hidden")], ["Susan, count", "Tom, are you there?"])

    def test_notes(self):
        susan, tom = self.home(self.bot), self.home(self.tom)
        susan.save("Knowledge", "Light", "Soft light is best")
        tom.save("Knowledge", "Susan: Light", "Soft light is best in the morning")
        tom.save("Knowledge", "Sound", "Use a pop filter")
        susan.save("Skills", "Cut a film", "Steps")
        tom.save("About me", "Mood", "Calm")
        susan.log("Hello")
        found = {note["title"]: note["body"] for note in self.home().notes()}
        self.assertEqual(found["Susan: Light"], "Soft light is best in the morning")
        self.assertIn("Tom: Sound", found)
        self.assertIn("Cut a film", found)
        self.assertNotIn("Mood", " ".join(found))
        self.assertTrue(brain.of_bot(self.tom["id"]).find("Mood"))
        self.assertIn("Susan: Hello", found[time.strftime("%Y-%m-%d")])
        self.assertFalse(any("Light" in note["title"] for note in brain.shared().notes()))
        self.assertTrue(any(layer.key == self.home().key for layer in brain.of_chat({"id": "x", "bot_id": self.bot["id"]}).layers()))
        self.assertEqual(brain.open_brain(self.home().key).name, "Studio")

    def test_background_work_waits_in_line(self):
        self.script({"text": "word " * 80, "slow": 0.02}, {"text": "One."}, {"text": "Two."}, {"text": "Two."})
        first = tasks.start(self.bot, "One", "Do one", origin=self.chat["id"])
        self.assertTrue(wait(lambda: tasks.running(first["chat_id"]).live))
        second = tasks.start(self.tom, "Two", "Do two", origin=self.chat["id"])
        self.assertTrue(wait(lambda: "other work" in store.get("tasks", second["id"])["activity"]))
        self.reach(second, "completed")
        self.assertEqual(self.state(first), "completed")
        self.assertFalse(groups.lines[self.team["id"]])
        self.assertEqual([name for name, _ in self.said()], ["Susan", "Tom"])
        self.assertIn("Tom: ", "\n".join(diary.read(self.home())[time.strftime("%Y-%m-%d")]))
        self.assertFalse(diary.read(brain.of_bot(self.tom["id"])).get(time.strftime("%Y-%m-%d")))

    def test_background_work_at_the_same_time(self):
        api.ACTIONS["group.update"](group_id=self.team["id"], parallel=True)
        self.script({"text": "word " * 60, "slow": 0.02}, {"text": "word " * 60, "slow": 0.02}, *[{"text": "Done."}] * 4)
        both = [tasks.start(bot, bot["name"], "Do it", origin=self.chat["id"]) for bot in (self.bot, self.tom)]
        self.assertTrue(wait(lambda: all((run := tasks.running(task["chat_id"])) and run.live and run.live["text"] for task in both)))
        for task in both:
            self.reach(task, "completed")
        self.assertEqual(sorted(name for name, _ in self.said()), ["Susan", "Tom"])
        self.assertFalse(groups.lines[self.team["id"]])

    def test_different_models_still_take_turns(self):
        for key, kind in (("near-one", "local"), ("near-two", "local"), ("far", "external")):
            store.put("models", {"id": key, "kind": kind, "name": key})
            self.addCleanup(store.delete, "models", "id=?", (key,))
        run = lambda model: SimpleNamespace(chat_id="x", group=self.team["id"], model=model)
        self.assertTrue(groups.blocks(run("near-one"), run("near-one")))
        groups.update(self.team["id"], {"parallel": True})
        for one, two, blocked in (("near-one", "near-one", False), ("near-one", "near-two", True), ("near-one", "far", False), ("far", "near-two", False)):
            self.assertEqual(groups.blocks(run(one), run(two)), blocked, (one, two))

    def test_who_works_at_the_same_time_is_told_so(self):
        for parallel in (False, True):
            groups.update(self.team["id"], {"parallel": parallel})
            self.script({"text": "I take the list."}, {"text": "I take the pictures."})
            stand_in.seen.clear()
            self.ask("Prepare the film")
            asked = [json.dumps(item["messages"]) for item in stand_in.seen if "tools" in item]
            self.assertEqual(["You all work at the same time here" in text for text in asked], [parallel] * 2)
            self.assertEqual(self.said()[-2:], [("Susan", "I take the list."), ("Tom", "I take the pictures.")])

    def test_work_moves_to_the_background(self):
        groups.update(self.team["id"], {"parallel": True})
        def reply(body):
            text = json.dumps(body["messages"])
            who = "Susan" if "You are Susan, a personal" in text else "Tom"
            place = PLACE / f"{who}.txt"
            if "tools" not in body or f"Report of {who}" in text:
                return {"text": "Fine."}
            if place.exists():
                return {"text": f"Report of {who}"}
            return {"text": "" if "## You are working on a background task" in text else f"{who} takes one.", "calls": [("write_file", {"path": str(place), "content": who})], "slow": 0.02}
        self.script(*[reply] * 20)
        most = []
        tasks.send(self.chat["id"], "Write two parts")
        self.assertTrue(wait(lambda: most.append(sum(run.kind == "task" for run in list(tasks.runs.values()))) or not tasks.runs and not groups.rounds))
        self.assertEqual((PLACE / "Susan.txt").read_text() + (PLACE / "Tom.txt").read_text(), "SusanTom")
        said = self.said()
        self.assertEqual(sorted(said), sorted([("Susan", "Susan takes one."), ("Tom", "Tom takes one."), ("Susan", "Report of Susan"), ("Tom", "Report of Tom")]))
        notes = [row for row in store.messages(self.chat["id"]) if row["role"] == "note"]
        self.assertEqual([row["who"] for row in notes], [self.bot["id"], self.tom["id"]])
        asked = store.messages(notes[0]["link"])[0]
        self.assertEqual(asked["content"], "Write two parts")
        self.assertIn("Tom got the same message", asked["extra"])
        self.assertIn("Susan: Susan takes one.", asked["extra"].replace("You:", "Susan:"))
        quiet()

    def test_work_of_one_moves_too_and_keeps_the_chat_free(self):
        groups.update(self.team["id"], {"parallel": True})
        self.script({"calls": [("run_command", {"command": "echo one"})]}, {"text": "word " * 60, "slow": 0.02}, {"text": "Tom here."}, *[{"text": "Done."}] * 4)
        tasks.send(self.chat["id"], "Susan, look around")
        self.assertTrue(wait(lambda: not groups.rounds and any(run.kind == "task" and run.live and run.live["text"] for run in list(tasks.runs.values()))))
        tasks.send(self.chat["id"], "Tom, are you there?")
        self.assertTrue(wait(lambda: ("Tom", "Tom here.") in self.said()))
        self.assertTrue(any(run.kind == "task" for run in list(tasks.runs.values())))
        self.assertIn("[ATLAS: Susan works on this in the background", json.dumps([item for item in stand_in.seen if "tools" in item][-1]["messages"]))
        self.assertTrue(wait(lambda: not tasks.runs))
        self.assertEqual(self.said()[-1][0], "Susan")
        quiet()

    def test_routines_report_to_the_group(self):
        item = routines.save(self.tom["id"], "Look", "Look around", {"kind": "daily", "time": "07:00"}, group=self.team["id"])
        self.script({"text": "All calm."}, {"text": "All calm."})
        task = routines.run(item)
        self.reach(task, "completed")
        self.assertEqual(self.said(), [("Tom", "All calm.")])

    def test_members(self):
        self.assertRaisesRegex(ValueError, "at least two", groups.create, "Small", [self.bot["id"]])
        self.assertRaisesRegex(ValueError, "name", groups.create, " ", [self.bot["id"], self.tom["id"]])
        twin = bots.create("tom")
        self.assertRaisesRegex(ValueError, "same name", groups.update, self.team["id"], {"members": [twin["id"], self.tom["id"]]})
        eva = bots.create("Eva")
        groups.update(self.team["id"], {"members": [self.bot["id"], self.tom["id"], eva["id"]]})
        bots.remove(eva["id"])
        bots.remove(twin["id"])
        self.assertEqual(groups.get(self.team["id"])["members"], [self.bot["id"], self.tom["id"]])

    def test_api(self):
        chat = api.ACTIONS["chat.new"](bot_id=self.team["id"], model="x", effort="high")
        self.assertEqual((chat["kind"], chat["effort"], "model" in chat), ("group", "", False))
        self.script({"text": "Yes."})
        api.ACTIONS["chat.send"](chat_id=chat["id"], text="Tom?")
        self.assertTrue(wait(lambda: not groups.rounds and not tasks.runs))
        quiet()
        rows = [row for row in api.ACTIONS["chat.messages"](chat_id=chat["id"])["messages"] if row["role"] in ("user", "assistant")]
        self.assertEqual([row["role"] for row in rows], ["user", "assistant"])
        copy = api.ACTIONS["chat.fork"](chat_id=chat["id"], message_id=rows[-1]["id"])
        self.assertEqual((copy["group"], len(self.said(copy))), (self.team["id"], 1))
        self.assertEqual(api.ACTIONS["state"]()["groups"][0]["name"], "Studio")

    def test_removing_keeps_the_bots(self):
        self.home(self.bot).save("Knowledge", "Light", "Soft")
        folder = self.home().folder
        groups.remove(self.team["id"])
        self.assertFalse(folder.exists() or store.get("chats", self.chat["id"]) or groups.listing())
        self.assertTrue(store.get("bots", self.tom["id"]))


class SummaryTests(Crew):
    def test_one_note_with_every_day(self):
        home = brain.of_bot(self.bot["id"])
        home.save("Logs", diary.TITLE, "## 2026-01-02 Friday\n- 10:00 Old work")
        line = diary.add(home, "Sort the folder")
        self.assertEqual(diary.add(home, "Sorted 12 files into folders", line)[8:], "Sorted 12 files into folders")
        diary.add(home, "Wrote a letter")
        body = home.find(diary.TITLE)["body"]
        self.assertTrue(body.startswith(f"## {date.today().isoformat()} "))
        self.assertNotIn("Sort the folder", body)
        self.assertLess(body.index("Sorted 12"), body.index("Wrote a letter"))
        self.assertIn("## 2026-01-02 Friday\n- 10:00 Old work", body)
        self.assertEqual(sum(1 for note in home.notes() if note["title"] == diary.TITLE), 1)
        self.assertNotIn(diary.TITLE, brain.lately(home))

    def test_the_right_day(self):
        today = date.today()
        for text, back in (("", 0), ("today", 0), ("Yesterday", 1), ("3 days ago", 3), ((today - timedelta(days=5)).strftime("%A"), 5), (today.strftime("%A").lower(), 7), ((today - timedelta(days=40)).isoformat(), 40), ((today - timedelta(days=2)).strftime("%d.%m.%Y"), 2)):
            self.assertEqual(diary.which(text), today - timedelta(days=back), text)
        self.assertRaisesRegex(ValueError, "Give the day", diary.which, "someday")

    def test_after_a_task(self):
        chat = tasks.new_chat(self.bot)
        self.script({"calls": [("run_command", {"command": "true"})]}, {"text": "The folder is sorted."})
        tasks.send(chat["id"], "Sort my folder")
        self.assertTrue(wait(lambda: not tasks.runs))
        quiet()
        run = SimpleNamespace(brain=brain.of_chat(chat))
        self.assertRegex(work.work_summary(run), r"- \d\d:\d\d A title|Sort my folder")
        self.assertIn("Nothing is noted", work.work_summary(run, "yesterday"))

    def test_better_words_from_the_model(self):
        susan, tom = self.home(self.bot), self.home(self.tom)
        runs = [SimpleNamespace(bot=self.bot, brain=susan, noted=diary.add(susan, "Go on"), used_tools=1, last_text=""), SimpleNamespace(bot=self.tom, brain=tom, noted="", used_tools=0, last_text="x" * 500)]
        for run in runs:
            run.round = SimpleNamespace(runs=runs)
        agent.note_done(runs[1], [{"name": "Susan", "text": "Collected five sources"}, {"name": "Tom", "text": "Drew the cover"}, {"name": "Nobody", "text": "Something strange"}, None])
        self.assertEqual([line[8:] for line in diary.read(self.home())[time.strftime("%Y-%m-%d")]], ["Susan: Collected five sources", "Tom: Drew the cover"])
        before = diary.read(self.home())
        agent.note_done(runs[0], [{"name": "Susan", "text": "写入了一个文件，包含一个视频创意"}], "Write a file")
        runs[1].last_text = "Hello"
        agent.note_done(runs[1], [{"name": "Tom", "text": "Said hello to the user"}])
        self.assertEqual(diary.read(self.home()), before)
        self.assertIn("In the group Studio:\n- ", diary.tell(brain.of_chat({"id": "x", "bot_id": self.tom["id"]}), date.today()))
        self.assertNotIn("Susan", diary.tell(brain.of_chat({"id": "x", "bot_id": self.tom["id"]}), date.today()))

    def test_without_an_entry_the_log_helps(self):
        home = brain.of_bot(self.bot["id"])
        home.save("Logs", "2026-02-03", "- 09:00 Message in ATLAS: Hello\n- 09:01 Problem while reading")
        text = diary.tell(home, "2026-02-03")
        self.assertIn("Hello", text)
        self.assertNotIn("Problem", text)


class BriefingTests(Crew):
    def setUp(self):
        super().setUp()
        marks.set("briefed", None)
        briefing.last, briefing.fresh = 0, True
        for patch in (mock.patch.object(system, "locked", lambda: False), mock.patch.object(morning, "status", lambda: {"ready": True})):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(settings.set, "briefing", None)

    def test_only_one_has_it(self):
        briefing.change("bot", self.bot["id"])
        self.assertTrue(briefing.mine(SimpleNamespace(bot=self.bot, group="")))
        self.assertFalse(briefing.mine(SimpleNamespace(bot=self.tom, group="")))
        briefing.change("group", self.team["id"])
        self.assertFalse(briefing.mine(SimpleNamespace(bot=self.bot, group="")))
        self.assertTrue(briefing.mine(SimpleNamespace(bot=self.bot, group=self.team["id"])))
        briefing.change("bot", self.bot["id"], on=False)
        self.assertTrue(briefing.plan())
        groups.remove(self.team["id"])
        self.assertFalse(briefing.plan())

    def test_what_is_in_it(self):
        home = brain.of_bot(self.bot["id"])
        yesterday = date.today() - timedelta(days=1)
        home.save("Logs", diary.TITLE, f"## {yesterday.isoformat()} Day\n- 10:00 Sorted the photos")
        briefing.change("bot", self.bot["id"], wish="The weather in Rome")
        text = briefing.facts(self.bot, home)
        for part in ("(yesterday)", "Sorted the photos", "The weather in Rome", "Open tasks:\nnone"):
            self.assertIn(part, text)

    def test_at_startup_in_the_chat(self):
        shown = []
        self.script({"text": "Good morning."})
        settings.set("briefing", {"kind": "bot", "id": self.bot["id"], "startup": True, "voice": False, "wish": ""})
        clock = time.localtime
        with mock.patch.object(morning.bus, "emit", lambda kind, **more: shown.append(more.get("chat_id")) if kind == "goto" else None), mock.patch.object(time, "localtime", lambda *moment: time.struct_time((*clock(*moment)[:3], 12, *clock(*moment)[4:]))):
            briefing.tick()
            self.assertTrue(wait(lambda: shown and not tasks.runs))
        quiet()
        rows = [row for row in store.messages(shown[0]) if not row.get("hidden")]
        self.assertEqual([row["content"] for row in rows], ["Good morning."])
        briefing.fresh = True
        briefing.tick()
        self.assertEqual(len(shown), 1)

    def test_switching_on_waits_for_the_next_start(self):
        briefing.change("bot", self.bot["id"], startup=True)
        with mock.patch.object(briefing, "greet") as greet:
            briefing.tick()
            time.sleep(0.1)
            self.assertFalse(greet.called)
            with mock.patch.object(system, "locked", lambda: True):
                briefing.tick()
            briefing.tick()
            self.assertTrue(wait(lambda: greet.called or time.localtime().tm_hour < 4))

    def test_a_group_speaks_one_by_one(self):
        spoken = []

        def aloud(text, speaker, speed=1.0, key=""):
            spoken.append(text)
            return SimpleNamespace(playing=False, live=True)
        self.script({"text": "Susan part."}, {"text": "Tom part."})
        briefing.change("group", self.team["id"])
        with mock.patch.object(morning.voice, "read_aloud", aloud):
            chat = briefing.start(True)
            self.assertTrue(wait(lambda: len(spoken) == 2 and not groups.rounds and not tasks.runs))
        self.assertEqual(spoken, ["Susan part.", "Tom part."])
        self.assertEqual(self.said(chat), [("Susan", "Susan part."), ("Tom", "Tom part.")])
        asked = [json.dumps(item["messages"]) for item in stand_in.seen if "tools" in item]
        self.assertIn("Start with one short greeting", asked[0])
        self.assertIn("start without a greeting", asked[1])

    def test_a_briefing_is_not_work(self):
        self.script({"calls": [("run_command", {"command": "echo sunny"})]}, {"text": "It is sunny."})
        briefing.change("bot", self.bot["id"], wish="The weather")
        chat = briefing.start()
        self.assertTrue(wait(lambda: not tasks.runs))
        quiet()
        task = store.all("tasks", "chat_id=?", (chat["id"],))[0]
        self.assertTrue(task["title"].startswith("Daily briefing"))
        self.assertFalse(any(diary.read(brain.of_bot(self.bot["id"])).values()))

    def test_stop_ends_all_reading(self):
        briefing.items = [("One", self.bot["id"], ""), ("Two", self.tom["id"], "")]
        spoken = []
        with mock.patch.object(morning.voice, "read_aloud", lambda text, *more: spoken.append(text) or SimpleNamespace(playing=False, live=False)):
            briefing.speak()
        self.assertEqual((spoken, briefing.items), (["One"], []))

    def test_on_request(self):
        briefing.change("bot", self.bot["id"])
        chat = tasks.new_chat(self.bot)
        run = agent.Run(chat, self.bot)
        self.assertIn("daily_briefing", [item.name for item in tools.offered(run)])
        with mock.patch.object(work, "status", lambda: {"ready": True}):
            self.assertIn("read aloud", work.daily_briefing(run, True))
        self.assertTrue(run.aloud)
        other = agent.Run(tasks.new_chat(self.tom), self.tom)
        self.assertNotIn("daily_briefing", [item.name for item in tools.offered(other)])


if __name__ == "__main__":
    unittest.main()
