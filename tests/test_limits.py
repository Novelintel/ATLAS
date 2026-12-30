import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import base
import stand_in
from atlas import agent, engine as motor, tools
from atlas.engine import circling, engine
from atlas.store import settings, store
from atlas.tasks import tasks

base.begin()


class LimitTests(base.Base):
    def tearDown(self):
        settings.set("temperature", None)

    def talk(self, text="go", **options):
        chat = tasks.new_chat(self.bot)
        if options:
            chat = store.change("chats", chat["id"], **options)
        seen = len(stand_in.seen)
        tasks.send(chat["id"], text)
        self.assertTrue(base.wait(lambda: not tasks.runs, 25))
        return store.messages(chat["id"]), [body for body in stand_in.seen[seen:] if not body.get("response_format")]

    def test_no_limit_sends_no_limit(self):
        _, asked = self.talk(effort="unlimited")
        self.assertNotIn("max_tokens", asked[0])
        _, asked = self.talk(effort="medium")
        self.assertEqual(asked[0]["max_tokens"], 5120)

    def test_no_limit_has_no_last_step(self):
        steps = [{"calls": [("run_command", {"command": f"echo {place}"})]} for place in range(16)]
        for effort, reached in (("low", False), ("unlimited", True)):
            self.script(*steps, {"text": "Finished."})
            rows, _ = self.talk(effort=effort)
            self.assertEqual(not any("many steps" in row["content"] for row in rows), reached)
            stand_in.script.clear()

    def test_tests_can_run_again_after_every_change(self):
        place = base.PLACE / "again.txt"
        place.write_text("0")
        steps = []
        for number in range(7):
            steps += [{"calls": [("edit_file", {"path": str(place), "old": str(number), "new": str(number + 1)})]}, {"calls": [("run_command", {"command": "echo the test fails"})]}]
        self.script(*steps)
        rows, _ = self.talk()
        self.assertEqual([row["content"] for row in rows if row["role"] == "tool" and not row["ok"]], [])
        self.script(*[{"calls": [("run_command", {"command": "echo same"})]} for _ in range(5)])
        rows, _ = self.talk()
        self.assertIn("exactly this several times", [row for row in rows if row["role"] == "tool"][-1]["content"])

    def test_cut_answer_goes_on(self):
        self.script({"text": "The first half", "finish": "length"}, {"text": "and the second."})
        rows, _ = self.talk()
        self.assertEqual(rows[-1]["content"], "and the second.")
        self.script(*[{"text": "part", "finish": "length"}] * 9)
        rows, _ = self.talk()
        self.assertEqual(len([row for row in rows if row["content"] == "part"]), 4)

    def test_cut_call_is_explained(self):
        self.script({"calls": [("write_file", '{"path": "/tmp/x", "content": "aaa')], "finish": "length"}, {"text": "I see."})
        rows, asked = self.talk()
        self.assertIn("in parts", next(row for row in rows if row["role"] == "tool")["content"])
        sent = next(message for message in asked[-1]["messages"] if message.get("tool_calls"))
        self.assertEqual(sent["tool_calls"][0]["function"]["arguments"], "{}")

    def test_circling_is_stopped(self):
        self.assertFalse(circling("abc" * 1000))
        self.assertEqual(circling("start " + "again and again. " * 400), 17)
        self.assertFalse(circling(" ".join(map(str, range(2000)))))
        self.script({"text": "again and again. " * 700}, {"text": "Better."})
        rows, _ = self.talk()
        self.assertEqual(rows[-1]["content"], "Better.")
        self.assertLess(max(len(row["content"]) for row in rows), 5000)

    def test_several_steps_at_once(self):
        first, second = base.PLACE / "one.txt", base.PLACE / "two.txt"
        first.write_text("eins")
        second.write_text("zwei")
        self.script({"calls": [("read_file", {"path": str(first)}), ("read_file", {"path": str(second)})]})
        rows, asked = self.talk()
        self.assertEqual([row["content"] for row in rows if row["role"] == "tool"], ["eins", "zwei"])
        self.assertTrue(asked[0]["parallel_tool_calls"])
        self.script({"calls": [("read_file", {"path": str(first) + "x"}), ("run_command", {"command": "echo ran"}), ("read_file", {"path": str(second)})]})
        rows, _ = self.talk()
        found = [row["content"] for row in rows if row["role"] == "tool"]
        self.assertIn("does not exist", found[0])
        self.assertIn("Not done", found[1])
        self.assertEqual(found[2], "zwei")

    def test_temperature(self):
        _, asked = self.talk()
        self.assertNotIn("temperature", asked[0])
        settings.set("temperature", 0.2)
        _, asked = self.talk()
        self.assertEqual(asked[0]["temperature"], 0.2)

    def test_old_results_go_only_as_far_as_needed(self):
        run = agent.Run(tasks.new_chat(self.bot), self.bot)
        rows = [{"role": "user", "content": "go"}]
        for place in range(12):
            rows += [{"role": "assistant", "content": "", "calls": [{"id": str(place), "name": "read_file", "arguments": "{}"}]}, {"role": "tool", "call_id": str(place), "content": "x" * 3000}]
        whole = lambda limit: [len(item["content"]) == 3000 for item in run.convert(rows, limit) if item["role"] == "tool"]
        self.assertEqual(whole(20000), [True] * 12)
        self.assertEqual(whole(16000), [False] * 3 + [True] * 9)
        self.assertEqual(whole(1000), [False] * 7 + [True] * 5)

    def test_real_size_decides_when_the_chat_is_full(self):
        limit = 32768
        steps = [{"calls": [("run_command", {"command": f"echo {place}"})]} for place in range(6)]
        self.script(*steps, {"text": "Finished.", "prompt": 1200})
        rows, _ = self.talk()
        self.assertFalse(any(row.get("link") for row in rows))
        self.script(*steps[:4], {**steps[4], "prompt": limit - 50}, {"text": "The handover."}, {"text": "Finished."})
        rows, _ = self.talk("word " * (limit // 4))
        self.assertTrue(rows[-1].get("link"))
        self.assertEqual(store.messages(rows[-1]["link"])[-1]["content"], "Finished.")

    def test_results_grow_with_the_context(self):
        store.put("models", {"id": "wide", "kind": "external", "name": "wide", "context": 200000})
        run = type("Run", (), {"model": "wide"})()
        self.assertEqual(tools.space(run, 9000, 40000, 0.3), 40000)
        run.model = "nothing"
        self.assertEqual(tools.space(run, 9000, 40000, 0.3), 9000)
        store.delete("models", "id=?", ("wide",))


class StartTests(unittest.TestCase):
    def test_closing_while_a_model_loads(self):
        one = type(engine)()
        process = SimpleNamespace(poll=lambda: None, terminate=lambda: None, wait=lambda seconds=0: 0)
        choice = {"context": 4096, "threads": 1, "threads_batch": 1, "cache": "q8_0", "auto": True, "vision_on_gpu": False}

        def begin(*command, **more):
            threading.Timer(0.3, one.shut).start()
            return process
        with mock.patch.object(motor, "spawn", begin), mock.patch.object(one, "prompt_cache", lambda: 0), self.assertRaises(motor.Stopped):
            one.launch({"path": "/x", "name": "x", "size": 1}, choice, {"binary": "/x", "tag": "b1", "libraries": []}, None)


class ThinkTests(unittest.TestCase):
    def test_thinking_leaves_room_for_the_answer(self):
        asked = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                asked.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'data: {"choices": [{"delta": {"content": "hi"}, "finish_reason": "stop"}]}\n\ndata: [DONE]\n\n')

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        port, key = engine.port, engine.key
        engine.port, engine.key = server.server_address[1], "x"
        try:
            model = {"id": "one", "kind": "local", "name": "one"}
            for effort, think, wanted in (("medium", None, 1024), ("unlimited", 9000, 9000), ("unlimited", None, None)):
                engine._chat(model, [], None, effort, True, motor.Cancel(), None, None, None, None, 0, "", None, think)
                self.assertEqual(asked[-1].get("thinking_budget_tokens"), wanted)
                self.assertNotIn("max_tokens", asked[-1])
            engine._chat(model, [], None, "unlimited", False, motor.Cancel(), None, None, None, None, 0, "", None, None)
            self.assertEqual(asked[-1]["thinking_budget_tokens"], 0)
        finally:
            engine.port, engine.key = port, key
            server.shutdown()


if __name__ == "__main__":
    unittest.main()
