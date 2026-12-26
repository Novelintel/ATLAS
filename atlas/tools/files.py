import fnmatch
import os
import re
import subprocess
import time
from pathlib import Path

from .. import documents, paths
from ..permissions import Denied, require
from . import number, tool

SKIP = {".git", "node_modules", "__pycache__", ".cache", ".venv", "venv", ".local", "snap"}


def locate(run, path):
    path = os.path.expandvars(str(path).strip().strip("\"'"))
    target = Path(path).expanduser()
    if not target.is_absolute():
        target = Path(run.cwd) / target
    target = Path(os.path.normpath(target))
    guard(target)
    return target


def guard(target):
    real = Path(os.path.realpath(target))
    if paths.closed(real):
        raise Denied("This belongs to ATLAS and is private. Use remember, recall and forget for your own notes")
    return real


def sensitive(target):
    home = str(Path.home())
    real = os.path.realpath(target)
    return any(real.startswith(home + mark) for mark in ("/.ssh", "/.gnupg", "/.aws", "/.config/gh", "/.netrc", "/.pki", "/.mozilla", "/.password-store")) or bool(re.search(r"(^|/)(\.env|id_rsa|id_ed25519|credentials|shadow)(\.|$)", real))


def short(path):
    home = str(Path.home())
    path = str(path)
    return "~" + path[len(home):] if path.startswith(home + "/") else path


@tool("list_files", "List a folder.", {"path": "Folder, for example ~/Documents"}, "files_read", lambda a: f"looking through {short(a.get('path', ''))}")
def list_files(run, path):
    folder = locate(run, path)
    require(run, "files_read", f"Look into {short(folder)}")
    if not folder.is_dir():
        raise ValueError(f"{short(folder)} is not a folder")
    entries = sorted(folder.iterdir(), key=lambda item: (item.is_file(), item.name.lower()))
    lines = []
    for item in entries[:300]:
        try:
            info = item.stat()
            lines.append(f"{item.name}/" if item.is_dir() else f"{item.name}  {info.st_size} bytes  {time.strftime('%Y-%m-%d %H:%M', time.localtime(info.st_mtime))}")
        except OSError:
            lines.append(item.name)
    if len(entries) > 300:
        lines.append(f"and {len(entries) - 300} more")
    return f"{folder}\n" + ("\n".join(lines) or "The folder is empty")


@tool("read_file", "Read a text file, PDF, Word, Excel, PowerPoint or look at an image.", {"path": "File path", "start?": number("First line, default 1", 1), "lines?": number("How many lines, default 400", 1, 2000)}, "files_read", lambda a: f"reading {short(a.get('path', ''))}")
def read_file(run, path, start=1, lines=400):
    target = locate(run, path)
    require(run, "files_read", f"Read {short(target)}", forced=sensitive(target))
    if target.is_dir():
        return list_files(run, str(target))
    if not target.is_file():
        near = [item.name for item in target.parent.iterdir()][:40] if target.parent.is_dir() else []
        raise ValueError(f"{short(target)} does not exist." + (f" Files there: {', '.join(near)}" if near else ""))
    if documents.is_image(target):
        return {"text": f"Image {target.name}", "images": [str(target)]}
    rows = documents.extract(target).splitlines()
    start = max(1, int(start))
    part = rows[start - 1:start - 1 + int(lines)]
    note = f"\n[{len(rows)} lines in total, continue with start={start + len(part)}]" if start - 1 + len(part) < len(rows) else ""
    return "\n".join(part) + note if part else "The file is empty"


@tool("write_file", "Create a file or replace all of its content.", {"path": "File path", "content": "Complete new content", "append?": {"type": "boolean", "description": "Add to the end instead of replacing"}}, "files_write", lambda a: f"writing {short(a.get('path', ''))}")
def write_file(run, path, content="", append=False):
    target = locate(run, path)
    require(run, "files_write", f"{'Add to' if append else 'Write'} {short(target)}", content, forced=sensitive(target))
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_dir():
        raise ValueError(f"{short(target)} is a folder")
    text = str(content)
    if append:
        with open(target, "a", encoding="utf-8") as handle:
            handle.write(text)
    else:
        temporary = target.with_name(target.name + ".atlas-part")
        temporary.write_text(text, "utf-8")
        if target.exists():
            os.chmod(temporary, target.stat().st_mode & 0o777)
        os.replace(temporary, os.path.realpath(target))
    run.produced(target)
    return f"Saved {target} ({len(text)} characters)"


@tool("edit_file", "Replace one exact passage inside a file.", {"path": "File path", "old": "Exact existing text, must appear once", "new": "New text"}, "files_write", lambda a: f"editing {short(a.get('path', ''))}")
def edit_file(run, path, old, new=""):
    target = locate(run, path)
    text = target.read_text("utf-8")
    count = text.count(old)
    if count != 1:
        raise ValueError("The old text was not found. Read the file and copy it exactly" if not count else f"The old text appears {count} times. Give a longer passage")
    require(run, "files_write", f"Change {short(target)}", f"- {old}\n+ {new}", forced=sensitive(target))
    target.write_text(text.replace(old, new), "utf-8")
    run.produced(target)
    return f"Changed {target}"


@tool("find_files", "Find files by name or by text inside them.", {"folder": "Where to search", "name?": "Name pattern like *.pdf", "text?": "Text inside the files"}, "files_read", lambda a: f"searching {short(a.get('folder', ''))}")
def find_files(run, folder, name="", text=""):
    base = locate(run, folder)
    require(run, "files_read", f"Search in {short(base)}")
    found = []
    limit = time.time() + 25
    pattern = name if any(mark in name for mark in "*?[") else f"*{name}*" if name else "*"
    for root, folders, names in os.walk(base):
        run.cancel.check()
        folders[:] = [item for item in folders if item not in SKIP and not item.startswith(".") and not paths.closed(os.path.join(root, item))]
        for item in names:
            if not fnmatch.fnmatch(item.lower(), pattern.lower()):
                continue
            path = os.path.join(root, item)
            if text:
                try:
                    if os.path.getsize(path) > 3_000_000 or sensitive(path):
                        continue
                    with open(path, encoding="utf-8", errors="ignore") as handle:
                        for row, line in enumerate(handle, 1):
                            if text.lower() in line.lower():
                                found.append(f"{path}:{row}: {line.strip()[:160]}")
                                break
                except OSError:
                    continue
            else:
                found.append(path)
            if len(found) >= 120:
                return "\n".join(found) + "\nMore results exist. Search more precisely"
        if time.time() > limit:
            return "\n".join(found) + "\nStopped after 25 seconds"
    return "\n".join(found) or "Nothing found"


@tool("delete_file", "Move a file or folder to the trash.", {"path": "Path"}, "files_delete", lambda a: f"deleting {short(a.get('path', ''))}")
def delete_file(run, path):
    target = locate(run, path)
    if not target.exists():
        raise ValueError(f"{short(target)} does not exist")
    if target in (Path.home(), Path("/")) or Path.home().is_relative_to(target):
        raise Denied("This folder is protected")
    require(run, "files_delete", f"Move {short(target)} to the trash")
    result = subprocess.run(["gio", "trash", str(target)], capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise ValueError(result.stderr.strip() or "It could not be moved to the trash")
    return f"Moved {target} to the trash. It can be restored from there"
