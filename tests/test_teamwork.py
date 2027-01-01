import json
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import stand_in
from base import PLACE, Base, begin, quiet, wait
from test_groups import Crew
from atlas import agent, api, awake, bots, teamwork, tools
from atlas.groups import groups, named
from atlas.store import settings, store
from atlas.tasks import tasks


def setUpModule():
    begin()


class CalledTests(unittest.TestCase):
    crew = [{"id": "s", "name": "Susan"}, {"id": "t", "name": "Tom"}, {"id": "a", "name": "Ana María"}, {"id": "b", "name": "Tom-Bot"}]

    def test_who_is_called(self):
        for text, wanted in (
            ("@Tom write the text", "t"), ("**@Tom**: write it. @Susan: check it", "ts"), ("Tom, write the text", ""), ("@Tom's text is good", ""), ("mail me at a@tom.de", ""), ("@Ana, and @susan", "as"),
            ("@Ana María please", "a"), ("@all go", "stab"), ("@Everyone go, first @Tom", "tsab"), ("```\n@Tom\n```", ""), ("@Tom-Bot, look", "b"), ("@tomorrow", ""), ("", ""), ("`@Tom` do it", "t"),
        ):
            self.assertEqual("".join(teamwork.called(text, self.crew)), wanted, text)
        self.assertEqual(teamwork.called("@Tom and @Susan", self.crew, "t"), ["s"])

    def test_a_name_in_the_middle_leaves_it_to_the_first(self):
        for text, wanted in (
            ("Make a site. Tom and Susan can work at the same time.", ""), ("Tom, make a site with Susan", "t"), ("What did you find, Tom?", "t"), ("Make a site about Tom", ""), ("hey susan and tom, begin", "st"), ("Begin with the text @Tom", "t"),
        ):
            self.assertEqual("".join(named(text, self.crew[:3], True)), wanted, text)

    def test_everybody(self):
        for text, wanted in (("@all hello", True), ("Hey everyone, what can you do?", True), ("Everyone should see my website", True), ("Make a site for everyone", False), ("Alle Dateien sortieren", False), ("Tom, go", False)):
            self.assertEqual(teamwork.everybody(text), wanted, text)

    def test_how_long_the_team_should_work(self):
        evening = time.mktime((2027, 1, 1, 22, 0, 0, 0, 0, -1))
        for text, wanted in (
            ("Write a poem and keep improving the folder until I stop you.", -1), ("Go on until I tell you to stop", -1), ("work on my site forever", -1), ("Don't stop until I say stop!", -1), ("keep going non-stop", -1),
            ("Work on it all night", 480), ("Work on it for 3 hours", 180), ("keep going for the next 1.5 hours please", 90), ("Continue for half an hour", 30), ("Work for two days", 2880), ("work for 90 minutes", 90),
            ("Work until 7 in the morning", 540), ("Work until 7:30", 570), ("work until 7 a.m. and then report", 540), ("Keep working until 11", 60), ("keep working until 11pm", 60), ("work until midnight", 120), ("keep improving it until tomorrow morning", 540),
            ("Write a script that runs until I stop it", 0), ("Write about people who work all night", 0), ("Work on page 3 until 7 files are done", 0), ("The meeting is for 3 hours", 0), ("I work for 8 hours a day, make a plan", 0), ("Make a website", 0), ("```\nkeep going forever\n```", 0), ("", 0), ("work until 99:99", 0),
            ("I want you to work all night on it", 480), ("The team should keep improving the folder until I stop you.", -1), ("@Tom keep writing for an hour", 60), ("Tom, go on until 6:15 am", 495), ("Make a plan and work for 2 hours", 120), ("Work forever", -1),
            ("keep the files until 7", 0), ("Keep my computer awake for 2 hours", 0), ("Create a list of songs for 3 hours of working out", 0), ("Plan my work for 3 hours tomorrow", 0), ("The program should keep running until I press stop", 0), ("Improve the text so it works forever", 0),
            ("I am going to work for 8 hours, make a playlist", 0), ("Continue the story about the man who slept for 3 hours", 0), ("Work out for 3 hours", 0),
        ):
            self.assertEqual(teamwork.working_time(text, evening), wanted, text)


class TeamTests(Crew):
    def setUp(self):
        super().setUp()
        groups.update(self.team["id"], {"team": True, "roles": {self.bot["id"]: "Planner", self.tom["id"]: "Writer"}})
        self.turns = []

    def said(self, chat=None):
        names = {bot["id"]: bot["name"] for bot in bots.listing()}
        return [(names.get(row.get("who")), row["content"]) for row in store.messages((chat or self.chat)["id"]) if row["role"] == "assistant" and row["content"]]

    def play(self, **lines):
        lines = {name: list(words) for name, words in lines.items()}

        def reply(body):
            text = json.dumps(body["messages"], ensure_ascii=False)
            who = next(name for name in ("Susan", "Tom", "Eva") if f"You are {name}, a personal" in text or f"You are {name}. Write precise" in text)
            self.turns.append((who, text))
            words = lines.get(who) or []
            step = words.pop(0) if words else {"text": "Nothing left."}
            step = step if isinstance(step, dict) else {"text": step}
            return step
        self.script(*[reply] * 200)

    def over(self, seconds=15):
        self.assertTrue(wait(lambda: not groups.rounds and not tasks.runs, seconds), [run.view() for run in tasks.runs.values()])
        quiet()

    def last(self, who):
        return [text for name, text in self.turns if name == who][-1]

    def crew(self):
        return (store.get("chats", self.chat["id"]) or {}).get("crew")

    def test_one_gives_work_to_another(self):
        self.play(Susan=["@Tom write the text about bees.", "The text is done."], Tom=["The text is in bees.md."])
        self.ask("Make a page about bees")
        self.assertEqual(self.said(), [("Susan", "@Tom write the text about bees."), ("Tom", "The text is in bees.md."), ("Susan", "The text is done.")])
        first = self.turns[0][1]
        for words in ("Your role in this group: Planner", "Tom (Writer)", "You lead this team", "@Tom write the text"):
            self.assertIn(words, first)
        self.assertIn("Susan gave you work in the group", self.turns[1][1])
        self.assertIn("Susan wrote for you: write the text about bees.", self.turns[1][1])
        self.assertNotIn("You lead this team", self.turns[1][1])
        self.assertIn("Tom finished what you asked for", self.turns[2][1])
        found = [task for task in store.all("tasks", "chat_id=?", (self.chat["id"],))]
        self.assertEqual([(task["state"], task["instructions"], task["result"]) for task in found], [("completed", "Make a page about bees", "The text is done.")])
        self.assertIsNone(self.crew())

    def test_without_a_name_only_the_first_answers(self):
        self.play(Susan=["Yes."])
        self.ask("Is it late?")
        self.assertEqual(self.said(), [("Susan", "Yes.")])
        self.assertFalse(store.all("tasks", "chat_id=?", (self.chat["id"],)))
        self.play(Susan=["Here."], Tom=["Here too."])
        self.ask("@all are you there?")
        self.assertEqual(self.said()[1:], [("Susan", "Here."), ("Tom", "Here too.")])
        self.play(Tom=["I am."])
        self.ask("Tom, are you there?")
        self.assertEqual(self.said()[-1], ("Tom", "I am."))

    def test_work_given_before_a_tool_counts_too(self):
        self.play(Susan=[{"text": "@Tom write the text.", "calls": [("run_command", {"command": "echo folder"})]}, "The folder is ready.", "All done."], Tom=["Written."])
        self.ask("Make a page")
        self.assertEqual(self.said(), [("Susan", "@Tom write the text."), ("Susan", "The folder is ready."), ("Tom", "Written."), ("Susan", "All done.")])

    def test_work_given_with_the_tool(self):
        self.play(Susan=[{"calls": [("ask_colleague", {"name": "@tom", "message": "Add a class to the list.\n\nAsk @Susan if something is open."})]}, "One thing is open.", "All done."], Tom=["Fixed."])
        self.ask("Make a page")
        self.assertEqual(self.said(), [("Susan", "One thing is open.\n\n@Tom Add a class to the list.\nAsk Susan if something is open."), ("Tom", "Fixed."), ("Susan", "All done.")])
        self.assertIn("Susan wrote for you: Add a class to the list.", next(text for who, text in self.turns if who == "Tom"))
        self.play(Susan=[{"calls": [("ask_colleague", {"name": "Otto", "message": "Go"})]}, "Nobody is called Otto."])
        self.ask("Ask Otto")
        row = [row for row in store.messages(self.chat["id"]) if row["role"] == "tool"][-1]
        self.assertFalse(row["ok"])
        self.assertIn("Your colleagues: Tom", row["content"])

    def test_nobody_waits_for_somebody_who_cannot_begin(self):
        self.play(Susan=[{"calls": [("ask_colleague", {"name": "Tom", "message": "Write the text"})]}, {"calls": [("wait", {"seconds": 600})]}, "Tom begins.", "All done.", {"text": "@Tom check the text", "calls": [("wait", {"seconds": 600})]}, "Tom begins.", "All done."], Tom=["Written.", "Checked."])
        self.ask("Make a page")
        self.ask("Check it")
        self.assertEqual([text for name, text in self.said() if name == "Tom"], ["Written.", "Checked."])
        self.assertEqual([row["ok"] for row in store.messages(self.chat["id"]) if row.get("name") == "wait"], [False, False])

    def test_the_tool_works_in_the_background_too(self):
        groups.update(self.team["id"], {"parallel": True})
        self.play(Susan=["@Tom write the text", "All done."], Tom=[{"text": "I begin.", "calls": [("run_command", {"command": "echo text"})]}, {"calls": [("run_command", {"command": "echo text"})]}, {"calls": [("ask_colleague", {"name": "Susan", "message": "Which title?"})]}, "I need a title.", "Written."])
        self.ask("Make a page")
        self.assertIn(("Tom", "I need a title.\n\n@Susan Which title?"), self.said())

    def test_work_goes_down_and_comes_back(self):
        eva = bots.create("Eva", preset="full")
        self.addCleanup(bots.remove, eva["id"])
        groups.update(self.team["id"], {"members": [self.bot["id"], self.tom["id"], eva["id"]]})
        self.play(Susan=["@Tom the text. @Eva the picture.", "All finished."], Tom=["@Eva which colour?", "The text is done."], Eva=["The picture is done.", "Blue, @Tom"])
        self.ask("Make a card")
        self.assertEqual([who for who, _ in self.turns], ["Susan", "Tom", "Eva", "Eva", "Tom", "Susan"])
        self.assertIn("Eva and Tom finished", self.turns[-1][1])
        self.assertEqual(self.said()[-1], ("Susan", "All finished."))

    def test_talk_comes_to_an_end(self):
        self.play(Susan=["@Tom thank you"] * 60, Tom=["@Susan you are welcome, @Susan"] * 60)
        self.ask("Be nice")
        self.assertLess(len(self.turns), 20)
        self.assertTrue(any("only talked for a while" in row["content"] for row in store.messages(self.chat["id"]) if row["role"] == "note"))

    def test_stop_ends_it_for_all(self):
        store.change("chats", self.chat["id"], shift=-1)
        self.play(Susan=["@Tom go on"], Tom=[{"text": "word " * 400, "slow": 0.02}])
        tasks.send(self.chat["id"], "Work until I stop you")
        self.assertTrue(wait(lambda: (run := tasks.running(self.chat["id"])) and run.bot["name"] == "Tom" and run.live and run.live["text"]))
        tasks.stop(self.chat["id"])
        self.over()
        chat = store.get("chats", self.chat["id"])
        self.assertEqual((chat["shift"], chat["until"]), (0, 0))
        found = store.all("tasks", "chat_id=?", (self.chat["id"],))
        self.assertEqual([(task["state"], task["by_user"]) for task in found], [("stopped", True)])
        self.assertEqual([who for who, _ in self.turns], ["Susan", "Tom"])

    def test_it_keeps_going_until_the_time_is_over(self):
        with mock.patch.object(teamwork, "PAUSES", (0, 0.05, 0.1)):
            store.change("chats", self.chat["id"], shift=60)
            self.play(Susan=["@Tom the first part", "Good.", "@Tom the second part", "Good.", *["Nothing."] * 100], Tom=["One.", "Two."])
            tasks.send(self.chat["id"], "Make a book")
            self.assertTrue(wait(lambda: sum(who == "Susan" for who, _ in self.turns) > 6))
            self.assertIn("more minutes", self.last("Susan"))
            self.assertIn("Make a book", self.last("Susan"))
            self.assertEqual(self.said()[:5], [("Susan", "@Tom the first part"), ("Tom", "One."), ("Susan", "Good."), ("Susan", "@Tom the second part"), ("Tom", "Two.")])
            store.change("chats", self.chat["id"], until=time.time() - 1)
            self.over()
        self.assertIn("the working time is over", self.last("Susan"))
        chat = store.get("chats", self.chat["id"])
        self.assertEqual((chat["shift"], chat["until"], self.crew()), (0, 0, None))

    def test_a_break_ends_with_a_message(self):
        store.change("chats", self.chat["id"], shift=-1)
        self.play(Susan=["Done."] * 20, Tom=["I am here."])
        tasks.send(self.chat["id"], "Keep going")
        self.assertTrue(wait(lambda: (run := tasks.running(self.chat["id"])) and run.hold and "break" in run.label))
        tasks.send(self.chat["id"], "Tom, are you there?")
        self.assertTrue(wait(lambda: ("Tom", "I am here.") in self.said()))
        rows = [row["content"] for row in store.messages(self.chat["id"]) if row["role"] == "user" and not row.get("hidden")]
        self.assertEqual(rows, ["Keep going", "Tom, are you there?"])
        tasks.stop(self.chat["id"])
        self.over()

    def test_a_bot_can_keep_the_team_going(self):
        self.play(Susan=[{"calls": [("keep_working", {"minutes": 120})]}, "@Tom begin"], Tom=[{"text": "word " * 200, "slow": 0.02}])
        tasks.send(self.chat["id"], "Work on my book for two hours")
        self.assertTrue(wait(lambda: any(who == "Tom" for who, _ in self.turns)))
        chat = store.get("chats", self.chat["id"])
        self.assertAlmostEqual(chat["until"] - time.time(), 7200, delta=60)
        tasks.stop(self.chat["id"])
        self.over()
        names = lambda run: [item.name for item in tools.offered(run)]
        alone = agent.Run(tasks.new_chat(self.bot), self.bot)
        self.assertNotIn("keep_working", names(alone))
        self.assertNotIn("ask_colleague", names(alone))

    def test_the_words_of_the_user_set_the_time(self):
        self.play(Susan=["@Tom begin", {"text": "word " * 200, "slow": 0.02}], Tom=["Done."])
        store.change("chats", self.chat["id"], shift=480, until=0)
        groups.say(self.chat, "Write a text and keep going until I stop you")
        wait(lambda: len(self.turns) > 2)
        self.assertEqual(store.get("chats", self.chat["id"])["shift"], -1)
        self.assertTrue(any(row["role"] == "note" and "until you stop it" in row["content"] for row in store.messages(self.chat["id"])))
        tasks.stop(self.chat["id"])
        quiet()
        self.assertFalse(store.get("chats", self.chat["id"]).get("shift"))

    def test_a_message_in_between_goes_to_the_first(self):
        self.play(Susan=["@Tom write", "Blue it is.", "Finished."], Tom=[{"text": "word " * 40, "slow": 0.02}])
        tasks.send(self.chat["id"], "Write a text")
        self.assertTrue(wait(lambda: (run := tasks.running(self.chat["id"])) and run.bot["name"] == "Tom" and run.live and run.live["text"]))
        tasks.send(self.chat["id"], "Use blue")
        self.over()
        self.assertEqual([who for who, _ in self.turns], ["Susan", "Tom", "Susan", "Susan"])
        self.assertIn("Use blue", self.turns[2][1])

    def test_a_failure_is_resumed_and_the_team_goes_on(self):
        self.play(Susan=["@Tom write", "Finished."], Tom=[{"status": 500, "text": "crashed"}, "Written."])
        with mock.patch("atlas.tasks.BACKOFF", (0, 0, 0)):
            tasks.send(self.chat["id"], "Write a text")
            self.assertTrue(wait(lambda: self.said() and self.said()[-1] == ("Susan", "Finished."), 30))
            self.over()
        self.assertEqual(self.said()[-2:], [("Tom", "Written."), ("Susan", "Finished.")])
        self.assertIn("You were interrupted", self.turns[2][1])
        self.assertEqual([task["state"] for task in store.all("tasks", "chat_id=?", (self.chat["id"],))], ["completed"])

    def test_it_goes_on_after_a_crash(self):
        self.play(Susan=["@Tom write", "Finished."], Tom=[{"text": "word " * 400, "slow": 0.02}])
        tasks.send(self.chat["id"], "Write a text")
        self.assertTrue(wait(lambda: (run := tasks.running(self.chat["id"])) and run.bot["name"] == "Tom" and run.live and run.live["text"]))
        saved, task = self.crew(), store.all("tasks", "chat_id=?", (self.chat["id"],))[0]
        tasks.stop(self.chat["id"])
        self.over()
        store.change("chats", self.chat["id"], crew=saved)
        store.change("tasks", task["id"], state="running", by_user=False)
        self.play(Susan=["Finished."], Tom=["Written."])
        self.assertGreaterEqual(tasks.recover(), 1)
        tasks.resume(task["id"], automatic=True)
        self.over()
        self.assertEqual(self.said()[-2:], [("Tom", "Written."), ("Susan", "Finished.")])

    def test_work_at_the_same_time(self):
        eva = bots.create("Eva", preset="full")
        self.addCleanup(bots.remove, eva["id"])
        groups.update(self.team["id"], {"parallel": True, "members": [self.bot["id"], self.tom["id"], eva["id"]]})
        write = lambda who: {"calls": [("write_file", {"path": str(PLACE / f"{who}-part.txt"), "content": who})], "slow": 0.02}
        self.play(Susan=["@Tom the text. @Eva the picture.", "All is there."], Tom=[write("Tom"), write("Tom"), {"text": "word " * 30 + "Text done.", "slow": 0.02}], Eva=[write("Eva"), write("Eva"), {"text": "word " * 30 + "Picture done.", "slow": 0.02}])
        most, held = [], []
        tasks.send(self.chat["id"], "Make a card")
        self.assertTrue(wait(lambda: most.append(sum(run.kind == "task" for run in list(tasks.runs.values()))) or held.extend(run.label for run in list(tasks.runs.values()) if run.hold) or not tasks.runs and not groups.rounds, 20))
        self.assertEqual(max(most), 2)
        self.assertTrue(any(label == "waiting for Tom and Eva" for label in held), set(held))
        self.assertEqual((PLACE / "Tom-part.txt").read_text() + (PLACE / "Eva-part.txt").read_text(), "TomEva")
        said = self.said()
        self.assertEqual(said[0][0], "Susan")
        self.assertEqual(sorted(name for name, _ in said[1:3]), ["Eva", "Tom"])
        self.assertEqual(said[3:], [("Susan", "All is there.")])
        behind = [task for task in store.all("tasks") if task.get("part")]
        self.assertEqual(sorted(task["title"] for task in behind), ["the picture.", "the text."])
        quiet()

    def test_background_work_is_stopped_too_and_the_same_chat_is_used_again(self):
        groups.update(self.team["id"], {"parallel": True})
        look = {"calls": [("run_command", {"command": "echo look"})]}
        self.play(Susan=["@Tom first", "@Tom second", "Done."], Tom=[look, look, "One.", look, look, {"text": "word " * 400, "slow": 0.02}])
        tasks.send(self.chat["id"], "Go")
        self.assertTrue(wait(lambda: any(run.kind == "task" and run.live and "word word" in run.live["text"] for run in list(tasks.runs.values())), 20))
        self.assertEqual(len([task for task in store.all("tasks") if task.get("part") and task["bot_id"] == self.tom["id"]]), 1)
        self.assertEqual(len([chat for chat in store.all("chats") if chat.get("kind") == "task" and chat["bot_id"] == self.tom["id"]]), 1)
        tasks.stop(self.chat["id"])
        self.over()
        self.assertEqual({task["state"] for task in store.all("tasks") if task["bot_id"] in (self.tom["id"], self.bot["id"])}, {"stopped"})

    def test_work_is_given_once_when_the_caller_moves_to_the_background(self):
        groups.update(self.team["id"], {"parallel": True})
        look = {"calls": [("run_command", {"command": "echo look"})]}
        self.play(Tom=[{"text": "@Susan write the text.", **look}, look, "The folder is there. @Susan write the text.", "Done."], Susan=["Written."])
        self.ask("Tom, make a page")
        self.assertEqual([who for who, _ in self.turns].count("Susan"), 1)
        self.assertEqual(self.said()[-2:], [("Susan", "Written."), ("Tom", "Done.")])
        self.turns.clear()
        self.play(Tom=[{"text": "@Susan write the text.", **look}, look, "The folder is there.", "Done."], Susan=["Written again."])
        self.ask("Tom, make another page")
        self.assertEqual(self.said()[-2:], [("Susan", "Written again."), ("Tom", "Done.")])

    def test_the_lead_works_in_the_chat(self):
        groups.update(self.team["id"], {"parallel": True})
        self.play(Susan=[{"calls": [("run_command", {"command": "echo look"})]}, "It is late."])
        self.ask("What time is it?")
        self.assertEqual(self.said(), [("Susan", "It is late.")])
        self.assertFalse([task for task in store.all("tasks") if task.get("part") and task["bot_id"] == self.bot["id"]])

    def test_the_one_who_gave_the_work_hears_of_a_stop(self):
        groups.update(self.team["id"], {"parallel": True})
        look = {"calls": [("run_command", {"command": "echo look"})]}
        self.play(Susan=["@Tom first", "Then not."], Tom=[look, look, {"text": "word " * 400, "slow": 0.02}])
        tasks.send(self.chat["id"], "Go")
        part = lambda: next((task for task in store.all("tasks") if task.get("part") and task["bot_id"] == self.tom["id"] and task["state"] == "running" and tasks.running(task["chat_id"]) and (tasks.running(task["chat_id"]).live or {}).get("text")), None)
        self.assertTrue(wait(part))
        tasks.stop(task_id=part()["id"])
        self.over()
        self.assertEqual(self.said()[-1], ("Susan", "Then not."))
        self.assertIn("Tom was stopped before the work was finished", self.last("Susan"))

    def test_resume_after_stop_goes_on_with_the_team(self):
        self.play(Susan=["@Tom write", "Finished."], Tom=[{"text": "word " * 400, "slow": 0.02}, "Written."])
        tasks.send(self.chat["id"], "Write a text")
        self.assertTrue(wait(lambda: (run := tasks.running(self.chat["id"])) and run.bot["name"] == "Tom" and run.live and run.live["text"]))
        tasks.stop(self.chat["id"])
        self.over()
        task = store.all("tasks", "chat_id=?", (self.chat["id"],))[0]
        self.assertEqual(task["state"], "stopped")
        api.ACTIONS["task.resume"](id=task["id"])
        self.over()
        self.assertEqual(self.said()[-2:], [("Tom", "Written."), ("Susan", "Finished.")])
        self.assertEqual(self.state(task), "completed")

    def test_a_removed_bot_does_not_hold_up_the_team(self):
        eva = bots.create("Eva", preset="full")
        groups.update(self.team["id"], {"members": [self.bot["id"], self.tom["id"], eva["id"]]})
        self.play(Susan=["@Tom write. @Eva draw.", "Finished."], Tom=[{"text": "word " * 60, "slow": 0.02}])
        tasks.send(self.chat["id"], "Make a card")
        self.assertTrue(wait(lambda: (run := tasks.running(self.chat["id"])) and run.bot["name"] == "Tom" and run.live and run.live["text"]))
        bots.remove(eva["id"])
        self.over()
        self.assertEqual([who for who, _ in self.turns], ["Susan", "Tom", "Susan"])

    def test_a_routine_can_start_the_team(self):
        self.play(Tom=["Two new mails. @Susan answer them."], Susan=["Answered."])
        task = tasks.start(self.tom, "Look", "Look at the mails", origin=self.chat["id"])
        self.reach(task, "completed")
        self.assertTrue(wait(lambda: ("Susan", "Answered.") in self.said()))
        self.over()

    def test_a_full_chat_goes_on_in_a_new_one(self):
        from atlas.engine import ContextFull
        from atlas.agent import Run
        done, real = [], Run.think_step

        def think(run):
            if run.bot["name"] == "Tom" and not done:
                done.append(True)
                raise ContextFull("full")
            return real(run)
        store.change("chats", self.chat["id"], shift=-1)
        self.play(Susan=["@Tom write", "Finished."], Tom=["My notes: page one is ready.", "Written."])
        with mock.patch.object(Run, "think_step", think):
            tasks.send(self.chat["id"], "Write a text")
            self.assertTrue(wait(lambda: done and ("Tom", "Written.") in self.said(tasks.newest(self.chat["id"])), 20))
            self.assertTrue(wait(lambda: ("Susan", "Finished.") in self.said(tasks.newest(self.chat["id"]))))
        fresh = tasks.newest(self.chat["id"])
        self.assertNotEqual(fresh["id"], self.chat["id"])
        self.assertEqual((store.get("chats", self.chat["id"])["shift"], fresh["shift"]), (0, -1))
        self.assertIn("Notes of Tom about the earlier part", next(text for who, text in reversed(self.turns) if who == "Susan"))
        tasks.stop(fresh["id"])
        self.over()

    def test_switched_off_everything_is_as_before(self):
        groups.update(self.team["id"], {"team": False})
        self.play(Susan=["@Tom write the text"], Tom=["Fine."])
        self.ask("Who are you?")
        self.assertEqual([who for who, _ in self.turns], ["Susan", "Tom"])
        self.assertIn("you cannot call them", self.turns[0][1])
        self.assertIn("Your role in this group: Planner", self.turns[0][1])

    def test_api(self):
        chat = api.ACTIONS["chat.new"](bot_id=self.team["id"], shift=480)
        self.assertEqual(chat["shift"], 480)
        chat = api.ACTIONS["chat.update"](chat_id=chat["id"], shift=-1)
        self.assertEqual((chat["shift"], chat["until"]), (-1, 0))
        team = api.ACTIONS["group.update"](group_id=self.team["id"], roles={self.bot["id"]: " Leads  the team ", self.tom["id"]: "", "nobody": "x"})
        self.assertEqual(team["roles"], {self.bot["id"]: "Leads the team"})
        self.assertFalse(any("crew" in item for item in api.ACTIONS["chats"]()))


class AwakeTests(Base):
    def test_only_while_a_bot_works(self):
        asked = []
        item = awake.Awake()
        item.call = lambda path, face, method, values=None: asked.append(method) or SimpleNamespace(unpack=lambda: ["/held"])
        with mock.patch.object(awake, "battery", lambda: None), mock.patch.object(tasks, "runs", {}):
            item.tick()
            self.assertEqual(asked, [])
            tasks.runs["x"] = object()
            item.tick()
            item.tick()
            self.assertEqual(asked, ["Inhibit"])
            settings.set("stay_awake", False)
            item.tick()
            self.assertEqual(asked, ["Inhibit", "Close"])
            settings.set("stay_awake", True)
            with mock.patch.object(awake, "battery", lambda: (40, True)):
                item.tick()
            self.assertEqual(asked, ["Inhibit", "Close"])
