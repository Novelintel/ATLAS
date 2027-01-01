import json
import time
import unittest
from unittest import mock

from PIL import Image

import base
import stand_in
from base import Base, begin, quiet, wait
from online_servers import KEY, World

from atlas import agent, api, desktop, engine as motor, hub, network, online, support
from atlas.engine import Cancel, EngineError, Unreachable, engine
from atlas.store import settings, store, vault
from atlas.tasks import tasks

world = World()
TOOLS = [{"type": "function", "function": {"name": "look", "description": "Look", "parameters": {"type": "object", "properties": {"place": {"type": "string"}}, "required": ["place"]}}}]
ASK = [{"role": "system", "content": "You are Susan."}, {"role": "user", "content": "Hello"}]


def setUpModule():
    begin()
    if not any(model["name"] == "stand-in" for model in store.all("models")):
        hub.add_external("stand-in", stand_in.start(), model="stand-in")


class Glass:
    position, width, height = (0, 0), 1000, 1000

    def __init__(self):
        self.pressed, self.colour = [], 0

    def image(self):
        return Image.new("RGB", (60, 60), (self.colour, 0, 0))

    def place(self, x, y):
        self.position = (x, y)

    def button(self, name, down):
        self.pressed.append((name, down))
        self.colour += 60 if down else 0

    def key(self, symbol, down):
        pass

    def close(self):
        pass


class Reader:
    def windows(self):
        return [{"app": "editor", "title": "Letter", "active": True, "node": "Letter"}]

    def describe(self, wanted="", limit=0):
        return "Elements"

    def size(self, node):
        return 500, 400


class OnlineBase(Base):
    def setUp(self):
        super().setUp()
        world.clear()
        self.pause = 0
        addresses = {key: {**about, "url": f"{world.url}/{key}{'/openai' if key == 'google' else ''}"} for key, about in online.PROVIDERS.items()}
        for patch in (mock.patch.object(online, "PROVIDERS", addresses), mock.patch.object(network, "online", lambda: True), mock.patch.object(Cancel, "wait", self.rest)):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(self.clean)
        settings.set("online_limit", 0)

    def rest(self, cancel_or_seconds, seconds=None):
        self.pause += seconds if seconds is not None else cancel_or_seconds

    def clean(self):
        quiet()
        for provider in online.PROVIDERS:
            online.shelf.forget(provider)
        settings.update({"online_limit": 10, "online_standby": True})

    def add(self, provider, model=""):
        offers = online.shelf.offered(provider, KEY)
        return online.shelf.add(provider, model or offers[0]["model"])

    def chat(self, model, **extra):
        return tasks.new_chat(self.bot, model=model["id"], **extra)

    def say(self, chat, text="Please do it"):
        tasks.send(chat["id"], text, [])
        self.assertTrue(quiet())
        return [row for row in store.messages(chat["id"])]

    def last(self):
        return [body for body in world.seen if "exactly this shape" not in json.dumps(body) and not body.get("response_format") and not (body.get("output_config") or {}).get("format") and not body.get("text")]


class RunTests(OnlineBase):
    def do_everything(self, provider, model="", made=None, wrong=()):
        made = made or self.add(provider, model)
        place = base.PLACE / f"work-{provider}"
        place.mkdir(exist_ok=True)
        settings.set("desktop", True)
        hand = desktop.desktop
        glass, before = Glass(), hand.elements
        hand.screen, hand.elements = glass, Reader()

        def back():
            settings.set("desktop", False)
            hand.screen = hand.user = None
            hand.elements = before
        self.addCleanup(back)
        world.script[:] = [
            {"think": "First I save it.", "calls": [("remember", {"section": "User", "title": "Cat", "content": "The cat of the user is called Mia"})]},
            {"think": "Now I look it up.", "text": "I saved it.", "calls": [("recall", {"query": "cat"}), ("write_file", {"path": str(place / "cat.txt"), "content": "Mia"})]},
            {"think": "A command.", "calls": [("run_command", {"command": f"cat {place}/cat.txt; echo; echo done"})]},
            {"think": "The screen.", "calls": [("screen_look", {"mode": "screenshot"})]},
            {"think": "A click.", "calls": [("desktop_act", {"action": "click", "x": 500, "y": 500})]},
            {"think": "Finished.", "text": "Everything is done. Your cat is Mia."},
        ]
        rows = self.say(self.chat(made))
        self.assertEqual([next((part for part in wrong if part in text), text) for text in world.wrong], list(wrong))
        self.assertEqual(world.script, [])
        results = [row for row in rows if row["role"] == "tool"]
        self.assertEqual([row["name"] for row in results], ["remember", "recall", "write_file", "run_command", "screen_look", "desktop_act"])
        self.assertTrue(all(row.get("ok", True) for row in results), results)
        self.assertEqual((place / "cat.txt").read_text(), "Mia")
        self.assertIn("Mia", next(row for row in results if row["name"] == "recall")["content"])
        self.assertIn("done", next(row for row in results if row["name"] == "run_command")["content"])
        self.assertIn(("left", True), glass.pressed)
        self.assertEqual([row for row in rows if row["role"] == "assistant"][-1]["content"], "Everything is done. Your cat is Mia.")
        self.assertEqual([row for row in rows if row["role"] == "assistant"][-1]["model"], made["name"])
        return made, self.last()

    def test_claude_does_everything(self):
        made, seen = self.do_everything("claude")
        body = seen[5]
        self.assertEqual(sum(block["type"] == "thinking" for row in body["messages"] for block in row["content"]), 5)
        self.assertTrue(any(part["type"] == "image" for row in body["messages"] for block in row["content"] if block["type"] == "tool_result" for part in block["content"]))
        self.assertEqual(body["thinking"]["type"], "adaptive")
        self.assertIn("an online model from Anthropic", json.dumps(body["system"]))
        self.assertEqual(body["output_config"]["effort"], "medium")
        self.assertTrue(body["system"][-1]["cache_control"])
        self.assertNotIn("temperature", body)

    def test_openai_does_everything(self):
        made, seen = self.do_everything("openai")
        body = seen[5]
        self.assertEqual(sum(item.get("type") == "reasoning" for item in body["input"]), 5)
        self.assertTrue(any(part["type"] == "input_image" for item in body["input"] if item.get("role") == "user" for part in item["content"]))

    def test_google_does_everything(self):
        made, seen = self.do_everything("google")
        marks = [call["extra_content"] for row in seen[5]["messages"] for call in row.get("tool_calls") or [] if "extra_content" in call]
        self.assertEqual(len(marks), 5)
        self.assertNotIn("skip_thought_signature_validator", json.dumps(marks))

    def test_openrouter_does_everything(self):
        made, seen = self.do_everything("openrouter")
        self.assertEqual(sum(bool(row.get("reasoning_details")) for row in seen[5]["messages"]), 5)
        self.assertEqual(seen[5]["cache_control"], {"type": "ephemeral"})
        self.assertGreater(online.shelf.view()["used"][made["name"]]["cost"], 0.05)

    def test_an_older_claude_works_too(self):
        made, seen = self.do_everything("claude", "claude-old")
        self.assertNotIn("thinking", seen[0])
        self.assertNotIn("output_config", seen[0])

    def test_an_older_gpt_works_too(self):
        made, seen = self.do_everything("openai", "gpt-4.1")
        self.assertNotIn("reasoning", seen[0])

    def test_any_other_address_does_everything(self):
        with mock.patch.object(online, "near", lambda host: False):
            made = hub.add_external("Somewhere", f"{world.url}/openrouter/v1", KEY, "some-model", True)
            self.addCleanup(hub.remove, made["id"])
            self.do_everything("other", made=made, wrong=("reasoning_content",))
            self.assertEqual(store.get("models", made["id"])["without"], ["thoughts"])
            self.assertEqual(vault.get(f"engine:{made['id']}"), KEY)
            hub.remove(made["id"])
            self.assertFalse(vault.get(f"engine:{made['id']}"))

    def test_the_next_message_leaves_old_thoughts_out(self):
        for provider in ("claude", "openai", "google", "openrouter"):
            world.clear()
            chat = self.chat(self.add(provider))
            world.script[:] = [{"think": "Hm.", "calls": [("recall", {"query": "cat"})]}, {"text": "Nothing known."}]
            self.say(chat)
            world.script[:] = [{"think": "Again.", "text": "Hello again."}]
            self.say(chat, "And now?")
            self.assertEqual(world.wrong, [], provider)
            self.assertNotIn("Hm.", json.dumps(self.last()[-1]), provider)

    def test_the_interface_never_gets_the_kept_parts(self):
        chat = self.chat(self.add("claude"))
        world.script[:] = [{"think": "Hm.", "calls": [("recall", {"query": "cat"})]}, {"text": "Nothing known."}]
        self.say(chat)
        self.assertTrue(any(row.get("kept") for row in store.messages(chat["id"])))
        self.assertFalse(any("kept" in row for row in api.ACTIONS["chat.messages"](chat_id=chat["id"])["messages"]))

    def test_changing_the_model_in_a_chat(self):
        chat = self.chat(self.add("claude"))
        world.script[:] = [{"think": "Hm.", "calls": [("recall", {"query": "cat"})]}, {"text": "Nothing known."}]
        self.say(chat)
        for provider in ("openai", "google", "openrouter"):
            store.change("chats", chat["id"], model=self.add(provider)["id"])
            world.script[:] = [{"think": "So.", "calls": [("recall", {"query": "dog"})]}, {"text": "Also nothing."}]
            self.say(chat, "And the dog?")
            self.assertEqual(world.wrong, [], provider)
        store.change("chats", chat["id"], model=next(model["id"] for model in store.all("models") if model["name"] == "stand-in"))
        stand_in.seen.clear()
        self.say(chat, "And the bird?")
        self.assertNotIn("kept", json.dumps(stand_in.seen))
        self.assertNotIn("an online model from", json.dumps(stand_in.seen))
        self.assertNotIn("signature", json.dumps(stand_in.seen))

    def test_a_cut_answer_goes_on(self):
        for provider in ("claude", "openai", "google", "openrouter"):
            world.clear()
            world.script[:] = [{"text": "One two", "finish": "max_tokens"}, {"text": "three."}]
            rows = self.say(self.chat(self.add(provider)))
            self.assertEqual(world.wrong, [], provider)
            self.assertEqual([row["content"] for row in rows if row["role"] == "assistant"], ["One two", "three."], provider)

    def test_a_lost_connection_in_the_middle_goes_on(self):
        for provider in ("claude", "openai", "google", "openrouter"):
            world.clear()
            world.script[:] = [{"text": "One two", "break": True}, {"text": "three."}]
            rows = self.say(self.chat(self.add(provider)))
            self.assertEqual([row["content"] for row in rows if row["role"] == "assistant"], ["One two", "three."], provider)

    def test_parallel_work_with_a_stopped_tool(self):
        chat = self.chat(self.add("claude"))
        world.script[:] = [{"calls": [("run_command", {"command": "sleep 30"}), ("recall", {"query": "x"})]}]
        tasks.send(chat["id"], "Work", [])
        self.assertTrue(wait(lambda: tasks.running(chat["id"]) and tasks.running(chat["id"]).state == "tool"))
        tasks.stop(chat["id"])
        self.assertTrue(quiet())
        world.script[:] = [{"text": "Fine."}]
        self.say(chat, "Go on")
        self.assertEqual(world.wrong, [])


class StandbyTests(OnlineBase):
    def setUp(self):
        super().setUp()
        self.near = next(model for model in store.all("models") if model["name"] == "stand-in")
        patch = mock.patch.object(online, "local_one", lambda: self.near)
        patch.start()
        self.addCleanup(patch.stop)

    def notes(self, rows):
        return [row["content"] for row in rows if row["role"] == "note"]

    def test_a_local_model_finishes_the_work(self):
        chat = self.chat(self.add("claude"))
        world.script[:] = [{"think": "Hm.", "calls": [("recall", {"query": "cat"})]}, {"status": 402, "text": "Your credit balance is too low"}]
        self.script({"text": "I finish it here."})
        rows = self.say(chat)
        self.assertEqual(self.notes(rows), ["Your account at Anthropic has no credit left. stand-in on this computer goes on."])
        self.assertEqual(rows[-1]["content"], "I finish it here.")

    def test_without_internet(self):
        chat = self.chat(self.add("openai"))
        self.script({"text": "Here."})
        with mock.patch.object(network, "online", lambda: False):
            rows = self.say(chat)
        self.assertIn("There is no internet", self.notes(rows)[0])
        self.assertEqual(world.seen, [])

    def test_the_daily_limit(self):
        chat = self.chat(self.add("openrouter"))
        settings.set("online_limit", 1)
        store.count("online", "Something", 1000000)
        self.addCleanup(store.count, "online", "Something", -1000000)
        self.script({"text": "Here."})
        self.assertIn("daily limit", self.notes(self.say(chat))[0])
        self.assertEqual(world.seen, [])

    def test_switched_off(self):
        settings.set("online_standby", False)
        chat = self.chat(self.add("claude"))
        world.script[:] = [{"status": 401, "text": "invalid x-api-key"}]
        rows = self.say(chat)
        self.assertIn("does not accept your key", json.dumps(rows))
        self.assertEqual(stand_in.script, [])


class AskTests(OnlineBase):
    def ask(self, model, messages=ASK, **wishes):
        return engine.chat(model["id"], messages, wishes.pop("tools", None), **wishes)

    def test_answers_in_a_shape(self):
        shape = {"type": "object", "properties": {"title": {"type": "string", "maxLength": 20}, "notes": {"type": "array", "maxItems": 3, "items": {"type": "object", "properties": {"text": {"type": "string"}}}}}}
        for provider, model in (("claude", ""), ("claude", "claude-old"), ("openai", ""), ("google", ""), ("openrouter", ""), ("openrouter", "tiny/talker")):
            result = self.ask(self.add(provider, model), schema=shape, max_tokens=500)
            self.assertEqual(json.loads(result["text"])["title"], "A title")
        self.assertEqual(world.wrong, [])

    def test_learns_what_a_model_does_not_know(self):
        made = self.add("claude")
        world.rules["fallbacks: Extra inputs are not permitted"] = lambda body, head: "fallbacks" in body
        world.rules["thinking.block_binding: Extra inputs are not permitted"] = lambda body, head: "block_binding" in (body.get("thinking") or {})
        world.rules["This model does not support effort level 'max'. Supported levels: high, low, medium"] = lambda body, head: (body.get("output_config") or {}).get("effort") == "max"
        world.rules["max_tokens: 128000 > 64000, which is the maximum allowed number of output tokens for claude-big"] = lambda body, head: body["max_tokens"] > 64000
        self.assertEqual(self.ask(made, effort="max")["text"], "All done.")
        self.assertEqual(len(world.wrong), 4)
        world.wrong.clear()
        self.assertEqual(self.ask(store.get("models", made["id"]), effort="max")["text"], "All done.")
        self.assertEqual(world.wrong, [])
        self.assertEqual(store.get("models", made["id"])["output"], 64000)

    def test_learns_for_any_other_address(self):
        made = self.add("openrouter", "tiny/talker")
        world.rules["Unsupported parameter: 'max_tokens' is not supported with this model. Use 'max_completion_tokens' instead."] = lambda body, head: "max_tokens" in body
        world.rules["Unsupported value: 'temperature' does not support 0.2 with this model."] = lambda body, head: "temperature" in body
        world.rules["Unrecognized request argument supplied: parallel_tool_calls"] = lambda body, head: "parallel_tool_calls" in body
        self.assertEqual(self.ask(made, tools=TOOLS, temperature=0.2)["text"], "All done.")
        self.assertIn("max_completion_tokens", world.seen[-1])

    def test_an_unknown_rule_is_told(self):
        world.rules["Your organization must be verified to use this model"] = lambda body, head: True
        with self.assertRaisesRegex(EngineError, "OpenAI reported a problem: Your organization must be verified"):
            self.ask(self.add("openai", "gpt-4.1"))

    def test_waits_as_long_as_told(self):
        made = self.add("claude")
        world.replies[:] = [{"status": 429, "text": "rate limit", "head": {"Retry_After": "7"}}, {"status": 529, "text": "Overloaded"}, {"error": True}]
        self.assertEqual(self.ask(made)["text"], "All done.")
        self.assertEqual(self.pause, 7 + 4 + 8)

    def test_the_chat_shows_the_waiting(self):
        told, real = [], agent.Run.show

        def show(run, state=None, text=None):
            real(run, state, text)
            told.append((run.state, run.label))
        made = self.add("claude")
        world.script[:] = [{"status": 429, "text": "rate limit", "head": {"Retry_After": "1"}}, {"status": 529, "text": "Overloaded"}, {"text": "Here I am."}]
        with mock.patch.object(agent.Run, "show", show):
            rows = self.say(self.chat(made))
        self.assertEqual(rows[-1]["content"], "Here I am.")
        words = [label for state, label in told if state == "thinking"]
        self.assertEqual([label for label in words if label], ["waiting for Anthropic and tries again in 1 second", "waiting for Anthropic and tries again in 4 seconds"])
        self.assertEqual(words[-1], "")

    def test_gives_up_in_the_end(self):
        made = self.add("openai")
        world.replies[:] = [{"status": 503, "text": "busy"}] * 6
        with self.assertRaisesRegex(Unreachable, "OpenAI has a problem"):
            self.ask(made)
        world.replies[:] = [{"status": 429, "text": "slow down", "head": {"Retry_After": "3600"}}]
        with self.assertRaises(Unreachable):
            self.ask(made)
        world.replies[:] = [{"status": 429, "text": "You exceeded your current quota, please check your plan and billing details"}]
        with self.assertRaisesRegex(Unreachable, "no credit left"):
            self.ask(made)

    def test_a_wrong_key_in_other_words(self):
        made = self.add("google")
        for text in ("Please pass a valid API key", "API key expired. Please renew the API key."):
            world.replies[:] = [{"status": 400, "text": text}]
            with self.assertRaisesRegex(Unreachable, "Google does not accept your key"):
                self.ask(made)

    def test_refusal(self):
        world.replies[:] = [{"finish": "refusal"}]
        with self.assertRaisesRegex(EngineError, "did not want to answer"):
            self.ask(self.add("claude"))

    def test_a_full_context(self):
        made = self.add("claude")
        for text in ("prompt is too long: 210000 tokens > 200000 maximum", "input length and max_tokens exceed context limit: 190000 + 20000 > 200000, context window"):
            world.replies[:] = [{"status": 400, "text": text}]
            with self.assertRaises(motor.ContextFull):
                self.ask(made)

    def test_damaged_thoughts_are_dropped_once(self):
        made = self.add("claude")
        call = {"id": "a", "type": "function", "function": {"name": "look", "arguments": '{"place": "here"}'}}
        rows = [*ASK, {"role": "assistant", "content": "", "tool_calls": [call], "kept": {"model": made["id"], "parts": [{"type": "thinking", "thinking": "old", "signature": "broken"}, {"type": "call", "place": 0}]}}, {"role": "tool", "tool_call_id": "a", "content": "A cat"}]
        self.assertEqual(self.ask(made, rows, tools=TOOLS)["text"], "All done.")
        self.assertEqual(len(world.wrong), 1)
        self.assertNotIn("effort", store.get("models", made["id"])["without"])

    def test_tool_results_stay_in_order(self):
        call = lambda name: {"id": name, "type": "function", "function": {"name": "look", "arguments": '{"place": "here"}'}}
        picture = {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,AAAA"}}
        rows = [
            ASK[0], {"role": "assistant", "content": "I start."}, {"role": "user", "content": "Hello"},
            {"role": "assistant", "content": "", "tool_calls": [call("same"), call("b.1"), call("lost")]},
            {"role": "tool", "tool_call_id": "b.1", "content": ""}, {"role": "user", "content": [{"type": "text", "text": online.SHOWN}, picture]}, {"role": "user", "content": "By the way"}, {"role": "tool", "tool_call_id": "same", "content": "Result"},
            {"role": "assistant", "content": "", "tool_calls": [call("same")]}, {"role": "tool", "tool_call_id": "same", "content": "Second"}, {"role": "tool", "tool_call_id": "nobody", "content": "Lost"},
            {"role": "assistant", "content": "Done"},
        ]
        for provider in ("claude", "openai", "google", "openrouter"):
            self.assertEqual(self.ask(self.add(provider), rows, tools=TOOLS)["text"], "All done.", provider)
        self.assertEqual(world.wrong, [])

    def test_two_calls_in_one_lane(self):
        talk = online.Chat({"id": "x", "kind": "external", "url": "https://example.com"}, [], None, "low", False, 0, None, None, 0)
        pieces = [{"index": 0, "id": "a", "function": {"name": "one", "arguments": "{}"}}, {"index": 0, "id": "b", "function": {"name": "two", "arguments": "{"}}, {"index": 0, "function": {"arguments": "}"}}]
        lanes = [talk.read({"choices": [{"delta": {"tool_calls": [piece]}}]})[0]["choices"][0]["delta"]["tool_calls"][0]["index"] for piece in pieces]
        self.assertEqual(lanes, [0, 1, 1])

    def test_effort(self):
        made = self.add("claude")
        for effort, sent in (("low", "low"), ("high", "high"), ("max", "max"), ("unlimited", "max")):
            self.ask(made, effort=effort)
            self.assertEqual(world.seen[-1]["output_config"]["effort"], sent)
        self.ask(made, effort="high", thinking=False)
        self.assertEqual(world.seen[-1]["output_config"]["effort"], "low")
        self.assertNotIn("thinking", world.seen[-1])

    def test_stop_while_writing(self):
        cancel, made = Cancel(), self.add("claude")
        world.replies[:] = [{"text": "word " * 200, "slow": 0.02}]
        started = time.time()
        with self.assertRaises(motor.Stopped):
            self.ask(made, cancel=cancel, on_text=lambda piece: cancel.set())
        self.assertLess(time.time() - started, 3)


class ShelfTests(OnlineBase):
    def test_lists(self):
        names = lambda provider: [item["model"] for item in online.shelf.offered(provider, KEY)]
        self.assertEqual(names("claude"), ["claude-big", "claude-old"])
        self.assertEqual(names("openai"), ["gpt-6-big", "gpt-4.1"])
        self.assertEqual(names("google"), ["gemini-4-pro"])
        self.assertEqual(names("openrouter"), ["anthropic/claude-big", "tiny/talker"])
        offers = online.shelf.offered("openrouter")
        self.assertEqual((offers[0]["price"], offers[0]["tools"], offers[1]["tools"]), ([4.0, 20.0], True, False))

    def test_a_wrong_key_is_not_stored(self):
        for provider in online.PROVIDERS:
            with self.assertRaisesRegex(ValueError, "does not accept this key"):
                online.shelf.offered(provider, "bad-key")
            self.assertFalse(vault.get(f"online:{provider}"))
        with self.assertRaisesRegex(ValueError, "Enter your key first"):
            online.shelf.offered("claude")
        with self.assertRaisesRegex(ValueError, "does not know"):
            online.shelf.offered("nobody", KEY)

    def test_the_key_stays_secret(self):
        made = self.add("claude")
        shown = json.dumps([api.ACTIONS["state"](), api.ACTIONS["models"](), api.ACTIONS["online"](), made])
        self.assertNotIn(KEY, shown)

    def test_local_models_stay_first(self):
        before = settings.get("default_model")
        made = self.add("claude")
        self.assertEqual(settings.get("default_model"), before)
        rows = online.listing()
        self.assertEqual((rows[-1]["id"], rows[-1]["online"], rows[-1]["by"]), (made["id"], True, "Anthropic"))
        self.assertNotIn("online", rows[0])
        local = {"id": "zz-local", "kind": "local", "name": "Local", "file": "x"}
        store.put("models", local)
        self.addCleanup(store.delete, "models", "id=?", ("zz-local",))
        settings.set("default_model", made["id"])
        self.addCleanup(settings.set, "default_model", before)
        self.assertEqual(online.local_one()["id"], "zz-local")
        self.assertEqual(support.Support().model(), "zz-local")
        hub.remove(made["id"])
        self.assertNotEqual(settings.get("default_model"), made["id"])

    def test_the_key_goes_with_the_last_model(self):
        one, two = self.add("claude"), self.add("claude", "claude-old")
        hub.remove(one["id"])
        self.assertEqual(vault.get("online:claude"), KEY)
        hub.remove(two["id"])
        self.assertFalse(vault.get("online:claude"))

    def test_disconnect(self):
        self.add("claude"), self.add("claude", "claude-old")
        api.ACTIONS["online.forget"](provider="claude")
        self.assertFalse([model for model in store.all("models") if model.get("provider")])
        self.assertFalse(vault.get("online:claude"))

    def test_the_size_of_the_memory(self):
        made = self.add("claude")
        self.assertEqual(made["context"], 200000)
        online.shelf.window(made["id"], 5000000)
        self.assertEqual(store.get("models", made["id"])["context"], 1000000)
        online.shelf.window(made["id"], 1)
        self.assertEqual(store.get("models", made["id"])["context"], 16000)

    def test_what_counts_as_online(self):
        kind = lambda url, **more: online.is_online({"kind": "external", "url": url, **more})
        for url in ("http://127.0.0.1:11434", "http://localhost:1234", "http://[::1]:80", "http://192.168.1.5:8080", "http://tower:8000", "http://tower.local", "http://100.100.1.2"):
            self.assertFalse(kind(url), url)
        for url in ("https://api.example.com", "https://8.8.8.8/x"):
            self.assertTrue(kind(url), url)
        self.assertTrue(kind("http://127.0.0.1", provider="claude"))
        self.assertFalse(online.is_online({"kind": "local"}))
        self.assertFalse(online.is_online(None))


if __name__ == "__main__":
    unittest.main()
