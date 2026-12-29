import json
import time
import unittest
from unittest import mock

from base import Base, begin
from atlas import sound
from atlas.call import Call, Shared, calls, lines, names
from atlas.sound import VoiceError
from atlas.tasks import tasks


def setUpModule():
    begin()


def node(key, kind, name, app="", program="", **more):
    return {"id": key, "type": "PipeWire:Interface:Node", "info": {"props": {"media.class": kind, "node.name": name, "application.name": app, "application.process.binary": program, "object.serial": key + 100, **more}}}


def link(key, out, into):
    return {"id": key, "type": "PipeWire:Interface:Link", "info": {"output-node-id": out, "input-node-id": into}}


DEVICES = [node(1, "Audio/Source", "atlas_mic"), node(2, "Audio/Sink", "atlas_speaker"), node(3, "Audio/Source", "headset"), node(4, "Audio/Sink", "desk")]


class StreamTests(unittest.TestCase):
    def seen(self, *found):
        with mock.patch.object(sound, "server", lambda: "pipewire"), mock.patch.object(sound, "ask", lambda *command: json.dumps([*DEVICES, *found]) if command[0] == "pw-dump" else ""):
            return sound.streams(), sound.wires()

    def test_apps_and_their_devices(self):
        rows, wires = self.seen(node(10, "Stream/Input/Audio", "a", "WEBRTC VoiceEngine", "/usr/share/discord/Discord"), link(20, 3, 10), node(11, "Stream/Output/Audio", "b", "Chromium", "Discord"), link(21, 11, 4), node(12, "Stream/Output/Audio", "c", "Spotify", "spotify"), link(22, 12, 4))
        self.assertEqual([(row["app"], row["kind"], row["to"]) for row in rows], [("Discord", "in", "headset"), ("Discord", "out", "desk"), ("Spotify", "out", "desk")])
        self.assertEqual(wires, {"microphone": [], "speaker": [], "plug": wires["plug"], "free": ["Discord"]})

    def test_half_connected(self):
        wires = self.seen(node(10, "Stream/Input/Audio", "a", "Zoom"), link(20, 1, 10), node(11, "Stream/Output/Audio", "b", "Zoom"), link(21, 11, 4))[1]
        self.assertEqual(wires, {"microphone": ["Zoom"], "speaker": [], "plug": wires["plug"], "free": ["Zoom"]})

    def test_own_streams_and_meters_do_not_count(self):
        rows, wires = self.seen(node(10, "Stream/Input/Audio", "pw-record"), link(20, 1, 10), node(11, "Stream/Input/Audio", "meter", "Settings", **{"stream.monitor": True}), link(21, 1, 11), node(12, "Stream/Input/Audio", "atlas_echo_capture"))
        self.assertEqual((rows, wires["microphone"]), ([], []))

    def test_pulse(self):
        said = {("list", "short", "sources"): "3\tatlas_mic\tx\n4\theadset\tx", ("list", "short", "sinks"): "7\tdesk\tx", ("list", "source-outputs"): 'Source Output #12\n\tSource: 4\n\tProperties:\n\t\tapplication.name = "Telegram Desktop"\n\nSource Output #13\n\tSource: 3\n\tProperties:\n\t\tapplication.name = "ATLAS"', ("list", "sink-inputs"): 'Sink Input #9\n\tSink: 7\n\tProperties:\n\t\tapplication.name = "Telegram Desktop"'}
        asked = []
        with mock.patch.object(sound, "server", lambda: "pulse"), mock.patch.object(sound, "ask", lambda *command: asked.append(command) or said.get(command[1:], "")):
            rows = sound.streams()
            self.assertEqual([(row["id"], row["app"], row["kind"], row["to"]) for row in rows], [("12", "Telegram Desktop", "in", "headset"), ("9", "Telegram Desktop", "out", "desk")])
            self.assertFalse(sound.wires(rows)["plug"])

    def test_connecting_leaves_nothing_behind(self):
        rows, asked = [{"id": 5, "kind": "in", "app": "Discord", "to": "headset"}, {"id": 6, "kind": "out", "app": "Discord", "to": "desk"}], []
        with mock.patch.object(sound, "ask", lambda *command: asked.append(command) or ""), mock.patch.object(sound, "streams", lambda: rows[:1]):
            sound.plug(rows)
            self.assertEqual([command[1:4] for command in asked], [("5", "target.object", "atlas_mic"), ("6", "target.object", "atlas_speaker")])
            asked.clear()
            sound.unplug(rows)
        self.assertEqual(asked, [("pw-metadata", "-d", "5", "target.object")])

    def test_the_bot_never_falls_back_to_real_devices(self):
        with mock.patch.object(sound, "server", lambda: "pipewire"), mock.patch.object(sound, "cat_words", lambda: "--raw --properties"):
            for command in (sound.recorder("atlas_heard"), sound.player(44100, "atlas_voice_in")):
                self.assertIn("node.dont-fallback=true", " ".join(command))
            self.assertNotIn("dont-fallback", " ".join(sound.recorder("headset")))

    def test_names(self):
        self.assertTrue(names("Telegram") & names("Telegram-desktop"))
        self.assertTrue(names("zoom") & names("ZOOM VoiceEngine"))
        self.assertFalse(names("Discord app") & names("Telegram app"))


class WireTests(Base):
    def test_a_call_connects_the_app_and_gives_it_back(self):
        state = {"to": "headset"}
        row = lambda: {"id": 5, "kind": "in", "app": "Discord", "to": state["to"]}
        call = Call(tasks.new_chat(self.bot)["id"], Shared(mock.Mock(source="a", sink="b"), "discord"))
        given = []
        with mock.patch.object(sound, "streams", lambda: [row()]), mock.patch.object(sound, "plug", lambda rows: state.update(to="atlas_mic")), mock.patch.object(sound, "unplug", given.extend), mock.patch.object(sound, "can_plug", lambda: True), mock.patch.object(lines, "tick"), mock.patch.object(lines, "on", lambda: True):
            work = __import__("threading").Thread(target=call.watch, daemon=True)
            work.start()
            limit = time.time() + 8
            while not (call.wires and call.wires["microphone"]) and time.time() < limit:
                time.sleep(0.05)
            self.assertEqual(call.view()["wires"], {"microphone": ["Discord"], "speaker": [], "plug": True, "free": []})
            call.finish()
            self.assertEqual(given, [])
            lines.give_back()
            work.join(5)
        self.assertEqual([item["to"] for item in given], ["headset"])
        self.assertFalse(work.is_alive())

    def test_your_microphone_stays_off_while_the_app_is_still_in_the_call(self):
        rows = [{"id": 5, "kind": "in", "app": "Discord", "to": "atlas_mic"}]
        before = [{"id": 5, "kind": "in", "app": "Discord", "to": "headset"}]
        for ends in ("app", "user"):
            call = Call(tasks.new_chat(self.bot)["id"], Shared(mock.Mock(source="a", sink="b"), "discord"))
            call.moved = list(before)
            now, given, told = list(rows), [], []
            with mock.patch.object(sound, "streams", lambda: list(now)), mock.patch.object(sound, "unplug", given.extend), mock.patch.object(lines, "bridge", mock.Mock(source="a", sink="b")), mock.patch("atlas.call.bus.emit", lambda kind, **data: told.append((kind, data.get("app")))):
                call.finish()
                self.assertEqual(given, [])
                self.assertRaisesRegex(VoiceError, "Discord", lines.device)
                self.assertTrue(lines.device("Discord"))
                if ends == "app":
                    now.clear()
                    limit = time.time() + 5
                    while lines.held and time.time() < limit:
                        time.sleep(0.05)
                else:
                    lines.give_back()
                limit = time.time() + 2
                while not given and time.time() < limit:
                    time.sleep(0.02)
            self.assertEqual(given, before)
            self.assertIsNone(lines.held)
            self.assertIn(("held", ""), told)

    def test_a_bot_that_hung_up_ends_the_call_in_the_app(self):
        for rule, sent in (("allow", 1), ("ask", 0)):
            self.bot["permissions"] = {**(self.bot.get("permissions") or {}), "desktop": rule}
            call = Call(tasks.new_chat(self.bot)["id"], Shared(mock.Mock(source="a", sink="b"), "discord"))
            call.bot = self.bot
            call.hang_up()
            asked = []
            with mock.patch.object(sound, "streams", lambda: [{"id": 5, "kind": "in", "app": "Discord", "to": "atlas_mic"}]), mock.patch.object(sound, "unplug"), mock.patch.object(tasks, "send", lambda chat, text, **more: asked.append((text, more))), mock.patch("atlas.call.settings.get", lambda name: name == "desktop"), mock.patch("atlas.call.time.sleep", lambda seconds: None):
                call.release([])
                limit = time.time() + 1
                while len(asked) < sent and time.time() < limit:
                    pass
                lines.give_back()
            self.assertEqual(len(asked), sent)
            if sent:
                self.assertIn("Discord", asked[0][0])
                self.assertEqual(asked[0][1], {"hidden": True})

    def test_no_sound_test_while_an_app_listens(self):
        with mock.patch.object(lines, "on", lambda: True), mock.patch.object(sound, "wires", lambda: {"microphone": ["Discord"], "speaker": [], "free": []}):
            self.assertRaisesRegex(VoiceError, "Discord", lines.trial)
        self.assertIsNone(calls.plug("Discord"))


if __name__ == "__main__":
    unittest.main()
