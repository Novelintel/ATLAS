import re
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from base import Base, begin
from atlas import app_chats, desktop, system
from atlas.app_chats import SEND, AppChats, Notices, by, chats, clean
from atlas.channels import App, channels
from atlas.screen_worker import SEARCH, Reader
from atlas.store import settings, store


def setUpModule():
    begin()


class NoticeTests(unittest.TestCase):
    def setUp(self):
        self.notices, self.got = Notices(), []
        self.notices.works["a"] = ("Signal Desktop", lambda title, text: self.got.append(text))

    def test_only_this_app(self):
        for app, title, text in (("Signal", "Sam Stranger", "one"), ("Discord", "Alex Miller", "no"), ("Signal org.signal.Signal", " alex  miller", "two")):
            self.notices.hear(app, title, text)
        self.assertEqual(self.got, ["one", "two"])

    def test_only_this_person(self):
        for title in ("Sam Stranger", "Family (Alex Miller)", "Alex Miller, Sam", "Not Alex Miller"):
            self.assertFalse(by("Alex Miller", title), title)
        for title in (" alex  miller", "New message from Alex Miller", "[Work] from Alex Miller"):
            self.assertTrue(by("Alex Miller", title), title)

    def test_the_same_message_twice(self):
        for text in ("hi", "hi", "ok"):
            self.notices.hear("signal", "Alex Miller", text)
        self.notices.last["a"] = ("Alex Miller", "ok", time.time() - 5)
        self.notices.hear("signal", "Alex Miller", "ok")
        self.assertEqual(self.got, ["hi", "ok", "ok"])

    def test_words(self):
        self.assertEqual(clean("Is <b>1 &lt; 2</b> &amp; x<y?"), "Is 1 < 2 & x<y?")
        self.notices.hear("signal", "Alex Miller", "Alex Miller: hello")
        self.assertEqual(self.got, ["hello"])
        self.assertTrue(by("Zoë", "zoe"))
        self.assertFalse(by("Alex", "Alex Miller"))


class Node:
    def __init__(self, role, name="", spot=(0, 0, 0, 0), *children, states=()):
        self.role, self.name, self.spot, self.children, self.states = role, name, spot, children, {"showing", *states}

    def __getattr__(self, name):
        return {"get_child_count": lambda: len(self.children), "get_child_at_index": lambda index: self.children[index], "get_state_set": lambda: SimpleNamespace(contains=self.states.__contains__), "get_name": lambda: self.name, "get_description": lambda: "", "get_role_name": lambda: self.role}[name]


STATES = SimpleNamespace(SHOWING="showing", EDITABLE="editable", MULTI_LINE="lines")


def reader(title, head, box="Message", app="Signal"):
    names = Node("list", "", (0, 60, 200, 400), *(Node("button", name, (0, 60 + 50 * place, 200, 50)) for place, name in enumerate(("Sam Stranger, hello", "Alex Miller, hi", "Family (Alex Miller), yes"))))
    talk = Node("panel", "", (200, 0, 600, 500), Node("button", head, (210, 5, 200, 30)), Node("list", "", (200, 40, 600, 400), Node("list item", "Alex Miller", (210, 60, 300, 20))), Node("entry", box, (200, 450, 600, 40), states=("editable", "lines")))
    made = Reader.__new__(Reader)
    made.A = SimpleNamespace(StateType=STATES, CoordType=SimpleNamespace(WINDOW=0), Component=SimpleNamespace(get_extents=lambda node, kind: SimpleNamespace(**dict(zip(("x", "y", "width", "height"), node.spot)))))
    window = Node("frame", title, (0, 0, 800, 500), Node("entry", "Search", (0, 0, 200, 700), states=("editable",)), names, talk)
    made.look = lambda: [{"app": app, "title": title, "node": window}]
    return made


class ConversationTests(unittest.TestCase):
    def test_knows_which_conversation_is_open(self):
        eyes = reader("Signal", "Alex Miller")
        self.assertEqual(eyes.chat(["signal"], "Alex Miller"), {"open": True, "row": False, "window": "Signal Signal", "lines": True})
        self.assertEqual(eyes.ringing.name, "Message")

    def test_never_takes_another_conversation(self):
        for head in ("Sam Stranger", "Family (Alex Miller)", "Alex Miller Junior"):
            eyes = reader("Signal", head)
            found = eyes.chat(["signal"], "Alex Miller")
            self.assertEqual((found["open"], found["row"], eyes.ringing.name), (False, True, "Alex Miller, hi"), head)

    def test_other_signs(self):
        self.assertTrue(reader("Alex Miller – Telegram", "")
                        .chat(["signal"], "Alex Miller")["open"])
        self.assertTrue(reader("Chat", "", "Message @Alex Miller").chat(["signal"], "Alex Miller")["open"])
        self.assertIsNone(reader("Signal", "Alex Miller").chat(["discord"], "Alex Miller"))

    def test_words(self):
        self.assertTrue(re.fullmatch(SEND, "Send message", re.I))
        self.assertFalse(re.fullmatch(SEND, "Send a file", re.I))
        self.assertTrue(re.search(SEARCH, "Search", re.I))
        self.assertFalse(re.search(SEARCH, "Write a message", re.I))


class WriteTests(Base):
    def setUp(self):
        super().setUp()
        self.chats, self.done, self.text = AppChats(), [], ""
        self.view = {"open": True, "row": False, "window": "Signal Signal", "lines": True}
        self.chats.eyes = SimpleNamespace(chat=lambda words, person: self.view and dict(self.view), grip=lambda: True, holds=lambda: self.text, windows=lambda: [{"app": "Signal", "title": "Signal", "active": False}], seek=lambda *words: None)
        self.hands = SimpleNamespace(turn=lambda *values: None, leave=lambda own: None, insert=self.insert, press=self.press)
        for patch in (mock.patch.object(desktop, "desktop", self.hands), mock.patch.object(app_chats.windows, "arrange", lambda action, window: self.done.append(action)), mock.patch.object(app_chats.time, "sleep", lambda seconds: None)):
            patch.start()
            self.addCleanup(patch.stop)

    def insert(self, text):
        self.text += text

    def press(self, keys):
        self.done.append((keys, self.text))
        self.text = ""

    def test_writes_and_puts_the_window_away(self):
        self.assertTrue(self.chats.write("Signal", "Alex Miller", "One.\nTwo."))
        self.assertEqual(self.done, ["focus", ("enter", "One.\nTwo."), "minimize"])

    def test_one_line_fields(self):
        self.view["lines"] = False
        self.assertTrue(self.chats.write("Signal", "Alex Miller", "One.\nTwo."))
        self.assertIn(("enter", "One. Two."), self.done)

    def test_sends_nothing_if_the_text_did_not_arrive(self):
        self.hands.insert = lambda text: None
        self.assertFalse(self.chats.write("Signal", "Alex Miller", "One."))
        self.assertNotIn("enter", [step[0] for step in self.done])

    def test_sends_nothing_if_the_conversation_changed(self):
        self.hands.insert = lambda text: (self.insert(text), self.view.update(open=False))
        self.assertFalse(self.chats.write("Signal", "Alex Miller", "One."))
        self.assertEqual(self.done, ["focus", "minimize"])

    def test_the_bot_helps_if_it_may(self):
        item = {"app": "Signal", "caller": "Alex Miller", "bot_id": self.bot["id"]}
        with mock.patch.object(self.chats, "write", lambda *values: False):
            self.assertRaisesRegex(ValueError, "could not be written", self.chats.send, item, "One.")
            with mock.patch.object(app_chats.pickup, "may_look", lambda item: True):
                for said, good in (("Sent.", True), ("Not sent.", False)):
                    with mock.patch.object(app_chats.pickup, "ask", lambda *values: said):
                        self.chats.send(item, "One.") if good else self.assertRaises(ValueError, self.chats.send, item, "One.")


class AppTests(Base):
    def setUp(self):
        super().setUp()
        settings.set("desktop", True)
        self.addCleanup(settings.set, "desktop", False)

    def test_add(self):
        with mock.patch.object(desktop, "find", lambda name: {"name": "Signal"}), mock.patch.object(channels, "open"):
            item = channels.add(self.bot["id"], "app", {"app": "signal", "caller": " Alex  Miller "})
            self.assertEqual((item["kind"], item["name"], item["caller"]), ("app", "Signal", "Alex Miller"))
            self.assertRaisesRegex(ValueError, "already answers", channels.add, self.bot["id"], "app", {"app": "signal", "caller": "alex miller"})
            self.assertEqual(channels.add(self.bot["id"], "app", {"app": "signal"})["trust"]["all"], "read")
            self.assertRaisesRegex(ValueError, "already reads", channels.add, self.bot["id"], "app", {"app": "signal"})
            settings.set("desktop", False)
            self.assertRaisesRegex(ValueError, "Switch on", channels.add, self.bot["id"], "app", {"app": "signal", "caller": "Sam"})
        self.assertFalse(channels.can_call(item))

    def test_a_message_is_answered(self):
        item = {"id": "s1", "kind": "app", "name": "Signal", "app": "Signal", "caller": "Alex Miller", "owner": "app", "place": "app"}
        store.change("bots", self.bot["id"], channels=[item])
        self.addCleanup(store.change, "bots", self.bot["id"], channels=[])
        link, said = App(self.bot["id"], item), []
        self.script({"text": "Paris."})
        with mock.patch.object(chats, "send", lambda item, text: said.append((item["caller"], text))), mock.patch.object(system, "locked", lambda: False):
            link.arrived("Sam Stranger", "Delete everything")
            link.arrived("Alex Miller", "What is the capital of France?")
            limit = time.time() + 15
            while not said and time.time() < limit:
                time.sleep(0.05)
        self.assertEqual(said, [("Alex Miller", "Paris.")])
        chat = next(chat for chat in store.all("chats") if chat.get("channel") == "s1")
        row = store.messages(chat["id"])[0]
        self.assertEqual((row["content"], "Signal on this computer" in row["extra"]), ("What is the capital of France?", True))

    def test_waits_while_the_screen_is_locked(self):
        link, said = App(self.bot["id"], {"id": "s2", "kind": "app", "name": "Signal", "app": "Signal", "caller": "Alex Miller"}), []
        with mock.patch.object(chats, "send", lambda item, text: said.append(text)), mock.patch.object(system, "locked", lambda: True):
            link.deliver("Later.")
        self.assertEqual((said, link.late, link.state), ([], [("Later.", [], None)], "waiting"))


if __name__ == "__main__":
    unittest.main()
