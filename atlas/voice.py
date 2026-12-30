import json
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from . import net, paths, runtime, sound
from .bus import bus
from .hardware import hardware
from .jobs import jobs
from .process import spawn
from .sound import VoiceError
from .store import settings

SITE = "https://github.com/k2-fsa/sherpa-onnx/releases/download"
VOICE_PACK = {"folder": "sherpa-onnx-supertonic-3-tts-int8-2026-05-11", "url": f"{SITE}/tts-models/sherpa-onnx-supertonic-3-tts-int8-2026-05-11.tar.bz2", "size": 128774318, "sha256": "82fa96f91c4ef8abaae3a14a3f4153facf88bed821d1f7331cec2700f432c427"}
EARS = {
    "accurate": {"name": "Accurate, 25 languages", "folder": "sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8", "url": f"{SITE}/asr-models/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8.tar.bz2", "size": 488140948, "sha256": "45894326b0394a80b928be7f80dad937e94275acd0ebbd8de356c95f4d539f9d"},
    "small": {"name": "Small, English only", "folder": "sherpa-onnx-moonshine-base-en-quantized-2026-02-27", "url": f"{SITE}/asr-models/sherpa-onnx-moonshine-base-en-quantized-2026-02-27.tar.bz2", "size": 111266225, "sha256": "43232c1d13013d37317163baec3135bd771a186a4356f28c889bab453bb0e891"},
}
DETECTOR = {"url": f"{SITE}/asr-models/silero_vad.onnx", "size": 643854, "sha256": "9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6"}
WORDS = {"file": "lexicon-en-us.txt", "url": f"{SITE}/tts-models/lexicon-en-us.txt", "size": 6305773, "sha256": "8b67ae549a465eee78f92ecb74644ad90c3c58ce65f19c68baf85878a10ef73a"}
KOKORO = "https://huggingface.co/csukuangfj/kokoro-multi-lang-v1_0/resolve/8da34122463e59320677a45b8b86ff182ba07c82"
LIFELIKE = tuple({"file": f"kokoro-multi-lang-v1_0/{name}", "url": f"{KOKORO}/{name}", "size": size, "sha256": sha256} for name, size, sha256 in (
    ("model.onnx", 325560556, "b40f62b166ac8164b0627ef48a0b358eda0985e272fb03ef5252e7206305da11"),
    ("voices.bin", 28200960, "1c5a5b983d3d50d8586d437a51f3faa2da7919ce76a013c081e65671a3447c29"),
    ("lexicon-us-en.txt", 5956885, "7daaab53a181be9885b853a8582bf1838186317e5dadacbcef9c426d6fa0da14"),
    ("lexicon-gb-en.txt", 6366635, "c4cbb37316f62210dff52718a7afcaae24f50c032cc75ab47ae67b831d1049e7"),
    ("tokens.txt", 687, "6ebb6bb288f20f3ae8d004d3c2ca27697da27c037d75e81a60e2a6a663f95425"),
    ("LICENSE", 11358, "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30"),
))
CLASSIC = {
    "kristin": {"folder": "vits-piper-en_US-kristin-medium-int8", "url": f"{SITE}/tts-models/vits-piper-en_US-kristin-medium-int8.tar.bz2", "size": 20882061, "sha256": "16289d7ee8e6b2311a0a0af6531a55f498f82499644a1bb6fddb991fe6fa950c"},
    "linda": {"folder": "vits-piper-en_US-ljspeech-medium-int8", "url": f"{SITE}/tts-models/vits-piper-en_US-ljspeech-medium-int8.tar.bz2", "size": 21090429, "sha256": "24dc3bd77dd48c291e52c297878d3437c9492f245d823d7f6a06c4bbb67f4b6b"},
    "bryce": {"folder": "vits-piper-en_US-bryce-medium-int8", "url": f"{SITE}/tts-models/vits-piper-en_US-bryce-medium-int8.tar.bz2", "size": 20910568, "sha256": "89cd4f464c91579440565927bfca9d26555f577c4e37431167568c934fdb82f6"},
    "norman": {"folder": "vits-piper-en_US-norman-medium-int8", "url": f"{SITE}/tts-models/vits-piper-en_US-norman-medium-int8.tar.bz2", "size": 20987233, "sha256": "cb481a514bc213ccf3899391c0f27fdcc4e4b814ec30496f28089a027b5aa01b"},
    "joe": {"folder": "vits-piper-en_US-joe-medium-int8", "url": f"{SITE}/tts-models/vits-piper-en_US-joe-medium-int8.tar.bz2", "size": 21230019, "sha256": "644527f29eca0ada5595d7b6e4daf6388f5ac0c4870b4d42996a6687fcefeb37"},
}
PACKS = {
    "robot": {"name": "Robot", "level": "Very robotic", "about": "Machine voices that ATLAS makes out of the natural ones. Nothing extra to download", "languages": "31 languages", "parts": ()},
    "classic": {"name": "Classic", "level": "A little robotic", "about": "Clear and even, like a navigation device", "languages": "English", "parts": (*CLASSIC.values(), WORDS)},
    "natural": {"name": "Natural", "level": "Natural", "about": "The standard voices of ATLAS. They change the language by themselves", "languages": "31 languages", "parts": ()},
    "lifelike": {"name": "Lifelike", "level": "Most realistic", "about": "Pauses and stresses words much like a person", "languages": "English", "parts": LIFELIKE},
}
VOICES = tuple(dict(zip(("id", "name", "kind", "tone", "pack", "speaker", "extra"), item)) for item in (
    ("rivet", "Rivet", "male", "flat", "robot", 5, {"effect": "machine"}), ("cobalt", "Cobalt", "male", "metallic", "robot", 6, {"effect": "metal"}),
    ("pixel", "Pixel", "female", "electric", "robot", 1, {"effect": "synth"}), ("astra", "Astra", "female", "ship computer", "robot", 0, {"effect": "relay"}),
    ("kristin", "Kristin", "female", "medium", "classic", 0, {"near": "vera", "accent": "broad"}), ("linda", "Linda", "female", "bright", "classic", 0, {"near": "nora", "accent": "broad"}),
    ("bryce", "Bryce", "male", "unhurried", "classic", 0, {"near": "theo", "accent": "broad", "pace": 1.12}), ("norman", "Norman", "male", "deep", "classic", 0, {"near": "oskar", "accent": "broad", "pace": 0.95}),
    ("joe", "Joe", "male", "very deep", "classic", 0, {"near": "bruno", "accent": ""}),
    ("clara", "Clara", "female", "warm", "natural", 0, {}), ("nora", "Nora", "female", "bright", "natural", 1, {}), ("mira", "Mira", "female", "calm", "natural", 2, {}), ("elin", "Elin", "female", "lively", "natural", 3, {}),
    ("vera", "Vera", "female", "deep", "natural", 4, {}), ("theo", "Theo", "male", "friendly", "natural", 5, {}), ("bruno", "Bruno", "male", "very deep", "natural", 6, {}), ("emil", "Emil", "male", "young", "natural", 7, {}),
    ("jonas", "Jonas", "male", "clear", "natural", 8, {}), ("oskar", "Oskar", "male", "deep", "natural", 9, {}),
    ("grace", "Grace", "female", "American", "lifelike", 3, {"near": "clara", "accent": "us"}), ("bella", "Bella", "female", "American", "lifelike", 2, {"near": "nora", "accent": "us"}), ("sarah", "Sarah", "female", "American", "lifelike", 9, {"near": "mira", "accent": "us"}),
    ("emma", "Emma", "female", "British", "lifelike", 21, {"near": "vera", "accent": "gb"}), ("michael", "Michael", "male", "American", "lifelike", 16, {"near": "theo", "accent": "us"}), ("felix", "Felix", "male", "American", "lifelike", 14, {"near": "emil", "accent": "us"}),
    ("finn", "Finn", "male", "American", "lifelike", 18, {"near": "jonas", "accent": "us"}), ("george", "George", "male", "British", "lifelike", 26, {"near": "oskar", "accent": "gb"}),
))
COMMON = {
    "en": "hello the and at in on from by is are you to of it that this have for with was will can not what your done now", "de": "der die das und ist ich du nicht ein eine mit für auf zu wird habe wir sie dein jetzt auch",
    "es": "el la los las que y es una un por para con no está tu lo como más ahora hola", "fr": "le la les des et est une un je vous que pour dans pas avec suis ce sur votre bonjour",
    "it": "il lo la gli che e è una un per con non sono di della questo ciao come più ora", "pt": "o os as que e é uma um para com não está você do da em isso agora mais olá",
    "nl": "de het een en is van ik je niet dat met voor op zijn wordt ook maar nu heb hallo", "pl": "i w nie to jest się na z że do jak po co ale już tak dla czy mam jestem",
    "sv": "och det att är en jag på som inte med för har du till av nu vi kan ett hej", "da": "og det at er en jeg på som ikke med for har du til af nu vi kan et hej",
    "tr": "ve bir bu için ile değil ne çok var ben sen olarak daha şimdi merhaba evet ama gibi", "cs": "a je se na to že v jsem s ne jako pro ale tak jsi už by co ano",
    "ro": "și este nu o un la pe cu că de în sunt pentru mai acum ce din salut", "hu": "a az és nem hogy is egy van ez de meg csak már most vagyok igen",
    "fi": "ja on ei se että en hän mutta kun olen tämä nyt niin voi minä hei", "id": "dan yang ini itu di ke dari untuk dengan tidak saya anda akan ada sudah", "vi": "và là của có không tôi bạn được này cho một đã với",
}
SCRIPTS = (("ko", r"[\uac00-\ud7af]"), ("ja", r"[\u3040-\u30ff]"), ("ar", r"[\u0600-\u06ff]"), ("el", r"[\u0370-\u03ff]"), ("hi", r"[\u0900-\u097f]"), ("uk", r"[іїєґ]"), ("ru", r"[\u0400-\u04ff]"))


def language(text, current="en"):
    for code, pattern in SCRIPTS:
        if re.search(pattern, text.lower()):
            return code
    names = re.findall(r"\w+", text.lower())
    rated = {code: sum(1 for name in names if name in known.split()) for code, known in COMMON.items()}
    best = max(rated, key=rated.get)
    needed = 1 if len(names) < 4 else 2
    if rated[best] < needed or rated[best] <= rated.get(current, 0):
        return current
    return best


def voices():
    return [{key: item[key] for key in ("id", "name", "kind", "tone", "pack")} for item in VOICES]


def place(part):
    return paths.RUNTIME / "voice" / (part.get("folder") or part["file"])


def owned(pack):
    return runtime.speech_ready() and all(place(part).exists() for part in (VOICE_PACK, *PACKS[pack]["parts"]))


def packs():
    return [{"id": key, **{name: item[name] for name in ("name", "level", "about", "languages")}, "size": sum(part["size"] for part in item["parts"]), "ready": owned(key)} for key, item in PACKS.items()]


def chosen(speaker, tongue):
    known = {item["id"]: item for item in VOICES}
    item = known.get(speaker) or known["clara"]
    near = item["extra"].get("near")
    return known[near] if near and (tongue != "en" or not owned(item["pack"])) else item


def recipe(item):
    extra = item["extra"]
    if item["pack"] == "classic":
        return {"kind": "vits", "folder": str(place(CLASSIC[item["id"]])), "words": str(place(WORDS)), "accent": extra["accent"]}
    if item["pack"] == "lifelike":
        home = place(LIFELIKE[0]).parent
        return {"kind": "kokoro", "folder": str(home), "words": str(home / f"lexicon-{extra['accent']}-en.txt"), "accent": extra["accent"]}
    return {"kind": "supertonic", "folder": str(place(VOICE_PACK))}


def ear():
    chosen = settings.get("speech_model")
    if chosen in EARS:
        return chosen
    return "accurate" if hardware.memory()["total"] > 7 << 30 else "small"


def folder(pack):
    return paths.RUNTIME / "voice" / pack["folder"]


def status():
    return {
        "ready": runtime.speech_ready() and folder(VOICE_PACK).is_dir() and folder(EARS[ear()]).is_dir() and (paths.RUNTIME / "voice" / "silero_vad.onnx").exists(),
        "ear": ear(), "ears": [{"id": key, "name": value["name"], "ready": folder(value).is_dir()} for key, value in EARS.items()], "size": VOICE_PACK["size"] + EARS[ear()]["size"] + 34_000_000,
        "packs": packs(),
    }


def running(key):
    return key in jobs.items and jobs.items[key].state == "running"


def install():
    if any(running(f"voice:{key}") for key in PACKS):
        raise VoiceError("Another voice pack is still being downloaded")

    def work(job):
        runtime.ensure_speech(job)
        home = paths.RUNTIME / "voice"
        home.mkdir(exist_ok=True)
        if not (home / "silero_vad.onnx").exists():
            net.fetch(DETECTOR["url"], home / "silero_vad.onnx", DETECTOR["size"], DETECTOR["sha256"], None, job.cancel)
        for stage, pack in (("Voices", VOICE_PACK), ("Speech recognition", EARS[ear()])):
            if folder(pack).is_dir():
                continue
            job.stage = stage
            archive = home / (pack["folder"] + ".tar.bz2")
            net.fetch(pack["url"], archive, pack["size"], pack["sha256"], jobs.tracker(job), job.cancel)
            job.stage = f"Unpacking {stage.lower()}"
            jobs.show(job)
            unpack(archive, folder(pack))
            archive.unlink()
        voice.restart()
        bus.emit("voice", status=status())
    return jobs.start("voice", "Voice pack", work)


def add_pack(key):
    parts = PACKS[key]["parts"]
    if not parts:
        raise VoiceError("This pack is part of ATLAS")
    if running("voice"):
        raise VoiceError("The voice pack is still being downloaded")
    if not status()["ready"]:
        raise VoiceError("Download the standard voices first")

    def archive(part):
        return paths.RUNTIME / "voice" / part["url"].rpartition("/")[2] if part.get("folder") else place(part)

    def work(job):
        runtime.ensure_speech(job)
        total, done = sum(part["size"] for part in parts), 0
        if shutil.disk_usage(paths.RUNTIME).free < total * 3:
            raise VoiceError("There is not enough free disk space for this voice pack")
        for part in parts:
            if not place(part).exists():
                job.stage = "Downloading voices"
                net.fetch(part["url"], archive(part), part["size"], part["sha256"], jobs.tracker(job, done, total), job.cancel)
                if part.get("folder"):
                    job.stage = "Unpacking voices"
                    jobs.show(job)
                    unpack(archive(part), place(part))
                    archive(part).unlink()
            done += part["size"]
        voice.restart()
        bus.emit("voice", status=status())

    def drop():
        for part in parts:
            Path(f"{archive(part)}.part").unlink(missing_ok=True)
    return jobs.start(f"voice:{key}", f"Voice pack {PACKS[key]['name']}", work, drop)


def remove_pack(key):
    if not PACKS[key]["parts"]:
        raise VoiceError("This pack is part of ATLAS")
    if running(f"voice:{key}"):
        raise VoiceError("Stop the download first")
    voice.restart()
    for part in PACKS[key]["parts"]:
        if part.get("folder"):
            shutil.rmtree(place(part), ignore_errors=True)
        else:
            place(part).unlink(missing_ok=True)
            if place(part).parent.name != "voice" and place(part).parent.is_dir() and not any(place(part).parent.iterdir()):
                place(part).parent.rmdir()
    jobs.items.pop(f"voice:{key}", None)
    bus.emit("voice", status=status())


def unpack(archive, target):
    fresh = target.with_name(target.name + ".new")
    shutil.rmtree(fresh, ignore_errors=True)
    fresh.mkdir(parents=True)
    if shutil.which("bzip2") and shutil.which("tar"):
        subprocess.run(["tar", "xjf", str(archive), "-C", str(fresh), "--no-same-owner"], check=True, timeout=600)
    else:
        runtime.extract(archive, fresh)
    inner = [item for item in fresh.iterdir() if item.is_dir()]
    ready = inner[0] if len(inner) == 1 else fresh
    shutil.rmtree(ready / "espeak-ng-data", ignore_errors=True)
    ready.replace(target)
    shutil.rmtree(fresh, ignore_errors=True)


class Worker:
    def __init__(self, threads):
        self.lock = threading.Lock()
        self.process = spawn(
            [sys.executable, "-B", str(paths.ROOT / "atlas" / "voice_worker.py"), str(runtime.speech_folder()), str(threads)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=open(paths.LOGS / "voice.log", "ab"), env=runtime.clean_environment(),
        )
        self.loaded = {}
        self.used = time.time()
        self.read()

    def read(self):
        head = self.process.stdout.read(8)
        if len(head) < 8:
            raise VoiceError("The voice service stopped")
        size, extra = struct.unpack("<II", head)
        return json.loads(self.process.stdout.read(size)), self.process.stdout.read(extra)

    def ask(self, head, body=b""):
        with self.lock:
            self.used = time.time()
            data = json.dumps(head).encode()
            try:
                self.process.stdin.write(struct.pack("<II", len(data), len(body)) + data + body)
                self.process.stdin.flush()
                answer, extra = self.read()
            except (OSError, ValueError) as error:
                raise VoiceError("The voice service stopped") from error
        if not answer.get("ok"):
            raise VoiceError(answer.get("error", "Voice problem"))
        return answer, extra

    def need(self, **parts):
        fresh = {key: value for key, value in parts.items() if self.loaded.get(key) != value}
        if fresh:
            self.ask({"do": "load", **parts})
            self.loaded.update(parts)

    def alive(self):
        return self.process.poll() is None

    def close(self):
        self.process.terminate()


def spoken(text):
    text = re.sub(r"```.*?(```|$)", " ", text, flags=re.S)
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"https?://(www\.)?([^/\s]+)\S*", r"\2", text)
    text = re.sub(r"[*_`#>|~]+", "", text)
    text = re.sub(r"^\s*[-•]\s+", "", text, flags=re.M)
    text = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def sentences(text, first=False):
    parts = []
    while True:
        match = re.search(r"[.!?…。！？]+[\"')\]]*(?=\s)|\n+|[。！？]", text)
        if match and re.search(r"(\b(Mr|Mrs|Ms|Dr|Prof|St|vs|etc|bzw|ca|Nr|z\.B|e\.g|i\.e)|\b\d+|\b[A-Z])\.$", text[:match.end()]):
            later = re.search(r"[.!?…]+[\"')\]]*(?=\s)|\n+", text[match.end():])
            match = None if not later else re.compile(r".{%d}" % (match.end() + later.end()), re.S).match(text)
        if not match and first and len(text) > 40:
            match = re.search(r"[,;:–](?=\s)", text[25:])
            if match:
                match = re.compile(r".{%d}" % (25 + match.end()), re.S).match(text)
        if not match:
            return parts, text
        piece = spoken(text[:match.end()])
        if piece:
            parts.append(piece)
        text = text[match.end():].lstrip()
        first = False


class Voice:
    def __init__(self):
        self.lock = threading.Lock()
        self.mouth = self.ear = None
        self.reader = None
        self.tongue = "en"

    def check(self):
        if not status()["ready"]:
            raise VoiceError("The voice pack is not installed yet")

    def get(self, name):
        self.check()
        with self.lock:
            worker = getattr(self, name)
            if not worker or not worker.alive():
                worker = Worker(max(2, min(6, hardware.static["cores"] - (0 if name == "mouth" else 2))))
                setattr(self, name, worker)
            return worker

    def restart(self):
        with self.lock:
            for name in ("mouth", "ear"):
                worker = getattr(self, name)
                if worker:
                    worker.close()
                setattr(self, name, None)

    def tick(self):
        with self.lock:
            for name in ("mouth", "ear"):
                worker = getattr(self, name)
                if worker and time.time() - worker.used > 900:
                    worker.close()
                    setattr(self, name, None)

    def speak(self, text, speaker="clara", speed=1.0):
        worker = self.get("mouth")
        self.tongue = language(text, self.tongue)
        item = chosen(speaker, self.tongue)
        speed = max(0.6, min(1.6, float(speed or 1))) * item["extra"].get("pace", 1)
        answer, audio = worker.ask({"do": "speak", "text": text, "model": recipe(item), "speaker": item["speaker"], "effect": item["extra"].get("effect", ""), "speed": speed, "language": self.tongue})
        return answer["rate"], audio

    def listen(self, audio, rate=16000):
        worker = self.get("ear")
        worker.need(listener=str(folder(EARS[ear()])))
        return worker.ask({"do": "listen", "rate": rate}, audio)[0]["text"]

    def warm(self, speaker, silence):
        self.speak("Hi.", speaker)
        self.get("ear").need(listener=str(folder(EARS[ear()])))
        self.get("ear").ask({"do": "load", "detector": str(paths.RUNTIME / "voice" / "silero_vad.onnx"), "silence": silence})

    def watch(self, audio):
        answer, part = self.get("ear").ask({"do": "watch"}, audio)
        return answer["speaking"], part if answer["ended"] else b""

    def reset(self):
        self.get("ear").ask({"do": "reset"})

    def transcribe_file(self, path):
        self.check()
        return self.transcribe(decode(path))

    def transcribe(self, audio):
        return " ".join(text for text in (self.listen(part) for part in portions(audio) if len(part) > 6400) if text).strip()

    def record(self, text, speaker, speed=1.0):
        audio, rate = b"", 44100
        for piece in split(text):
            rate, part = self.speak(piece, speaker, speed)
            audio += part + bytes(int(rate * 0.18) * 2)
        target = paths.MEDIA / f"voice-{time.time_ns()}.ogg"
        with tempfile.NamedTemporaryFile(suffix=".raw", dir=paths.MEDIA) as raw:
            raw.write(audio)
            raw.flush()
            subprocess.run(["gst-launch-1.0", "-q", "filesrc", f"location={raw.name}", "!", "rawaudioparse", "use-sink-caps=false", "format=pcm", "pcm-format=s16le", f"sample-rate={rate}", "num-channels=1", "!", "audioconvert", "!", "audioresample", "!", "audio/x-raw,rate=48000", "!", "opusenc", "bitrate=32000", "!", "oggmux", "!", "filesink", f"location={target}"], check=True, timeout=120, env=runtime.clean_environment())
        return target

    def read_aloud(self, text, speaker, speed=1.0, key=""):
        self.stop_reading()
        reader = self.reader = Aloud(self, text, speaker, speed, key)
        return reader

    def sample(self, speaker, speed=1.0):
        item = chosen(speaker, "en")
        if item["id"] == speaker and status()["ready"]:
            self.tongue = "en"
            return self.read_aloud(f"Hello, I am {item['name']}. This is how I sound.", speaker, speed, f"try:{speaker}")
        file = paths.ROOT / "assets" / "voices" / f"{speaker}.ogg"
        if not file.exists():
            self.check()
        self.stop_reading()
        self.reader = Aloud(self, "", speaker, speed, f"try:{speaker}", file)
        return self.reader

    def stop_reading(self):
        reader, self.reader = self.reader, None
        if reader:
            reader.stop()

    def frames(self, path, count=4):
        found = []
        with tempfile.TemporaryDirectory(dir=paths.MEDIA) as place:
            try:
                subprocess.run(["gst-launch-1.0", "-q", "uridecodebin", f"uri={Path(path).resolve().as_uri()}", "!", "videoconvert", "!", "videorate", "!", "video/x-raw,framerate=1/4", "!", "videoscale", "!", "jpegenc", "!", "multifilesink", f"location={place}/%05d.jpg", "max-files=40"], timeout=90, env=runtime.clean_environment(), capture_output=True)
            except subprocess.TimeoutExpired:
                pass
            shots = sorted(Path(place).glob("*.jpg"))
            for shot in shots[::max(1, len(shots) // count)][:count]:
                target = paths.MEDIA / f"frame-{time.time_ns()}.jpg"
                shot.replace(target)
                found.append(str(target))
        return found


def split(text):
    parts, rest = sentences(text + " ")
    rest = spoken(rest)
    return parts + ([rest] if rest else [])


def decode(path, rate=16000):
    result = subprocess.run(["gst-launch-1.0", "-q", "uridecodebin", f"uri={Path(path).resolve().as_uri()}", "!", "audioconvert", "!", "audioresample", "!", f"audio/x-raw,format=S16LE,rate={rate},channels=1", "!", "fdsink", "fd=1"], capture_output=True, timeout=300, env=runtime.clean_environment())
    if not result.stdout:
        raise VoiceError("This recording could not be decoded")
    return result.stdout


def shape(path, most=256):
    audio = decode(path)
    seconds = len(audio) / 32000
    count = max(1, min(most, int(seconds * 10)))
    size = max(2, len(audio) // count // 2 * 2)
    return seconds, [round(loudness(audio[place * size:(place + 1) * size]) * 255) for place in range(count)]


class Microphone:
    def __init__(self, target=None, chunk=512):
        self.size = chunk * 2
        self.process = spawn(sound.recorder(target), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=runtime.clean_environment())

    def read(self):
        data = self.process.stdout.read(self.size)
        if len(data) < self.size:
            raise VoiceError("The microphone stopped working")
        return data

    def close(self):
        self.process.terminate()


def portions(audio, most=24, rate=16000):
    second, start = rate * 2, 0
    while len(audio) - start > most * second:
        size = second // 5
        spots = range(start + (most - 8) * second, start + most * second - size, size)
        end = min(spots, key=lambda spot: loudness(audio[spot:spot + size])) + size // 2
        yield audio[start:end]
        start = end
    yield audio[start:]


def loudness(data):
    if not data:
        return 0.0
    values = memoryview(data).cast("h")[::4]
    return min(1.0, (sum(value * value for value in values) / max(1, len(values))) ** 0.5 / 6000)


class Player:
    def __init__(self, rate=44100, target=None):
        self.rate = rate
        self.step = int(rate * 0.02) * 2
        self.connect(target)
        self.lock = threading.Lock()
        self.pieces = []
        self.offset = 0
        self.paused = False
        self.open = True
        self.level = 0.0
        self.heard = []
        self.thread = threading.Thread(target=self.pump, daemon=True, name="player")
        self.thread.start()

    def connect(self, target):
        self.process = spawn(sound.player(self.rate, target), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=runtime.clean_environment())
        try:
            import fcntl
            fcntl.fcntl(self.process.stdin.fileno(), 1031, 4096)
        except (ImportError, OSError):
            pass

    def write(self, block, quiet):
        self.process.stdin.write(block)
        self.process.stdin.flush()

    def add(self, audio, text=""):
        with self.lock:
            self.pieces.append((audio, text))

    def busy(self):
        return bool(self.pieces)

    def clear(self):
        with self.lock:
            cut = ""
            if self.pieces:
                audio, text = self.pieces[0]
                share = self.offset / max(1, len(audio))
                names = text.split()
                cut = " ".join(names[:int(len(names) * share + 0.5)])
            left = bool(self.pieces)
            self.pieces, self.offset, self.paused = [], 0, False
            heard = " ".join(self.heard + ([cut] if cut else []))
            self.heard = []
        return heard, left

    def pump(self):
        clock = time.monotonic()
        silence = bytes(self.step)
        while self.open:
            block = silence
            with self.lock:
                if self.pieces and not self.paused:
                    audio, text = self.pieces[0]
                    block = audio[self.offset:self.offset + self.step]
                    self.offset += self.step
                    if self.offset >= len(audio):
                        self.pieces.pop(0)
                        self.offset = 0
                        if text:
                            self.heard.append(text)
                        block = block.ljust(self.step, b"\0")
            self.level = 0.0 if block is silence else loudness(block)
            try:
                self.write(block, block is silence)
            except OSError:
                self.open = False
                return
            clock += 0.02
            rest = clock - time.monotonic() - 0.06
            if rest > 0:
                time.sleep(rest)
            elif rest < -0.5:
                clock = time.monotonic()

    def close(self):
        self.open = False
        try:
            self.process.stdin.close()
        except OSError:
            pass
        self.process.terminate()


class Aloud:
    def __init__(self, service, text, speaker, speed, key, file=None):
        self.key = key
        self.file = file
        self.live = self.playing = True
        self.player = None
        self.service = service
        threading.Thread(target=self.body, args=(text, speaker, speed), daemon=True, name="aloud").start()

    def body(self, text, speaker, speed):
        bus.emit("aloud", key=self.key, playing=True)
        try:
            if self.file:
                self.player = Player(44100, sound.chosen("speaker"))
                self.player.add(decode(self.file, 44100) + bytes(8820), "sample")
            for piece in split(text):
                if not self.live:
                    break
                rate, audio = self.service.speak(piece, speaker, speed)
                if not self.live:
                    break
                if not self.player:
                    self.player = Player(rate, sound.chosen("speaker"))
                self.player.add(audio + bytes(int(rate * 0.15) * 2), piece)
                while self.live and len(self.player.pieces) > 2:
                    time.sleep(0.05)
            while self.live and self.player and self.player.busy():
                time.sleep(0.05)
            time.sleep(0.15 if self.live else 0)
        except VoiceError as error:
            bus.emit("toast", text=str(error), kind="error")
        finally:
            if self.player:
                self.player.close()
            self.playing = False
            bus.emit("aloud", key=self.key, playing=False)

    def stop(self):
        self.live = False
        if self.player:
            self.player.clear()


class Dictation:
    def __init__(self):
        self.source = None
        self.chunks = []

    def start(self):
        voice.check()
        if sound.can_list() and not sound.microphones():
            raise VoiceError("No microphone was found. Connect one and try again")
        self.stop(False)
        self.chunks = []
        self.source = Microphone(sound.chosen("microphone"))
        threading.Thread(target=self.body, args=(self.source,), daemon=True, name="dictation").start()

    def body(self, source):
        try:
            while self.source is source:
                data = source.read()
                self.chunks.append(data)
                if len(self.chunks) % 2 == 0:
                    bus.emit("mic", level=round(loudness(data), 3))
                if len(self.chunks) > 16000 / 512 * 300:
                    return
        except VoiceError as error:
            if self.source is source:
                bus.emit("toast", text=str(error), kind="error")

    def stop(self, use=True):
        source, self.source = self.source, None
        if not source:
            return ""
        source.close()
        audio = b"".join(self.chunks)
        self.chunks = []
        if not use or len(audio) < 9600:
            return ""
        return voice.transcribe(audio)


voice = Voice()
dictation = Dictation()
