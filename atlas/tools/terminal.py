import os
import shutil
import signal
import subprocess
import threading
import time
from pathlib import Path

from .. import paths, runtime
from ..permissions import RISKY, Denied, is_payment, require
from ..steps import attach
from ..store import new_id
from . import number, tool
from .files import short

BACKGROUND = {}
SHELL = ("bash", "-c") if shutil.which("bash") else ("sh", "-c")


def shorten(text, limit=9000):
    if len(text) <= limit:
        return text
    return text[:limit // 3] + f"\n[… {len(text) - limit} characters left out …]\n" + text[-limit * 2 // 3:]


def kill(process):
    try:
        os.killpg(process.pid, signal.SIGTERM)
        process.wait(3)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


@tool("run_command", "Run a bash command on this Linux computer and get its output. For programs that keep running set background to true.", {"command": "Command", "folder?": "Folder to run it in", "timeout?": number("Seconds, default 120", 1, 7200), "background?": {"type": "boolean", "description": "Keep running, returns an id"}}, "terminal", lambda a: f"running {a.get('command', '')[:70]}")
def run_command(run, command, folder="", timeout=120, background=False):
    where = Path(folder).expanduser() if folder else Path(run.cwd)
    if not where.is_dir():
        raise ValueError(f"{folder} is not a folder")
    if paths.closed(where) or paths.mentions_closed(command):
        raise Denied("The private files of ATLAS are off limits. Use remember, recall and forget for your own notes")
    require(run, "terminal", f"Run a command in {short(where)}", command, money=is_payment(command) and any(word in command for word in ("curl", "wget", "http")), forced=bool(RISKY.search(command)))
    env = runtime.clean_environment()
    env.update(TERM="dumb", PAGER="cat", GIT_TERMINAL_PROMPT="0", DEBIAN_FRONTEND="noninteractive")
    if background:
        identity = new_id()[:6]
        output = paths.LOGS / f"command-{identity}.txt"
        with open(output, "wb") as handle:
            process = subprocess.Popen([*SHELL, command], cwd=where, stdin=subprocess.DEVNULL, stdout=handle, stderr=subprocess.STDOUT, env=env, start_new_session=True)
        attach(run, process.pid)
        BACKGROUND[identity] = (process, output, command)
        time.sleep(1.5)
        state = "running" if process.poll() is None else f"ended with code {process.returncode}"
        return f"Background command {identity} is {state}\n{shorten(output.read_text('utf-8', 'replace'), 3000)}"
    process = subprocess.Popen([*SHELL, command], cwd=where, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, start_new_session=True)
    attach(run, process.pid)
    chunks = []
    size = 0

    def pump():
        nonlocal size
        with process.stdout:
            while block := os.read(process.stdout.fileno(), 65536):
                size += len(block)
                if size < 4_000_000:
                    chunks.append(block)

    reader = threading.Thread(target=pump, daemon=True)
    reader.start()
    limit = time.time() + min(int(timeout), 7200)
    ended = ""
    while process.poll() is None:
        if run.cancel.is_set():
            kill(process)
            run.cancel.check()
        if time.time() > limit:
            kill(process)
            ended = f"\n[stopped after {timeout} seconds]"
            break
        time.sleep(0.05)
    reader.join(2)
    text = b"".join(chunks).decode("utf-8", "replace")
    return f"{shorten(text) or '(no output)'}{ended}\n[exit code {process.returncode}]"


@tool("background_command", "Look at or stop a background command.", {"id": "Id of the command", "stop?": {"type": "boolean", "description": "Stop it"}}, "terminal", lambda a: "checking a background command")
def background_command(run, id, stop=False):
    item = BACKGROUND.get(id)
    if not item:
        raise ValueError("Unknown id. Known: " + (", ".join(BACKGROUND) or "none"))
    process, output, command = item
    if stop and process.poll() is None:
        kill(process)
    state = "running" if process.poll() is None else f"ended with code {process.returncode}"
    return f"{command}\n{state}\n{shorten(output.read_text('utf-8', 'replace'), 5000)}"


def close():
    for process, _, _ in BACKGROUND.values():
        if process.poll() is None:
            kill(process)
