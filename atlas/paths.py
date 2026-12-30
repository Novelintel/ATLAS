import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UI = ROOT / "ui"
ASSETS = ROOT / "assets"

DATA = Path(os.environ.get("ATLAS_DATA") or Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "ATLAS")
MODELS = DATA / "models"
RUNTIME = DATA / "runtime"
BOTS = DATA / "bots"
SHARED_BRAIN = DATA / "shared-brain"
CHAT_BRAINS = DATA / "chat-brains"
GROUPS = DATA / "groups"
MEDIA = DATA / "media"
UPLOADS = DATA / "uploads"
LOGS = DATA / "logs"
PLUGINS = DATA / "plugins"
BACKUPS = DATA / "backups"
LABS = DATA / "labs"
WORKSPACE = DATA / "workspace"
SKIP = {".git", "node_modules", "__pycache__", ".cache", ".venv", "venv", ".local", "snap"}


def prepare():
    for folder in (DATA, MODELS, RUNTIME, BOTS, SHARED_BRAIN, CHAT_BRAINS, GROUPS, MEDIA, UPLOADS, LOGS, PLUGINS, BACKUPS, LABS, WORKSPACE):
        folder.mkdir(parents=True, exist_ok=True)
    os.chmod(DATA, 0o700)


def safe_name(text, fallback="item", limit=80):
    cleaned = re.sub(r"[^\w\-. ]+", "", str(text), flags=re.UNICODE).strip(" .")
    cleaned = re.sub(r"\s+", "-", cleaned)[:limit].strip("-.")
    return cleaned or fallback


def inside(base, *parts):
    base = Path(base).resolve()
    target = base.joinpath(*parts).resolve()
    if target != base and base not in target.parents:
        raise ValueError("Path leaves its folder")
    return target


def closed(path):
    real, private = Path(os.path.realpath(path)), Path(os.path.realpath(DATA))
    if real != private and private not in real.parents:
        return False
    return not any(Path(os.path.realpath(folder)) in (real, *real.parents) for folder in (MEDIA, UPLOADS, WORKSPACE))


def mentions_closed(text):
    data = str(DATA)
    short = data.removeprefix(str(Path.home()) + "/")
    return bool(re.search(rf"{re.escape(short)}(?!/(media|uploads|workspace)\b)(?=[/\s\"'*;|&)]|$)", text)) or any(mark in text for mark in ("chat-brains", "shared-brain", "secrets.json", "atlas.db", "library.db"))


def sensitive(target):
    home = str(Path.home())
    real = os.path.realpath(target)
    return any(real.startswith(home + mark) for mark in ("/.ssh", "/.gnupg", "/.aws", "/.config/gh", "/.netrc", "/.pki", "/.mozilla", "/.password-store")) or bool(re.search(r"(^|/)(\.env|id_rsa|id_ed25519|credentials|shadow)(\.|$)", real))


def thin(pattern, most):
    found = []
    for path in MEDIA.glob(pattern):
        try:
            found.append((path.stat().st_mtime, path))
        except OSError:
            continue
    for _, old in sorted(found)[:-most]:
        old.unlink(missing_ok=True)


def unique(path):
    path = Path(path)
    if not path.exists():
        return path
    for number in range(2, 10000):
        candidate = path.with_name(f"{path.stem}-{number}{path.suffix}")
        if not candidate.exists():
            return candidate
    raise FileExistsError(path)
