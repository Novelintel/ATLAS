import json
import os
import random
import re
import select
import shutil
import subprocess
import time
import urllib.parse

from . import net, paths, power, runtime
from .bus import bus
from .engine import engine
from .jobs import jobs
from .process import spawn
from .store import settings, store

HUB = "https://huggingface.co"
PACKS = {
    "z-image-turbo": {
        "kind": "image", "name": "Z-Image Turbo", "about": "Fast and detailed pictures, readable text. Works from about 6 GB of graphics memory.",
        "files": {"--diffusion-model": ("leejet/Z-Image-Turbo-GGUF", "z_image_turbo-Q4_K.gguf"), "--llm": ("unsloth/Qwen3-4B-GGUF", "Qwen3-4B-Q4_K_M.gguf"), "--vae": ("Comfy-Org/z_image_turbo", "split_files/vae/ae.safetensors")},
        "options": ["--steps", "8", "--cfg-scale", "1.0"], "size": 6_700_000_000,
    },
    "flux2-klein-4b": {
        "kind": "image", "name": "FLUX.2 klein", "about": "Quick, and the best choice for changing a picture you already have.",
        "files": {"--diffusion-model": ("unsloth/FLUX.2-klein-4B-GGUF", "flux-2-klein-4b-Q4_K_M.gguf"), "--llm": ("unsloth/Qwen3-4B-GGUF", "Qwen3-4B-Q4_K_M.gguf"), "--vae": ("Comfy-Org/flux2-klein-4B", "split_files/vae/flux2-vae.safetensors")},
        "options": ["--steps", "4", "--cfg-scale", "1.0"], "size": 5_430_000_000, "looks": True,
    },
    "dreamshaper-8": {
        "kind": "image", "name": "DreamShaper 8", "about": "Small, for computers with a weak graphics card. Simpler pictures, no readable text.",
        "files": {"--model": ("Lykon/dreamshaper-8-lcm", "DreamShaper8_LCM.safetensors")},
        "options": ["--steps", "8", "--cfg-scale", "1.5", "--sampling-method", "lcm", "--scheduler", "sgm_uniform"], "size": 2_130_000_000,
        "shapes": {"square": (640, 640), "wide": (768, 448), "tall": (448, 768)},
    },
    "dreamshaper-xl": {
        "kind": "image", "name": "DreamShaper XL Turbo", "about": "Paintings, fantasy and artistic styles.",
        "files": {"--model": ("Lykon/dreamshaper-xl-v2-turbo", "DreamShaperXL_Turbo_V2-SFW.safetensors")},
        "options": ["--steps", "8", "--cfg-scale", "2.0", "--sampling-method", "dpm++2m_sde", "--scheduler", "karras"], "size": 6_940_000_000,
        "shapes": {"square": (1024, 1024), "wide": (1216, 704), "tall": (704, 1216)},
    },
    "wan-1.3b": {
        "kind": "video", "name": "Wan 2.1 small", "about": "Short clips of a few seconds. Needs several minutes for each clip.",
        "files": {"--diffusion-model": ("Comfy-Org/Wan_2.1_ComfyUI_repackaged", "split_files/diffusion_models/wan2.1_t2v_1.3B_fp16.safetensors"), "--t5xxl": ("city96/umt5-xxl-encoder-gguf", "umt5-xxl-encoder-Q4_K_M.gguf"), "--vae": ("Comfy-Org/Wan_2.1_ComfyUI_repackaged", "split_files/vae/wan_2.1_vae.safetensors")},
        "options": ["--steps", "20", "--cfg-scale", "6.0", "--flow-shift", "3.0"], "size": 6_800_000_000,
    },
    "wan22-5b": {
        "kind": "video", "name": "Wan 2.2", "about": "Newer and bigger, with more detail. Needs several minutes for each clip.",
        "files": {"--diffusion-model": ("QuantStack/Wan2.2-TI2V-5B-GGUF", "Wan2.2-TI2V-5B-Q4_K_M.gguf"), "--t5xxl": ("city96/umt5-xxl-encoder-gguf", "umt5-xxl-encoder-Q4_K_M.gguf"), "--vae": ("QuantStack/Wan2.2-TI2V-5B-GGUF", "VAE/Wan2.2_VAE.safetensors")},
        "options": ["--steps", "20", "--cfg-scale", "5.0", "--flow-shift", "3.0"], "size": 8_500_000_000, "fps": 24,
    },
}
SHAPES = {"square": (1024, 1024), "wide": (1280, 720), "tall": (720, 1280)}


def folder(key):
    return paths.MODELS / f"studio-{key}"


def ready(key):
    return bool(key) and (folder(key) / "ready").exists()


def use(key):
    if key not in PACKS or not ready(key):
        raise ValueError("Download this model first")
    settings.set(f"{PACKS[key]['kind']}_model", key)
    bus.emit("models")


def shared(key, name, size):
    for other in PACKS:
        found = folder(other) / name
        if other != key and ready(other) and found.is_file() and found.stat().st_size == size:
            return found
    return None


def active(kind):
    chosen = settings.get(f"{kind}_model")
    if ready(chosen):
        return chosen
    return next((key for key, pack in PACKS.items() if pack["kind"] == kind and ready(key)), "")


def view():
    return [{"id": key, "kind": pack["kind"], "name": pack["name"], "about": pack["about"], "size": pack["size"], "ready": ready(key), "active": active(pack["kind"]) == key} for key, pack in PACKS.items()]


def install(key):
    return jobs.start(f"studio:{key}", PACKS[key]["name"], fetcher(key), lambda: remove(key), {"studio": True})


def current(key):
    wanted = []
    for repo, name in PACKS[key]["files"].values():
        info = net.request(f"{HUB}/api/models/{repo}?blobs=true")
        entry = next((item for item in info["siblings"] if item["rfilename"] == name), None)
        if not entry:
            raise ValueError("A file of this pack no longer exists on Hugging Face")
        wanted.append((repo, name, entry["size"], (entry.get("lfs") or {}).get("sha256", "")))
    return wanted


def fetcher(key):
    pack = PACKS[key]

    def work(job):
        runtime.ensure_diffusion(job)
        place = folder(key)
        place.mkdir(parents=True, exist_ok=True)
        wanted = current(key)
        for _, name, size, _ in wanted:
            target = place / name.split("/")[-1]
            twin = None if target.exists() else shared(key, target.name, size)
            if twin:
                try:
                    os.link(twin, target)
                except OSError:
                    pass
        total = sum(item[2] for item in wanted)
        if sum(net.missing(place / item[1].split("/")[-1], item[2]) for item in wanted) * 1.02 > shutil.disk_usage(paths.MODELS).free:
            raise ValueError("Not enough disk space")
        done = 0
        job.stage = pack["name"]
        for repo, name, size, digest in wanted:
            target = place / name.split("/")[-1]
            if not (target.exists() and target.stat().st_size == size):
                net.fetch(f"{HUB}/{repo}/resolve/main/{urllib.parse.quote(name)}", target, size, digest, jobs.tracker(job, done, total), job.cancel)
            done += size
        (place / "ready").write_text(json.dumps({"time": time.time()}))
        settings.set(f"{pack['kind']}_model", key)
        bus.emit("models")
    return work


def remove(key):
    if key in PACKS and folder(key).is_dir():
        shutil.rmtree(folder(key))
        bus.emit("models")


def create(kind, prompt, cancel, shape="square", source="", seconds=2, tell=None):
    key = active(kind)
    if not key:
        raise ValueError(f"No model for {'videos' if kind == 'video' else 'images'} is installed. Your user can add one under Models, Studio")
    engine_info = runtime.diffusion_installed()
    if not engine_info:
        raise ValueError("The image engine is missing. Install the studio model again")
    pack = PACKS[key]
    sizes = pack.get("shapes") or SHAPES
    width, height = sizes.get(shape, sizes["square"])
    if kind == "video":
        width, height = {"square": (480, 480), "wide": (832, 480), "tall": (480, 832)}.get(shape, (832, 480))
    name = f"{paths.safe_name(' '.join(prompt.split()[:6]), kind, 48)}-{time.strftime('%H%M%S')}"
    target = paths.unique(paths.MEDIA / f"{name}.{'webm' if kind == 'video' else 'png'}")
    command = [str(engine_info["binary"])]
    if kind == "video":
        rate = pack.get("fps", 16)
        command += ["-M", "vid_gen", "--video-frames", str(max(17, min(5 * rate + 1, int(seconds) * rate + 1))), "--fps", str(rate)]
    for option, (_, file) in pack["files"].items():
        command += [option, str(folder(key) / file.split("/")[-1])]
    command += pack["options"] + ["-p", prompt, "-W", str(width), "-H", str(height), "-s", str(random.randint(1, 2 ** 31)), "-o", str(target), "--flash-attn", "on", "--vae-tiling"]
    if source:
        command += ["-r", source] if pack.get("looks") else ["-i", source, "--strength", "0.6"]
    engine.borrow(cancel)
    output = ""
    started, work = time.time(), power.meter.start()
    try:
        process = spawn(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=runtime.clean_environment(engine_info["libraries"]), start_new_session=True)
        while process.poll() is None:
            if cancel.is_set():
                process.terminate()
                process.wait(10)
                cancel.check()
            if select.select([process.stdout], [], [], 0.3)[0]:
                piece = os.read(process.stdout.fileno(), 8192).decode("utf-8", "replace")
                output = (output + piece)[-6000:]
                total = pack["options"][1]
                steps = re.findall(rf"(\d+)/{total} - ", output)
                if steps and tell:
                    tell(f"step {steps[-1]} of {total}")
        output += process.stdout.read().decode("utf-8", "replace")
    finally:
        engine.give_back()
        store.count("energy", pack["name"], power.meter.stop(work))
        store.count("seconds", pack["name"], time.time() - started)
    (paths.LOGS / "studio.log").write_text(output)
    if not target.exists() and kind == "video":
        target = next(iter(sorted(paths.MEDIA.glob(f"{name}*"))), target)
    if not target.exists():
        reason = "Not enough graphics memory" if re.search(r"out of memory|failed to alloc", output, re.I) else (re.findall(r"\[ERROR\][^\n]*", output) or ["Unknown problem"])[-1][:200]
        raise ValueError(f"The {kind} could not be created: {reason}")
    return target
