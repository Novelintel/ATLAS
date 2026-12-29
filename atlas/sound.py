import functools
import json
import os
import re
import shutil
import subprocess
import time

from . import runtime
from .process import spawn
from .store import settings

HELD = ("atlas_heard", "atlas_voice_in")
NAMELESS = re.compile(r"WEBRTC VoiceEngine|Chromium|PipeWire|ALSA|SDL|audio-|GStreamer|libcanberra|python", re.I)
_known = {"server": "", "time": 0}


class VoiceError(Exception):
    pass


def ask(*command):
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=6, env={**runtime.clean_environment(), "LC_ALL": "C"})
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout if result.returncode == 0 else ""


@functools.lru_cache
def cat_words():
    return ask("pw-record", "--help") if shutil.which("pw-play") else ""


def raw_cat():
    return "--raw" in cat_words()


def dump():
    try:
        return json.loads(ask("pw-dump") or "[]")
    except ValueError:
        return []


def nodes():
    kept = [(node.get("info") or {}).get("props") or {} for node in dump()]
    return [node for node in kept if str(node.get("media.class", "")).startswith("Audio/")]


def server():
    if not _known["server"] or time.time() - _known["time"] > 30:
        if nodes():
            _known["server"] = "pipewire"
        elif shutil.which("parec") and ask("pactl", "info"):
            _known["server"] = "pulse"
        else:
            _known["server"] = "alsa" if shutil.which("arecord") else "pipewire"
        _known["time"] = time.time()
    return _known["server"]


def title(about):
    name, program = str(about.get("application.name") or ""), os.path.basename(str(about.get("application.process.binary") or ""))
    if not name or NAMELESS.match(name):
        name = program or name or str(about.get("node.name") or "An app")
    name = re.sub(r"[ .-](input|output|bin)$", "", name)
    return name[:1].upper() + name[1:60]


def pipewire_streams():
    found = dump()
    about = {item["id"]: (item.get("info") or {}).get("props") or {} for item in found if str(item.get("type", "")).endswith("Node")}
    live = {item["id"] for item in found if (item.get("info") or {}).get("state") == "running"}
    ends = [((item.get("info") or {}).get("output-node-id"), (item.get("info") or {}).get("input-node-id")) for item in found if str(item.get("type", "")).endswith("Link")]
    for key, node in about.items():
        kind = {"Stream/Input/Audio": "in", "Stream/Output/Audio": "out"}.get(node.get("media.class"))
        if kind and str(node.get("stream.monitor", "")).lower() != "true":
            other = next((out if kind == "in" else into for out, into in ends if key == (into if kind == "in" else out)), None)
            yield node, {"id": key, "kind": kind, "to": about.get(other, {}).get("node.name") or "", "live": key in live}


def pulse_streams():
    for kind, devices, parts, word in (("in", "sources", "source-outputs", "Source"), ("out", "sinks", "sink-inputs", "Sink")):
        names = {line.split("\t")[0]: line.split("\t")[1] for line in ask("pactl", "list", "short", devices).splitlines() if "\t" in line}
        for block in re.split(r"\n(?=\S)", ask("pactl", "list", parts)):
            number, device = re.match(r"\S.*#(\d+)", block), re.search(rf"^\s*{word}: (\d+)$", block, re.M)
            if number and device:
                yield dict(re.findall(r'^\s*([\w.]+) = "(.*)"$', block, re.M)), {"id": number[1], "kind": kind, "to": names.get(device[1], ""), "live": "Corked: yes" not in block}


def streams():
    rows = pipewire_streams() if server() == "pipewire" else pulse_streams()
    return [{**row, "app": title(about)} for about, row in rows if about.get("application.name") != "ATLAS" and not re.match(r"atlas_|pw-(record|play|cat|loopback)$", str(about.get("node.name") or ""))]


def used(name):
    return any(row["kind"] == "in" and row["to"] == name for row in streams())


def wires(rows=None):
    rows = streams() if rows is None else rows
    apps = lambda test: sorted({row["app"] for row in rows if test(row)})
    talks, heard = apps(lambda row: row["to"] == "atlas_mic"), apps(lambda row: row["to"] == "atlas_speaker")
    plays = apps(lambda row: row["kind"] == "out")
    return {"microphone": talks, "speaker": heard, "plug": can_plug(), "free": [app for app in apps(lambda row: row["kind"] == "in") if app not in talks or app in plays and app not in heard]}


def can_plug():
    return server() == "pipewire" and bool(shutil.which("pw-metadata"))


def plug(rows):
    for row in rows:
        ask("pw-metadata", str(row["id"]), "target.object", "atlas_mic" if row["kind"] == "in" else "atlas_speaker", "Spa:String")


def unplug(rows):
    now = {(row["id"], row["app"]) for row in streams()} if rows else ()
    for row in rows:
        if (row["id"], row["app"]) in now:
            ask("pw-metadata", "-d", str(row["id"]), "target.object")


def microphones():
    if server() == "pipewire":
        return [{"id": node.get("node.name"), "name": node.get("node.description") or node.get("node.name")} for node in nodes() if node["media.class"] in ("Audio/Source", "Audio/Source/Virtual", "Audio/Duplex") and not str(node.get("node.name", "")).startswith("atlas_")]
    found = []
    if server() == "pulse":
        for name, about in re.findall(r"^\s*Name: (.+)\n\s*Description: (.+)$", ask("pactl", "list", "sources"), re.M):
            if not name.startswith("atlas_") and not name.endswith(".monitor"):
                found.append({"id": name, "name": about})
    return found


def speakers():
    if server() == "pipewire":
        return [{"id": node.get("node.name"), "name": node.get("node.description") or node.get("node.name")} for node in nodes() if node["media.class"] in ("Audio/Sink", "Audio/Duplex") and not str(node.get("node.name", "")).startswith("atlas_")]
    if server() == "pulse":
        return [{"id": name, "name": about} for name, about in re.findall(r"^\s*Name: (.+)\n\s*Description: (.+)$", ask("pactl", "list", "sinks"), re.M) if not name.startswith("atlas_")]
    return []


def chosen(kind):
    wanted = settings.get(kind) or ""
    return wanted if wanted and any(item["id"] == wanted for item in (speakers() if kind == "speaker" else microphones())) else None


def announce():
    sink = chosen("speaker")
    if sink:
        os.environ["PULSE_SINK"] = sink
    else:
        os.environ.pop("PULSE_SINK", None)


def can_list():
    return server() != "alsa"


def tool(modern, pulse, alsa, target):
    if server() == "pipewire" and raw_cat():
        held = ["-P", "{ node.dont-fallback=true node.linger=true }"] if target in HELD and "--properties" in cat_words() else []
        return modern + (["--target", target] if target else []) + held + ["-"]
    if shutil.which(pulse[0]):
        return pulse + ([f"--device={target}"] if target else [])
    if shutil.which(alsa[0]) and not target:
        return alsa
    raise VoiceError("Speaking and listening need the package pulseaudio-utils or a newer PipeWire. The installation guide shows the names")


def recorder(target=None):
    return tool(
        ["pw-record", "--raw", "--rate", "16000", "--channels", "1", "--format", "s16", "--latency", "32ms"],
        ["parec", "--raw", "--rate=16000", "--channels=1", "--format=s16le", "--latency-msec=32", "--client-name=ATLAS"],
        ["arecord", "-q", "-t", "raw", "-f", "S16_LE", "-r", "16000", "-c", "1"], target)


def player(rate, target=None):
    return tool(
        ["pw-play", "--raw", "--rate", str(rate), "--channels", "1", "--format", "s16", "--latency", "40ms", "--media-role", "Accessibility"],
        ["pacat", "--playback", "--raw", f"--rate={rate}", "--channels=1", "--format=s16le", "--latency-msec=40", "--client-name=ATLAS"],
        ["aplay", "-q", "-t", "raw", "-f", "S16_LE", "-r", str(rate), "-c", "1"], target)


def start(command):
    return spawn(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=runtime.clean_environment())


def loop(name, sink, sink_name, source, source_name, weight=1):
    back = "node.passive=true priority.driver=1 priority.session="
    return start(["pw-loopback", "-n", name, "-c", "1", "-m", "[ MONO ]", "--capture-props={ media.class=Audio/Sink node.name=" + sink + ' node.description="' + sink_name + '" ' + back + "1 }", "--playback-props={ media.class=Audio/Source node.name=" + source + ' node.description="' + source_name + '" ' + back + f"{weight} }}"])


class Bridge:
    ENV = {"PULSE_SINK": "atlas_speaker", "PULSE_SOURCE": "atlas_mic", "PIPEWIRE_NODE": ""}

    def __init__(self):
        self.parts, self.modules = [], []
        self.source, self.sink, self.clean = "atlas_heard", "atlas_voice_in", True
        if server() == "pipewire" and shutil.which("pw-loopback"):
            self.parts = [loop("atlas_bridge_voice", "atlas_voice_in", "ATLAS internal voice", "atlas_mic", "ATLAS call microphone", 1200), loop("atlas_bridge_heard", "atlas_speaker", "ATLAS call speaker", "atlas_heard", "ATLAS internal sound")]
            for _ in range(40):
                time.sleep(0.1)
                if not self.alive() or {"atlas_mic", "atlas_speaker", "atlas_heard", "atlas_voice_in"} <= {node.get("node.name") for node in nodes()}:
                    break
        elif server() == "pulse":
            self.source = "atlas_speaker.monitor"
            self.tidy()
            for line in (
                ("module-null-sink", "sink_name=atlas_voice_in", "sink_properties=device.description=ATLAS-internal-voice"),
                ("module-null-sink", "sink_name=atlas_speaker", "sink_properties=device.description=ATLAS-call-speaker"),
                ("module-remap-source", "master=atlas_voice_in.monitor", "source_name=atlas_mic", "source_properties=device.description=ATLAS-call-microphone"),
            ):
                number = ask("pactl", "load-module", *line).strip()
                if number:
                    self.modules.append(number)
        if not (self.parts and self.alive() or len(self.modules) == 3):
            self.close()
            raise VoiceError("The virtual microphone needs PipeWire or PulseAudio with pactl. The installation guide shows the package names")

    def tidy(self):
        for number in re.findall(r"^(\d+)\tmodule-\S+\t[^\n]*atlas_(?:voice_in|speaker|mic)", ask("pactl", "list", "short", "modules"), re.M)[::-1]:
            ask("pactl", "unload-module", number)

    def alive(self):
        return all(part.poll() is None for part in self.parts)

    def close(self):
        for part in self.parts:
            part.terminate()
        for number in self.modules[::-1]:
            ask("pactl", "unload-module", number)
        self.parts, self.modules = [], []
