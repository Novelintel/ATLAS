import json
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from PIL import Image

from base import Base, begin, quiet, wait
from atlas import app_chats, channels as links, desktop, net, paths, system, wayland
from atlas.app_chats import AppChats
from atlas.channels import App, Discord, Matrix, Telegram, channels
from atlas.store import store
from atlas.tasks import tasks
from atlas.tools import work
from atlas.voice import Voice


def setUpModule():
    begin()


class VoiceMessageTests(Base):
    def setUp(self):
        super().setUp()
        self.spoken = []
        for patch in (mock.patch("atlas.tools.work.status", lambda: {"ready": True}), mock.patch.object(Voice, "record", lambda own, text, speaker, speed=1.0: self.record(text))):
            patch.start()
            self.addCleanup(patch.stop)

    def record(self, text):
        self.spoken.append(text)
        target = paths.MEDIA / f"voice-{time.time_ns()}.ogg"
        target.write_bytes(b"OggS")
        return target

    def test_in_atlas(self):
        chat = tasks.new_chat(self.bot, "Talk", "chat")
        self.script({"calls": [("send_voice_message", {"text": "Good morning."})]}, {"text": ""})
        done = []
        tasks.send(chat["id"], "Send me a voice message.", on_done=lambda run, state, answer, reason: done.append((state, answer)))
        self.assertTrue(wait(lambda: done))
        quiet()
        self.assertEqual((done, self.spoken), ([("completed", "")], ["Good morning."]))
        files = [path for row in store.messages(chat["id"]) for path in row.get("files", [])]
        self.assertTrue(files and all(path.endswith(".ogg") for path in files), files)

    def talk(self, *steps):
        item = {"id": "t1", "kind": "telegram", "name": "Telegram", "owner": "1", "place": "1", "code": "x"}
        store.change("bots", self.bot["id"], channels=[item])
        link, sent = Telegram(self.bot["id"], item), []
        link.deliver = lambda text, files=(), place=None, voice=False: sent.append((text, len(files), voice))
        link.typing = lambda: None
        channels.items["t1"] = link
        self.addCleanup(channels.items.pop, "t1", None)
        self.script(*steps)
        link.handle("Tell me by voice.", [], False)
        quiet()
        time.sleep(0.2)
        return sent

    def test_in_a_messenger(self):
        sent = self.talk({"calls": [("send_voice_message", {"text": "It is done."})]}, {"text": "Sent."})
        self.assertEqual((sent, self.spoken), ([("", 1, True)], ["It is done."]))

    def test_a_long_text_after_it_is_kept(self):
        sent = self.talk({"calls": [("send_voice_message", {"text": "Short."})]}, {"text": "Here is the list. " * 20})
        self.assertEqual([item[2] for item in sent], [True, False])

    def test_unknown_app_and_no_voices(self):
        run = SimpleNamespace(bot=self.bot, channel=None, kind="chat", voiced=False)
        self.assertRaisesRegex(ValueError, "Unknown messaging app", work.send_voice_message, run, "Hi", "Signal")
        with mock.patch("atlas.tools.work.status", lambda: {"ready": False}):
            self.assertRaisesRegex(ValueError, "Settings, Voice", work.send_voice_message, run, "Hi")

    def test_discord_shows_a_real_voice_message(self):
        link, calls = Discord(self.bot["id"], {"id": "d1", "kind": "discord", "name": "Discord", "place": "5"}), []
        link.secret = {"token": "x"}
        path = self.record("x")
        with mock.patch.object(links, "shape", lambda path, most=256: (2.5, [0, 128, 255])), mock.patch.object(net, "multipart", lambda url, fields, files, head=None: calls.append((fields, files))):
            link.deliver("", [str(path)], voice=True)
        about = json.loads(calls[0][0]["payload_json"])
        self.assertEqual((len(calls), about["flags"], about["attachments"][0]["duration_secs"], about["attachments"][0]["waveform"]), (1, 8192, 2.5, "AID/"))
        calls.clear()

        def refuse(url, fields, files, head=None):
            calls.append(fields)
            if fields:
                raise OSError("no")
        with mock.patch.object(links, "shape", lambda path, most=256: (2.5, [0])), mock.patch.object(net, "multipart", refuse):
            link.deliver("", [str(path)], voice=True)
        self.assertEqual([bool(fields) for fields in calls], [True, False])

    def test_matrix_marks_it_as_a_voice_message(self):
        link, sent = Matrix(self.bot["id"], {"id": "m1", "kind": "matrix", "name": "Matrix"}), []
        link.secret = {"token": "x", "url": "https://matrix.example.org"}
        path = str(self.record("x"))

        def broken(path, most=256):
            raise links.VoiceError("no")
        with mock.patch.object(net, "request", lambda *values, **more: {"content_uri": "mxc://a/b"}), mock.patch.object(link, "api", lambda method, path, data=None, **more: sent.append(data)):
            for curve in (lambda path, most=256: (2.5, [0, 255]), broken):
                with mock.patch.object(links, "shape", curve):
                    link.deliver("", [path], place="!r:example.org", voice=True)
        self.assertEqual([(item["msgtype"], "org.matrix.msc3245.voice" in item, item["info"].get("duration")) for item in sent], [("m.audio", True, 2500), ("m.audio", True, None)])

    def test_a_linked_app_gets_the_file(self):
        link, told = App(self.bot["id"], {"id": "a1", "kind": "app", "name": "Signal", "app": "Signal", "caller": "Alex"}), []
        path = str(self.record("x"))
        with mock.patch.object(app_chats.chats, "send", lambda item, text: told.append(text)), mock.patch.object(system, "locked", lambda: False):
            with mock.patch.object(app_chats.chats, "hand_over", lambda item, files: told.append(files) or True):
                link.speak("Hello")
                link.deliver("Look", [path])
            self.assertEqual(told[1:], [[path], "Look"])
            told.clear()
            with mock.patch.object(app_chats.chats, "hand_over", lambda item, files: False):
                self.assertRaisesRegex(ValueError, "could not be put", link.speak, "Hello")
                link.deliver("Look", [path])
            self.assertEqual(told, [f"Look\n\nYou find it on the computer: {path}"])


class HandOverTests(unittest.TestCase):
    def setUp(self):
        self.chats, self.done = AppChats(), []
        self.chats.eyes = SimpleNamespace(chat=lambda words, person: {"open": True, "row": False, "window": "Signal", "lines": True}, grip=lambda: True, windows=lambda: [])
        self.pictures = [Image.new("RGB", (40, 80)), Image.new("RGB", (40, 80), "white")]
        self.hands = SimpleNamespace(turn=lambda *values: None, leave=lambda own: None, give=lambda files: self.done.append(list(files)) or True, press=self.done.append, picture=lambda: self.pictures.pop(0))
        for patch in (mock.patch.object(desktop, "desktop", self.hands), mock.patch.object(desktop, "find", lambda name: {"id": "signal", "name": "Signal"}), mock.patch.object(app_chats.windows, "arrange", lambda action, window: None), mock.patch.object(app_chats.time, "sleep", lambda seconds: None)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_pastes_and_sends(self):
        with mock.patch.object(desktop, "fenced", lambda app: False):
            self.assertTrue(self.chats.hand_over({"app": "Signal", "caller": "Alex"}, ["/tmp/a.ogg"]))
        self.assertEqual(self.done, [["/tmp/a.ogg"], "enter"])

    def test_sends_nothing_if_nothing_changed(self):
        self.pictures[1] = self.pictures[0]
        with mock.patch.object(desktop, "fenced", lambda app: False):
            self.assertFalse(self.chats.hand_over({"app": "Signal", "caller": "Alex"}, ["/tmp/a.ogg"]))
        self.assertNotIn("enter", self.done)

    def test_a_fenced_app_gets_a_copy(self):
        source = paths.MEDIA / "voice-1.ogg"
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_bytes(b"OggS")
        place = paths.DATA / "downloads"
        with mock.patch.object(desktop, "fenced", lambda app: True), mock.patch.object(system, "downloads", lambda: place), mock.patch.object(app_chats, "background", lambda *values, **more: None):
            self.assertTrue(self.chats.hand_over({"app": "Signal", "caller": "Alex"}, [str(source)]))
        self.assertEqual(self.done[0], [place / "voice-1.ogg"])
        self.assertTrue((place / "voice-1.ogg").exists())

    def test_what_the_clipboard_offers(self):
        self.assertEqual(wayland.offer("Hi")["text/plain"], b"Hi")
        kinds = wayland.offer(["/tmp/a b.ogg"])
        self.assertEqual((kinds["text/uri-list"], kinds["x-special/gnome-copied-files"]), (b"file:///tmp/a%20b.ogg\r\n", b"copy\nfile:///tmp/a%20b.ogg"))


if __name__ == "__main__":
    unittest.main()
