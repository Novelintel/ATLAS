import fnmatch
import os
import re
import shutil
import stat
import time
from pathlib import Path

from .. import code, documents, paths, system, undo
from ..paths import SKIP, sensitive
from ..permissions import Denied, require
from . import choice, number, space, tool

SEEN = {".txt", ".md", ".csv", ".json", ".log", ".ini", ".conf", ".toml", ".yaml", ".yml", ".xml", ".css", ".js", ".py", ".tex", ".pdf", ".docx", ".odt", ".xlsx", ".ods", ".pptx", ".odp", ".png", ".jpg", ".jpeg", ".webp", ".gif"}
VIRTUAL = {"/proc", "/sys", "/dev", "/run"}


def locate(run, path):
    path = os.path.expandvars(str(path).replace("\0", "").strip().strip("\"'"))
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


def short(path):
    home = str(Path.home())
    path = str(path)
    return "~" + path[len(home):] if path.startswith(home + "/") else path


def reveal(run, target, pause=1.1):
    if not run.watch:
        return
    try:
        if target.is_dir() and not pause:
            if str(target) in run.opened:
                return
            run.opened.add(str(target))
            system.launch(target)
        else:
            while not target.exists() and target != target.parent:
                target = target.parent
            system.reveal(target)
    except (OSError, ValueError):
        return
    run.cancel.wait(pause or 0.6)


def present(run, target):
    if not run.watch:
        return
    reveal(run, target)
    if str(target) not in run.opened and target.suffix.lower() in SEEN and not os.access(target, os.X_OK):
        run.opened.add(str(target))
        try:
            system.launch(target)
        except (OSError, ValueError):
            return
        run.cancel.wait(1)


@tool("list_files", "List a folder.", {"path": "Folder, for example ~/Documents"}, "files_read", lambda a: f"looking through {short(a.get('path', ''))}")
def list_files(run, path):
    folder = locate(run, path)
    require(run, "files_read", f"Look into {short(folder)}")
    if not folder.is_dir():
        raise ValueError(f"{short(folder)} is not a folder")
    reveal(run, folder, 0)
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


EDITED = (".docx", ".xlsx", ".xlsm", ".pptx")


def pages(target, first):
    from ..office import preview
    found = preview.show(target, first, 3, 1100)
    last = found["first"] + len(found["pictures"]) - 1
    return {"text": f"Pages {found['first']} to {last} of {found['pages']} from {target.name}" + ("" if found["exact"] else ". This is a simple preview, the real design can look different") + (f". Continue with start={last + 1}" if last < found["pages"] else ""), "images": found["pictures"], "series": True}


@tool("read_file", "Read a text file, PDF, Word, Excel, PowerPoint or look at an image.", {
    "path": "File path", "start?": number("First line, default 1. With look: first page", 1), "lines?": number("How many lines, default 400", 1, 2000), "look?": {"type": "boolean", "description": "See up to 3 pages of a document as pictures, to check its layout, scans, charts or handwriting"},
}, "files_read", lambda a: f"{'looking at' if a.get('look') else 'reading'} {short(a.get('path', ''))}")
def read_file(run, path, start=1, lines=400, look=False):
    target = locate(run, path)
    require(run, "files_read", f"Read {short(target)}", forced=sensitive(target))
    if target.is_dir():
        return list_files(run, str(target))
    if not target.is_file():
        near = [item.name for item in target.parent.iterdir()][:40] if target.parent.is_dir() else []
        raise ValueError(f"{short(target)} does not exist." + (f" Files there: {', '.join(near)}" if near else ""))
    reveal(run, target, 0.6)
    if documents.is_image(target):
        return {"text": f"Image {target.name}", "images": [str(target)]}
    if look:
        seen = pages(target, start)
        if int(start) <= 1 and target.suffix.lower() in EDITED:
            text = documents.extract(target)
            seen["text"] += f"\nIts text:\n{text[:4000]}" + ("\n[shortened, read it without look for the rest]" if len(text) > 4000 else "")
        return seen
    try:
        rows = documents.extract(target).splitlines()
    except documents.Scanned:
        from .memory import sees
        if not sees(run):
            raise
        return pages(target, start)
    start = max(1, int(start))
    part, size, most = [], 0, space(run, 20000, 80000, 0.6)
    for row in rows[start - 1:start - 1 + int(lines)]:
        size += len(row) + 1
        if part and size > most:
            break
        part.append(row if len(row) <= most else row[:most] + f" [this line has {len(row) - most} more characters]")
    note = f"\n[{len(rows)} lines in total, continue with start={start + len(part)}]" if start - 1 + len(part) < len(rows) else ""
    return "\n".join(part) + note if part else "The file is empty"


@tool("write_file", "Create a file or replace all of its content.", {"path": "File path", "content": "Complete new content", "append?": {"type": "boolean", "description": "Add to the end instead of replacing"}}, "files_write", lambda a: f"writing {short(a.get('path', ''))}")
def write_file(run, path, content="", append=False):
    target, text = locate(run, path), str(content)
    if target.is_dir():
        raise ValueError(f"{short(target)} is a folder")
    if target.suffix.lower() in documents.PAPERS:
        raise ValueError(f"{target.suffix} files are not plain text. Make them with create_document and change them with edit_document")
    old = code.text_of(target)
    shown = code.brief(old, old + text if append else text) if old else None
    require(run, "files_write", f"{'Add to' if append else 'Write'} {short(target)}", shown or text, forced=sensitive(target))
    change = undo.before(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    if append:
        data = code.encoded(text, code.format_of(target)).removeprefix(b"\xff\xfe")
        with open(target, "ab") as handle:
            handle.write(data)
    else:
        code.store(target, text)
    undo.after(run, change)
    run.produced(target)
    present(run, target)
    return written(f"Saved {target} ({len(text)} characters)", target, shown)


def written(text, target, shown):
    wrong = code.check(target)
    return {"text": text + (f"\nCareful, the file has a mistake: {wrong}" if wrong else ""), "diff": shown or ""}


def receive(run, files, target):
    saved = []
    for name, data in files:
        name = Path(str(name).replace("/", "-"))
        place = paths.unique(target / (paths.safe_name(name.stem, "file") + re.sub(r"[^\w.]", "", name.suffix)[:12]))
        change = undo.before(place)
        target.mkdir(parents=True, exist_ok=True)
        place.write_bytes(data)
        undo.after(run, change)
        run.produced(place)
        saved.append(str(place))
    return "Saved " + ", ".join(saved)


@tool("edit_file", "Replace one exact passage inside a text or code file. Use it instead of writing the whole file again.", {
    "path": "File path", "old": "Exact existing text, must appear once", "new": "New text", "all?": {"type": "boolean", "description": "Replace every place where the old text appears"},
}, "files_write", lambda a: f"editing {short(a.get('path', ''))}")
def edit_file(run, path, old, new="", all=False):
    target = locate(run, path)
    if not target.is_file():
        raise ValueError(f"{short(target)} does not exist")
    if not old:
        raise ValueError("The old text is empty. Give the passage that should change, or use write_file for the whole file")
    if target.suffix.lower() in EDITED:
        from .papers import edit_document
        return edit_document(run, path, "replace", old, new)
    data = target.read_bytes()
    if target.suffix.lower() in documents.PAPERS or not code.plain(data):
        raise ValueError(f"{short(target)} is not a text file" + (". Change it with edit_document" if target.suffix.lower() in documents.PAPERS else ""))
    text, how = code.decoded(data)
    if not how:
        raise ValueError(f"{short(target)} contains damaged signs and cannot be changed safely")
    if "\r\n" in text and "\r\n" not in old:
        old, new = old.replace("\n", "\r\n"), new.replace("\r\n", "\n").replace("\n", "\r\n")
    count = text.count(old)
    if count > 1 and not all:
        raise ValueError(f"The old text appears {count} times. Give a longer passage, or set all to true to change every place")
    fresh = text.replace(old, new) if count else code.fitting(text, old, new)
    if fresh is None:
        near = code.nearest(text, old)
        raise ValueError("The old text was not found. Copy it exactly from the file." + (f"\n{near}" if near and not sensitive(target) else ""))
    if fresh == text:
        raise ValueError("The new text is the same as the old one")
    shown = code.brief(text, fresh)
    require(run, "files_write", f"Change {short(target)}", shown, forced=sensitive(target))
    reveal(run, target)
    change = undo.before(target)
    code.store(target, fresh, how)
    undo.after(run, change)
    run.produced(target)
    present(run, target)
    return written(f"Changed {target}" + (f" in {count} places" if count > 1 else ""), target, shown)


@tool("move_file", "Rename or move a file or folder.", {"path": "File or folder", "to": "New name, or the folder or complete path it should go to"}, "files_write", lambda a: f"moving {short(a.get('path', ''))} to {short(a.get('to', ''))}")
def move_file(run, path, to):
    source = locate(run, path)
    if not os.path.lexists(source):
        raise ValueError(f"{short(source)} does not exist")
    if source in (Path.home(), Path("/")) or Path.home().is_relative_to(source):
        raise Denied("This folder is protected")
    plain = "/" not in str(to).strip() and str(to).strip() not in ("~", ".", "..")
    target = locate(run, source.parent / str(to).strip().strip("\"'")) if plain else locate(run, to)
    if target != source and target.is_dir() and not (plain and source.is_dir()):
        target = target / source.name
    if target == source:
        return f"{source} already has this name and place"
    if target.is_relative_to(source):
        raise ValueError("A folder cannot be moved into itself")
    if os.path.lexists(target) and not (target.exists() and source.exists() and target.samefile(source)):
        raise ValueError(f"{short(target)} exists already. Choose another name")
    verb = "Rename" if source.parent == target.parent else "Move"
    require(run, "files_write", f"{verb} {short(source)} to {target.name if verb == 'Rename' else short(target)}", forced=sensitive(source) or sensitive(target))
    reveal(run, source)
    made = undo.missing(target.parent)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(source), str(target))
    undo.moved(run, source, target, made)
    reveal(run, target)
    return f"{'Renamed' if verb == 'Rename' else 'Moved'} to {target}"


@tool("find_files", "Find files by name or by text inside them. With text you get the lines and their numbers.", {
    "folder": "Where to search", "name?": "Name pattern like *.pdf", "text?": "Text inside the files", "regex?": {"type": "boolean", "description": "The text is a regular expression"},
}, "files_read", lambda a: f"searching {short(a.get('folder', ''))}")
def find_files(run, folder, name="", text="", regex=False):
    base = locate(run, folder)
    require(run, "files_read", f"Search in {short(base)}")
    found = []
    limit = time.time() + 25
    pattern = name if any(mark in name for mark in "*?[") else f"*{name}*" if name else "*"
    try:
        wanted = re.compile(text if regex else re.escape(text), re.I) if text else None
    except re.error as error:
        raise ValueError(f"This regular expression is wrong: {error}") from error
    for root, folders, names in os.walk(base):
        run.cancel.check()
        folders[:] = [item for item in folders if item not in SKIP and not item.startswith(".") and os.path.join(root, item) not in VIRTUAL and not paths.closed(os.path.join(root, item))]
        for item in names:
            if time.time() > limit:
                break
            if not fnmatch.fnmatch(item.lower(), pattern.lower()):
                continue
            path = os.path.join(root, item)
            if text:
                try:
                    state = os.stat(path)
                    if not stat.S_ISREG(state.st_mode) or not 0 < state.st_size <= 3_000_000 or sensitive(path):
                        continue
                    with open(path, "rb") as handle:
                        if b"\0" in handle.read(2000):
                            continue
                    hits = 0
                    with open(path, encoding="utf-8", errors="ignore") as handle:
                        for row, line in enumerate(handle, 1):
                            if wanted.search(line[:5000]):
                                found.append(f"{path}:{row}: {line.strip()[:160]}")
                                hits += 1
                                if hits == 5:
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
    reveal(run, target)
    undo.to_trash(target)
    undo.deleted(run, target)
    return f"Moved {target} to the trash. undo_changes brings it back"


@tool("undo_changes", "Take back files you created, changed, moved, renamed or deleted with your file tools. Use it when your user wants something undone. Things done in the terminal or in other programs cannot be taken back this way.", {
    "what": choice("list shows the last changes, last takes back everything from your latest piece of work, one takes back a single change", "list", "last", "one"), "id?": "Id of the change for one, from the list",
}, "files_write", lambda a: "looking at the last changes" if a.get("what") == "list" else "taking back changes")
def undo_changes(run, what, id=""):
    mine = undo.latest(30, bot_id=run.bot["id"])
    if what == "list":
        return "\n".join(f"{change['id'][:6]} {time.strftime('%d %b %H:%M', time.localtime(change['created']))}: {undo.described(change)}{' (already undone)' if change['state'] == 'undone' else ''}" for change in mine) or "No changes are known"
    open_ones = [change for change in mine if change["state"] == "done"]
    if what == "one":
        chosen = [change for change in open_ones if id and change["id"].startswith(id)][:1]
    else:
        chosen = [change for change in undo.of_turn(open_ones[0]["turn"]) if change["state"] == "done"] if open_ones else []
    if not chosen:
        raise ValueError("There is no such change to take back")
    require(run, "files_write", f"Undo {len(chosen)} change{'s' if len(chosen) > 1 else ''}", "\n".join(undo.described(change) for change in chosen))
    result = undo.back_all(chosen)
    parts = [f"Taken back: {', '.join(result['done'])}"] if result["done"] else []
    parts += [f"Not taken back: {reason}" for reason in result["problems"]]
    parts += [f"Not taken back: {reason}. Your user can still undo it with the button in the chat" for reason in result["asks"]]
    return "\n".join(parts)
