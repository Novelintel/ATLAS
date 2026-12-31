import http.client
import json
import socket
from unittest import mock

import stand_in
from base import Base, begin, wait
from atlas import api
from atlas import share as module
from atlas.engine import engine
from atlas.share import key, share
from atlas.store import settings, store


def setUpModule():
    begin()


class ShareTests(Base):
    def setUp(self):
        super().setUp()
        port = int(stand_in.start().rsplit(":", 1)[1])
        store.put("models", {"id": "one", "name": "Ornith 1.5 9B", "kind": "local", "path": "/x"})
        self.taken = []
        for change in (mock.patch.object(module, "PORT", 0), mock.patch.object(engine, "port", port), mock.patch.object(engine, "key", "inner"), mock.patch.object(engine, "acquire", lambda model, cancel, patient=False: self.taken.append(model)), mock.patch.object(engine, "release", lambda patient=False: self.taken.append("free"))):
            change.start()
            self.addCleanup(change.stop)
        api.ACTIONS["settings.set"](share=True)
        self.addCleanup(store.delete, "models", "id=?", ("one",))
        self.addCleanup(api.ACTIONS["settings.set"], share=False)

    def ask(self, way="/v1/chat/completions", body=None, secret=None, method="POST", **head):
        link = http.client.HTTPConnection("127.0.0.1", share.server.server_address[1], timeout=10)
        link.request(method, way, json.dumps(body) if body is not None else None, {"Authorization": f"Bearer {secret or key()}", **head})
        reply = link.getresponse()
        text = reply.read().decode()
        link.close()
        return reply.status, text

    def test_answers_arrive(self):
        self.script({"text": "Hello from the model"})
        status, text = self.ask(body={"model": "anything", "messages": [{"role": "user", "content": "hi"}], "stream": True})
        self.assertEqual(status, 200)
        self.assertIn("[DONE]", text)
        self.assertEqual("".join(json.loads(line[6:])["choices"][0]["delta"].get("content", "") for line in text.splitlines() if line.startswith("data: {")), "Hello from the model")
        self.assertTrue(wait(lambda: self.taken == ["one", "free"]))
        self.assertEqual([item["id"] for item in json.loads(self.ask("/v1/models", method="GET")[1])["data"]], ["Ornith 1.5 9B"])

    def test_a_level_the_model_does_not_know_is_fitted(self):
        with mock.patch.object(engine, "levels", ["low", "high", "xhigh"]):
            self.assertEqual([engine.effort(level) for level in ("minimal", "low", "medium", "high", "max", "none", "odd")], ["low", "low", "high", "high", "xhigh", "none", "odd"])
            for sent, reached in (({"reasoning_effort": "medium"}, {"reasoning_effort": "high"}), ({"reasoning": {"effort": "minimal"}}, {"reasoning": {"effort": "low"}}), ({"output_config": {"effort": "max", "format": None}}, {"output_config": {"effort": "xhigh", "format": None}}), ({"reasoning": None, "reasoning_effort": "low"}, {"reasoning": None, "reasoning_effort": "low"})):
                self.script({"text": "ok"})
                self.assertEqual(self.ask(body={"messages": [{"role": "user", "content": "ü \ud83d"}], **sent})[0], 200)
                self.assertEqual({name: stand_in.seen[-1][name] for name in sent}, reached)
            store.put("models", {"id": "one", "name": "Ornith 1.5 9B", "kind": "local", "path": "/x", "size": 1, "thinking": True})
            for effort, level in (("medium", "high"), ("max", "xhigh"), ("low", "low")):
                self.script({"text": "ok"})
                engine.chat("one", [{"role": "user", "content": "hi"}], effort=effort, thinking=True)
                self.assertEqual(stand_in.seen[-1]["reasoning_effort"], level)
        self.assertEqual([engine.effort(level) for level in ("low", "medium", "max")], ["low", "medium", "high"])

    def test_nobody_else_gets_in(self):
        for change in ({"secret": "wrong"}, {"Host": "evil.example:80"}, {"secret": "ü"}):
            with self.subTest(change):
                self.assertEqual(self.ask("/v1/models", method="GET", **change)[0], 401)
                self.assertEqual(self.ask(body={"messages": []}, **change)[0], 401)
        self.assertEqual([self.ask("/v1/files", body={})[0], self.ask("/slots", method="GET")[0], self.ask(body=[])[0]], [404, 404, 400])
        self.assertEqual(self.taken, [])

    def test_a_new_key_ends_the_old_one(self):
        old = key()
        self.assertNotEqual(api.ACTIONS["share.key"]()["key"], old)
        self.assertEqual(self.ask("/v1/models", method="GET", secret=old)[0], 401)

    def test_a_used_port_is_explained_and_tried_again(self):
        api.ACTIONS["settings.set"](share=False)
        other = socket.create_server(("127.0.0.1", 0))
        with mock.patch.object(module, "PORT", other.getsockname()[1]):
            with self.assertRaises(ValueError):
                api.ACTIONS["settings.set"](share=True)
            self.assertFalse(settings.get("share"))
            settings.set("share", True)
            self.assertIn("another program", api.ACTIONS["share"]()["problem"])
            other.close()
            found = api.ACTIONS["share"]()
            self.assertEqual((found["on"], found["problem"]), (True, ""))

    def test_a_dead_model_is_reported(self):
        with mock.patch.object(engine, "port", 9):
            self.assertEqual(self.ask(body={"messages": []})[0], 502)
        self.assertTrue(wait(lambda: self.taken == ["one", "free"]))

    def test_off_means_off(self):
        api.ACTIONS["settings.set"](share=False)
        self.assertIsNone(share.server)
        self.assertEqual(share.view()["key"], "")
        self.assertFalse(settings.get("share"))
