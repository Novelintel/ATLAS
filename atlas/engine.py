import base64
import http.client
import json
import os
import re
import secrets
import socket
import ssl
import subprocess
import threading
import time
import urllib.parse
from collections import deque
from pathlib import Path

from . import hub, net, network, online, paths, planner, power, runtime
from .bus import bus
from .log import background, log
from .process import spawn
from .store import settings, store

EFFORT = {
    "low": {"think": 256, "answer": 1500, "steps": 12, "level": "low"},
    "medium": {"think": 1024, "answer": 4096, "steps": 40, "level": "medium"},
    "high": {"think": 4096, "answer": 8192, "steps": 120, "level": "high"},
    "max": {"think": 12288, "answer": 12288, "steps": 400, "level": "max"},
    "unlimited": {"think": 0, "answer": 0, "steps": 0, "level": "max"},
}
PATIENT = 2
LOOP = 12000
LEVELS = ("minimal", "low", "medium", "high", "xhigh", "max")


class Stopped(Exception):
    pass


class EngineError(Exception):
    pass


class ContextFull(EngineError):
    pass


class Unreachable(EngineError):
    pass


class Busy(EngineError):
    wait = 0


def repeated(tail):
    for size, longest in ((4000, 400), (LOOP, LOOP // 4)):
        step = circling(tail, size, longest)
        if step:
            return size - step
    return 0


def circling(text, size=4000, longest=400):
    if len(text) < size:
        return 0
    tail = text[-size:]
    step = size - 60 - tail.rfind(tail[-60:], 0, size - 1)
    return step if 0 < step <= longest and tail[step:] == tail[:-step] else 0


class Cancel:
    def __init__(self):
        self.flag = threading.Event()
        self.connection = None
        self.reason = ""

    def set(self, reason="stopped"):
        self.reason = self.reason or reason
        self.flag.set()
        connection = self.connection
        if connection:
            try:
                if connection.sock:
                    connection.sock.shutdown(socket.SHUT_RDWR)
            except (OSError, AttributeError):
                pass

    def is_set(self):
        return self.flag.is_set()

    def check(self):
        if self.flag.is_set():
            raise Stopped(self.reason)

    def wait(self, seconds):
        if self.flag.wait(seconds):
            raise Stopped(self.reason)


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class Engine:
    def __init__(self):
        self.gate = threading.Condition()
        self.process = self.prepared = None
        self.heads = set()
        self.model = None
        self.port = 0
        self.key = ""
        self.levels = LEVELS[1:4]
        self.plan = None
        self.active = self.patient = 0
        self.queue = deque()
        self.loading = False
        self.used = time.time()
        self.state = "off"
        self.speed = 0

    def view(self):
        return {"state": self.state, "model": self.model, "plan": self.plan, "summary": planner.describe(self.plan) if self.plan else "", "active": self.active, "speed": self.speed}

    def tell(self, state):
        self.state = state
        bus.emit("engine", engine=self.view())

    def alive(self):
        return self.process is not None and self.process.poll() is None

    def acquire(self, key, cancel, patient=False):
        ticket = object()
        with self.gate:
            self.queue.append((ticket, key))
            try:
                while True:
                    cancel.check()
                    ready = self.alive() and self.model == key and not self.loading
                    ahead = [name for other, name in self.queue if other is not ticket]
                    first = self.queue[0][0] is ticket
                    if ready and (first or all(name == key for name in ahead)) and not (patient and self.patient >= PATIENT):
                        self.active += 1
                        self.patient += patient
                        return
                    if first and not self.active and not self.loading:
                        self.loading = True
                        break
                    self.gate.wait(0.5)
            finally:
                self.queue = deque(item for item in self.queue if item[0] is not ticket)
                self.gate.notify_all()
        try:
            self.load(key, cancel)
        finally:
            with self.gate:
                self.loading = False
                if self.alive() and self.model == key:
                    self.active += 1
                    self.patient += patient
                    loaded = True
                else:
                    loaded = False
                self.gate.notify_all()
        if not loaded:
            raise EngineError("The model could not be started")

    def release(self, patient=False):
        with self.gate:
            self.active = max(0, self.active - 1)
            self.patient = max(0, self.patient - patient)
            self.used = time.time()
            self.gate.notify_all()

    def load(self, key, cancel=None):
        model = store.get("models", key)
        if not model:
            raise EngineError("This model is not installed anymore. Choose another one")
        if not Path(model["path"]).exists():
            raise EngineError(f"The file of {model['name']} is missing")
        engine = runtime.llama_installed()
        if not engine:
            raise EngineError("The engine is not installed yet. Open Models and download a model")
        self.shut()
        self.model = key
        self.tell("loading")
        info = hub.header(key)
        vision = os.path.getsize(model["eyes"]) if model.get("eyes") and os.path.exists(model["eyes"]) else 0
        sight, current, drive = bool(settings.get("desktop") or settings.get("live_view")), runtime.build(engine["tag"]) >= runtime.REPEATS, planner.hardware.drive(model["path"])
        problem = "This model needs more memory than this computer has free. Close other apps or choose a smaller model"
        for attempt in range(4):
            if cancel and cancel.is_set():
                self.tell("off")
                raise Stopped(cancel.reason)
            choice = planner.plan(info, vision, limit=int(settings.get("context_limit") or 0), tight=attempt, sight=sight, pooled=current, drive=drive)
            if attempt == 3 or not choice:
                choice = None if attempt < 3 else self.fallback(info)
            if not choice:
                continue
            try:
                self.launch(model, choice, engine, cancel)
                self.plan = choice
                self.used = time.time()
                self.tell("ready")
                return
            except EngineError as error:
                problem = str(error)
                log("engine", f"attempt {attempt}: {problem}")
                self.shut(quiet=True)
        self.model, self.plan = None, None
        self.tell("off")
        raise EngineError(problem)

    def fallback(self, info):
        state, gpus = planner.available()
        return {
            "auto": True, "context": 8192, "cache": "q8_0", "threads": planner.threads(state), "threads_batch": state["cores"], "gpu_layers": 0, "expert_layers": 0,
            "vision_on_gpu": False, "split": None, "layers": info["layers"], "gpu_names": [gpu["name"] for gpu in gpus], "full_gpu": False, "vram": 0, "ram": 0, "speed": 0, "lookup": 0, "shared": False, "places": planner.PLACES,
        }

    def launch(self, model, choice, engine, cancel):
        self.port, self.key = free_port(), secrets.token_urlsafe(24)
        free = planner.hardware.memory()["free"]
        command = [
            str(engine["binary"]), "-m", model["path"], "--host", "127.0.0.1", "--port", str(self.port), "-c", str(choice["context"]), "-np", str(choice["places"]), "--kv-unified",
            "-t", str(choice["threads"]), "-tb", str(choice["threads_batch"]), "-fa", "auto", "-ctk", choice["cache"], "-ctv", choice["cache"],
            "--jinja", "--no-ui", "--offline", "--alias", model["name"].replace(",", " "), "--cache-ram", str(self.prompt_cache(free)), "--ctx-checkpoints", str(12 if free > 8 * planner.GIB else 24 // choice["places"]),
        ]
        if choice.get("auto"):
            command += ["-fit", "on"]
        else:
            command += ["-ngl", str(choice["gpu_layers"]), "-fit", "off"]
            if choice["expert_layers"]:
                command += ["--n-cpu-moe", str(choice["expert_layers"])]
            if choice.get("pool"):
                command += ["--moe-cache-fit", "--fit-target", str(choice["margin"]), "--load-mode", "mmap", *(["--moe-cache-cpu-share", "1"] if choice["pool"] == "drive" else [])]
            if choice["split"]:
                command += ["-ts", ",".join(str(part) for part in choice["split"])]
        if model.get("eyes") and os.path.exists(model["eyes"]):
            command += ["--mmproj", model["eyes"], "--image-max-tokens", "1400"]
            if not choice["vision_on_gpu"]:
                command += ["--no-mmproj-offload"]
        if runtime.build(engine["tag"]) >= runtime.REPEATS:
            command += ["--spec-type", "ngram-mod", "--reasoning-budget-message", "\n\nThat is enough thinking. I decide now and go on with the best way.\n"]
        env = runtime.clean_environment(engine["libraries"])
        env.update(LLAMA_API_KEY=self.key, CUDA_DEVICE_ORDER="PCI_BUS_ID")
        output = open(paths.LOGS / "engine.log", "wb")
        process = self.process = spawn(command, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT, env=env, start_new_session=True)
        output.close()
        limit = time.time() + 60 + model["size"] / 60e6
        while time.time() < limit:
            if cancel and cancel.is_set():
                self.shut()
                raise Stopped(cancel.reason)
            if self.process is not process:
                raise Stopped("closed")
            if process.poll() is not None:
                raise EngineError(self.reason())
            try:
                connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=2)
                connection.request("GET", "/health")
                if connection.getresponse().status == 200:
                    return self.learn()
            except OSError:
                pass
            finally:
                connection.close()
            time.sleep(0.15)
        raise EngineError("The model took too long to start")

    def learn(self):
        self.levels = LEVELS[1:4]
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            connection.request("GET", "/props", headers={"Authorization": f"Bearer {self.key}"})
            known = json.loads(connection.getresponse().read())["chat_template_caps"]["reasoning_effort_levels"]
            self.levels = [level for level in LEVELS if level in known] or self.levels
        except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
            pass
        finally:
            connection.close()

    def new_head(self, messages, tools):
        started, head = self.prepared is not self.process, hash(json.dumps([messages[0], tools]))
        if started:
            self.prepared, self.heads = self.process, set()
        known = head in self.heads
        self.heads.add(head)
        return started or not known and not any(row["role"] == "assistant" for row in messages)

    def read_ahead(self, body, shared, cancel):
        def ask(path, values):
            connection = cancel.connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=900)
            try:
                connection.request("POST", path, json.dumps(values).encode(), {"Content-Type": "application/json", "Authorization": f"Bearer {self.key}"})
                return json.loads(connection.getresponse().read())
            finally:
                connection.close()
        options = {key: body[key] for key in ("chat_template_kwargs", "reasoning_effort") if key in body}
        try:
            texts = [ask("/apply-template", {**options, "tools": body["tools"][:count], "messages": [{"role": "system", "content": word}, {"role": "user", "content": word}]})["prompt"] for word, count in (("One", None), ("Two", shared))]
            head = os.path.commonprefix(texts)
            if len(head) > 4000:
                ask("/completion", {"prompt": head, "n_predict": 0, "cache_prompt": True})
        except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
            pass

    def effort(self, wanted):
        if wanted not in LEVELS:
            return wanted
        place = LEVELS.index(wanted)
        return min(self.levels, key=lambda level: (abs(LEVELS.index(level) - place), -LEVELS.index(level)))

    def prompt_cache(self, free):
        return int(max(256, min(4096, free / planner.MIB * 0.12)))

    def reason(self):
        try:
            text = (paths.LOGS / "engine.log").read_text("utf-8", "replace")
        except OSError:
            text = ""
        if re.search(r"out of (device )?memory|failed to allocate|OutOfDeviceMemory|unable to allocate", text, re.I):
            return "Not enough free memory for this model"
        unknown = re.search(r"unknown model architecture: '([^']+)'", text)
        if unknown:
            return f"The engine does not support the model type {unknown.group(1)} yet. Update the engine under Models"
        lines = [line for line in text.splitlines() if re.search(r"error|failed", line, re.I)]
        return ("The model could not be started. " + (lines[-1][:200] if lines else "")).strip()

    def shut(self, quiet=False):
        process, self.process = self.process, None
        if process and process.poll() is None:
            process.terminate()
            try:
                process.wait(6)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(5)
        if not quiet:
            self.model, self.plan = None, None
            self.tell("off")

    def unload(self):
        with self.gate:
            if self.active or self.loading:
                return False
            self.loading = True
        try:
            self.shut()
        finally:
            with self.gate:
                self.loading = False
                self.gate.notify_all()
        return True

    def borrow(self, cancel):
        ticket = object()
        with self.gate:
            self.queue.append((ticket, None))
            try:
                while self.active or self.loading or self.queue[0][0] is not ticket:
                    cancel.check()
                    self.gate.wait(0.5)
                self.loading = True
            finally:
                self.queue = deque(item for item in self.queue if item[0] is not ticket)
                self.gate.notify_all()
        self.shut()

    def give_back(self):
        with self.gate:
            self.loading = False
            self.gate.notify_all()

    def tick(self):
        minutes = float(settings.get("idle_unload") or 0)
        if minutes and self.alive() and not self.active and time.time() - self.used > minutes * 60:
            self.unload()

    def warm(self, key):
        def body():
            cancel = Cancel()
            try:
                self.acquire(key, cancel)
                self.release()
            except (EngineError, Stopped) as error:
                log("engine", f"warm: {error}")
        if key and not (self.alive() and self.model == key):
            model = store.get("models", key)
            if model and model["kind"] == "local":
                background(body)

    def limit(self, key):
        model = store.get("models", key) or {}
        if self.model == key and self.plan:
            return self.plan["context"]
        if model.get("kind") == "external":
            return int(model.get("context") or 32768)
        return 16384

    def chat(self, key, messages, tools=None, effort="medium", thinking=True, cancel=None, on_text=None, on_think=None, on_tool=None, schema=None, max_tokens=None, bot="", temperature=None, think=None, patient=False, shared=0, on_wait=None):
        cancel = cancel or Cancel()
        model = store.get("models", key)
        if not model:
            raise EngineError("Choose a model first")
        local, away = model["kind"] == "local", online.is_online(model)
        if away and not network.online():
            raise Unreachable("There is no internet")
        if away and online.over_limit():
            raise Unreachable("Your daily limit for online models is reached. You can change it under Models")
        for attempt in range(6 if away else 3):
            pause, busy = 1 + attempt, False
            if local:
                self.acquire(key, cancel, patient)
            try:
                return self._chat(model, messages, tools, effort, thinking, cancel, on_text, on_think, on_tool, schema, max_tokens, bot, temperature, think, shared)
            except Busy as error:
                pause, busy = error.wait or 2 ** (attempt + 1), True
                if attempt == 5 or pause > 60:
                    raise Unreachable(str(error)) from error
            except (ConnectionError, http.client.HTTPException, OSError) as error:
                cancel.check()
                log("engine", f"connection lost: {error!r}")
                if attempt >= 2:
                    raise Unreachable(f"{online.maker(model)} cannot be reached") if away else EngineError("The connection to the model was lost") from error
                if local and self.process and self.process.poll() is not None:
                    log("engine", self.reason())
            finally:
                if local:
                    self.release(patient)
            if busy and on_wait:
                on_wait(f"waiting for {online.maker(model)} and tries again in {pause} second{'' if pause == 1 else 's'}")
            cancel.wait(pause)
            if busy and on_wait:
                on_wait("")

    def _chat(self, model, messages, tools, effort, thinking, cancel, on_text, on_think, on_tool, schema, max_tokens, bot, temperature, think=None, shared=0):
        effort = effort if effort in EFFORT else "medium"
        level = EFFORT[effort]
        thinking = thinking and model.get("thinking", True) and not schema
        budget = level["think"] if think is None else think
        local, talk = model["kind"] == "local", None
        if temperature is None and not schema:
            temperature = settings.get("temperature")
        if local:
            body = {"messages": [online.sendable(row) for row in messages], "stream": True, "stream_options": {"include_usage": True}, "chat_template_kwargs": {"enable_thinking": thinking}, "cache_prompt": True}
            if max_tokens or level["answer"] and max_tokens is None:
                body["max_tokens"] = max_tokens or level["answer"] + (budget if thinking else 0)
            if temperature is not None:
                body["temperature"] = temperature
            if tools:
                body.update(tools=tools, parallel_tool_calls=True)
            if schema:
                body["response_format"] = {"type": "json_schema", "json_schema": {"name": "answer", "schema": schema, "strict": True}}
            if budget or not thinking:
                body["thinking_budget_tokens"] = budget if thinking else 0
            if thinking:
                body["reasoning_effort"] = self.effort(level["level"])
            address, head = f"http://127.0.0.1:{self.port}/v1/chat/completions", {"Authorization": f"Bearer {self.key}"}
        else:
            talk = online.talk(model, messages, tools, effort, thinking, max_tokens or 0, schema, temperature, level["answer"] and level["answer"] + (budget if thinking else 0))
            body, address, head = talk.request(), talk.address(), talk.head()
        parts = urllib.parse.urlsplit(address)
        connection = self.dial(parts)
        head.update({"Content-Type": "application/json", "User-Agent": net.AGENT})
        cancel.connection = connection
        text, thought, calls, finish = [], [], {}, ""
        tail, checked, written = "", 0, 0
        usage, timing = {}, {}
        started = time.time()
        first = None
        near = local or parts.hostname in ("127.0.0.1", "localhost", "::1") and not talk.away
        work = power.meter.start() if near else None
        try:
            cancel.check()
            if local and shared and self.new_head(messages, tools):
                self.read_ahead(body, shared, cancel)
                cancel.connection = connection
                cancel.check()
            for _ in range(12):
                connection.request("POST", parts.path, json.dumps(body).encode(), head)
                response = connection.getresponse()
                if response.status == 200:
                    break
                told = response.read(20000).decode("utf-8", "replace")
                if not talk or not talk.learn(response.status, told):
                    self.complain(response.status, told, talk, response.headers.get("Retry-After"))
                connection.close()
                connection = cancel.connection = self.dial(parts)
                body, head = talk.request(), {**talk.head(), "Content-Type": "application/json", "User-Agent": net.AGENT}
            else:
                raise EngineError(f"{talk.by} does not understand ATLAS")
            if talk:
                talk.remember()
            while not (talk and talk.done):
                line = response.readline()
                if cancel.is_set():
                    raise Stopped(cancel.reason)
                if not line:
                    if not finish:
                        raise ConnectionError("stream ended")
                    break
                line = line.strip()
                if not line.startswith(b"data:"):
                    if line.startswith(b"error:"):
                        self.complain(500, line.decode("utf-8", "replace"))
                    continue
                payload = line[5:].strip()
                if payload == b"[DONE]":
                    break
                event = json.loads(payload)
                events = talk.read(event) if talk else [event]
                trouble = next((item["error"] for item in events if item.get("error")), None)
                if trouble and text and talk and talk.away:
                    finish = "broken"
                    break
                if trouble:
                    self.complain(500, json.dumps(trouble), talk, error=trouble)
                if any(item.get("forget") for item in events):
                    calls.clear()
                for item in events:
                    usage, timing = item.get("usage") or usage, item.get("timings") or timing
                for option in [option for item in events for option in item.get("choices") or []]:
                    finish = option.get("finish_reason") or finish
                    delta = option.get("delta") or {}
                    think = delta.get("reasoning_content") or delta.get("reasoning")
                    if first is None and (think or delta.get("content") or delta.get("tool_calls")):
                        first = time.time()
                    said = think or delta.get("content") or ""
                    tail, checked = (tail + said)[-LOOP:], checked + len(said)
                    if checked > 400:
                        checked = 0
                        if extra := repeated(tail):
                            finish = "circling"
                            whole = "".join(thought if think else text)
                            (thought if think else text)[:] = [whole[:-extra]]
                            break
                    if think:
                        thought.append(think)
                        if on_think:
                            on_think(think)
                    if delta.get("content"):
                        text.append(delta["content"])
                        if on_text:
                            on_text(delta["content"])
                    for piece in delta.get("tool_calls") or []:
                        slot = calls.setdefault(piece.get("index", 0), {"id": "", "name": "", "arguments": ""})
                        slot["id"] = piece.get("id") or slot["id"]
                        function = piece.get("function") or {}
                        slot["name"] = function.get("name") or slot["name"]
                        more = function.get("arguments") or ""
                        slot["arguments"] += more
                        written += len(more)
                        if on_tool:
                            on_tool(slot)
                        if written > 1500:
                            written = 0
                            if circling(slot["arguments"][-LOOP:], LOOP, LOOP // 4):
                                finish = "circling"
                                del calls[piece.get("index", 0)]
                                break
                if finish == "circling":
                    break
        except (OSError, http.client.HTTPException, ValueError, LookupError, TypeError, AttributeError) as error:
            cancel.check()
            if isinstance(error, (ValueError, LookupError, TypeError)):
                raise EngineError("The model sent an unreadable answer") from error
            if not (talk and talk.away and text):
                raise
            finish = "broken"
        finally:
            cancel.connection = None
            connection.close()
            energy = power.meter.stop(work) if near else 0
            store.count("energy", model["name"], energy)
        if talk and talk.away:
            if finish == "refusal" and not text:
                raise EngineError(f"{talk.by} did not want to answer this. Say it in other words or use another model")
            if finish in ("refusal", "broken"):
                calls.clear()
            elif finish == "length" and calls:
                calls.pop(max(calls))
            finish = "length" if finish == "broken" else finish
            store.count("online", model["name"], usage.get("prompt_tokens", 0) + usage.get("completion_tokens", 0) or (talk.weight() + len("".join(text + thought))) // 4)
            if usage.get("cost"):
                store.count("cost", model["name"], usage["cost"])
        answer = "".join(text)
        if schema and talk:
            answer = online.only_json(answer)
        seconds = time.time() - started
        produced = usage.get("completion_tokens", 0)
        self.speed = round(timing.get("predicted_per_second") or produced / max(time.time() - (first or started), 0.1), 1)
        store.count("in", model["name"], usage.get("prompt_tokens", 0))
        store.count("out", model["name"], produced)
        store.count("seconds", model["name"], seconds)
        if bot:
            store.count("bot", bot, produced + usage.get("prompt_tokens", 0))
        return {
            "text": answer, "thought": "".join(thought), "finish": finish, "kept": talk.parts() if talk and finish != "circling" else None, "prompt": usage.get("prompt_tokens", 0), "produced": produced, "seconds": round(seconds, 2), "energy": energy,
            "calls": [{"id": call["id"] or "call_" + secrets.token_hex(5), "name": call["name"], "arguments": call["arguments"]} for _, call in sorted(calls.items()) if call["name"]],
        }

    def dial(self, parts):
        if parts.scheme == "https":
            return http.client.HTTPSConnection(parts.netloc, timeout=900, context=ssl.create_default_context())
        return http.client.HTTPConnection(parts.netloc, timeout=900)

    def complain(self, status, text, talk=None, wait=None, error=None):
        if talk and talk.away:
            log("engine", f"{talk.by}: {status} {online.words(text)}")
            kind, told = talk.broken(error) if error else talk.trouble(status, text)
            if kind == "busy":
                busy = Busy(told)
                busy.wait = int(wait) if re.fullmatch(r"\d+", wait or "") else 0
                raise busy
            raise {"full": ContextFull, "gone": Unreachable}.get(kind, EngineError)(told)
        if "exceed" in text and "context" in text:
            raise ContextFull("The conversation is longer than the context window")
        try:
            detail = json.loads(text)
            detail = detail.get("error", detail)
            detail = detail.get("message", text) if isinstance(detail, dict) else str(detail)
        except (ValueError, AttributeError):
            detail = text
        raise EngineError(f"The model reported a problem: {str(detail)[:300] or status}")


def picture(path, side=1280):
    from io import BytesIO
    from PIL import Image
    with Image.open(path) as image:
        image = image.convert("RGB")
        image.thumbnail((side, side))
        output = BytesIO()
        image.save(output, "JPEG", quality=88)
    return "data:image/jpeg;base64," + base64.b64encode(output.getvalue()).decode()


engine = Engine()
