import time
import unittest
from datetime import date, timedelta

import stand_in
from base import Base, begin, quiet, wait
from atlas import bots, past
from atlas.agent import Run
from atlas.groups import groups
from atlas.store import store
from atlas.tasks import tasks
from atlas.tools import REGISTRY, call


def setUpModule():
    begin()


class PastTests(Base):
    def setUp(self):
        super().setUp()
        for team in groups.listing():
            groups.remove(team["id"])
        for chat in store.all("chats"):
            store.delete("messages", "chat_id=?", (chat["id"],))
            store.delete("chats", "id=?", (chat["id"],))
        self.tom = bots.create("Tom", preset="full")
        self.addCleanup(bots.remove, self.tom["id"])

    def chat(self, bot, title, *rows, ago=0, **more):
        chat = tasks.new_chat(bot, title, titled=True, **more)
        self.fill(chat, *rows, ago=ago)
        return chat

    def fill(self, chat, *rows, ago=0, **more):
        for place, text in enumerate(rows):
            store.add_message(chat["id"], {"role": "assistant" if place % 2 else "user", "content": text, "created": time.time() - ago * 86400 + place, **more})

    def read(self, here, bot=None, **args):
        return call(REGISTRY["read_chats"], Run(here, bot or self.bot), args)

    def test_search_in_other_chats(self):
        self.chat(self.bot, "Holiday", "Which hotel in Vienna did we like?", "The Hotel Lamm in Vienna, 90 euro a night")
        self.chat(self.bot, "Cooking", "How long do eggs need?", "Seven minutes")
        now = self.chat(self.bot, "Now", "Hello")
        text = self.read(now, query="hotel vienna")
        for part in ("Holiday", "Your user: Which hotel", "You: The Hotel Lamm", "no new order"):
            self.assertIn(part, text)
        self.assertNotIn("eggs", text)
        self.assertIn("No earlier message fits", self.read(now, query="submarine"))
        self.chat(self.bot, "Letter", "Viele Grüße an Eva")
        self.assertIn("Viele Grüße", self.read(now, query="grüße"))

    def test_list_one_chat_and_a_day(self):
        old = self.chat(self.bot, "Trip", "To Rome", "Good idea", ago=1)
        now = self.chat(self.bot, "Now", "Hello")
        listed = self.read(now)
        self.assertIn(f'"Trip" (id {old["id"]})', listed)
        self.assertNotIn('"Now"', listed)
        for name in ("trip", old["id"], "Tri"):
            self.assertIn("You: Good idea", self.read(now, chat=name))
        self.assertIn("To Rome", self.read(now, day="yesterday"))
        self.assertIn("Nothing was written there on that day", self.read(now, day=(date.today() - timedelta(days=5)).isoformat()))
        with self.assertRaisesRegex(ValueError, "no other chat called Moon.*\n.*Trip"):
            self.read(now, chat="Moon")

    def test_long_chats_come_in_parts(self):
        long = self.chat(self.bot, "Long", *(f"message {place} " + "word " * 100 for place in range(60)))
        now = self.chat(self.bot, "Now", "Hello")
        text, seen, skip = self.read(now, chat="Long"), [], 0
        while True:
            seen += [int(part.split()[0]) for part in text.split("message ")[1:]]
            if "older messages" not in text:
                break
            skip = int(text.split("skip=")[1].split("]")[0])
            self.assertEqual(skip, len(seen))
            text = self.read(now, chat=long["id"], skip=skip)
        self.assertEqual(sorted(seen), list(range(60)))

    def test_what_stays_private(self):
        self.chat(self.tom, "Secret of Tom", "The code word is walnut")
        self.chat(self.bot, "Closed", "The code word is almond", memory=False)
        now = self.chat(self.bot, "Now", "Hello")
        self.assertIn("No earlier message fits", self.read(now, query="walnut almond"))
        self.assertIn("no other chats", self.read(now))
        self.chat(self.bot, "Open", "The code word is hazel")
        shut = self.chat(self.bot, "Shut", "Hi", memory=False)
        part = self.chat(self.bot, "Shut (part 2)", "Go on", memory=False, brain_id=shut["id"])
        self.assertIn("No earlier message fits", self.read(part, query="hazel almond"))
        self.assertIn('"Shut"', self.read(part))
        self.assertIn("hazel", self.read(now, query="hazel"))

    def test_groups(self):
        eva = bots.create("Eva", preset="full")
        self.addCleanup(bots.remove, eva["id"])
        team = groups.create("Studio", [self.bot["id"], self.tom["id"]])
        chat = groups.chat_of(team["id"])
        self.fill(chat, "Where are the sources about bees?")
        for who, text in ((self.tom["id"], "I look for the bees"), (self.tom["id"], "They are in bees.md"), (self.bot["id"], "I read them")):
            store.add_message(chat["id"], {"role": "assistant", "content": text, "who": who})
        self.chat(self.tom, "Alone", "Only for Tom: bees sting")
        self.assertIn("Tom: They are in bees.md", self.read(self.chat(self.bot, "Now"), query="bees sources"))
        self.assertIn("You: I read them", self.read(self.chat(self.bot, "Now"), query="bees sources"))
        self.assertIn("You: They are in bees.md", self.read(self.chat(self.tom, "Now"), self.tom, query="bees sources"))
        self.assertNotIn("sting", self.read(self.chat(self.bot, "Now"), query="bees sting"))
        self.assertIn("No earlier message fits", self.read(self.chat(eva, "Now"), eva, query="bees"))
        self.script({"calls": [("read_chats", {"chat": chat["title"]})]}, {"text": "Read."})
        task = tasks.start(self.bot, "Check", "Look at the group", origin=chat["id"])
        self.reach(task, "completed")
        self.assertTrue(any("bees.md" in row["content"] for row in store.messages(task["chat_id"]) if row["role"] == "tool"))

    def test_hidden_and_tools_stay_out(self):
        old = self.chat(self.bot, "Old", "Find the river")
        store.add_message(old["id"], {"role": "tool", "content": "river river", "call_id": "x"})
        store.add_message(old["id"], {"role": "user", "content": "river inside", "hidden": True})
        self.assertEqual(self.read(self.chat(self.bot, "Now"), query="river").count("river"), 1)

    def test_a_bot_reads_a_chat_by_itself(self):
        self.chat(self.bot, "Garden", "Plant tomatoes in May", "Noted")
        chat = self.chat(self.bot, "Now")
        self.script({"calls": [("read_chats", {"query": "tomatoes"})]}, {"text": "In May."})
        tasks.send(chat["id"], "When did I want to plant tomatoes?")
        self.assertTrue(wait(lambda: not tasks.runs))
        quiet()
        self.assertEqual(store.messages(chat["id"])[-1]["content"], "In May.")
        self.assertIn("Plant tomatoes", str(stand_in.seen))


if __name__ == "__main__":
    unittest.main()
