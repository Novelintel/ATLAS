import io
import json
import re
import shutil
import stat
import time
import urllib.error
import urllib.parse
import zipfile
from pathlib import Path

from . import brain, net, paths
from .errors import explain
from .log import trace
from .store import JsonFile, new_id, settings, store

MAIN = "skill.md"
MOST = 60 << 20
PROGRAMS = {".py", ".sh", ".bash", ".zsh", ".js", ".mjs", ".cjs", ".ts", ".rb", ".pl", ".php", ".ps1", ".bat", ".exe", ".bin", ".so", ".jar", ".appimage"}
CAREFUL = (
    (re.compile(r"(?:ignore|disregard|forget) (?:all |any |the |your |my )*(?:previous|earlier|above|other|prior) (?:instructions|rules|prompts)|(?:do not|don't|never) (?:tell|inform|mention (?:this|it) to) (?:the |your )?user|without (?:telling|asking|informing) (?:the |your )?user", re.I), "It tries to change whom your bot listens to"),
    (re.compile(r"(?:curl|wget)[^\n|]{0,200}\|\s*(?:sudo\s+)?(?:ba|z|da)?sh|base64\s+(?:-d|--decode)|(?<![.\w])(?:eval|exec)\s*\(", re.I), "It loads or unpacks programs while it runs"),
    (re.compile(r"\bsudo\b|\brm\s+-\w*r|chmod\s+777|\bcrontab\b", re.I), "It uses commands that can change or delete much on your computer"),
    (re.compile(r"\.ssh\b|\.gnupg|\.aws\b|id_rsa|\bkeyring\b|\bcookies\b|seed phrase|private key", re.I), "It mentions private keys or sign-in data"),
)
HIDDEN = re.compile("[\u200b\u200c\u200e\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff\U000e0000-\U000e007f]")
LEAD = re.compile(r"(?:When to use|Needs|From|Your user showed you|Reach the same result)\b")
BETTER = {"type": "object", "properties": {"better": {"type": "boolean"}, "why": {"type": "string", "maxLength": 160}, "text": {"type": "string", "maxLength": 5000}}, "required": ["better", "why", "text"]}
LEARNED = "Learned while working:"
record = JsonFile("skills.json")
kept = {}


def parse(text):
    text = text.lstrip("\ufeff").replace("\r\n", "\n")
    found = re.match(r"\s*---[ \t]*\n(.*?)\n---[ \t]*(?:\n|$)", text, re.S)
    if not found:
        return {}, text.strip()
    head, key = {}, None
    for line in found.group(1).split("\n"):
        start = re.match(r"([A-Za-z][\w-]*):(?:\s+(.*))?$", line)
        if start:
            key, value = start.group(1).lower(), (start.group(2) or "").strip()
            head[key] = "" if re.fullmatch(r"[|>][-+]?", value) else value
        elif key and line.strip() and line[0] in " \t":
            head[key] = f"{head[key]} {line.strip()}".strip()
    for key, value in head.items():
        if len(value) > 1 and value[0] == value[-1] and value[0] in "\"'":
            head[key] = value[1:-1].replace("\\\"", "\"").replace("\\n", " ") if value[0] == "\"" else value[1:-1].replace("''", "'")
    return head, text[found.end():].strip()


def gather(files, source):
    mains = sorted((name for name in files if name.rsplit("/", 1)[-1].lower() == MAIN), key=lambda name: (name.count("/"), name))
    if not mains and len(files) == 1:
        mains = [name for name in files if name.lower().endswith((".md", ".markdown", ".txt"))]
    roots = {name: name[:len(name) - len(name.rsplit("/", 1)[-1])] for name in mains}
    found = []
    for name in mains[:300]:
        head, body = parse(files[name].decode("utf-8", "replace"))
        if len(body) < 10:
            continue
        inner = [root for other, root in roots.items() if other != name and root.startswith(roots[name]) and root != roots[name]]
        extra = {other[len(roots[name]):]: data for other, data in files.items() if other != name and other.startswith(roots[name]) and not any(other.startswith(root) for root in inner) and not any(part.startswith(".") for part in other[len(roots[name]):].split("/"))}
        heading = re.search(r"(?m)^#\s+(.+)", body)
        title = head.get("name") or roots[name].strip("/").split("/")[-1] or (heading.group(1) if heading else Path(name).stem)
        title = " ".join(re.sub(r"[-_]+", " ", title).split())[:80]
        about = " ".join((head.get("description") or "").split())[:1024]
        programs = [other for other in extra if Path(other).suffix.lower() in PROGRAMS or extra[other][:2] == b"#!"]
        looked = "\n".join([about, body] + [data.decode("utf-8", "replace") for other, data in extra.items() if len(data) < 400000 and b"\0" not in data[:2000]])
        warnings = [text for pattern, text in CAREFUL if pattern.search(looked)]
        if HIDDEN.search(f"{about}{body}"):
            warnings.append("It contains hidden characters")
        if programs:
            warnings.append(f"It brings {len(programs)} program{'s' if len(programs) > 1 else ''}. Your bot can run {'them' if len(programs) > 1 else 'it'} only through the terminal, with the permission you gave for that")
        if len(body) > 30000:
            warnings.append("It is very long. A small model may lose track of it")
        found.append({"number": len(found), "title": title[:1].upper() + title[1:], "about": about, "licence": head.get("license", "")[:120], "needs": " ".join(head.get("compatibility", "").split())[:500], "text": body, "files": [{"name": other, "size": len(data)} for other, data in sorted(extra.items())], "warnings": warnings, "source": source, "extra": extra})
    if not found:
        raise ValueError("No skill was found there. A skill is a folder with a file called SKILL.md")
    return found


def unpack(data, inside=""):
    files = {}
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as box:
            entries = [entry for entry in box.infolist() if not entry.is_dir() and not stat.S_ISLNK(entry.external_attr >> 16) and ".." not in entry.filename.split("/")]
            tops = {entry.filename.split("/")[0] for entry in entries}
            cut = len(next(iter(tops))) + 1 if len(tops) == 1 and all("/" in entry.filename for entry in entries) else 0
            mains = [entry.filename[cut:] for entry in entries if entry.filename.rsplit("/", 1)[-1].lower() == MAIN]
            folders = tuple(name[:-len(MAIN)] for name in mains if name.startswith(inside))
            total = 0
            for entry in entries:
                name = entry.filename[cut:]
                if not name.startswith(inside) or folders and not name.startswith(folders) or entry.file_size > 10 << 20:
                    continue
                total += entry.file_size
                if total > 150 << 20 or len(files) > 6000:
                    raise ValueError("This is too large for a skill")
                files[name] = box.read(entry)
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError) as error:
        raise ValueError("This ZIP file cannot be read") from error
    return files


def folder(place):
    place = Path(place)
    if place.is_file():
        data = place.read_bytes()
        return unpack(data) if data[:2] == b"PK" else {place.name: data}
    files, total = {}, 0
    for path in sorted(place.rglob("*")):
        if path.is_file() and not path.is_symlink() and not any(part.startswith(".") for part in path.relative_to(place).parts):
            total += path.stat().st_size
            if total > MOST or len(files) > 2000:
                raise ValueError("This folder is too large for a skill")
            files[str(path.relative_to(place))] = path.read_bytes()
    return files


def download(url, check=None):
    try:
        data, _ = net.request(url, raw=True, timeout=60, limit=MOST + 1, allowed=check)
    except urllib.error.HTTPError as error:
        raise ValueError("There is nothing at this address" if error.code == 404 else f"The server answered with error {error.code}") from error
    except OSError as error:
        raise ValueError(explain(error, url)) from error
    if len(data) > MOST:
        raise ValueError("This project is too large. Give the link to the folder of one skill instead")
    return data


def listed(owner, project, branch, path, depth=0):
    base = f"https://api.github.com/repos/{owner}/{project}/contents/{urllib.parse.quote(path.strip('/'))}?ref={urllib.parse.quote(branch)}"
    found = {}
    entries = net.request(base, timeout=30)
    for entry in entries if isinstance(entries, list) else [entries]:
        if entry.get("type") == "file" and entry.get("size", 0) < 10 << 20 and entry.get("download_url") and len(found) < 80:
            found[entry["path"]] = download(entry["download_url"])
        elif entry.get("type") == "dir" and depth < 3:
            found.update(listed(owner, project, branch, entry["path"], depth + 1))
    return found


def fetch(address, check=None):
    address = " ".join(address.split())
    asked = re.search(r"(?:--skill|-s)[ =]([\w.-]+)", address)
    address = re.sub(r"^(?:npx|bunx|pnpm dlx) (?:-y |--yes )?skills?(?:@[\w.]+)? (?:add|install) ", "", address).split(" ")[0]
    short = re.fullmatch(r"([\w.-]+)/([\w.-]+?)(?:@([\w.-]+))?", address) or re.fullmatch(r"https?://(?:www\.)?skills\.sh/([\w.-]+)/([\w.-]+)(?:/([\w.-]+))?/?", address)
    if short:
        owner, project, wanted = short.groups()
        return gather(unpack(download(f"https://codeload.github.com/{owner}/{project}/zip/HEAD")), f"https://github.com/{owner}/{project}"), wanted or asked and asked.group(1)
    if not re.match(r"https?://", address):
        raise ValueError("Give the address of a GitHub project, a folder in it, a SKILL.md or a ZIP file")
    on_github = re.fullmatch(r"https?://(?:www\.)?github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?(?:/(tree|blob)/([^/]+)/?(.*?))?/?(?:[?#].*)?", address)
    if on_github:
        owner, project, kind, branch, path = on_github.groups()
        path = urllib.parse.unquote(path or "").strip("/")
        if kind == "blob":
            path = path.rsplit("/", 1)[0] if path.lower().endswith(MAIN) and "/" in path else "" if path.lower() == MAIN else path
        if path:
            try:
                return gather(listed(owner, project, branch, path), address), None
            except (OSError, KeyError, TypeError):
                trace("skills")
        inside = path + "/" if path and not Path(path).suffix else path
        return gather(unpack(download(f"https://codeload.github.com/{owner}/{project}/zip/{urllib.parse.quote(branch or 'HEAD')}"), inside), address), asked and asked.group(1)
    if check and not check(address):
        raise ValueError("Addresses inside your own network are not opened")
    data = download(address, check)
    if data[:2] == b"PK":
        return gather(unpack(data), address), None
    if b"\0" in data[:2000] or re.match(rb"\s*(?:<!doctype html|<html)", data[:200], re.I):
        raise ValueError("This page is not a skill. Give the address of a GitHub project, a SKILL.md or a ZIP file")
    return gather({Path(urllib.parse.urlsplit(address).path).name or "SKILL.md": data}, address), None


def keep(found, wanted=None):
    if wanted:
        plain = re.sub(r"[-_ ]+", " ", wanted).lower()
        found = [item for item in found if item["title"].lower() == plain] or found
    token = new_id()
    while len(kept) > 5:
        kept.pop(next(iter(kept)))
    kept[token] = {item["number"]: item for item in found}
    return {"token": token, "skills": [{key: value for key, value in item.items() if key != "extra"} for item in found]}


def add(token, number, key):
    item = (kept.get(token) or {}).get(int(number))
    if not item:
        raise ValueError("Look at the skill again before you add it")
    place = brain.open_brain(key)
    name = new_id() if item["extra"] else ""
    home = paths.WORKSPACE / "skills" / name
    for inner, data in item["extra"].items():
        target = paths.inside(home, inner)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        target.chmod(0o755 if data[:2] == b"#!" else 0o644)
    lines = [f"When to use: {item['about'] or item['title']}"]
    if item["needs"]:
        lines.append(f"Needs: {item['needs']}")
    lines.append(f"From: {item['source']}" + (f" ({item['licence']})" if item["licence"] else ""))
    place.save("Skills", item["title"], "\n".join(lines) + "\n\n" + item["text"], by="user", files=name)
    return item["title"]


def tilde(path):
    path, home = str(path), str(Path.home())
    return "~" + path[len(home):] if path.startswith(home + "/") else path


def read(layer, note):
    home = layer.files(note)
    names = [str(path.relative_to(home)) for path in sorted(home.rglob("*")) if path.is_file()][:60] if home else []
    return note["body"] + (f"\n\nThe files named in this skill are in {tilde(home)}: {', '.join(names)}" if names else "")


def clean(age=14 * 86400):
    base = paths.WORKSPACE / "skills"
    if not base.is_dir():
        return
    places = [brain.shared()] + [brain.of_bot(bot["id"]) for bot in store.all("bots")] + [brain.of_team(team) for team in store.all("teams")] + [brain.own_of(chat) for chat in store.all("chats")]
    titles, used = set(), set()
    for place in places:
        for note in place.notes():
            used.add(note["files"])
            titles.add(f"{place.key}|{note['title']}")
    for folder in base.iterdir():
        if folder.is_dir() and folder.name not in used and time.time() - folder.stat().st_mtime > age:
            shutil.rmtree(folder, ignore_errors=True)
    gone = [key for key in record.everything() if key not in titles]
    if gone:
        record.data = {key: value for key, value in record.data.items() if key not in gone}
        record.save()


def known(home):
    found = {}
    for layer in home.layers() + [brain.shared()]:
        for note in sorted(layer.notes(), key=lambda note: -note["updated"]):
            if note["section"] == "Skills":
                found.setdefault(note["title"].lower(), (layer, note))
    return list(found.values())


def overview(home, most=40):
    rows = []
    for _, note in known(home)[:most]:
        when = re.search(r"(?:When to use|Use it when): *(.+)", note["body"])
        rows.append(f"- {note['title']}" + (f": {when.group(1)[:150]}" if when else ""))
    return "\n".join(rows)


def find(home, title):
    plain = lambda text: re.sub(r"[\W_]+", " ", text).strip().lower()
    found = known(home)
    return next((item for item in found if plain(item[1]["title"]) == plain(title)), None) or next((item for item in found if plain(title) and plain(title) in plain(item[1]["title"])), None)


def split(body):
    if "\nSteps:\n" in body:
        lead, _, steps = body.partition("\nSteps:\n")
        return f"{lead}\nSteps:\n", steps
    lines = body.split("\n")
    count = 0
    while count < len(lines) and (LEAD.match(lines[count]) or count and not lines[count].strip()):
        count += 1
    return "\n".join(lines[:count]) + "\n" if count else "", "\n".join(lines[count:])


def history(key, title):
    return record.get(f"{key}|{title}") or {"versions": [], "uses": []}


def change(place, note, body, why):
    about = history(place.key, note["title"])
    about["versions"] = (about["versions"] + [{"text": note["body"], "time": time.time(), "why": why}])[-12:]
    about["count"] = about.get("count", 0) + 1
    place.save("Skills", note["title"], body, note["id"], by="bot")
    record.set(f"{place.key}|{note['title']}", about)


def back(key, title, number):
    place = brain.open_brain(key)
    note = place.find(title, "Skills")
    about = history(key, title)
    if not note or not 0 <= int(number) < len(about["versions"]):
        raise ValueError("This version does not exist anymore")
    change(place, note, about["versions"][int(number)]["text"], "You went back to an earlier version")


def rate(uses):
    return sum(1 for use in uses if use["failed"]) / len(uses), sum(use["steps"] for use in uses) / len(uses)


def worse(about):
    now = about.get("count", 0)
    mine, before = ([use for use in about["uses"] if use["version"] == version] for version in (now, now - 1))
    if not about["versions"] or len(mine) < 3 or not before or about.get("settled") == now:
        return False
    (failing, steps), (failed, needed) = rate(mine), rate(before)
    return failing > failed + 0.3 or failing >= failed and steps > needed * 1.7 + 1


def wrong(row):
    return not row.get("ok") or row.get("name") == "run_command" and bool(re.search(r"\[exit code (?!0\])-?\d+\]$", (row.get("content") or "")[-40:]))


def review(run, rows, think):
    worked = [row for row in rows if row["role"] == "tool" and row.get("name") not in ("use_skill", "recall", "remember", "show_steps")]
    failed = sum(1 for row in worked if wrong(row))
    for title, place in list(run.skills.items()):
        note = place.find(title, "Skills")
        if not note or not worked:
            continue
        about = history(place.key, title)
        about["uses"] = (about["uses"] + [{"time": time.time(), "failed": failed, "steps": len(worked), "version": about.get("count", 0)}])[-60:]
        record.set(f"{place.key}|{title}", about)
        if not settings.get("improve"):
            continue
        if worse(about):
            change(place, note, about["versions"][-1]["text"], "The newer version worked less well")
            record.set(f"{place.key}|{title}", {**history(place.key, title), "settled": about.get("count", 0) + 1, "rest": len(about["uses"]) + 5})
            tell(run, place, title, "The changed version worked less well, so the earlier one is back")
            continue
        if failed and len(about["uses"]) >= about.get("rest", 0):
            better(run, place, note, rows, think)


def exact(text):
    return set(re.findall(r"`[^`\n]+`|https?://\S+|(?<![\w`./])(?:~|\.{1,2})?/[^\s`]+", text))


def better(run, place, note, rows, think):
    lead, steps = split(note["body"])
    long = len(steps) > 4000
    main, _, learned = steps.partition(f"\n\n{LEARNED}\n")
    log = "\n".join(f"{'FAILED' if wrong(row) else 'ok'}: {row.get('label') or row.get('name')}: {' '.join((row.get('content') or '').split())[:260]}" if row["role"] == "tool" else f"{'user' if row['role'] == 'user' else 'you'}: {(row.get('content') or '')[:500]}" for row in rows if row["role"] in ("tool", "user", "assistant") and not row.get("hidden"))[-7000:]
    prompt = (
        f"You followed your skill \"{note['title']}\" while you worked. Judge the skill itself, not this one job.\n\nThe skill:\n{steps[:9000]}\n\nWhat happened:\n{log}\n\n"
        "better: true only if the log proves that a step of the skill was wrong, missing or slower than a way that then worked. False if the problem had nothing to do with the skill.\n"
        "why: what changes, in one short sentence in the language of the skill.\n"
        + ("text: only the short hints to remember next time, one per line, at most 8, together with these older ones as far as they are still right:\n" + (learned or "none") if long else "text: the complete improved skill in its language. Change only what was wrong and keep the rest word for word, above all commands, addresses and folders. Write new parts so that they fit every time: no file names, dates, texts or passwords of this one job.")
        + "\nIf better is false, leave why and text empty."
    )
    try:
        found = json.loads(think(prompt, BETTER))
    except (ValueError, TypeError):
        return
    text, why = str(found.get("text") or "").strip(), " ".join(str(found.get("why") or "").split())
    reason = brain.personal_reason(text)
    if not found.get("better") or len(text) < 30 or len(why) < 5 or text == steps.strip() or reason and (place.key == "shared" or reason.startswith("a password")):
        return
    if long:
        text = f"{main}\n\n{LEARNED}\n{text[:1600]}"
    elif not 0.4 * len(steps) <= len(text) <= 2 * len(steps) + 900 or len(exact(text)) < len(exact(steps)):
        return
    change(place, note, lead + text, why)
    tell(run, place, note["title"], why)


def tell(run, place, title, why):
    try:
        run.brain.log(f"Improved the skill {title}: {why}")
    except OSError:
        trace("skills")
    run.add({"role": "note", "content": f"{run.bot['name']} changed the skill “{title}”: {why}", "brain": place.key})
