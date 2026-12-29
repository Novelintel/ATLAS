import re
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from base import Base, begin
from atlas import app_calls, desktop, sound, tools
from atlas.app_calls import RINGS, AppCalls, of, pickup
from atlas.call import lines
from atlas.page_calls import AVOID, DECLINE, HANG
from atlas.screen_worker import Reader
from atlas.store import settings, store
from atlas.tasks import tasks


def setUpModule():
    begin()


class Node:
    def __init__(self, role, name="", *children, acts=("click",)):
        self.role, self.name, self.children, self.acts, self.done = role, name, children, acts, []

    def get_child_count(self):
        return len(self.children)

    def get_child_at_index(self, index):
        return self.children[index]

    def get_state_set(self):
        return SimpleNamespace(contains=lambda state: True)

    def get_name(self):
        return self.name

    def get_description(self):
        return ""

    def get_role_name(self):
        return self.role

    def get_action_iface(self):
        return True

    def get_component_iface(self):
        return True

    def get_parent(self):
        return None


ATSPI = SimpleNamespace(StateType=SimpleNamespace(SHOWING=1), Action=SimpleNamespace(get_n_actions=lambda node: len(node.acts), get_action_name=lambda node, index: node.acts[index], do_action=lambda node, index: node.done.append(node.acts[index]) or True), Component=SimpleNamespace(grab_focus=lambda node: node.done.append("focus") or True))


def reader(*windows):
    made = Reader.__new__(Reader)
    made.A, made.ringing = ATSPI, None
    made.look = lambda: [{"app": app, "title": node.name, "node": node} for app, node in windows]
    return made


def asks(name, *extra):
    return Node("filler", "", Node("label", name), Node("label", "is calling"), Node("filler", "", Node("button", "Decline"), Node("button", "Accept with video"), *extra or (Node("button", "Accept"),)))


class RingTests(unittest.TestCase):
    def test_finds_who_calls_and_presses_the_right_button(self):
        yes = Node("button", "Accept")
        eyes = reader(("TelegramDesktop", Node("filler", "Telegram", Node("button", "Search"))), ("TelegramDesktop", Node("filler", "Call", asks("Alex Miller", yes))), ("Mail", Node("frame", "Mail", asks("Sam"))))
        found = eyes.ring(["telegram"], RINGS, DECLINE, AVOID)
        self.assertIn("Alex Miller", found["who"])
        self.assertNotIn("Sam", found["who"])
        self.assertEqual((found["window"], eyes.take(), yes.done), ("TelegramDesktop Call", "pressed", ["click"]))

    def test_a_name_elsewhere_in_the_app_does_not_count(self):
        chats = Node("list", "", *(Node("list item", name) for name in ("Alex Miller", "Sam Stranger", "Family", "Work")))
        page = Node("frame", "@Alex Miller", Node("filler", "", chats, Node("entry", "Message Alex Miller")), Node("filler", "", asks("Sam Stranger")))
        found = reader(("Discord", page)).ring(["discord"], RINGS, DECLINE, AVOID)
        self.assertIn("Sam Stranger", found["who"])
        self.assertNotIn("Alex", found["who"])

    def test_no_call(self):
        eyes = reader(("Talk", Node("frame", "Talk", *(Node("button", name) for name in ("Accept cookies", "Search", "Settings", "New", "History", "Help")))))
        self.assertEqual(eyes.ring(["talk"], RINGS, DECLINE, AVOID), {"who": "", "clear": True})
        self.assertEqual(eyes.take(), "")
        bare = Node("frame", "Talk", *(Node("button", name) for name in ("Minimize", "Maximize", "Close") * 3))
        self.assertFalse(reader(("Talk", bare)).ring(["talk"], RINGS, DECLINE, AVOID)["clear"])

    def test_focus_is_not_a_press(self):
        button = Node("button", "End call", acts=("Set Focus",))
        eyes = reader(("Talk", Node("frame", "Call", Node("button", "Leave server"), button)))
        self.assertEqual(eyes.seek(["talk"], HANG), {"window": "Talk Call"})
        self.assertEqual((eyes.take(), button.done), ("", []))
        self.assertTrue(eyes.grip())
        self.assertIsNone(reader(("Talk", Node("frame", "Talk", Node("button", "Leave server")))).seek(["talk"], HANG))


class PickTests(Base):
    def setUp(self):
        super().setUp()
        self.calls = AppCalls()
        self.found = {"who": "Alex Miller\nis calling", "clear": True, "window": "Telegram Call"}
        self.windows = [{"app": "TelegramDesktop"}]
        self.rows = [{"app": "Telegram Desktop", "kind": "out", "live": True}]
        self.calls.eyes = SimpleNamespace(ring=lambda *words: self.found, windows=lambda: self.windows)
        self.item = {"id": "a", "app": "Telegram", "bot_id": self.bot["id"], "caller": "Alex Miller", "until": 0, "chat_id": ""}
        settings.set("app_calls", [self.item])
        self.started = []
        for patch in (mock.patch.object(sound, "streams", lambda: self.rows), mock.patch.object(app_calls, "background", lambda work, *values, **more: self.started.append(values[0].__name__))):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(settings.set, "app_calls", [])

    def test_picks_up_only_for_you(self):
        self.calls.look()
        self.assertEqual((self.started, self.calls.busy), (["pick"], True))
        self.calls.look()
        self.assertEqual(len(self.started), 1)
        self.calls.busy, self.found["who"] = False, "Sam Stranger\nis calling"
        self.calls.look()
        self.assertEqual(len(self.started), 1)

    def test_only_looks_when_the_app_makes_a_sound_or_opens_a_window(self):
        self.rows = []
        self.calls.look()
        self.assertEqual(self.started, [])
        self.windows = self.windows * 2
        self.calls.look()
        self.assertEqual(self.started, ["pick"])

    def test_leaves_your_own_call_alone(self):
        self.rows = [*self.rows, {"app": "Telegram Desktop", "kind": "in", "live": True}]
        self.calls.look()
        self.assertEqual(self.started, [])

    def test_the_bot_looks_itself_if_the_buttons_are_hidden(self):
        self.found = {"who": "", "clear": False}
        with mock.patch.object(self.calls, "may_look", lambda item: True):
            self.calls.look()
            self.assertEqual(self.started, [])
            self.calls.look()
        self.assertEqual(self.started, ["ask_bot"])

    def test_no_look_without_permission(self):
        self.found = {"who": "", "clear": False}
        for _ in range(3):
            self.calls.look()
        self.assertEqual(self.started, [])

    def test_ends_with_its_time_and_its_bot(self):
        settings.set("app_calls", [{**self.item, "until": time.time() - 1}, {**self.item, "id": "b", "bot_id": "gone"}])
        self.assertEqual(self.calls.items(), [])
        self.calls.tick()
        self.assertEqual(settings.get("app_calls"), [])

    def test_names_of_apps(self):
        self.assertTrue(of("Telegram Desktop", [{"app": "TelegramDesktop"}]))
        self.assertFalse(of("Telegram Desktop", [{"app": "Discord"}]))

    def test_the_call_goes_on_in_the_chat_where_it_was_agreed(self):
        chat = tasks.new_chat(self.bot)
        self.assertEqual(self.calls.chat({**self.item, "chat_id": chat["id"]}), chat["id"])
        own = self.calls.chat(self.item)
        self.assertEqual((store.get("chats", own)["title"], self.calls.chat(self.item)), ("Calls in Telegram", own))


class AgreeTests(Base):
    def ask(self, **values):
        run = SimpleNamespace(bot=self.bot, chat_id=tasks.new_chat(self.bot)["id"], task_id="", kind="chat")
        with mock.patch("atlas.tools.work.require"):
            return tools.REGISTRY["expect_call"].run(run, **{"app": "Telegram", "caller": "Alex Miller", **values}), run

    def test_says_what_is_missing(self):
        self.assertIn("See and control the desktop", self.ask()[0])

    def test_gets_ready(self):
        self.addCleanup(settings.set, "app_calls", [])
        with mock.patch.object(pickup, "missing", lambda: ""), mock.patch.object(app_calls.voice, "check"), mock.patch.object(desktop, "find", lambda name: {"name": "Telegram Desktop"}), mock.patch.object(pickup, "open") as opened, mock.patch.object(pickup, "tick"):
            said, run = self.ask(minutes=60)
            self.ask(minutes=90)
        item, = settings.get("app_calls")
        self.assertEqual((item["app"], item["caller"]), ("Telegram Desktop", "Alex Miller"))
        self.assertAlmostEqual(item["until"], time.time() + 10800, delta=20)
        self.assertIn("Ready", said)
        opened.assert_called_with("Telegram Desktop")

    def test_needs_a_name(self):
        self.assertRaisesRegex(ValueError, "your name", pickup.add, "Telegram", self.bot["id"], " ")


class OpenTests(unittest.TestCase):
    def started(self, name, line, readable):
        info = SimpleNamespace(get_id=lambda: f"{name}.desktop", get_commandline=lambda: line, get_filename=lambda: "x")
        with mock.patch.object(desktop, "find", lambda wanted: {"id": f"{name}.desktop", "name": name}), mock.patch.object(desktop, "installed", lambda: [info]), mock.patch.object(desktop.subprocess, "Popen") as opened, mock.patch.object(desktop.shutil, "which", lambda tool: tool):
            opened.return_value = SimpleNamespace(poll=lambda: 0, returncode=0)
            desktop.launch(name, readable=readable)
        return opened.call_args[0][0]

    def test_chat_apps_show_their_buttons(self):
        self.assertEqual(self.started("Discord", "env A=b /snap/bin/discord @@u %U @@", True), ["env", "A=b", "/snap/bin/discord", "--force-renderer-accessibility"])
        self.assertEqual(self.started("Discord", "/snap/bin/discord %U", False), ["gtk-launch", "Discord.desktop"])
        self.assertEqual(self.started("Telegram", "telegram -- %u", True), ["gtk-launch", "Telegram.desktop"])


class LeaveTests(Base):
    def test_every_way_to_say_accept(self):
        for word in ("Accept", "Answer", "Join call", "Join", "Annehmen"):
            self.assertTrue(re.search(RINGS, word, re.I), word)
        for word in ("Accept with video", "Joined groups", "Settings"):
            self.assertFalse(re.search(RINGS, word, re.I) and not re.search(AVOID, word, re.I), word)

    def test_a_device_knows_whose_call_it_is(self):
        with mock.patch.object(lines, "bridge", mock.Mock(source="a", sink="b")):
            self.assertEqual((lines.device("Talk", True).mine, lines.device("Talk").mine), (True, False))


if __name__ == "__main__":
    unittest.main()
