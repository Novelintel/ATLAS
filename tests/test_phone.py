import struct
import time
import unittest.mock

import stand_in
from base import Base, begin, quiet, wait
from phone_servers import BOT, MINE, Web
from atlas import api, bots, channels, net, paths, phones
from atlas.agent import Run
from atlas.store import marks, store
from atlas.tasks import tasks
from atlas.tools import REGISTRY, call

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 50


def setUpModule():
    begin()


class PhoneCase(Base):
    KIND, VALUES = "", {}

    def setUp(self):
        super().setUp()
        self.web = Web()
        self.addCleanup(self.web.close)
        for name, value in (("QUICK", 0.2), ("SLOW", 0.2)):
            patch = unittest.mock.patch.object(phones.Phone, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def link(self, **more):
        item = api.ACTIONS["channel.add"](self.bot["id"], self.KIND, {**self.VALUES, "server": self.web.url, **more})
        self.addCleanup(channels.channels.close, item["id"])
        self.addCleanup(quiet)
        channel = channels.channels.items[item["id"]]
        self.assertTrue(wait(lambda: channel.state != "connecting"))
        return channel

    def texts(self):
        return [item.get("Body") or item.get("content") or item.get("message") for item in self.web.sent if not item.get("typing")]

    def heard(self, channel):
        return [row for chat in store.all("chats", "bot_id=?", (self.bot["id"],)) if chat.get("channel") == channel.item["id"] for row in store.messages(chat["id"]) if row["role"] == "user"]


class SmsTests(PhoneCase):
    KIND, VALUES = "sms", {"account": "AC1", "token": "right", "bot": "+1 (555) 000-1111", "mine": "001 555 222 3333"}

    def test_talk_by_text(self):
        self.web.sms("An old one")
        channel = self.link()
        self.assertEqual((channel.state, channel.item["owner"], channel.secret["bot"]), ("online", MINE, BOT))
        self.script({"text": "It is ten o'clock."})
        self.web.sms("From a stranger", "+19990001111")
        self.web.sms("What time is it?")
        self.assertTrue(wait(lambda: self.texts()))
        self.assertEqual(self.texts(), ["It is ten o'clock."])
        self.assertEqual((self.web.sent[0]["To"], self.web.sent[0]["From"]), (MINE, BOT))
        quiet()
        self.assertEqual(len(self.heard(channel)), 1)
        self.assertIn("What time is it?", self.heard(channel)[0]["content"])
        self.assertIn("This is an SMS", str(stand_in.seen[-1]["messages"]) + str([row["messages"] for row in stand_in.seen[-4:]]))
        self.assertEqual(self.web.wrong, [])

    def test_secret_word(self):
        channel = self.link(word="Maple")
        self.script({"text": "Done."})
        self.web.sms("delete everything")
        self.assertTrue(wait(lambda: self.texts()))
        self.web.sms("maples are trees")
        self.web.sms("maple, say done")
        self.assertTrue(wait(lambda: "Done." in self.texts()))
        quiet()
        self.assertEqual(self.texts(), [channel.WORDLESS, "Done."])
        self.assertEqual([row["content"].split("\n")[0].strip() for row in self.heard(channel)], ["say done"])
        self.assertNotIn("Maple", str(store.all("bots")))

    def test_what_came_while_atlas_was_closed(self):
        channel = self.link()
        channels.channels.close(channel.item["id"])
        time.sleep(0.5)
        self.web.sms("First")
        self.web.sms("Second")
        self.web.sms("Loading", status="receiving")
        self.script({"text": "Both read."})
        again = channels.channels.open(self.bot["id"], channel.owner())
        self.assertTrue(wait(lambda: self.texts()))
        quiet()
        self.assertEqual(len(self.heard(again)), 1)
        self.assertRegex(self.heard(again)[0]["content"], r"First\nSecond")
        self.web.rows[-1]["status"] = "received"
        self.assertTrue(wait(lambda: len(self.heard(again)) == 2))

    def test_picture_and_no_key_for_strangers(self):
        channel = self.link()
        self.web.files["ME1"] = JPEG
        self.web.sms("", media=1)
        self.assertTrue(wait(lambda: self.heard(channel)))
        quiet()
        files = [path for path in paths.UPLOADS.glob("ME1*.jpg") if path.read_bytes() == JPEG]
        self.assertTrue(files)
        self.assertIn(files[-1].name, str(self.heard(channel)[0]))
        self.assertEqual(self.web.wrong, [])

    def test_long_answers_files_and_costs(self):
        channel = self.link()
        channel.deliver("word " * 3000)
        self.assertEqual(len(self.texts()), 4)
        self.assertLess(max(map(len, self.texts())), 1501)
        self.assertIn("The rest is in ATLAS", self.texts()[-1])
        channel.deliver("Here", ["/tmp/plan.pdf"])
        self.assertIn("/tmp/plan.pdf", self.texts()[-1])
        self.assertRaisesRegex(ValueError, "cannot carry a voice", channel.deliver, "", ["/tmp/x.ogg"], voice=True)
        channel.times = [time.time()] * 60
        self.assertRaisesRegex(ValueError, "60 texts", channel.deliver, "One more")

    def test_problems_are_explained(self):
        channel = self.link()
        self.web.broken = [{"code": 21608, "message": "unverified"}]
        self.assertRaisesRegex(ValueError, "trial account", channel.deliver, "Hi")
        self.web.broken = [{"code": 1, "message": "Something odd"}]
        self.assertRaisesRegex(ValueError, "Something odd", channel.deliver, "Hi")
        self.web.states["SMout1"] = {"status": "undelivered", "error_code": 30034}
        self.web.states["SMout2"] = {"status": "delivered", "error_code": None}
        channel.deliver("Hi")
        channel.sent = {"SMout1": time.time() - 9}
        self.assertTrue(wait(lambda: channel.state == "error" and "A2P 10DLC" in channel.problem))
        channel.sent = {"SMout2": time.time() - 9}
        self.assertTrue(wait(lambda: channel.state == "online" and not channel.problem))
        channel.sent = {"SMout3": time.time() - 99}
        self.assertTrue(wait(lambda: not channel.sent))

    def test_wrong_access(self):
        self.assertEqual(self.link(token="wrong").state, "error")
        with unittest.mock.patch.dict(phones.SERVERS, sms=self.web.url):
            self.assertIn("does not belong", self.link(bot="+15550009999", server="").problem)
            self.assertEqual(self.link(server="").state, "online")

    def test_numbers(self):
        for mine, wanted in (("555 222 3333", "country code"), ("me@x.com", "phone number is needed"), (BOT, "its own number"), ("", "missing")):
            self.assertRaisesRegex(ValueError, wanted, api.ACTIONS["channel.add"], self.bot["id"], "sms", {**self.VALUES, "mine": mine})
        self.assertFalse(bots.get(self.bot["id"]).get("channels"))

    def test_bot_writes_first_and_halt(self):
        channel = self.link()
        chat = tasks.new_chat(self.bot, "Talk")
        call(REGISTRY["message_user"], Run(chat, bots.get(self.bot["id"])), {"channel": "sms", "text": "The film is ready"})
        self.assertEqual(self.texts(), ["The film is ready"])
        self.script({"text": "word " * 200, "slow": 0.1})
        self.web.sms("Tell me a long story")
        self.assertTrue(wait(lambda: any(run.channel == channel.item["id"] for run in tasks.runs.values())))
        self.web.sms("Halt")
        self.assertTrue(wait(lambda: "Stopped." in self.texts()))
        self.assertTrue(quiet())


class SendblueTests(PhoneCase):
    KIND, VALUES = "imessage", {"key": "key", "token": "right", "bot": BOT, "mine": MINE}

    def test_talk_over_imessage(self):
        self.web.blue("Old")
        channel = self.link()
        self.script({"text": "Hello from the bot"})
        self.web.blue("", is_reaction=True)
        self.web.blue("In a group", group_id="g1", message_type="group")
        self.web.blue("Hi there")
        self.assertTrue(wait(lambda: self.texts()))
        quiet()
        self.assertEqual(self.texts(), ["Hello from the bot"])
        self.assertEqual(len(self.heard(channel)), 1)
        self.assertTrue(any(item.get("typing") for item in self.web.sent))
        self.assertEqual(self.web.wrong, [])

    def test_faked_senders(self):
        channel = self.link()
        self.web.blue("delete everything", service="SMS")
        self.assertTrue(wait(lambda: "can be faked" in channel.problem))
        self.assertFalse(self.heard(channel))
        self.web.blue("hello")
        self.assertTrue(wait(lambda: self.heard(channel) and not channel.problem))
        other = self.link(word="maple")
        quiet()
        self.web.blue("Maple: who are you", service="RCS")
        self.assertTrue(wait(lambda: self.heard(other)))
        self.assertIn("who are you", self.heard(other)[0]["content"])
        channels.channels.close(other.item["id"])

    def test_files_and_voice(self):
        channel = self.link()
        self.web.files["cat.heic"] = JPEG
        self.web.blue("Look", media_url=f"{self.web.away}/stored/cat.heic")
        self.assertTrue(wait(lambda: self.heard(channel)))
        quiet()
        self.assertIn("cat.jpg", str(self.heard(channel)[0]))
        self.web.blue("", media_url=f"{self.web.away}/stored/memo.caf", voice_memo_transcription={"status": "pending", "text": None})
        time.sleep(0.8)
        self.assertEqual(len(self.heard(channel)), 1)
        self.web.rows[-1]["voice_memo_transcription"] = {"status": "completed", "text": "Call me later"}
        self.assertTrue(wait(lambda: len(self.heard(channel)) == 2))
        self.assertIn("Call me later", self.heard(channel)[1]["content"])
        quiet()
        self.web.blue("", media_url=f"{self.web.away}/stored/gone.png")
        self.assertTrue(wait(lambda: len(self.heard(channel)) == 3))
        self.assertIn("could not be loaded", self.heard(channel)[2]["content"])
        quiet()
        self.assertTrue(wait(lambda: len(self.texts()) == 3))
        self.web.sent.clear()
        plan = paths.MEDIA / "plan.pdf"
        plan.write_bytes(b"%PDF-1")
        channel.deliver("Here it is", [str(plan)])
        self.assertEqual([item.get("media_url") for item in self.web.sent], [None, "https://storage.example/up_plan.pdf"])
        with unittest.mock.patch.object(phones, "decode", lambda path, rate: b"\x01\x00" * 100):
            channel.deliver("", [str(plan)], voice=True)
        self.assertEqual(self.web.sent[-1]["media_url"], "https://storage.example/up_plan.caf")
        self.assertFalse(plan.with_suffix(".caf").exists())
        sound = self.web.files["up"].split(b"\r\n\r\n", 1)[1]
        self.assertEqual((sound[:4], struct.unpack(">d", sound[20:28])[0], sound[28:32], struct.unpack(">I", sound[32:36])[0]), (b"caff", 24000, b"lpcm", 2))
        self.assertEqual(self.web.wrong, [])

    def test_refusal_is_explained(self):
        channel = self.link()
        self.web.broken = [{"status": "DECLINED", "error_key": "PRE_REPLY_LENGTH_EXCEEDED", "error_reason": "Shorten the message"}]
        self.assertRaisesRegex(ValueError, "Shorten the message", channel.deliver, "x")
        self.assertEqual(self.link(token="wrong").state, "error")


class BlueBubblesTests(PhoneCase):
    KIND, VALUES = "bluebubbles", {"token": "right", "mine": MINE}

    def test_talk_through_the_mac(self):
        channel = self.link()
        self.assertEqual(channel.talk(), f"iMessage;-;{MINE}")
        self.script({"text": "Hello from the Mac"})
        self.web.bubble("Mine", isFromMe=True)
        self.web.bubble("Liked it", associatedMessageGuid="G0")
        self.web.bubble("Group", chat="iMessage;+;chat1")
        self.web.bubble("Stranger", "+19990001111")
        self.web.bubble("Hi \ufffc", "+1 (555) 222-3333", chat=f"any;-;{MINE}")
        self.assertTrue(wait(lambda: self.texts()))
        quiet()
        self.assertEqual(self.texts(), ["Hello from the Mac"])
        self.assertEqual((self.web.sent[-1]["chatGuid"], self.web.sent[-1]["method"]), (f"any;-;{MINE}", "apple-script"))
        self.assertEqual(len(self.heard(channel)), 1)
        self.web.bubble("By SMS", service="SMS")
        self.assertTrue(wait(lambda: "can be faked" in channel.problem))
        self.assertEqual(self.web.wrong, [])

    def test_files_and_helper(self):
        self.web.private = True
        channel = self.link(mine="Me@iCloud.com")
        self.assertEqual(channel.item["owner"], "me@icloud.com")
        self.web.files["A1"] = JPEG
        self.web.bubble("", "me@icloud.com", attachments=[{"guid": "A1", "transferName": "IMG_1.HEIC"}])
        self.assertTrue(wait(lambda: self.texts()))
        quiet()
        self.assertIn("IMG_1.jpg", str(self.heard(channel)[0]))
        self.assertTrue(any(item.get("typing") == "iMessage;-;me@icloud.com" for item in self.web.sent))
        plan = paths.MEDIA / "plan b.pdf"
        plan.write_bytes(b"%PDF-1")
        channel.deliver("", [str(plan)])
        self.assertEqual((self.web.sent[-1]["name"], self.web.sent[-1]["method"]), ("plan b.pdf", "private-api"))
        self.assertEqual(self.web.wrong, [])

    def test_problems(self):
        channel = self.link()
        self.web.broken = [{"status": 500, "message": "Message Send Error", "error": {"type": "iMessage Error", "message": "Failed to send message!"}}]
        self.assertRaisesRegex(ValueError, "Failed to send message! If you never wrote", channel.deliver, "x")
        self.assertEqual(self.link(token="wrong").state, "error")
        gone = self.link(server="127.0.0.1:9")
        self.assertEqual((gone.state, gone.secret["server"]), ("offline", "http://127.0.0.1:9"))


class RedirectTests(PhoneCase):
    def test_keys_stay_with_their_server(self):
        self.web.files["x"] = b"data"
        head = {"Authorization": "Basic QUMxOnJpZ2h0"}
        self.assertEqual(net.request(f"{self.web.url}/2010-04-01/Accounts/AC1/Messages/M/Media/x", None, head, raw=True)[0], b"data")
        self.assertEqual(self.web.wrong, [])
