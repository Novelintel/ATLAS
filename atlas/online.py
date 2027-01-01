import ipaddress
import json
import re
import threading
import time
import urllib.error
import urllib.parse

from . import net, paths
from .bus import bus
from .errors import explain
from .store import settings, store, vault

PROVIDERS = {
    "claude": {"name": "Claude", "by": "Anthropic", "about": "The Claude models, directly from Anthropic", "url": "https://api.anthropic.com/v1", "keys": "https://platform.claude.com/keys/api-keys"},
    "openai": {"name": "OpenAI", "by": "OpenAI", "about": "The GPT models, directly from OpenAI", "url": "https://api.openai.com/v1", "keys": "https://platform.openai.com/api-keys"},
    "google": {"name": "Google Gemini", "by": "Google", "about": "The Gemini models, directly from Google", "url": "https://generativelanguage.googleapis.com/v1beta/openai", "keys": "https://aistudio.google.com/apikey"},
    "openrouter": {"name": "OpenRouter", "by": "OpenRouter", "about": "One key for the models of many companies. OpenRouter passes your chats on to them", "url": "https://openrouter.ai/api/v1", "keys": "https://openrouter.ai/keys"},
}
SCALE = ("none", "minimal", "low", "medium", "high", "xhigh", "max")
ANSWER = {"low": 16000, "medium": 32000, "high": 64000, "max": 128000, "unlimited": 128000}
WINDOW = 200000
THOUGHTS = 8000
MILLION = 1000000
SHOWN = "This is the picture that belongs to the tool result above."
EARLIER = "[picture from earlier]"
SIZES = (("gpt-6", 1050000, 128000), ("gpt-5", 272000, 128000), ("gpt-4.1", 1000000, 32000), ("o", 200000, 100000), ("", 128000, 16000))
FULL = re.compile(r"context[ _](?:length|window|size)|exceeds? .{0,60}context|prompt is too long|maximum number of tokens allowed|context_length_exceeded", re.I)
BROKE = re.compile(r"credit[ _]balance|insufficient[ _](?:quota|credits|funds)|billing|exceeded your current quota", re.I)
LIMITS = {"maxLength": "At most {} characters.", "minLength": "", "maxItems": "At most {} items.", "minItems": "", "maximum": "At most {}.", "minimum": "At least {}.", "pattern": ""}


def near(host):
    host = (host or "").strip("[]").lower()
    try:
        return not ipaddress.ip_address(host).is_global
    except ValueError:
        return "." not in host or host.endswith((".local", ".lan", ".home", ".internal", ".localhost"))


def is_online(model):
    if not model or model.get("kind") != "external":
        return False
    return bool(model.get("provider")) or not near(urllib.parse.urlsplit(model.get("url") or "").hostname)


def maker(model):
    return PROVIDERS.get(model.get("provider"), {}).get("by") or urllib.parse.urlsplit(model.get("url") or "").hostname or "the provider"


def listing():
    return sorted(({**model, "online": True, "by": maker(model)} if is_online(model) else model for model in store.all("models")), key=lambda model: bool(model.get("online")))


def local_one():
    near, chosen = [model for model in store.all("models") if not is_online(model)], settings.get("default_model")
    return min(near, key=lambda model: (model["id"] != chosen, model["kind"] != "local"), default=None)


def spent_today():
    return sum(row["amount"] for row in store.usage(0) if row["kind"] == "online")


def over_limit():
    limit = float(settings.get("online_limit") or 0)
    return bool(limit) and spent_today() >= limit * MILLION


def nearest(wanted, known):
    known = [level for level in SCALE if level in known]
    place = SCALE.index({"unlimited": "max"}.get(wanted, wanted))
    return min(known, key=lambda level: (abs(SCALE.index(level) - place), -SCALE.index(level))) if known else ""


def strict(schema):
    if isinstance(schema, list):
        return [strict(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    made, notes = {}, []
    for key, value in schema.items():
        if key in LIMITS and not isinstance(value, dict):
            notes.append(LIMITS[key].format(value))
        elif key == "properties":
            made[key] = {name: strict(field) for name, field in value.items()}
        else:
            made[key] = strict(value)
    if made.get("type") == "object":
        made.update(additionalProperties=False, required=list(made.get("properties") or {}))
    about = " ".join(filter(None, [made.get("description", ""), *notes]))
    return {**made, "description": about} if about else made


def only_json(text):
    found = re.search(r"\{.*\}", text, re.S)
    return found.group(0) if found else text


def words(text):
    try:
        detail = json.loads(text)
        detail = detail[0] if isinstance(detail, list) and detail else detail
        detail = detail.get("error", detail)
        detail = detail.get("message", text) if isinstance(detail, dict) else detail
    except (ValueError, AttributeError):
        detail = text
    return " ".join(str(detail).split())[:300].rstrip(".")


def sendable(row):
    return {key: value for key, value in row.items() if key not in ("kept", "pictures")}


def tidy(messages):
    rows, used, place = [], set(), 0

    def fresh(wanted):
        name = base = re.sub(r"[^a-zA-Z0-9_-]", "_", wanted or "call")[:56]
        count = 1
        while name in used:
            count += 1
            name = f"{base}_{count}"
        used.add(name)
        return name

    while place < len(messages):
        row = messages[place]
        place += 1
        if row["role"] == "tool":
            continue
        calls = row.get("tool_calls") or []
        if not calls:
            rows.append(row)
            continue
        names = [fresh(call["id"]) for call in calls]
        rows.append({**row, "tool_calls": [{**call, "id": name} for call, name in zip(calls, names)]})
        results, others, last = {}, [], None
        while place < len(messages) and messages[place]["role"] != "assistant":
            item, content = messages[place], messages[place].get("content")
            place += 1
            if item["role"] == "tool":
                last = next((at for at, call in enumerate(calls) if call["id"] == item["tool_call_id"] and at not in results), None)
                if last is not None:
                    results[last] = {"role": "tool", "tool_call_id": names[last], "content": content or "Done"}
            elif last is not None and content == f"{SHOWN}\n{EARLIER}":
                results[last]["content"] += f"\n{EARLIER}"
            elif last is not None and isinstance(content, list) and content[0].get("text") == SHOWN:
                results[last]["pictures"] = content[1:]
            else:
                others.append(item)
        rows += [results.get(at) or {"role": "tool", "tool_call_id": name, "content": "There is no result, because the work was interrupted"} for at, name in enumerate(names)] + others
    while len(rows) > 1 and rows[1]["role"] == "assistant" and rows[0]["role"] == "system" and not rows[1].get("tool_calls"):
        rows.insert(1, {"role": "user", "content": "(The chat begins)"})
    if rows and rows[-1]["role"] == "assistant":
        rows.append({"role": "user", "content": "Go on."})
    return rows


def delta(finish=None, **values):
    return {"choices": [{"delta": values, "finish_reason": finish}]}


class Talk:
    path = ""
    options = ()

    def __init__(self, model, messages, tools, effort, thinking, most, schema, temperature, budget):
        self.model, self.messages, self.tools = model, messages, tools or []
        self.effort, self.thinking, self.most, self.schema, self.temperature, self.budget = effort, thinking, most, schema, temperature, budget
        self.away = is_online(model)
        self.by = maker(model)
        self.without = set(model.get("without") or ())
        self.efforts = list(model.get("efforts") or ())
        self.cap = int(model.get("output") or 0)
        self.sent = ""
        self.plain = self.changed = self.done = False
        self.kept, self.lanes, self.count, self.taken, self.streamed = [], {}, 0, 0, set()

    def key(self):
        provider = self.model.get("provider")
        return vault.get(f"online:{provider}" if provider else f"engine:{self.model['id']}", "")

    def head(self):
        key = self.key()
        return {"Authorization": f"Bearer {key}"} if key else {}

    def address(self):
        return self.model["url"] + self.path

    def old(self, row):
        kept, silent = row.get("kept") or {}, not self.thinking and self.model.get("provider") != "google"
        return None if self.plain or silent or kept.get("model") != self.model["id"] else kept["parts"]

    def room(self):
        if not self.model.get("provider"):
            return self.most or self.budget
        whole = int(self.model.get("most") or self.model.get("context") or 32768)
        wanted = self.most + THOUGHTS if self.most else ANSWER[self.effort]
        return max(2000, min(wanted, self.cap or wanted, whole - self.weight() // 3 - 1000))

    def weight(self):
        return sum(len(row["content"]) if isinstance(row["content"], str) else 4000 * len(row["content"]) for row in self.messages) + len(json.dumps(self.tools))

    def level(self):
        self.sent = "" if "effort" in self.without else nearest(self.effort if self.thinking else "none", self.efforts)
        return self.sent

    def asked(self, rows):
        if not self.schema or "schema" not in self.without:
            return rows
        order = "\n\nAnswer only with one JSON object in exactly this shape, without any other text:\n" + json.dumps(self.schema)
        last = rows[-1]
        return [*rows[:-1], {**last, "content": last["content"] + order if isinstance(last["content"], str) else [*last["content"], {"type": "text", "text": order}]}]

    def learn(self, status, text):
        if status not in (400, 404, 422) or FULL.search(text) or BROKE.search(text):
            return False
        if not self.plain and any(row.get("kept") for row in self.messages) and re.search(r"signature|thinking.{0,40}block|encrypted_content|reasoning.{0,40}item|item with id|reasoning_details", text, re.I):
            self.plain = True
            return True
        sizes = re.search(r"max_(?:completion_|output_)?tokens\D{0,80}(\d{4,7})\D{1,120}?(\d{4,7})", text)
        if sizes and min(map(int, sizes.groups())) < (self.cap or 10 * MILLION):
            self.cap = min(map(int, sizes.groups()))
            self.changed = True
            return True
        if self.sent and "effort" not in self.without and re.search(r"effort|thinking.?level", text, re.I):
            self.efforts.remove(self.sent)
            if not self.efforts or not re.search(rf"\b{self.sent}\b", text, re.I):
                self.without.add("effort")
            self.changed = True
            return True
        for name, pattern in self.options:
            if name not in self.without and re.search(pattern, text, re.I):
                self.without.add(name)
                self.changed = True
                return True
        return False

    def remember(self):
        if self.changed:
            self.changed = False
            store.change("models", self.model["id"], without=sorted(self.without), efforts=self.efforts, output=self.cap)

    def trouble(self, status, text):
        told = words(text)
        if FULL.search(text):
            return "full", "The conversation is longer than the context window"
        if status == 402 or BROKE.search(text):
            return "gone", f"Your account at {self.by} has no credit left"
        if status == 401 or re.search(r"api key (?:not valid|expired)|valid api key|incorrect api key", text, re.I):
            return "gone", f"{self.by} does not accept your key. Enter a new one under Models"
        if status == 403:
            return "gone", f"{self.by} does not allow this: {told}"
        if status == 404:
            return "gone", f"{self.by} does not offer {self.model['name']} to you: {told}"
        if status == 429:
            return "busy", f"{self.by} lets you send only a certain amount at a time"
        if status >= 500 or status == 408:
            return "busy", f"{self.by} has a problem at the moment"
        return "bad", f"{self.by} reported a problem: {told or status}"

    def broken(self, error):
        code, kind = error.get("code"), f"{error.get('type')} {error.get('code')}"
        status = code if isinstance(code, int) else 429 if "rate_limit" in kind else 529 if re.search(r"overload|server|api_error|timeout|unavailable", kind) else 400
        return self.trouble(status, json.dumps({"error": error}))

    def parts(self):
        return {"model": self.model["id"], "parts": self.kept} if self.kept and self.away else None


class Chat(Talk):
    path = "/chat/completions"
    options = (
        ("max_tokens", r"max_tokens"), ("temperature", r"temperature"), ("parallel", r"parallel_tool_calls"), ("stream_options", r"stream_options"), ("schema", r"response_format|json_schema|structured output"),
        ("thoughts", r"reasoning_content"), ("cache", r"cache_control"), ("effort", r"reasoning"),
    )

    def address(self):
        return self.model["url"] + ("" if self.model.get("provider") else "/v1") + self.path

    def request(self):
        provider, rows = self.model.get("provider"), self.messages
        if self.away:
            rows = self.shown(tidy(rows))
        body = {"model": self.model.get("model") or "default", "messages": self.asked([sendable(row) for row in rows]), "stream": True}
        if "stream_options" not in self.without:
            body["stream_options"] = {"include_usage": True}
        if self.room():
            body["max_completion_tokens" if "max_tokens" in self.without else "max_tokens"] = self.room()
        if self.temperature is not None and "temperature" not in self.without:
            body["temperature"] = self.temperature
        if self.tools:
            body["tools"] = self.tools
            if "parallel" not in self.without:
                body["parallel_tool_calls"] = True
        if self.schema and "schema" not in self.without:
            body["response_format"] = {"type": "json_schema", "json_schema": {"name": "answer", "schema": strict(self.schema) if self.away else self.schema, "strict": True}}
        if self.level():
            body.update({"reasoning": {"effort": self.sent}} if provider == "openrouter" else {"reasoning_effort": self.sent})
        if provider == "openrouter" and "claude" in body["model"] and "cache" not in self.without:
            body["cache_control"] = {"type": "ephemeral"}
        return body

    def shown(self, rows):
        made, pictures = [], []
        for row in rows:
            if row["role"] != "tool":
                made += pictures
                pictures = []
            made.append(self.dressed(row))
            if row.get("pictures"):
                pictures.append({"role": "user", "content": [{"type": "text", "text": SHOWN}, *row["pictures"]]})
        return made + pictures

    def dressed(self, row):
        provider, old = self.model.get("provider"), self.old(row)
        row = dict(row)
        if provider or "thoughts" in self.without:
            row.pop("reasoning_content", None)
        if old and provider == "openrouter":
            row["reasoning_details"] = old
        if provider == "google" and row.get("tool_calls"):
            marks = {part["call"]: part["extra"] for part in old or []} or {0: {"google": {"thought_signature": "skip_thought_signature_validator"}}}
            row["tool_calls"] = [{**call, "extra_content": marks[place]} if place in marks else call for place, call in enumerate(row["tool_calls"])]
        return row

    def lane(self, call):
        place = call.get("index") or 0
        name, lane = self.lanes.get(place, (None, None))
        if lane is None or call.get("id") and name and call["id"] != name and (call.get("function") or {}).get("name"):
            lane = len({lane for _, lane in self.lanes.values()}) if lane is None else max(lane for _, lane in self.lanes.values()) + 1
        self.lanes[place] = (call.get("id") or name, lane)
        return lane

    def read(self, event):
        for option in event.get("choices") or []:
            piece = option.get("delta") or {}
            if isinstance(piece.get("content"), list):
                inside = lambda kind: "".join(part.get("text") or "".join(item.get("text", "") for item in part.get("thinking") or []) for part in piece["content"] if (part.get("type") == "thinking") == kind)
                piece["reasoning_content"], piece["content"] = inside(True), inside(False)
            for detail in piece.get("reasoning_details") or []:
                before = next((item for item in self.kept if item.get("index") == detail.get("index") and item.get("type") == detail.get("type")), None)
                if not before:
                    self.kept.append(dict(detail))
                    continue
                for key, value in detail.items():
                    before[key] = before.get(key, "") + value if key in ("text", "summary", "data") and isinstance(value, str) and isinstance(before.get(key, ""), str) else value if value is not None else before.get(key)
            for call in piece.get("tool_calls") or []:
                call["index"] = self.lane(call)
                if call.get("extra_content") and self.model.get("provider") == "google":
                    self.kept.append({"call": call["index"], "extra": call["extra_content"]})
        return [event]


class Claude(Talk):
    path = "/messages"
    options = (
        ("fallbacks", r"fallback"), ("binding", r"block_binding|thinking-binding|prefix_mismatch"), ("eager", r"eager_input"), ("effort", r"effort"), ("schema", r"output_config|format|schema"), ("thinking", r"thinking|adaptive"), ("cache", r"cache_control"),
    )
    ENDS = {"max_tokens": "length", "model_context_window_exceeded": "length", "schema_enforcement_failed": "length", "refusal": "refusal"}

    def head(self):
        extras = [name for name, option in (("server-side-fallback-2026-07-01", "fallbacks"), ("thinking-binding-controls-2026-08-01", "binding")) if option not in self.without]
        return {"x-api-key": self.key(), "anthropic-version": "2026-10-21", **({"anthropic-beta": ",".join(extras)} if extras else {})}

    def request(self):
        system, rows = [], []
        for row in self.asked(tidy(self.messages)):
            if row["role"] == "system":
                system.append({"type": "text", "text": row["content"]})
                continue
            role = "assistant" if row["role"] == "assistant" else "user"
            blocks = self.said(row) if role == "assistant" else [self.result(row)] if row["role"] == "tool" else self.blocks(row["content"]) or [{"type": "text", "text": "..."}]
            if rows and rows[-1]["role"] == role:
                rows[-1]["content"] += blocks
            elif blocks:
                rows.append({"role": role, "content": blocks})
        if "cache" not in self.without:
            self.mark(system, rows)
        body = {"model": self.model["model"], "max_tokens": self.room(), "stream": True, "messages": rows}
        if system:
            body["system"] = system
        if self.tools:
            body["tools"] = [{"name": item["function"]["name"], "description": item["function"]["description"], "input_schema": item["function"]["parameters"], **({} if "eager" in self.without else {"eager_input_streaming": True})} for item in self.tools]
        if self.thinking and self.model.get("adaptive") and "thinking" not in self.without:
            body["thinking"] = {"type": "adaptive", "display": "summarized", **({} if "binding" in self.without else {"block_binding": {"prefix_mismatch_behavior": "drop_block"}})}
        config = {"effort": self.sent} if self.level() else {}
        if self.schema and "schema" not in self.without:
            config["format"] = {"type": "json_schema", "schema": strict(self.schema)}
        if config:
            body["output_config"] = config
        if "fallbacks" not in self.without:
            body["fallbacks"] = "default"
        return body

    def mark(self, system, rows):
        pictured = next((place for place, row in enumerate(rows) if any(block["type"] == "image" or block["type"] == "tool_result" and len(block["content"]) > 1 for block in row["content"])), 0)
        users = [place for place, row in enumerate(rows) if row["role"] == "user"]
        spots = {*users[-2:], *[place for place in users if place < pictured][-1:]}
        for blocks in [system, *(rows[place]["content"] for place in spots)]:
            if blocks:
                blocks[-1] = {**blocks[-1], "cache_control": {"type": "ephemeral"}}

    def blocks(self, content):
        made = []
        for part in [{"type": "text", "text": content}] if isinstance(content, str) else content:
            if part["type"] == "text" and part["text"].strip():
                made.append({"type": "text", "text": part["text"]})
            elif part["type"] == "image_url":
                kind, data = part["image_url"]["url"].removeprefix("data:").split(";base64,", 1)
                made.append({"type": "image", "source": {"type": "base64", "media_type": kind, "data": data}})
        return made

    def result(self, row):
        return {"type": "tool_result", "tool_use_id": row["tool_call_id"], "content": (self.blocks(row["content"]) or [{"type": "text", "text": "Done"}]) + self.blocks(row.get("pictures") or [])}

    def given(self, text):
        try:
            values = json.loads(text, strict=False)
        except ValueError:
            return {}
        return values if isinstance(values, dict) else {}

    def said(self, row):
        calls = [{"type": "tool_use", "id": call["id"], "name": call["function"]["name"], "input": self.given(call["function"]["arguments"])} for call in row.get("tool_calls") or []]
        made, open_calls, old = [], dict(enumerate(calls)), self.old(row)
        for part in old or []:
            if part["type"] == "call":
                if part["place"] in open_calls:
                    made.append(open_calls.pop(part["place"]))
            else:
                made.append(part)
        if not old:
            made = self.blocks(row.get("content") or "")
        return made + list(open_calls.values())

    def read(self, event):
        kind = event.get("type")
        if kind == "message_start":
            used = event["message"].get("usage") or {}
            self.taken = sum(used.get(part) or 0 for part in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
            self.open, self.count, self.spoiled = {}, 0, False
        elif kind == "content_block_start":
            block, place = dict(event["content_block"]), event["index"]
            self.open[place] = block
            if block["type"] == "tool_use":
                block["place"], self.count = self.count, self.count + 1
                block["json"] = json.dumps(block["input"]) if block.get("input") else ""
                return [delta(tool_calls=[{"index": place, "id": block["id"], "function": {"name": block["name"], "arguments": block["json"]}}])]
            if block["type"] == "fallback":
                self.kept, self.spoiled, self.count = [], True, 0
                return [{"forget": True}]
            if block["type"] == "text" and block.get("text"):
                return [delta(content=block["text"])]
        elif kind == "content_block_delta":
            part, block = event["delta"], self.open.get(event["index"], {})
            if part["type"] == "text_delta":
                block["text"] = block.get("text", "") + part["text"]
                return [delta(content=part["text"])]
            if part["type"] == "thinking_delta":
                block["thinking"] = block.get("thinking", "") + part["thinking"]
                return [delta(reasoning_content=part["thinking"])]
            if part["type"] == "signature_delta":
                block["signature"] = part["signature"]
            if part["type"] == "input_json_delta" and part["partial_json"]:
                return [delta(tool_calls=[{"index": event["index"], "function": {"arguments": part["partial_json"]}}])]
        elif kind == "content_block_stop":
            self.keep(self.open.pop(event["index"], {}))
        elif kind == "message_delta":
            used = event.get("usage") or {}
            return [{**delta(self.ENDS.get(event["delta"].get("stop_reason"), "stop")), "usage": {"prompt_tokens": self.taken, "completion_tokens": used.get("output_tokens") or 0}}]
        elif kind == "message_stop":
            self.done = True
            self.kept = self.kept if any(part["type"] in ("thinking", "redacted_thinking") for part in self.kept) else []
        elif kind == "error":
            return [{"error": event.get("error") or {}}]
        return []

    def keep(self, block):
        if self.spoiled:
            return
        kind = block.get("type")
        if kind == "tool_use":
            self.kept.append({"type": "call", "place": block["place"]})
        elif kind == "text" and block.get("text", "").strip():
            self.kept.append({"type": "text", "text": block["text"]})
        elif kind in ("thinking", "redacted_thinking"):
            self.kept.append({key: block[key] for key in ("type", "thinking", "signature", "data") if key in block})


class Responses(Talk):
    path = "/responses"
    options = (
        ("summary", r"reasoning\.summary|summar|verif"), ("temperature", r"temperature"), ("parallel", r"parallel_tool_calls"), ("schema", r"text\.format|json_schema"), ("include", r"include"), ("phase", r"phase"), ("effort", r"reasoning"), ("max_tokens", r"max_output_tokens"),
    )

    def request(self):
        orders, items = [], []
        for row in self.asked(tidy(self.messages)):
            if row["role"] == "system":
                orders.append(row["content"])
            elif row["role"] == "user":
                items.append({"role": "user", "content": self.blocks(row["content"])})
            elif row["role"] == "assistant":
                items += self.said(row)
            else:
                items.append({"type": "function_call_output", "call_id": row["tool_call_id"], "output": row["content"]})
                if row.get("pictures"):
                    items.append({"role": "user", "content": self.blocks([{"type": "text", "text": SHOWN}, *row["pictures"]])})
        results = [place for place, item in enumerate(items) if item.get("type") == "function_call_output"]
        body = {"model": self.model["model"], "input": items if not results else self.sorted(items), "stream": True, "store": False}
        if orders:
            body["instructions"] = "\n\n".join(orders)
        if "max_tokens" not in self.without:
            body["max_output_tokens"] = self.room()
        if self.tools:
            body["tools"] = [{"type": "function", **item["function"], "strict": False} for item in self.tools]
            if "parallel" not in self.without:
                body["parallel_tool_calls"] = True
        if self.level():
            body["reasoning"] = {"effort": self.sent, **({"summary": "auto"} if self.thinking and "summary" not in self.without else {})}
            if "include" not in self.without:
                body["include"] = ["reasoning.encrypted_content"]
        if self.temperature is not None and "temperature" not in self.without:
            body["temperature"] = self.temperature
        if self.schema and "schema" not in self.without:
            body["text"] = {"format": {"type": "json_schema", "name": "answer", "schema": strict(self.schema), "strict": True}}
        return body

    def sorted(self, items):
        made, waiting = [], []
        for item in items:
            if item.get("type") == "function_call_output":
                made.append(item)
                continue
            if item.get("role") == "user" and made and made[-1].get("type") == "function_call_output":
                waiting.append(item)
                continue
            made += waiting + [item]
            waiting = []
        return made + waiting

    def blocks(self, content):
        if isinstance(content, str):
            return [{"type": "input_text", "text": content}]
        return [{"type": "input_text", "text": part["text"]} if part["type"] == "text" else {"type": "input_image", "image_url": part["image_url"]["url"]} for part in content]

    def said(self, row):
        calls = dict(enumerate({"type": "function_call", "call_id": call["id"], "name": call["function"]["name"], "arguments": call["function"]["arguments"]} for call in row.get("tool_calls") or []))
        text, made = row.get("content") or "", []
        for part in self.old(row) or []:
            if part["type"] == "call":
                made += [calls.pop(part["place"])] if part["place"] in calls else []
            elif part["type"] == "say":
                made += [{"role": "assistant", "content": text, **({"phase": part["phase"]} if part.get("phase") and "phase" not in self.without else {})}] if text else []
                text = ""
            else:
                made.append(part)
        return made + ([{"role": "assistant", "content": text}] if text else []) + list(calls.values())

    def read(self, event):
        kind = event.get("type") or ""
        if kind in ("response.output_text.delta", "response.refusal.delta"):
            return [delta(content=event["delta"])]
        elif kind == "response.reasoning_summary_text.delta":
            return [delta(reasoning_content=event["delta"])]
        elif kind == "response.reasoning_summary_part.added" and event.get("summary_index"):
            return [delta(reasoning_content="\n\n")]
        elif kind == "response.output_item.added" and event["item"]["type"] == "function_call":
            return [delta(tool_calls=[{"index": event["output_index"], "id": event["item"]["call_id"], "function": {"name": event["item"]["name"], "arguments": ""}}])]
        elif kind == "response.function_call_arguments.delta":
            self.streamed.add(event["output_index"])
            return [delta(tool_calls=[{"index": event["output_index"], "function": {"arguments": event["delta"]}}])]
        elif kind == "response.output_item.done":
            item, place = event["item"], event["output_index"]
            if item["type"] == "reasoning":
                self.kept.append(item)
            elif item["type"] == "message":
                self.kept.append({"type": "say", "phase": item.get("phase")})
            elif item["type"] == "function_call":
                self.kept.append({"type": "call", "place": self.count})
                self.count += 1
                if place not in self.streamed:
                    return [delta(tool_calls=[{"index": place, "id": item["call_id"], "function": {"name": item["name"], "arguments": item.get("arguments") or ""}}])]
        elif kind in ("response.completed", "response.incomplete"):
            answer, self.done = event["response"], True
            used, why = answer.get("usage") or {}, (answer.get("incomplete_details") or {}).get("reason")
            self.kept = self.kept if any(part["type"] == "reasoning" for part in self.kept) else []
            finish = "stop" if kind == "response.completed" else "refusal" if why == "content_filter" else "length"
            return [{**delta(finish), "usage": {"prompt_tokens": used.get("input_tokens") or 0, "completion_tokens": used.get("output_tokens") or 0}}]
        elif kind == "response.failed":
            return [{"error": (event.get("response") or {}).get("error") or {}}]
        elif kind == "error":
            return [{"error": event.get("error") or event}]
        return []


STYLES = {"claude": Claude, "openai": Responses}


def talk(model, *wishes):
    return STYLES.get(model.get("provider"), Chat)(model, *wishes)


def head(provider, key):
    if provider == "claude":
        return {"x-api-key": key, "anthropic-version": "2026-10-21"}
    return {"x-goog-api-key": key} if provider == "google" else {"Authorization": f"Bearer {key}"}


def claude_models(url, ask):
    for row in ask(f"{url}/models?limit=1000")["data"]:
        can = row.get("capabilities") or {}
        fits = lambda part: bool((part or {}).get("supported"))
        effort, thinking = can.get("effort") or {}, can.get("thinking") or {}
        yield {
            "model": row["id"], "name": row.get("display_name") or row["id"], "most": row.get("max_input_tokens") or 200000, "output": row.get("max_tokens") or 32000, "vision": fits(can.get("image_input")) if can else True,
            "efforts": [level for level in SCALE if fits(effort.get(level))], "adaptive": fits((thinking.get("types") or {}).get("adaptive")), "without": [] if fits(can.get("structured_outputs")) else ["schema"],
        }


def openai_models(url, ask):
    for row in sorted(ask(f"{url}/models")["data"], key=lambda row: -(row.get("created") or 0)):
        name = row["id"]
        if not re.match(r"gpt-[4-9]|o\d", name) or re.search(r"audio|realtime|image|tts|transcribe|search|instruct|embedding|moderation|live", name):
            continue
        most, output = next((size, answer) for start, size, answer in SIZES if name.startswith(start))
        thinks = bool(re.match(r"gpt-[5-9]|o\d", name))
        yield {"model": name, "name": name.replace("gpt-", "GPT-"), "most": most, "output": output, "vision": True, "efforts": ["low", "medium", "high", *(["xhigh", "max"] if re.match(r"gpt-[6-9]", name) else [])] if thinks else [], "without": ["temperature"] if thinks else []}


def google_models(url, ask):
    for row in ask(f"{url.removesuffix('/openai')}/models?pageSize=1000")["models"]:
        name = row["name"].removeprefix("models/")
        if "generateContent" not in (row.get("supportedGenerationMethods") or []) or not name.startswith("gemini") or re.search(r"image|tts|audio|live|embedding|robotics|computer-use", name):
            continue
        yield {"model": name, "name": row.get("displayName") or name, "most": row.get("inputTokenLimit") or 128000, "output": row.get("outputTokenLimit") or 0, "vision": True, "efforts": ["low", "medium", "high"] if row.get("thinking") else []}


def openrouter_models(url, ask):
    ask(f"{url}/key")
    for row in ask(f"{url}/models")["data"]:
        able, shape, thinks, price = row.get("supported_parameters") or [], row.get("architecture") or {}, row.get("reasoning") or {}, row.get("pricing") or {}
        if "text" not in (shape.get("output_modalities") or ["text"]) or row["id"].endswith(":batch"):
            continue
        efforts = list(thinks.get("supported_efforts") or (["low", "medium", "high"] if "reasoning" in able else []))
        try:
            cost = [round(float(price.get(part) or 0) * MILLION, 3) for part in ("prompt", "completion")]
        except ValueError:
            cost = []
        yield {
            "model": row["id"], "name": row.get("name") or row["id"], "most": row.get("context_length") or 32768, "output": (row.get("top_provider") or {}).get("max_completion_tokens") or 0, "vision": "image" in (shape.get("input_modalities") or []),
            "tools": "tools" in able, "efforts": efforts, "price": cost if cost and min(cost) >= 0 else [], "without": [] if "structured_outputs" in able or "response_format" in able else ["schema"],
        }


LISTS = {"claude": claude_models, "openai": openai_models, "google": google_models, "openrouter": openrouter_models}


class Shelf:
    def __init__(self):
        self.lock = threading.Lock()
        self.offers = {}

    def offered(self, provider, key=""):
        if provider not in PROVIDERS:
            raise ValueError("ATLAS does not know this provider")
        about, key = PROVIDERS[provider], "".join(key.split())
        known = vault.get(f"online:{provider}", "")
        if not key and not known:
            raise ValueError("Enter your key first")
        try:
            found = list(LISTS[provider](self.address(provider), lambda address: net.request(address, headers=head(provider, key or known), timeout=40, limit=60 << 20)))
        except urllib.error.HTTPError as error:
            told = words(error.read(4000).decode("utf-8", "replace"))
            if error.code == 401 or "api key" in told.lower():
                raise ValueError(f"{about['by']} does not accept this key. Copy it again, without leaving anything out") from error
            raise ValueError(f"{about['by']} says: {told or error.code}") from error
        except OSError as error:
            raise ValueError(f"{about['by']} cannot be reached: {explain(error)}") from error
        except (KeyError, TypeError, AttributeError) as error:
            raise ValueError(f"{about['by']} sent a list that ATLAS does not understand") from error
        if key and key != known:
            vault.set(f"online:{provider}", key)
        with self.lock:
            self.offers[provider] = {item["model"]: item for item in found}
        have = {model.get("model") for model in store.all("models") if model.get("provider") == provider}
        return [{"model": item["model"], "name": item["name"], "most": item["most"], "vision": item["vision"], "tools": item.get("tools", True), "price": item.get("price") or [], "have": item["model"] in have} for item in found]

    def address(self, provider):
        return PROVIDERS[provider]["url"]

    def add(self, provider, model):
        item = self.offers.get(provider, {}).get(model)
        if not item:
            raise ValueError("Open the list of models again")
        identity = paths.safe_name(f"online__{provider}__{model}", limit=150)
        made = store.put("models", {
            "tools": True, "without": [], "adaptive": False, "price": [], **item, "id": identity, "kind": "external", "provider": provider, "url": self.address(provider), "context": min(item["most"], WINDOW), "thinking": True, "size": 0, "arch": "", "quant": "", "repo": "",
        })
        if not settings.get("default_model"):
            settings.set("default_model", identity)
        bus.emit("models")
        return made

    def window(self, identity, size):
        model = store.get("models", identity)
        if not model or model.get("kind") != "external":
            raise ValueError("This model is not an online model")
        store.change("models", identity, context=max(16000, min(int(size), model.get("most") or 2 * MILLION)))
        bus.emit("models")

    def forget(self, provider):
        from . import hub
        for model in store.all("models"):
            if model.get("provider") == provider:
                hub.remove(model["id"])
        vault.set(f"online:{provider}", None)
        bus.emit("models")

    def view(self):
        rows = [row for row in store.usage(29) if row["kind"] in ("online", "cost")]
        day = time.strftime("%Y-%m-%d")
        used = {}
        for row in rows:
            item = used.setdefault(row["name"], {"today": 0, "month": 0, "cost": 0})
            if row["kind"] == "cost":
                item["cost"] += row["amount"]
                continue
            item["month"] += row["amount"]
            item["today"] += row["amount"] if row["day"] == day else 0
        return {"providers": [{"id": key, **{part: about[part] for part in ("name", "by", "about", "keys")}, "ready": bool(vault.get(f"online:{key}"))} for key, about in PROVIDERS.items()], "used": used, "today": spent_today()}


shelf = Shelf()
