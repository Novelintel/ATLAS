import json
import time
import unittest

import stand_in
from base import PLACE, Base, begin
from atlas import VERSION, bots, brain, hub, paths, support_data
from atlas.library import library
from atlas.store import settings, store
from atlas.support import GLANCE, PLACES, Book, Support, cut
from atlas.tasks import tasks


def setUpModule():
    begin()


class BookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.book = Book()

    def test_pages(self):
        titles = [page["title"] for page in self.book.pages]
        self.assertEqual([name for name in PLACES if name not in titles], [])
        self.assertTrue({"Problems", "Where to find things", "Tips and tricks"} <= set(titles))
        pages = cut("# Guide\n\n## Calls\n\nOne\n\n### By phone\n\nTwo\n\n```\n# not a title\n```\n\n## Next\n\nThree", "Guide")
        self.assertEqual([page["way"] for page in pages], ["Guide > Calls", "Guide > Calls > By phone", "Guide > Next"])
        self.assertIn("# not a title", pages[1]["text"])

    def test_questions(self):
        for question, title in {"what settings have to be on for calls": "Settings for calls", "which settings do i need for messages on signal": "Settings for messages", "can a bot send me files in a message": "What a bot can do in calls and messages", "how can i connect my AI bot to my work site": "Work, school and other websites", "How do I call my bot from my phone?": "Automatic calls", "how to delete ATLAS": "Remove", "give me tips and tricks": "Tips and tricks", "is my data private": "Your data and your safety",
                                "bot doesnt answer on telegram": "If a call or a message does not work", "how to make it wake up when i say its name": "Wake word", "which model fits my computer": "Models", "can i use claude in ATLAS": "Online models", "how do i add chatgpt": "Online models", "does ATLAS support cloud models": "Online models", "how much does an online model cost": "Online models", "where do i put my api key": "Online models", "how do i connect openrouter": "Online models", "run a task every morning": "Routines", "what can a bot see on my screen": "Websites and the desktop", "can it make pictures": "Studio", "how can a bot join my telegram call?": "Which way to call for which app", "can my bot talk in a zoom call": "Which way to call for which app", "is there an ATLAS app for iphone?": "From your phone", "can ATLAS order a pizza automatically every friday without asking me?": "Payments", "my bot is slow, what can i do?": "If something does not work well",
                                "how do i make a group of bots": "Groups", "can two bots work together in one chat": "Groups", "how do i get a daily briefing": "Daily briefing", "what is the today page": "Today", "how do i see my appointments": "Today", "how do i remove a bot from a group": "Groups", "how do i delete a group": "Groups", "can a group answer on discord": "Groups", "how many bots can be in a group": "Groups", "can the bot use the browser i have open": "Your open browser and apps", "use my existing browser tab": "Your open browser and apps", "can a bot send me a voice message": "Voice messages from a bot",
                                "does ATLAS resume failed tasks": "Interrupted tasks", "what did my bot do yesterday": "Memory", "summary of the work of a day": "Memory", "can bots read previous messages from other chats": "Earlier messages and other chats", "does the bot remember an older chat": "Earlier messages and other chats", "pick up calls in app": "Pick up calls in an app", "what is new in ATLAS?": "What is new", "whats new": "What is new", "what changed in the latest version": "What is new", "new features": "What is new", "How do I connect Discord?": "Messaging", "how do i connect whatsapp": "Messaging", "the bot does not hear me in a call": "If a call or a message does not work", "can ATLAS text me by sms": "SMS and iMessage", "does it support imessage": "SMS and iMessage", "how do i connect twilio": "SMS and iMessage", "can a bot react when a new mail arrives": "When a new mail arrives", "how do i connect my email": "Messaging", "can ATLAS email me": "Messaging", "can the bot read messages from other people": "Trusted people", "how do i trust someone": "Trusted people", "what is the difference between only read and execute": "Trusted people", "can my friend write to my bot on telegram": "Trusted people", "can the bot read all my emails": "Trusted people in each app", "can the bot reply to my whatsapp messages from others": "Trusted people", "how do i trust everyone": "Trusted people", "does david need to be trusted to text him": "Trusted people", "can i tell the bot in the chat to trust someone": "Trusted people", "can a routine happen only the first time": "Routines", "can david have a whole chat with the bot": "Trusted people", "what does own memory mean for other people": "Trusted people", "can the bot download a file that someone sent me": "Trusted people", "download the attachment from a mail": "Trusted people in each app", "how does the bot read my own telegram messages": "Trusted people in each app", "how do i know that a mail is not faked": "Trusted people in each app", "does the bot read mails from strangers": "Trusted people in each app", "can the bot read the chats of my own telegram account": "Trusted people in each app"}.items():
            with self.subTest(question):
                self.assertIn(title, [page["title"] for page in self.book.find(question)[0]])

    def test_calls_and_messages_come_with_the_overview(self):
        for question in ("How do calls work?", "Can the bot pick up calls?", "How can my bot call me?", "what messaging apps are supported", "How do I connect WhatsApp?", "can the bot call my friend", "Can the bot join a Zoom meeting?", "my bot doesn't answer on whatsapp", "tell me everything about calls and messages"):
            with self.subTest(question):
                pages = self.book.complete(self.book.find(question)[0], question)
                self.assertIn(GLANCE, [page["title"] for page in pages[:2]])
                self.assertEqual(len(pages), len({page["id"] for page in pages}))
        for question in ("which model fits my computer", "how to delete ATLAS", "whats new"):
            with self.subTest(question):
                self.assertNotIn(GLANCE, [page["title"] for page in self.book.complete(self.book.find(question)[0], question)[:2]])

    def test_the_overview_names_every_way(self):
        text = self.book.titled(GLANCE)["text"]
        for part in ("Direct connection", "Website", "Answer messages in an app", "Pick up calls in an app", "Use in another app", "The bot calls from an app", "Call microphone for other apps", "See and control the desktop", "See the screen", "Always reachable", "voice pack"):
            self.assertIn(part, text)

    def test_the_news_are_about_this_version(self):
        self.assertIn(f"**{VERSION}, this version**", self.book.titled("What is new")["text"])

    def test_other_languages_are_unsure(self):
        self.assertLess(self.book.find("wie kann ich die Stimme ändern")[1], 0.6)
        self.assertGreater(self.book.find("How do I change the voice?")[1], 0.6)

    def test_the_question_before_helps(self):
        self.assertIn("Wake word", [page["title"] for page in self.book.find("and on the laptop?", "How does the wake word work?")[0]])

    def test_places_exist(self):
        settings_page, profile = ((paths.ROOT / "ui/js" / name).read_text() for name in ("settings.js", "profile.js"))
        for place in set(PLACES.values()):
            kind, _, part = place.partition("/")
            if part:
                self.assertIn(f'["{part}", "', settings_page if kind == "settings" else profile)


class SupportTests(Base):
    def setUp(self):
        super().setUp()
        self.support = Support()
        stand_in.script[:], stand_in.seen[:], stand_in.answers[:] = [], [], []

    def tearDown(self):
        stand_in.script[:] = []
        super().tearDown()

    def model(self):
        made = hub.add_external("Helper", stand_in.start(), model="stand-in")
        settings.set("default_model", made["id"])
        return made

    def ask(self, text):
        self.support.ask(text)
        end = time.time() + 15
        while self.support.cancel and time.time() < end:
            time.sleep(0.02)
        return self.support.rows[-1]

    def test_answer(self):
        self.model()
        stand_in.script[:] = [{"text": "Open the profile and **Accounts**."}]
        row = self.ask("how can i connect my AI bot to my work site")
        self.assertEqual(row["text"], "Open the profile and **Accounts**.")
        self.assertEqual(row["pages"][0]["title"], "Work, school and other websites")
        self.assertEqual(row["pages"][0]["go"], "bot/accounts")
        sent = stand_in.seen[-1]
        self.assertFalse(sent.get("tools"))
        self.assertIn("Any other app", json.dumps(sent))
        self.assertIn("ATLAS version", json.dumps(sent))
        self.assertNotIn(str(settings.get("user_name") or "nobody-at-all"), json.dumps(sent))
        stand_in.script[:] = [{"text": "Yes."}]
        self.ask("Is that safe?")
        self.assertEqual([part["role"] for part in stand_in.seen[-1]["messages"]], ["system", "user", "assistant", "user"])
        self.support.clear()
        self.assertEqual(self.support.view()["rows"], [])

    def test_without_a_model(self):
        for item in store.all("models"):
            store.delete("models", "id=?", (item["id"],))
        row = self.ask("How do I remove ATLAS?")
        self.assertIn("You have no model yet", row["text"])
        self.assertIn("Remove", row["text"])

    def test_the_model_fails(self):
        self.model()
        stand_in.script[:] = [{"status": 400, "text": "broken"}] * 5
        row = self.ask("How does the wake word work?")
        self.assertIn("could not answer", row["text"])
        self.assertIn("Wake word", row["text"])

    def test_the_model_chooses_pages_for_other_languages(self):
        self.model()
        voices = self.support.book.titled("Voices")["id"]
        asked = []
        real = self.support.choose
        self.support.choose = lambda *values: asked.append(1) or [self.support.book.page(voices)]
        stand_in.script[:] = [{"text": "Unter Einstellungen."}]
        self.assertEqual(self.ask("wie kann ich die Stimme ändern")["pages"][0]["title"], "Voices")
        self.assertTrue(asked)
        calls = self.support.book.titled("Calls")["id"]
        self.support.choose = lambda *values: [self.support.book.page(calls)]
        stand_in.script[:] = [{"text": "Ja."}]
        self.ask("Kann der Bot Anrufe annehmen?")
        self.assertIn("### Guide > " + GLANCE, stand_in.seen[-1]["messages"][0]["content"])
        self.support.choose = real
        stand_in.script[:] = [{"text": "Unter Einstellungen."}]
        self.assertEqual(self.ask("wie kann ich die Stimme ändern")["text"], "Unter Einstellungen.")

    def test_stop_and_clear_while_it_answers(self):
        self.model()
        stand_in.script[:] = [{"text": "word " * 200, "slow": 0.02}]
        self.support.ask("How do calls work?")
        self.assertRaises(ValueError, self.support.ask, "Another one")
        end = time.time() + 10
        while not self.support.live and time.time() < end:
            time.sleep(0.02)
        self.support.stop()
        while self.support.cancel and time.time() < end:
            time.sleep(0.02)
        self.assertTrue(self.support.rows[-1]["text"].startswith("word"))
        stand_in.script[:] = [{"text": "word " * 200, "slow": 0.02}]
        self.support.ask("How do calls work?")
        self.support.clear()
        time.sleep(0.6)
        self.assertEqual((self.support.rows, self.support.live, self.support.cancel), ([], "", None))
        self.assertRaises(ValueError, self.support.ask, "  ")
        self.assertRaises(ValueError, self.support.read, 999)

    def talk(self, bot, title, *said):
        chat = tasks.new_chat(bot, title)
        for place, text in enumerate(said):
            store.add_message(chat["id"], {"role": "assistant" if place % 2 else "user", "content": text})
        store.change("chats", chat["id"], title=title)
        return chat

    def sent(self):
        return stand_in.seen[-1]["messages"][0]["content"]

    def test_nothing_is_read_until_it_is_allowed(self):
        self.model()
        settings.set("support_reads", [])
        chat = self.talk(self.bot, "Bike repair", "My brakes squeak", "Buy the pads B05S")
        brain.of_bot(self.bot["id"]).save("Knowledge", "Printer", "The printer has the address 192.168.1.40", new=True)
        stand_in.script[:] = [{"text": "I may not look there yet."}] * 3
        row = self.ask("Which pads for my squeaking brakes, and what is the address of the printer?")
        self.assertNotIn("B05S", json.dumps(stand_in.seen))
        self.assertNotIn("192.168.1.40", json.dumps(stand_in.seen))
        self.assertNotIn("Bike repair", json.dumps(stand_in.seen))
        self.assertEqual(row["found"], [])
        self.assertIn("may not read", self.sent())
        self.support.allow("chats", True)
        stand_in.script[:] = [{"text": "The pads B05S."}] * 3
        row = self.ask("Which pads for my squeaking brakes, and what is the address of the printer?")
        self.assertIn("B05S", self.sent())
        self.assertNotIn("192.168.1.40", self.sent())
        self.assertEqual(row["found"][0]["go"], f"chat/{chat['id']}")
        self.support.allow("notes", True)
        stand_in.script[:] = [{"text": "It is there."}] * 3
        row = self.ask("What is the address of the printer?")
        self.assertIn("192.168.1.40", self.sent())
        self.assertIn("Printer", [item["name"] for item in row["found"]])
        self.support.allow("chats", False)
        self.support.allow("notes", False)
        self.assertEqual(support_data.gather("printer brakes pads"), ("", []))
        self.assertRaises(ValueError, self.support.allow, "passwords", True)

    def test_bots_tasks_and_files(self):
        bots.add_part(self.bot["id"], "accounts", {"name": "Shop", "url": "https://shop.example", "user": "me@shop.example"}, {"password": "very-secret-word"})
        chat = self.talk(self.bot, "Tax", "Get the form")
        store.put("tasks", {"bot_id": self.bot["id"], "chat_id": chat["id"], "state": "failed", "updated": time.time(), "title": "Download the tax form", "reason": "The website needs a sign-in", "activity": ""})
        folder = PLACE / "papers"
        folder.mkdir(exist_ok=True)
        (folder / "rent.txt").write_text("The notice period of the flat is three months.")
        for key in support_data.READS:
            support_data.allow(key, True)
        library.add(str(folder))
        library.fresh(8)
        text, links = support_data.gather("Why did the tax task fail and how long is the notice period of the flat?")
        for part in ("Susan", "Terminal", "Shop", "The website needs a sign-in", "three months"):
            self.assertIn(part, text)
        self.assertNotIn("very-secret-word", text)
        self.assertNotIn("me@shop.example", text)
        self.assertIn(str(folder / "rent.txt"), [item.get("open") for item in links])
        settings.set("library", [])
        settings.set("support_reads", [])

    def test_questions_about_one_bot(self):
        settings.set("support_reads", ["chats"])
        other = bots.create("Nova", preset="careful")
        self.talk(self.bot, "Garden", "When do I plant roses?", "In autumn")
        self.talk(other, "Website bug", "Hidden menu", "Fixed in menu.js")
        text, links = support_data.gather("sum up my last chat with Nova")
        self.assertIn("Fixed in menu.js", text)
        self.assertNotIn("In autumn", text)
        self.assertEqual(links[0]["name"], "Website bug")
        self.assertIn('The last message the user wrote to a bot: "Hidden menu"', support_data.gather("what did I ask last?")[0])
        self.assertIn("Zürich", support_data.gather("Zürich")[0] if self.talk(other, "Reise", "Fahrt nach Zürich") else "")
        settings.set("support_reads", [])


if __name__ == "__main__":
    unittest.main()
