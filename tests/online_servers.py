import http.server
import json
import re
import threading
import time

KEY = "good-key"
NAME = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
NOTES = {"notes": [], "title": "A title", "user_facts": [], "lessons": [], "tips": [], "skill": {"title": "", "steps": ""}}
EFFORTS = ("low", "medium", "high", "xhigh", "max")
CLAUDE_FIELDS = {"model", "max_tokens", "stream", "messages", "system", "tools", "thinking", "output_config", "fallbacks"}
RESPONSES_FIELDS = {"model", "input", "stream", "store", "instructions", "max_output_tokens", "tools", "parallel_tool_calls", "reasoning", "include", "text"}
CHAT_FIELDS = {"model", "messages", "stream", "stream_options", "max_tokens", "max_completion_tokens", "temperature", "tools", "parallel_tool_calls", "response_format", "reasoning", "reasoning_effort", "cache_control"}

MODELS = {
    "claude": {"data": [
        {"type": "model", "id": "claude-big", "display_name": "Claude Big", "max_input_tokens": 1000000, "max_tokens": 128000, "capabilities": {"image_input": {"supported": True}, "structured_outputs": {"supported": True}, "effort": {"supported": True, **{level: {"supported": True} for level in EFFORTS}}, "thinking": {"supported": True, "types": {"adaptive": {"supported": True}, "enabled": {"supported": False}}}}},
        {"type": "model", "id": "claude-old", "display_name": "Claude Old", "max_input_tokens": 200000, "max_tokens": 64000, "capabilities": {"image_input": {"supported": True}, "structured_outputs": {"supported": False}, "effort": {"supported": False}, "thinking": {"supported": True, "types": {"adaptive": {"supported": False}, "enabled": {"supported": True}}}}},
    ]},
    "openai": {"data": [{"id": "gpt-6-big", "created": 30}, {"id": "gpt-6-image", "created": 29}, {"id": "gpt-4.1", "created": 5}, {"id": "text-embedding-9", "created": 2}, {"id": "gpt-6-realtime", "created": 1}]},
    "google": {"models": [
        {"name": "models/gemini-4-pro", "displayName": "Gemini 4 Pro", "inputTokenLimit": 1048576, "outputTokenLimit": 65536, "supportedGenerationMethods": ["generateContent"], "thinking": True},
        {"name": "models/gemini-4-image", "displayName": "Gemini Image", "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/embedding", "displayName": "Embedding", "supportedGenerationMethods": ["embedContent"]},
    ]},
    "openrouter": {"data": [
        {"id": "anthropic/claude-big", "name": "Anthropic: Claude Big", "context_length": 1000000, "top_provider": {"max_completion_tokens": 128000}, "architecture": {"input_modalities": ["text", "image"], "output_modalities": ["text"]}, "supported_parameters": ["tools", "reasoning", "structured_outputs", "max_tokens"], "pricing": {"prompt": "0.000004", "completion": "0.00002"}},
        {"id": "tiny/talker", "name": "Tiny Talker", "context_length": 16000, "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]}, "supported_parameters": ["max_tokens"], "pricing": {"prompt": "0", "completion": "0"}},
        {"id": "anthropic/claude-big:batch", "name": "Anthropic: Claude Big (batch)", "context_length": 1000000, "architecture": {"output_modalities": ["text"]}, "supported_parameters": ["tools"], "pricing": {"prompt": "0.000002", "completion": "0.00001"}},
        {"id": "some/painter", "name": "Painter", "context_length": 16000, "architecture": {"output_modalities": ["image"]}, "supported_parameters": [], "pricing": {}},
    ]},
}


class Wrong(Exception):
    pass


def need(fact, text):
    if not fact:
        raise Wrong(text)


def strict(schema, place="schema"):
    if isinstance(schema, dict):
        bad = {"maxLength", "minLength", "maxItems", "minItems", "minimum", "maximum", "pattern"} & set(schema) if not isinstance(schema.get("maxItems"), dict) else set()
        need(not bad, f"{place}: unsupported keyword {bad}")
        if schema.get("type") == "object":
            need(schema.get("additionalProperties") is False, f"{place}: additionalProperties must be false")
            need(set(schema.get("required") or []) == set(schema["properties"]), f"{place}: required must name every property")
        for key, value in schema.items():
            if key == "properties":
                for name, field in value.items():
                    strict(field, f"{place}.{name}")
            else:
                strict(value, place)
    elif isinstance(schema, list):
        for item in schema:
            strict(item, place)


class World:
    def __init__(self):
        self.script, self.seen, self.wrong, self.replies, self.issued, self.rules, self.count = [], [], [], [], {}, {}, 0
        self.lock = threading.Lock()
        world = self
        handler = type("Handler", (Handler,), {"world": world})
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def clear(self):
        self.script.clear(), self.seen.clear(), self.wrong.clear(), self.replies.clear(), self.rules.clear()

    def mark(self, value):
        with self.lock:
            self.count += 1
            name = f"mark{self.count}"
            self.issued[name] = value
            return name

    def step(self, wants_json):
        if self.replies:
            return self.replies.pop(0)
        if wants_json:
            return {"text": json.dumps(NOTES)}
        return self.script.pop(0) if self.script else {"text": "All done."}


class Handler(http.server.BaseHTTPRequestHandler):
    world = None

    def log_message(self, *args):
        pass

    def fail(self, status, text, **head):
        body = json.dumps({"error": {"type": "invalid_request_error", "message": text}}).encode()
        self.send_response(status)
        for name, value in head.items():
            self.send_header(name.replace("_", "-"), value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def company(self):
        return self.path.split("/")[1]

    def allowed(self):
        key = self.headers.get("x-api-key") if self.company() == "claude" else self.headers.get("x-goog-api-key") or self.headers.get("Authorization", "").removeprefix("Bearer ")
        return key == KEY

    def do_GET(self):
        if not self.allowed() and not self.path.startswith("/openrouter/models"):
            return self.fail(401, "invalid x-api-key")
        body = json.dumps({"data": {}} if self.path == "/openrouter/key" else MODELS[self.company()]).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        world, company = self.world, self.company()
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if not self.allowed():
            return self.fail(401, "invalid x-api-key")
        for text, rule in world.rules.items():
            if rule(body, self.headers):
                world.wrong.append(text)
                return self.fail(400, text)
        check, tell = {"claude": (self.check_claude, self.tell_claude), "openai": (self.check_responses, self.tell_responses)}.get(company, (self.check_chat, self.tell_chat))
        try:
            wants = check(body)
        except (Wrong, KeyError, IndexError, TypeError) as error:
            world.wrong.append(repr(error))
            return self.fail(400, str(error))
        world.seen.append(body)
        step = world.step(wants)
        step = step(body) if callable(step) else step
        if step.get("status"):
            return self.fail(step["status"], step.get("text", "no"), **step.get("head", {}))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        try:
            tell(step, body)
        except OSError:
            pass

    def event(self, data, name=""):
        self.wfile.write((f"event: {name}\n" if name else "").encode() + b"data: " + (data if isinstance(data, str) else json.dumps(data)).encode() + b"\n\n")
        self.wfile.flush()

    def check_claude(self, body):
        need(set(body) <= CLAUDE_FIELDS, f"unknown field {set(body) - CLAUDE_FIELDS}")
        need(self.headers.get("anthropic-version") == "2026-10-21", "anthropic-version")
        betas = (self.headers.get("anthropic-beta") or "").split(",")
        old = body["model"] == "claude-old"
        need("fallbacks" not in body or "server-side-fallback-2026-07-01" in betas, "fallbacks needs its beta")
        need(0 < body["max_tokens"] <= (64000 if old else 128000), "max_tokens")
        for block in body.get("system") or []:
            need(block["type"] == "text" and block["text"].strip(), "system: text content blocks must be non-empty")
        marks = sum("cache_control" in block for block in [*(body.get("system") or []), *(block for row in body["messages"] for block in row["content"]), *(body.get("tools") or [])])
        need(marks <= 4, "A maximum of 4 blocks with cache_control may be provided")
        thinking = body.get("thinking")
        need(not thinking or not old and set(thinking) <= {"type", "display", "block_binding"} and thinking["type"] == "adaptive", "adaptive thinking is not supported on this model")
        config = body.get("output_config") or {}
        need(not (old and "effort" in config), "This model does not support the effort parameter")
        need(config.get("effort", "low") in EFFORTS, "effort")
        for item in body.get("tools") or []:
            need(NAME.match(item["name"]) and item["input_schema"]["type"] == "object" and item["description"], "tools")
        rows = body["messages"]
        need(rows[0]["role"] == "user" and rows[-1]["role"] == "user", "messages: the first and the last message must use the user role")
        waiting, used = [], set()
        for row in rows:
            kinds = [block["type"] for block in row["content"]]
            need(kinds, "messages: content must be non-empty")
            if row["role"] == "user":
                results = [block for block in row["content"] if block["type"] == "tool_result"]
                need(kinds[:len(results)] == ["tool_result"] * len(results), "tool_result blocks must come first")
                need(sorted(block["tool_use_id"] for block in results) == sorted(waiting), f"tool_use ids were found without tool_result blocks immediately after: {waiting}")
                for block in results:
                    for part in block["content"]:
                        need(part["type"] != "text" or part["text"].strip(), "text content blocks must be non-empty")
                        need(part["type"] != "image" or part["source"]["type"] == "base64" and part["source"]["data"], "image")
                waiting = []
            else:
                need(not waiting, "tool results are missing")
                need(kinds[-1] not in ("thinking", "redacted_thinking"), "The final block in an assistant message cannot be thinking")
                for block in row["content"]:
                    if block["type"] == "thinking":
                        need(self.world.issued.get(block["signature"]) == block["thinking"], "Invalid signature in thinking block")
                    if block["type"] == "tool_use":
                        need(NAME.match(block["id"]) and block["id"] not in used and isinstance(block["input"], dict), "tool_use ids must be unique")
                        used.add(block["id"])
                        waiting.append(block["id"])
            for block in row["content"]:
                need(block["type"] != "text" or block["text"].strip(), "text content blocks must be non-empty")
                need("cache_control" not in block or block["type"] not in ("thinking",), "thinking blocks cannot have cache_control")
        if config.get("format"):
            need(not old, "output_config.format: structured outputs are not supported on this model")
            strict(config["format"]["schema"])
        return "format" in config or "exactly this shape" in json.dumps(rows[-1])

    def tell_claude(self, step, body):
        self.event({"type": "message_start", "message": {"usage": {"input_tokens": 100, "cache_read_input_tokens": step.get("prompt", 900), "cache_creation_input_tokens": 0}}}, "message_start")
        self.event({"type": "ping"}, "ping")
        place = 0
        if step.get("think") and body.get("thinking"):
            name = self.world.mark(step["think"])
            self.event({"type": "content_block_start", "index": place, "content_block": {"type": "thinking", "thinking": "", "signature": ""}})
            self.event({"type": "content_block_delta", "index": place, "delta": {"type": "thinking_delta", "thinking": step["think"]}})
            self.event({"type": "content_block_delta", "index": place, "delta": {"type": "signature_delta", "signature": name}})
            self.event({"type": "content_block_stop", "index": place})
            place += 1
        if step.get("text"):
            self.event({"type": "content_block_start", "index": place, "content_block": {"type": "text", "text": ""}})
            for word in re.findall(r"\S+\s*", step["text"]):
                self.event({"type": "content_block_delta", "index": place, "delta": {"type": "text_delta", "text": word}})
                time.sleep(step.get("slow", 0))
            if step.get("break"):
                return
            if step.get("error"):
                return self.event({"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}, "error")
            self.event({"type": "content_block_stop", "index": place})
            place += 1
        elif step.get("error"):
            return self.event({"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}, "error")
        for name, values in step.get("calls", []):
            text = values if isinstance(values, str) else json.dumps(values)
            self.event({"type": "content_block_start", "index": place, "content_block": {"type": "tool_use", "id": "toolu_" + self.world.mark(name), "name": name, "input": {}}})
            for start in range(0, len(text), 11):
                self.event({"type": "content_block_delta", "index": place, "delta": {"type": "input_json_delta", "partial_json": text[start:start + 11]}})
            self.event({"type": "content_block_stop", "index": place})
            place += 1
        self.event({"type": "message_delta", "delta": {"stop_reason": step.get("finish") or ("tool_use" if step.get("calls") else "end_turn")}, "usage": {"output_tokens": 50}}, "message_delta")
        self.event({"type": "message_stop"}, "message_stop")

    def check_responses(self, body):
        thinks = body["model"].startswith("gpt-6")
        need(set(body) <= RESPONSES_FIELDS | (set() if thinks else {"temperature"}), f"Unsupported parameter: {set(body) - RESPONSES_FIELDS} is not supported with this model")
        need(body["store"] is False and body["stream"] is True, "store")
        need(thinks or "reasoning" not in body, "Unsupported parameter: 'reasoning.effort' is not supported with this model.")
        need(body.get("reasoning", {}).get("effort", "low") in EFFORTS, "effort")
        for item in body.get("tools") or []:
            need(item["type"] == "function" and item["name"] and item["parameters"]["type"] == "object", "tools")
        calls, results, items = [], [], body["input"]
        for place, item in enumerate(items):
            kind = item.get("type", "message")
            if kind == "message":
                need(item["role"] in ("user", "assistant", "system", "developer"), "role")
                need(item["role"] == "assistant" and isinstance(item["content"], str) and item["content"] or item["role"] != "assistant" and all(part["type"] in ("input_text", "input_image") for part in item["content"]), "content")
            elif kind == "reasoning":
                need(self.world.issued.get(item["encrypted_content"]) == item["id"], "The encrypted content could not be verified")
                need(place + 1 < len(items) and (items[place + 1].get("type") == "function_call" or items[place + 1].get("role") == "assistant"), f"Item '{item['id']}' of type 'reasoning' was provided without its required following item.")
            elif kind == "function_call":
                need(item["call_id"] not in calls and json.loads(item["arguments"]) is not None, "call_id")
                calls.append(item["call_id"])
            elif kind == "function_call_output":
                need(item["call_id"] in calls and item["call_id"] not in results and item["output"], "No tool call found for function call output")
                results.append(item["call_id"])
            else:
                raise Wrong(f"unknown item {kind}")
        need(sorted(calls) == sorted(results), "No tool output found for function call")
        shape = (body.get("text") or {}).get("format")
        if shape:
            need(shape["type"] == "json_schema" and shape["name"] and shape["strict"], "text.format")
            strict(shape["schema"])
        return bool(shape)

    def tell_responses(self, step, body):
        self.event({"type": "response.created", "response": {"status": "in_progress"}}, "response.created")
        place = 0
        if "reasoning" in body:
            item = {"type": "reasoning", "id": f"rs_{self.world.count}", "summary": [{"type": "summary_text", "text": step.get("think", "")}]}
            item["encrypted_content"] = self.world.mark(item["id"])
            self.event({"type": "response.output_item.added", "output_index": place, "item": {"type": "reasoning", "id": item["id"], "summary": []}})
            if step.get("think"):
                self.event({"type": "response.reasoning_summary_part.added", "output_index": place, "summary_index": 0})
                self.event({"type": "response.reasoning_summary_text.delta", "output_index": place, "summary_index": 0, "delta": step["think"]})
            self.event({"type": "response.output_item.done", "output_index": place, "item": item})
            place += 1
        if step.get("error"):
            return self.event({"type": "response.failed", "response": {"error": {"code": "server_error", "message": "The server had an error"}}})
        if step.get("text"):
            self.event({"type": "response.output_item.added", "output_index": place, "item": {"type": "message", "role": "assistant", "content": []}})
            for word in re.findall(r"\S+\s*", step["text"]):
                self.event({"type": "response.output_text.delta", "output_index": place, "delta": word})
                time.sleep(step.get("slow", 0))
            if step.get("break"):
                return
            self.event({"type": "response.output_item.done", "output_index": place, "item": {"type": "message", "role": "assistant", "phase": "final_answer", "content": [{"type": "output_text", "text": step["text"]}]}})
            place += 1
        for name, values in step.get("calls", []):
            text, known = values if isinstance(values, str) else json.dumps(values), "call_" + self.world.mark(name)
            self.event({"type": "response.output_item.added", "output_index": place, "item": {"type": "function_call", "id": f"fc_{place}", "call_id": known, "name": name, "arguments": ""}})
            for start in range(0, len(text), 11):
                self.event({"type": "response.function_call_arguments.delta", "output_index": place, "delta": text[start:start + 11]})
            self.event({"type": "response.function_call_arguments.done", "output_index": place, "arguments": text})
            self.event({"type": "response.output_item.done", "output_index": place, "item": {"type": "function_call", "id": f"fc_{place}", "call_id": known, "name": name, "arguments": text}})
            place += 1
        cut = step.get("finish") == "max_tokens"
        self.event({"type": "response.incomplete" if cut else "response.completed", "response": {"status": "incomplete" if cut else "completed", "incomplete_details": {"reason": "max_output_tokens"} if cut else None, "usage": {"input_tokens": step.get("prompt", 900) + 100, "output_tokens": 50}}})

    def check_chat(self, body):
        company = self.company()
        need(set(body) <= CHAT_FIELDS, f"unknown field {set(body) - CHAT_FIELDS}")
        need("reasoning" not in body or company == "openrouter", "reasoning")
        need("cache_control" not in body or company == "openrouter", "cache_control")
        rows, waiting, used = body["messages"], [], set()
        last = max((place for place, row in enumerate(rows) if row["role"] == "user" and "belongs to the tool result" not in json.dumps(row["content"])), default=0)
        for place, row in enumerate(rows):
            need(set(row) <= {"role", "content", "tool_calls", "tool_call_id", "reasoning_details"}, f"unknown message field {set(row)}")
            if row["role"] == "tool":
                need(row["tool_call_id"] in waiting and row["content"], "tool result without a call")
                waiting.remove(row["tool_call_id"])
                continue
            need(not waiting, f"An assistant message with tool_calls must be followed by tool messages: {waiting}")
            for number, call in enumerate(row.get("tool_calls") or []):
                need(call["id"] not in used and call["type"] == "function", "ids must be unique")
                json.loads(call["function"]["arguments"])
                used.add(call["id"])
                waiting.append(call["id"])
                if company == "google" and place > last and not number:
                    mark = call.get("extra_content", {}).get("google", {}).get("thought_signature")
                    need(mark == "skip_thought_signature_validator" or self.world.issued.get(mark) == call["function"]["name"], "Function call is missing a thought_signature in functionCall parts")
            for part in row.get("reasoning_details") or []:
                need(company == "openrouter" and self.world.issued.get(part.get("signature")) == part.get("text"), "Invalid signature in reasoning_details")
        need(not waiting and rows[-1]["role"] != "assistant", "the last message")
        shape = (body.get("response_format") or {}).get("json_schema")
        if shape:
            strict(shape["schema"])
        return bool(shape) or "exactly this shape" in json.dumps(rows[-1])

    def tell_chat(self, step, body):
        company = self.company()
        piece = lambda finish=None, **values: self.event({"choices": [{"index": 0, "delta": values, "finish_reason": finish}]})
        self.wfile.write(b": OPENROUTER PROCESSING\n\n")
        if step.get("think") and company == "openrouter":
            half = len(step["think"]) // 2
            for text in (step["think"][:half], step["think"][half:]):
                piece(content="", reasoning=text, reasoning_details=[{"type": "reasoning.text", "text": text, "format": "anthropic-claude-v1", "index": 0}])
            piece(content="", reasoning_details=[{"type": "reasoning.text", "signature": self.world.mark(step["think"]), "format": "anthropic-claude-v1", "index": 0}])
        for word in re.findall(r"\S+\s*", step.get("text", "")):
            piece(content=word)
            time.sleep(step.get("slow", 0))
        if step.get("break"):
            return
        if step.get("error"):
            return self.event({"error": {"code": 502, "message": "Provider disconnected"}, "choices": [{"index": 0, "delta": {"content": ""}, "finish_reason": "error"}]})
        for place, (name, values) in enumerate(step.get("calls", [])):
            call = {"index": place, "id": "call_" + self.world.mark(name), "type": "function", "function": {"name": name, "arguments": values if isinstance(values, str) else json.dumps(values)}}
            if company == "google" and not place:
                call["extra_content"] = {"google": {"thought_signature": self.world.mark(name)}}
            piece(tool_calls=[call])
        piece({"max_tokens": "length"}.get(step.get("finish"), step.get("finish")) or ("tool_calls" if step.get("calls") else "stop"))
        self.event({"choices": [], "usage": {"prompt_tokens": step.get("prompt", 900) + 100, "completion_tokens": 50, **({"cost": 0.0125} if company == "openrouter" else {})}})
        self.event("[DONE]")
