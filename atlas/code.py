import ast
import difflib
import json
import os
import re
import shutil
import subprocess
import warnings
from pathlib import Path
from xml.etree import ElementTree

MOST = 2_000_000
ROWS = 30000


class Diff(str):
    pass


def plain(data):
    return data[:2] in (b"\xff\xfe", b"\xfe\xff") or b"\0" not in data[:8000]


def decoded(data):
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "replace"), "utf-16"
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError as error:
        sample = data[max(0, error.start - 4000):error.start + 100_000].decode("utf-8", "replace")
    if sum(ord(char) > 127 for char in sample) >= 2 * sample.count("\ufffd"):
        return data.decode("utf-8", "replace"), ""
    try:
        return data.decode("cp1252"), "cp1252"
    except UnicodeDecodeError:
        return data.decode("latin-1"), "latin-1"


def written(data, charset=None):
    try:
        return data.decode(charset, "replace") if charset else decoded(data)[0]
    except (LookupError, ValueError):
        return decoded(data)[0]


def format_of(*paths):
    found = []
    for path in paths:
        try:
            found.append(decoded(Path(path).read_bytes())[1])
        except OSError:
            continue
    return next((name for name in found if name not in ("", "utf-8")), "utf-8")


def encoded(text, how="utf-8"):
    try:
        return text.encode(how)
    except UnicodeEncodeError as error:
        raise ValueError(f"This file uses an old text format that has no sign for {text[error.start]}. Use other words or write the whole file again") from None


def text_of(path):
    path = Path(path)
    try:
        if not path.is_file() or path.stat().st_size > MOST:
            return None
        data = path.read_bytes()
    except OSError:
        return None
    text, how = decoded(data) if plain(data) else (None, "")
    return text if how else None


def changes(old, new):
    first, second = old.splitlines(keepends=True), new.splitlines(keepends=True)
    top = 0
    while top < min(len(first), len(second)) and first[top] == second[top]:
        top += 1
    end = 0
    while end < min(len(first), len(second)) - top and first[-1 - end] == second[-1 - end]:
        end += 1
    a, b = first[top:len(first) - end], second[top:len(second) - end]
    if len(a) + len(b) > ROWS:
        found = [("replace", 0, len(a), 0, len(b))]
    else:
        found = [step for step in difflib.SequenceMatcher(None, a, b, False).get_opcodes() if step[0] != "equal"]
    return first, second, [(top + i1, top + i2, top + j1, top + j2) for _, i1, i2, j1, j2 in found if i1 != i2 or j1 != j2]


def groups(steps, around):
    found = []
    for step in steps:
        if found and step[0] - found[-1][-1][1] <= around * 2:
            found[-1].append(step)
        else:
            found.append([step])
    return found


def hunks(old, new, around=3):
    first, second, steps = changes(old, new)
    found = []
    for number, group in enumerate(groups(steps, around)):
        start, stop = max(0, group[0][0] - around), min(len(first), group[-1][1] + around)
        rows, at = [], start
        shift = group[0][2] - group[0][0]
        for i1, i2, j1, j2 in group:
            rows += [[" ", line.rstrip("\r\n")] for line in first[at:i1]]
            rows += [["-", line.rstrip("\r\n")] for line in first[i1:i2]] + [["+", line.rstrip("\r\n")] for line in second[j1:j2]]
            at = i2
        rows += [[" ", line.rstrip("\r\n")] for line in first[at:stop]]
        found.append({"number": number, "old": start + 1, "new": start + shift + 1, "rows": rows})
    return found


def without(old, new, number, around=3):
    first, second, steps = changes(old, new)
    found = groups(steps, around)
    if not 0 <= number < len(found):
        raise ValueError("This part does not exist anymore")
    for i1, i2, j1, j2 in reversed(found[number]):
        second[j1:j2] = first[i1:i2]
    return "".join(second)


def brief(old, new, most=12000):
    parts = ["\n".join(f"{mark} {line}" for mark, line in hunk["rows"]) for hunk in hunks(old, new, 2)]
    text = "\n⋯\n".join(parts)
    return Diff(text if len(text) <= most else text[:most].rsplit("\n", 1)[0] + "\n⋯")


def lead(line):
    return line[:len(line) - len(line.lstrip())]


def fitting(text, old, new):
    rows, wanted = text.splitlines(keepends=True), old.strip("\n").splitlines()
    while wanted and not wanted[0].strip():
        wanted.pop(0)
    while wanted and not wanted[-1].strip():
        wanted.pop()
    plain = [line.strip() for line in wanted]
    if not plain or sum(len(line) for line in plain) < 6:
        return None
    have = [line.strip() for line in rows]
    spots = [at for at in range(len(have) - len(plain) + 1) if have[at] == plain[0] and have[at:at + len(plain)] == plain]
    if len(spots) != 1:
        return None
    at, told = spots[0], lead(wanted[0])
    real, fresh = lead(rows[at]), []
    for line in new.strip("\n").splitlines():
        fresh.append((real + line[len(told):] if line.startswith(told) else line) if line.strip() else "")
    ending = "\r\n" if rows[at].endswith("\r\n") else "\n"
    last = rows[at + len(plain) - 1]
    middle = ending.join(fresh) + (last[len(last.rstrip("\r\n")):] if fresh else "")
    return "".join(rows[:at]) + middle + "".join(rows[at + len(plain):])


def nearest(text, old):
    rows, wanted = text.splitlines(), [line for line in old.splitlines() if len(line.strip()) > 3]
    if not wanted or len(rows) > ROWS:
        return ""
    spots = {line.strip(): at for at, line in reversed(list(enumerate(rows))) if line.strip()}
    for line in sorted(wanted, key=len, reverse=True)[:4]:
        found = difflib.get_close_matches(line.strip(), spots, 1, 0.6)
        if found:
            start = max(0, spots[found[0]] - 3)
            return f"The nearest text in the file, from line {start + 1}:\n" + "\n".join(rows[start:start + len(wanted) + 6][:40])
    return ""


def check(path):
    path = Path(path)
    ending = path.suffix.lower()
    text = text_of(path)
    if not text or not text.strip():
        return ""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            if ending in (".py", ".pyw"):
                ast.parse(text, path.name)
            elif ending == ".json" and not re.search(r"(?m)^\s*(?://|/\*)", text):
                json.loads(text)
            elif ending == ".toml":
                try:
                    import tomllib
                except ImportError:
                    return ""
                tomllib.loads(text)
            elif ending in (".svg", ".xml") and "<!ENTITY" not in text[:4000]:
                ElementTree.fromstring(text.encode())
    except SyntaxError as error:
        return f"line {error.lineno}: {error.msg}"
    except (ValueError, RecursionError, MemoryError, ElementTree.ParseError) as error:
        return str(error)[:200]
    command = ["bash", "-n", str(path)] if ending in (".sh", ".bash") else ["node", "--check", str(path)] if ending in (".js", ".mjs", ".cjs") else None
    if command and shutil.which(command[0]):
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=8)
        except (OSError, subprocess.TimeoutExpired):
            return ""
        if result.returncode and not re.search(r"import statement|Unexpected token 'export'", result.stderr):
            return " ".join(result.stderr.replace(str(path), path.name).split())[:240]
    return ""


def store(path, text, how="utf-8"):
    path, data = Path(os.path.realpath(path)), encoded(text, how)
    fresh = path.with_name(path.name + ".atlas-part")
    fresh.write_bytes(data)
    if path.exists():
        os.chmod(fresh, path.stat().st_mode & 0o7777)
    os.replace(fresh, path)
