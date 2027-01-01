import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from unittest import mock

import base
import stand_in
from atlas import agent, engine as motor, tools
from atlas.engine import circling, engine, repeated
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

    def test_bots_in_messengers_go_on_too(self):
        steps = [{"calls": [("run_command", {"command": f"echo {place}"})]} for place in range(6)]
        with mock.patch.dict(agent.EFFORT["high"], steps=3), mock.patch.dict(agent.EFFORT["medium"], steps=3):
            for effort, reached in (("medium", False), ("high", True)):
                self.script(*steps, {"text": "Finished."})
                rows, _ = self.talk(effort=effort, kind="channel")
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

    def test_a_longer_loop_is_found_too(self):
        part = " ".join(map(str, range(600))) + ". "
        self.assertEqual(repeated("start " + part * 8), 12000 - len(part))
        self.assertFalse(repeated("start " + part * 3))
        self.script({"text": part * 12}, {"text": "Better."})
        rows, _ = self.talk()
        self.assertEqual(rows[-1]["content"], "Better.")
        self.assertLess(max(len(row["content"]) for row in rows), 3 * len(part))

    def test_circling_inside_a_call_is_stopped(self):
        place = base.PLACE / "loop.txt"
        self.script({"text": "I write it.", "calls": [("write_file", '{"path": "%s", "content": "%s' % (place, "a line of text\\n" * 1500))]}, {"text": "Better."})
        rows, asked = self.talk()
        self.assertEqual(rows[-1]["content"], "Better.")
        self.assertFalse(place.exists() or [row for row in rows if row["role"] == "tool"])
        self.assertIn("You repeated the same text", json.dumps(asked[1]["messages"]))
        self.script(*[{"calls": [("write_file", '{"path": "%s", "content": "%s' % (place, "a line of text\\n" * 1500))]}] * 3)
        rows, _ = self.talk()
        self.assertIn("kept repeating itself", rows[-1]["content"])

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
        choice = {"context": 4096, "threads": 1, "threads_batch": 1, "cache": "q8_0", "auto": True, "vision_on_gpu": False, "places": 3}

        def begin(*command, **more):
            threading.Timer(0.3, one.shut).start()
            return process
        with mock.patch.object(motor, "spawn", begin), mock.patch.object(one, "prompt_cache", lambda free: 0), self.assertRaises(motor.Stopped):
            one.launch({"path": "/x", "name": "x", "size": 1}, choice, {"binary": "/x", "tag": "b1", "libraries": []}, None)


class PlaceTests(unittest.TestCase):
    def setUp(self):
        self.engine = type(engine)()
        self.engine.process, self.engine.model = SimpleNamespace(poll=lambda: None, terminate=lambda: None, wait=lambda seconds=0: 0), "one"
        self.order = []

    def begin(self, name, work):
        def body():
            work()
            self.order.append(name)
        thread = threading.Thread(target=body, daemon=True)
        thread.start()
        return thread

    def test_tasks_leave_a_place_for_the_user(self):
        one = self.engine
        for _ in range(2):
            one.acquire("one", motor.Cancel(), True)
        third = self.begin("task", lambda: one.acquire("one", motor.Cancel(), True))
        self.assertTrue(base.wait(lambda: len(one.queue) == 1))
        self.begin("chat", lambda: one.acquire("one", motor.Cancel())).join(3)
        self.assertEqual((self.order, one.active, one.patient), (["chat"], 3, 2))
        one.release()
        third.join(0.7)
        self.assertTrue(third.is_alive())
        one.release(True)
        third.join(3)
        self.assertEqual((self.order, one.active, one.patient), (["chat", "task"], 2, 2))
        one.release(True)
        one.release(True)
        self.assertEqual((one.active, one.patient), (0, 0))

    def test_a_picture_gets_its_turn_between_busy_tasks(self):
        one = self.engine
        one.acquire("one", motor.Cancel(), True)
        with mock.patch.object(one, "shut"):
            picture = self.begin("picture", lambda: one.borrow(motor.Cancel()))
            self.assertTrue(base.wait(lambda: len(one.queue) == 1))
            later = self.begin("task", lambda: one.acquire("one", motor.Cancel(), True))
            self.assertTrue(base.wait(lambda: len(one.queue) == 2))
            one.release(True)
            picture.join(3)
            self.assertEqual((self.order, one.loading), (["picture"], True))
            one.give_back()
            later.join(3)
        self.assertEqual((self.order, one.active, len(one.queue)), (["picture", "task"], 1, 0))

    def test_who_gives_up_waiting_blocks_nobody(self):
        one, cancel = self.engine, motor.Cancel()
        one.acquire("one", motor.Cancel())
        with mock.patch.object(one, "shut"):
            def give_up():
                try:
                    one.borrow(cancel)
                except motor.Stopped:
                    pass
            waiting = self.begin("stopped", give_up)
            self.assertTrue(base.wait(lambda: len(one.queue) == 1))
            cancel.set()
            waiting.join(3)
        self.assertEqual((self.order, one.loading, len(one.queue)), (["stopped"], False, 0))
        one.acquire("one", motor.Cancel())
        self.assertEqual(one.active, 2)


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

    def test_the_same_beginning_is_read_only_once(self):
        asked = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                asked.append((self.path, body))
                self.send_response(200)
                self.end_headers()
                if self.path == "/apply-template":
                    self.wfile.write(json.dumps({"prompt": "".join(json.dumps(item) for item in body["tools"]) + body["messages"][0]["content"]}).encode())
                elif self.path == "/completion":
                    self.wfile.write(b"{}")
                else:
                    self.wfile.write(b'data: {"choices": [{"delta": {"content": "hi"}, "finish_reason": "stop"}]}\n\ndata: [DONE]\n\n')

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        same, own = {"name": "same " * 1200}, {"name": "own"}
        new, going = [{"role": "system", "content": "Tom"}, {"role": "user", "content": "hi"}], [{"role": "system", "content": "Susan"}, {"role": "user", "content": "hi"}, {"role": "assistant", "content": "hi"}, {"role": "user", "content": "go on"}]
        paths = lambda: [path for path, _ in asked]
        full = ["/apply-template", "/apply-template", "/completion", "/v1/chat/completions"]
        try:
            with mock.patch.multiple(engine, port=server.server_address[1], key="x", process=object(), prepared=None):
                for messages, tools_, shared, wanted in ((going, [same, own], 1, full), (going, [same, own], 1, full[3:]), (going[:2], [same, own], 1, full[3:]), (new, [same, own], 1, full), (new, [same, own], 1, full[3:]), (new, [own, same], 1, full[:2] + full[3:]), (new, None, 0, full[3:])):
                    asked.clear()
                    engine._chat({"id": "one", "kind": "local", "name": "one"}, messages, tools_, "low", False, motor.Cancel(), None, None, None, None, 0, "", None, None, shared)
                    self.assertEqual(paths(), wanted)
                    if "/completion" in wanted:
                        self.assertEqual(asked[2][1]["prompt"], json.dumps(same))
        finally:
            server.shutdown()

    def test_tools_that_never_change_come_first(self):
        base.quiet()
        bot = base.bots.create("Order", preset="full")
        self.addCleanup(base.bots.remove, bot["id"])
        chat = tasks.new_chat(bot)
        lists = [tools.offered(agent.Run(chat, bot, kind)) for kind in ("chat", "task", "call")]
        heads = [[item.name for item in items if tools.steady(item)] for items in lists]
        self.assertEqual(heads[0], heads[1])
        self.assertEqual(heads[0], heads[2])
        for items, head in zip(lists, heads):
            self.assertEqual([item.name for item in items][:len(head)], head)
            self.assertGreater(len(head), 20)


if __name__ == "__main__":
    unittest.main()
