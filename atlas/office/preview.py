import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from .. import documents, paths, process, runtime
from ..log import log
from . import edit_pdf, look, pages, sheet, slides, word
from .edit_sheet import File
from .formulas import shown
from .markup import blocks as split
from .package import store

FOLDER = paths.DATA / "previews"
PROFILE = "profile"
OFFICE = {".docx", ".docm", ".doc", ".rtf", ".odt", ".xlsx", ".xlsm", ".xls", ".ods", ".pptx", ".ppt", ".odp"}
TEXT = {".md", ".txt", ".csv", ".log"}
FORMATS = {".pdf", ".docx", ".odt", ".rtf", ".txt", ".html", ".xlsx", ".ods", ".csv", ".pptx", ".odp"}
RULES = """<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry" xmlns:xs="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="DisableMacrosExecution" oor:op="fuse"><value>true</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="BlockUntrustedRefererLinks" oor:op="fuse"><value>true</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Misc"><prop oor:name="FirstRun" oor:op="fuse"><value>false</value></prop></item>
</oor:items>
"""
_lock = threading.Lock()


def program():
    for name in ("soffice", "libreoffice"):
        if shutil.which(name):
            return shutil.which(name)
    return ""


def room():
    return Path.home() / "snap/libreoffice/common/ATLAS" if program().startswith("/snap/") else FOLDER


def office(source, ending, target):
    command = program()
    if not command:
        raise ValueError("This needs LibreOffice, which is not installed")
    base = room()
    base.mkdir(parents=True, exist_ok=True)
    profile = base / PROFILE
    with _lock, tempfile.TemporaryDirectory(dir=base, prefix="work-") as folder:
        rules = profile / "user" / "registrymodifications.xcu"
        if not rules.exists():
            rules.parent.mkdir(parents=True, exist_ok=True)
            rules.write_text(RULES, "utf-8")
        copy = Path(folder) / f"document{Path(source).suffix.lower()}"
        shutil.copyfile(source, copy)
        out = Path(folder) / "out"
        worker = process.spawn([command, f"-env:UserInstallation=file://{profile}", "--headless", "--norestore", "--nolockcheck", "--convert-to", ending.lstrip("."), "--outdir", str(out), str(copy)], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=runtime.clean_environment(), start_new_session=True)
        try:
            text = worker.communicate(timeout=120)[0].decode("utf-8", "replace")
        except subprocess.TimeoutExpired:
            os.killpg(worker.pid, signal.SIGKILL)
            worker.communicate()
            raise ValueError("LibreOffice took too long with this document") from None
        made = next(iter(out.glob("document*")), None) if out.is_dir() else None
        if not made:
            log("office", text[-400:])
            raise ValueError("LibreOffice could not open this document")
        shutil.move(str(made), str(target))
    return target


def tables(path):
    file, out = File(path), []
    for name in file.names:
        cells = file.cells(name)
        wide, high = max((across for across, _ in cells), default=0), max((down for _, down in cells), default=0)
        rows = [[(lambda item: shown(item["value"], file.pattern(item["style"])) if item and item["value"] is not None else "")(cells.get((across, down))) for across in range(1, min(wide, 12) + 1)] for down in range(1, min(high, 400) + 1)]
        rows = [row for row in rows if any(cell.strip() for cell in row)]
        out.append({"kind": "heading", "level": 2, "runs": [(name, frozenset(), "")]})
        if rows:
            numeric = [sum(1 for row in rows[1:] if re.match(r"\W*\d", row[at])) * 2 > len(rows[1:]) for at in range(len(rows[0]))]
            clean = lambda cell: re.sub(r"([*_`\[<\\])", r"\\\1", cell)
            out.append({"kind": "table", "head": [clean(cell) for cell in rows[0]], "rows": [[clean(cell) for cell in row] for row in rows[1:]], "sides": ["right" if one else "" for one in numeric]})
    return out


def simple(source, target):
    ending = Path(source).suffix.lower()
    if ending in (".xlsx", ".xlsm"):
        pages.write(target, tables(source))
    elif ending == ".pptx":
        text = re.sub(r"^## Slide \d+(: )?", "## ", documents.extract(source), flags=re.M)
        slides.print_out(target, slides.plan(split(text), look.choose()))
    else:
        text = documents.extract(source)
        rows = sheet.grid(text) if ending == ".csv" else None
        if rows:
            head, *body = rows[0]["tables"][0]
            found = [{"kind": "table", "head": head, "rows": body[:400], "sides": [""] * len(head)}]
        else:
            found = split("```\n" + text[:60000] + "\n```" if ending in (".csv", ".log", ".txt") else text)
        pages.write(target, found)
    return target


def spot(path):
    path = Path(path)
    info = path.stat()
    return FOLDER / hashlib.sha256(f"{path.resolve()}|{info.st_mtime_ns}|{info.st_size}".encode()).hexdigest()[:24]


def printed(path, exact=True):
    path = Path(path)
    if path.suffix.lower() == ".pdf":
        return path, True
    if path.suffix.lower() not in OFFICE | TEXT:
        raise ValueError(f"There is no preview for {path.suffix or 'this kind of'} files")
    folder = spot(path)
    target, drawn = folder / "document.pdf", folder / "simple.pdf"
    if target.exists():
        return target, True
    folder.mkdir(parents=True, exist_ok=True)
    if exact and program() and path.suffix.lower() in OFFICE:
        try:
            return office(path, "pdf", target), True
        except (ValueError, OSError) as error:
            log("office", str(error))
    if not drawn.exists():
        simple(path, drawn)
    return drawn, False


def show(path, first=1, count=1, wide=900):
    source, exact = printed(path)
    folder = spot(path)
    folder.mkdir(parents=True, exist_ok=True)
    note = folder / f"{source.stem if source.parent == folder else 'pdf'}.json"
    if note.exists():
        total = json.loads(note.read_text())["pages"]
    else:
        total = edit_pdf.count(source)
        note.write_text(json.dumps({"pages": total}))
    first = max(1, min(int(first), total))
    last = min(total, first + max(1, int(count)) - 1)
    names = {number: folder / f"{note.stem}-{wide}-{number}.png" for number in range(first, last + 1)}
    missing = [number for number, name in names.items() if not name.exists()]
    if missing:
        with tempfile.TemporaryDirectory(dir=folder) as fresh:
            done = subprocess.run([edit_pdf.tool("pdftoppm"), "-png", "-f", str(min(missing)), "-l", str(max(missing)), "-scale-to-x", str(int(wide)), "-scale-to-y", "-1", str(source), f"{fresh}/p"], capture_output=True, timeout=120)
            for item in Path(fresh).glob("p-*.png"):
                number = int(item.stem.rsplit("-", 1)[-1])
                os.replace(item, folder / f"{note.stem}-{wide}-{number}.png")
            if done.returncode and not all(name.exists() for name in names.values()):
                raise ValueError("The pages could not be drawn")
    os.utime(folder)
    return {"pictures": [str(name) for name in names.values() if name.exists()], "pages": total, "first": first, "exact": exact}


def convert(source, target):
    source, target = Path(source), Path(target)
    one, two = source.suffix.lower(), target.suffix.lower()
    if two not in FORMATS:
        raise ValueError(f"Documents can be saved as {', '.join(sorted(ending[1:] for ending in FORMATS))}")
    with tempfile.TemporaryDirectory(prefix="atlas-") as folder:
        made = Path(folder) / f"made{two}"
        if one in TEXT and two in (".docx", ".pdf", ".xlsx", ".pptx"):
            text = documents.extract(source)
            if one == ".csv" and two != ".xlsx":
                rows = sheet.grid(text)
                text = "\n".join(documents.table_row(row) + ("\n|" + "---|" * len(row) if not at else "") for at, row in enumerate(rows[0]["tables"][0])) if rows else text
            compose(made, text, source.stem)
        elif program() and one in OFFICE:
            office(source, two, made)
        elif two == ".pdf" and one in OFFICE:
            simple(source, made)
        elif two in (".txt", ".html") or one == ".pdf" and two == ".docx":
            text = documents.extract(source)
            if two == ".docx":
                compose(made, text, source.stem)
            else:
                made.write_text(text, "utf-8")
        else:
            raise ValueError(f"Turning {one[1:]} into {two[1:]} needs LibreOffice, which is not installed" if one in OFFICE else f"A {one[1:]} file cannot be turned into {two[1:]}")
        target.parent.mkdir(parents=True, exist_ok=True)
        store(target, made.read_bytes())
    return target


def compose(path, content, title="", style=None, landscape=False):
    path, style = Path(path), style or look.choose()
    ending = path.suffix.lower()
    if ending == ".xlsx":
        return sheet.write(path, content, title, style, landscape)
    found = split(content)
    if ending == ".pptx":
        ready = slides.write(path, found, title, style)
        return {"slides": len(ready), "ready": ready}
    if not found:
        raise ValueError("The document needs content")
    (word if ending == ".docx" else pages).write(path, found, title, style, landscape)
    return {}


def clean(limit=300 << 20, age=30 * 86400):
    if not FOLDER.is_dir():
        return
    for item in FOLDER.glob("work-*"):
        if time.time() - item.stat().st_mtime > 86400:
            shutil.rmtree(item, ignore_errors=True)
    rows = sorted(((item.stat().st_mtime, item) for item in FOLDER.iterdir() if item.is_dir() and re.fullmatch(r"[0-9a-f]{24}", item.name)), reverse=True)
    total = 0
    for when, item in rows:
        total += sum(part.stat().st_size for part in item.rglob("*") if part.is_file())
        if total > limit or time.time() - when > age:
            shutil.rmtree(item, ignore_errors=True)
