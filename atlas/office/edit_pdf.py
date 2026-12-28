import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from .package import store


def tool(name):
    if not shutil.which(name):
        raise ValueError("Changing PDF files needs the package poppler-utils")
    return name


def work(command):
    done = subprocess.run(command, capture_output=True, text=True, timeout=180)
    if done.returncode:
        reason = done.stderr.strip().splitlines()
        raise ValueError("This PDF has a password" if "password" in done.stderr.lower() else reason[-1] if reason else "The PDF could not be changed")


def count(path):
    done = subprocess.run([tool("pdfinfo"), str(path)], capture_output=True, text=True, timeout=30)
    found = re.search(r"^Pages:\s+(\d+)", done.stdout, re.M)
    if not found:
        raise ValueError(f"{Path(path).name} is not a readable PDF or has a password")
    return int(found.group(1))


def numbers(text, most):
    found = []
    for part in re.split(r"[,;\s]+", re.sub(r"\s*[-\u2013]\s*", "-", str(text).strip())):
        match = re.fullmatch(r"(\d+)?(-)?(\d+|last|end)?", part, re.I)
        if not part or not match or not (match.group(1) or match.group(3)):
            raise ValueError(f"{text} is not a list like 1-3,5")
        last = lambda value: most if value and not value.isdigit() else int(value) if value else None
        first, end = last(match.group(1)) or 1, last(match.group(3)) if match.group(2) else last(match.group(1) or match.group(3))
        end = end or most
        if first > most or end > most or first < 1:
            raise ValueError(f"There is no page {max(first, end)}. There are {most}")
        found += range(first, end + 1) if first <= end else range(first, end - 1, -1)
    return found


def join(paths, target):
    for path in paths:
        count(path)
    with tempfile.TemporaryDirectory(prefix="atlas-") as folder:
        made = Path(folder) / "joined.pdf"
        work([tool("pdfunite"), *map(str, paths), str(made)])
        store(target, made.read_bytes())
    return count(target)


def keep(path, chosen, target=None):
    with tempfile.TemporaryDirectory(prefix="atlas-") as folder:
        work([tool("pdfseparate"), str(path), f"{folder}/p-%d.pdf"])
        made = Path(folder) / "joined.pdf"
        if len(chosen) == 1:
            shutil.copy(f"{folder}/p-{chosen[0]}.pdf", made)
        else:
            work([tool("pdfunite"), *[f"{folder}/p-{number}.pdf" for number in chosen], str(made)])
        store(target or path, made.read_bytes())
    return len(chosen)
