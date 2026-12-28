import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import zipfile

from . import net, paths
from .bus import bus
from .hardware import hardware
from .jobs import jobs
from .log import log

LLAMA = ("ggml-org/llama.cpp", "b13713")
REPEATS = 13713
DIFFUSION = ("leejet/stable-diffusion.cpp", "master-1307-0a45f1e")
SPEECH_VERSION = "2.0.4"
SHIELD_VERSION = "0.2.1"


def release(repo, tag=None):
    end = f"tags/{tag}" if tag else "latest"
    return net.request(f"https://api.github.com/repos/{repo}/releases/{end}")


def unpack(archive, folder):
    fresh = folder.with_name(folder.name + ".new")
    shutil.rmtree(fresh, ignore_errors=True)
    fresh.mkdir(parents=True)
    if str(archive).endswith((".zip", ".whl")):
        with zipfile.ZipFile(archive) as box:
            for entry in box.infolist():
                paths.inside(fresh, entry.filename)
            box.extractall(fresh)
            for entry in box.infolist():
                mode = entry.external_attr >> 16
                if mode & 0o111 and not entry.is_dir():
                    os.chmod(fresh / entry.filename, 0o755)
    else:
        extract(archive, fresh)
    shutil.rmtree(folder, ignore_errors=True)
    fresh.replace(folder)
    return folder


def extract(archive, folder):
    with tarfile.open(archive) as box:
        if hasattr(tarfile, "data_filter"):
            box.extractall(folder, filter="data")
        else:
            careful(box, folder)


def careful(box, folder):
    for entry in box.getmembers():
        place = paths.inside(folder, entry.name)
        if entry.issym() or entry.islnk():
            paths.inside(folder, str((place.parent if entry.issym() else folder) / entry.linkname))
        elif not (entry.isfile() or entry.isdir()):
            raise ValueError("The archive contains something unexpected")
        entry.uid, entry.gid, entry.uname, entry.gname = os.getuid(), os.getgid(), "", ""
        entry.mode = entry.mode & 0o755 | 0o600 | (0o100 if entry.isdir() else 0)
    box.extractall(folder)


def download(asset, job, folder):
    archive = paths.RUNTIME / asset["name"]
    digest = (asset.get("digest") or "").removeprefix("sha256:")
    net.fetch(asset["browser_download_url"], archive, asset.get("size", 0), digest, jobs.tracker(job), job.cancel)
    job.stage = "Unpacking"
    jobs.show(job)
    try:
        return unpack(archive, folder)
    finally:
        archive.unlink(missing_ok=True)


def find(folder, name):
    for found in folder.rglob(name):
        if found.is_file():
            return found
    return None


def libraries(folder):
    return ":".join(sorted({str(item.parent) for item in folder.rglob("*.so*")}))


def clean_environment(extra_libraries=""):
    env = {key: value for key, value in os.environ.items() if not key.startswith(("SNAP", "GTK_PATH", "PYTHON", "PULSE_SINK"))}
    if extra_libraries:
        env["LD_LIBRARY_PATH"] = extra_libraries
    return env


def flavours():
    arm = platform.machine() in ("aarch64", "arm64")
    if arm:
        return ["vulkan", "cpu"]
    order = []
    cuda = hardware.nvidia.cuda()
    if cuda >= 13.5:
        order.append("cuda-13.5")
    elif cuda >= 12.8:
        order.append("cuda-12.8")
    if hardware.gpus():
        order.append("vulkan")
    return order + ["cpu"]


def llama_folder(flavour):
    return paths.RUNTIME / f"llama-{flavour}"


def llama_installed():
    for flavour in flavours():
        folder = llama_folder(flavour)
        if (folder / "ready.json").exists():
            binary = find(folder, "llama-server")
            if binary:
                return {"flavour": flavour, "binary": binary, "libraries": libraries(folder), **json.loads((folder / "ready.json").read_text())}
    return None


missing = set()


def probe(folder, flavour):
    binary = find(folder, "llama-server")
    if not binary:
        return False
    try:
        result = subprocess.run([str(binary), "--list-devices"], capture_output=True, text=True, timeout=40, env=clean_environment(libraries(folder)))
    except (OSError, subprocess.SubprocessError) as error:
        log("runtime", f"{flavour}: {error}")
        return False
    text = result.stdout + result.stderr
    if result.returncode != 0:
        log("runtime", f"{flavour}: {text[-400:]}")
        lost = re.search(r"loading shared libraries: (\S+?):", text)
        if lost:
            missing.add(lost.group(1))
        return False
    return flavour == "cpu" or "MiB" in text


def install_llama(job, latest=None):
    machine = "arm64" if platform.machine() in ("aarch64", "arm64") else "x64"
    info = release(LLAMA[0], newest() if latest else LLAMA[1])
    tag = info["tag_name"]
    current = llama_installed()
    patterns = {
        "cuda-13.5": rf"^llama-.+-bin-ubuntu-cuda-13\.5-{machine}\.tar\.gz$",
        "cuda-12.8": rf"^llama-.+-bin-ubuntu-cuda-12\.8-{machine}\.tar\.gz$",
        "vulkan": rf"^llama-.+-bin-ubuntu-vulkan-{machine}\.tar\.gz$",
        "cpu": rf"^llama-.+-bin-ubuntu-{machine}\.tar\.gz$",
    }
    fresh = paths.RUNTIME / "next"
    missing.clear()
    ready_made = platform.libc_ver()[0] == "glibc" and platform.machine() in ("x86_64", "aarch64", "arm64")
    for flavour in flavours() if ready_made else ():
        asset = next((item for item in info["assets"] if re.match(patterns[flavour], item["name"])), None)
        if asset:
            job.stage = f"Engine ({flavour})"
            download(asset, job, fresh)
            helper = next((item for item in info["assets"] if item["name"].startswith("cudart-") and flavour in item["name"] and machine in item["name"]), None) if flavour.startswith("cuda") else None
            if helper:
                job.stage = "NVIDIA libraries"
                download(helper, job, paths.RUNTIME / "cudart").replace(fresh / "cudart")
            if probe(fresh, flavour):
                return adopt(fresh, flavour, tag, latest is not None and bool(current))
            shutil.rmtree(fresh, ignore_errors=True)
        if current and current["flavour"] == flavour:
            raise RuntimeError("The new engine does not run on this computer. The installed one stays")
    build_llama(job, info, tag, fresh, bool(current))


def adopt(fresh, flavour, tag, hold=False):
    from .engine import Cancel, engine
    (fresh / "ready.json").write_text(json.dumps({"tag": tag}))
    if hold:
        engine.borrow(Cancel())
    try:
        folder = llama_folder(flavour)
        old = folder.with_name("old-" + folder.name)
        shutil.rmtree(old, ignore_errors=True)
        if folder.exists():
            folder.replace(old)
        fresh.replace(folder)
        shutil.rmtree(old, ignore_errors=True)
        for other in paths.RUNTIME.glob("llama-*"):
            if other != folder:
                shutil.rmtree(other, ignore_errors=True)
    finally:
        if hold:
            engine.give_back()


def build_llama(job, info, tag, fresh, hold):
    compiler = shutil.which("c++") or shutil.which("g++") or shutil.which("clang++")
    if not (shutil.which("cmake") and compiler and (shutil.which("make") or shutil.which("ninja"))):
        if missing:
            raise RuntimeError(f"The engine needs {' and '.join(sorted(missing))}, which is not installed. Install the package that contains it, then try again. Running install.sh again helps with most systems")
        raise RuntimeError("No ready-made engine runs on this system, so ATLAS has to build it once. Install cmake, make and a C++ compiler with your package manager and try again. You can also connect another engine such as Ollama under Add another way")
    job.stage = "Engine source"
    source = download({"name": "llama-source.tar.gz", "browser_download_url": f"https://github.com/{LLAMA[0]}/archive/refs/tags/{tag}.tar.gz"}, job, paths.RUNTIME / "source")
    root = next(path for path in source.iterdir() if path.is_dir())
    vulkan = bool(shutil.which("glslc") and hardware.gpus() and any(os.path.exists(f"{place}/include/vulkan/vulkan.h") for place in ("/usr", "/usr/local")))
    job.stage, job.size, job.speed = "Building the engine, this takes some minutes", 0, 0
    jobs.show(job)
    place = source / "build"
    options = ["-DCMAKE_BUILD_TYPE=Release", "-DBUILD_SHARED_LIBS=OFF", "-DLLAMA_BUILD_TESTS=OFF", "-DLLAMA_BUILD_EXAMPLES=OFF", "-DLLAMA_BUILD_UI=OFF", "-DLLAMA_USE_PREBUILT_UI=OFF", "-DLLAMA_CURL=OFF", "-DLLAMA_OPENSSL=OFF", f"-DGGML_VULKAN={'ON' if vulkan else 'OFF'}"]
    with open(paths.LOGS / "build.log", "wb") as output:
        for command in (["cmake", "-S", str(root), "-B", str(place), *options], ["cmake", "--build", str(place), "--target", "llama-server", "-j", str(max(1, min((os.cpu_count() or 2) - 1, hardware.memory()["free"] // (1 << 30))))]):
            process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT, env=clean_environment(), start_new_session=True)
            while process.poll() is None:
                if job.cancel.wait(0.3):
                    os.killpg(process.pid, signal.SIGTERM)
                    process.wait()
                    raise net.Cancelled()
            if process.returncode:
                raise RuntimeError("The engine could not be built. The file build.log in the log folder shows why")
    shutil.rmtree(fresh, ignore_errors=True)
    fresh.mkdir(parents=True)
    shutil.copy2(find(place, "llama-server"), fresh / "llama-server")
    shutil.rmtree(source, ignore_errors=True)
    flavour = "vulkan" if vulkan and probe(fresh, "vulkan") else "cpu"
    if flavour == "cpu" and not probe(fresh, "cpu"):
        raise RuntimeError("The engine was built but does not start on this computer")
    adopt(fresh, flavour, tag, hold)


def newest():
    info = release(LLAMA[0])
    note = next((item for item in info["assets"] if item["name"] == "nightly-tag.txt"), None)
    if note:
        text, _ = net.request(note["browser_download_url"], raw=True, timeout=20)
        found = re.search(r"\bb\d+\b", text if isinstance(text, str) else text.decode("utf-8", "replace"))
        if found:
            return found.group()
    return info["tag_name"] if build(info["tag_name"]) else LLAMA[1]


def build(tag):
    found = re.fullmatch(r"b(\d+)", tag or "")
    return int(found.group(1)) if found else 0


def engine_view():
    from .store import settings
    current = llama_installed()
    latest = settings.get("engine_latest") or ""
    return {"tag": current["tag"], "changed": current["tag"] != LLAMA[1], "flavour": current["flavour"], "latest": latest, "new": build(latest) > build(current["tag"])} if current else None


def renew_engine(latest=True):
    def work(job):
        install_llama(job, bool(latest))
        bus.emit("models")
    return jobs.start("engine", "Engine", work)


def ensure_llama(job):
    if not llama_installed():
        install_llama(job)


def diffusion_installed():
    folder = paths.RUNTIME / "diffusion"
    binary = find(folder, "sd-cli") or find(folder, "sd") if folder.exists() else None
    return {"binary": binary, "libraries": libraries(folder)} if binary else None


def diffusion_version():
    current = diffusion_installed()
    if not current:
        return ""
    note = paths.RUNTIME / "diffusion" / "version"
    try:
        return note.read_text("utf-8").strip()
    except OSError:
        pass
    try:
        result = subprocess.run([str(current["binary"]), "--version"], capture_output=True, text=True, timeout=20, env=clean_environment(current["libraries"]))
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    commit = DIFFUSION[1].rsplit("-", 1)[-1]
    version = DIFFUSION[1] if commit in result.stdout + result.stderr else "unknown"
    note.write_text(version, "utf-8")
    return version


def ensure_diffusion(job, renew=False):
    if diffusion_installed() and not (renew and diffusion_version() != DIFFUSION[1]):
        return
    info = release(*DIFFUSION)
    assets = [item for item in info["assets"] if "Linux" in item["name"] and "x86_64" in item["name"]]
    wanted = [item for item in assets if "vulkan" in item["name"]] if hardware.gpus() else []
    wanted += [item for item in assets if item["name"].endswith("x86_64.zip")]
    if not wanted:
        raise RuntimeError("Image generation is not available for this processor yet")
    job.stage = "Image engine"
    download(wanted[0], job, paths.RUNTIME / "diffusion")
    binary = diffusion_installed()["binary"]
    os.chmod(binary, 0o755)
    (paths.RUNTIME / "diffusion" / "version").write_text(DIFFUSION[1], "utf-8")


def speech_folder():
    return paths.RUNTIME / f"speech-py{sys.version_info[0]}{sys.version_info[1]}"


def speech_ready():
    return (speech_folder() / "ready").exists()


def speech_version():
    try:
        return (speech_folder() / "ready").read_text("utf-8").strip() or "unknown"
    except OSError:
        return ""


def _wheel(package, version=None):
    info = net.request(f"https://pypi.org/pypi/{package}/{version}/json" if version else f"https://pypi.org/pypi/{package}/json")
    tag = f"cp{sys.version_info[0]}{sys.version_info[1]}"
    machine = platform.machine()
    older = {} if version else {name: files for name, files in info["releases"].items() if re.fullmatch(r"[\d.]+", name)}
    for files in [info["urls"], *(older[name] for name in sorted(older, key=lambda name: [int(part) for part in name.strip(".").split(".")], reverse=True))]:
        for item in files:
            name = item["filename"]
            if name.endswith(".whl") and not item.get("yanked") and "manylinux" in name and machine in name and (f"-{tag}-{tag}-" in name or "-py3-none-" in name):
                return item
    raise RuntimeError(f"{package} is not available for Python {sys.version_info[0]}.{sys.version_info[1]}")


def ensure_speech(job):
    if speech_version() == SPEECH_VERSION:
        return
    if platform.libc_ver()[0] != "glibc":
        raise RuntimeError("Voice needs a system with glibc. This one uses another C library, so dictation and calls are not available here")
    _place(job, "Speech engine", speech_folder(), (("sherpa-onnx", SPEECH_VERSION), ("sherpa-onnx-core", SPEECH_VERSION), ("numpy", None)), "numpy, sherpa_onnx")


def shield_folder():
    return paths.RUNTIME / f"shield-py{sys.version_info[0]}{sys.version_info[1]}"


def shield_ready():
    return (shield_folder() / "ready").exists()


def ensure_shield(job):
    if not shield_ready():
        _place(job, "Encryption for calls", shield_folder(), (("davey", SHIELD_VERSION),), "davey")


def _place(job, stage, folder, packages, names):
    fresh = folder.with_name(folder.name + ".new")
    shutil.rmtree(fresh, ignore_errors=True)
    fresh.mkdir(parents=True)
    for package, version in packages:
        item = _wheel(package, version)
        job.stage = stage
        target = paths.RUNTIME / item["filename"]
        net.fetch(item["url"], target, item["size"], item["digests"]["sha256"], jobs.tracker(job), job.cancel)
        with zipfile.ZipFile(target) as box:
            for entry in box.infolist():
                paths.inside(fresh, entry.filename)
            box.extractall(fresh)
        target.unlink()
    trial = subprocess.run([sys.executable, "-B", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import " + names, str(fresh)], capture_output=True, text=True, timeout=120, env=clean_environment())
    if trial.returncode:
        log("runtime", f"{names}: {trial.stderr[-600:]}")
        shutil.rmtree(fresh, ignore_errors=True)
        raise RuntimeError(f"The part “{stage}” does not run on this computer. The log shows why")
    (fresh / "ready").write_text(packages[0][1])
    shutil.rmtree(folder, ignore_errors=True)
    fresh.replace(folder)
