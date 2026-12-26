import re
import shutil
import subprocess
import zipfile
import zlib
from pathlib import Path
from xml.etree import ElementTree

IMAGES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tiff"}
SOUNDS = {".wav", ".mp3", ".ogg", ".oga", ".opus", ".flac", ".m4a", ".aac", ".wma"}
FILMS = {".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4v"}


def is_image(path):
    return Path(path).suffix.lower() in IMAGES


def is_sound(path):
    return Path(path).suffix.lower() in SOUNDS


def is_film(path):
    return Path(path).suffix.lower() in FILMS


def _tree(box, name):
    data = box.read(name)
    if b"<!ENTITY" in data[:4000]:
        raise ValueError("This document contains unsafe content")
    return ElementTree.fromstring(data)


def _local(node):
    return node.tag.rsplit("}", 1)[-1]


def word(path):
    with zipfile.ZipFile(path) as box:
        lines = []
        for paragraph in _tree(box, "word/document.xml").iter():
            if _local(paragraph) != "p":
                continue
            text = ""
            for node in paragraph.iter():
                kind = _local(node)
                if kind == "t":
                    text += node.text or ""
                elif kind == "tab":
                    text += "\t"
                elif kind in ("br", "cr"):
                    text += "\n"
            lines.append(text)
        return "\n".join(lines)


def excel(path):
    with zipfile.ZipFile(path) as box:
        names = box.namelist()
        shared = []
        if "xl/sharedStrings.xml" in names:
            for item in _tree(box, "xl/sharedStrings.xml"):
                shared.append("".join(node.text or "" for node in item.iter() if _local(node) == "t"))
        titles = [node.get("name") for node in _tree(box, "xl/workbook.xml").iter() if _local(node) == "sheet"]
        sheets = sorted((name for name in names if re.match(r"xl/worksheets/sheet\d+\.xml", name)), key=lambda name: int(re.search(r"\d+", name).group()))
        output = []
        for place, name in enumerate(sheets):
            output.append(f"## {titles[place] if place < len(titles) else name}")
            for row in (node for node in _tree(box, name).iter() if _local(node) == "row"):
                cells = []
                for cell in row:
                    value = next((node.text or "" for node in cell.iter() if _local(node) in ("v", "t")), "")
                    if cell.get("t") == "s" and value.isdigit():
                        value = shared[int(value)] if int(value) < len(shared) else value
                    column = 0
                    for char in re.sub(r"\d", "", cell.get("r") or ""):
                        column = column * 26 + ord(char) - 64
                    while column and len(cells) < column - 1:
                        cells.append("")
                    cells.append(value)
                output.append("\t".join(cells))
        return "\n".join(output)


def slides(path):
    with zipfile.ZipFile(path) as box:
        names = sorted((name for name in box.namelist() if re.match(r"ppt/slides/slide\d+\.xml", name)), key=lambda name: int(re.search(r"\d+", name).group()))
        output = []
        for place, name in enumerate(names, 1):
            output.append(f"## Slide {place}")
            for paragraph in (node for node in _tree(box, name).iter() if _local(node) == "p"):
                text = "".join(node.text or "" for node in paragraph.iter() if _local(node) == "t")
                if text.strip():
                    output.append(text)
        return "\n".join(output)


def opendocument(path):
    with zipfile.ZipFile(path) as box:
        output = []
        for node in _tree(box, "content.xml").iter():
            if _local(node) in ("p", "h"):
                output.append("".join(node.itertext()))
        return "\n".join(output)


def pdf(path):
    if shutil.which("pdftotext"):
        result = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", str(path), "-"], capture_output=True, timeout=90)
        text = result.stdout.decode("utf-8", "replace").strip()
        if text:
            return text
    data = Path(path).read_bytes()
    output = []
    for match in re.finditer(rb"stream\r?\n(.*?)endstream", data, re.S):
        block = match.group(1)
        try:
            block = zlib.decompressobj().decompress(block)
        except zlib.error:
            pass
        if b"BT" not in block:
            continue
        for piece in re.finditer(rb"\[(.*?)\]\s*TJ|\(((?:\\.|[^\\)])*)\)\s*Tj|(T\*|ET)", block, re.S):
            if piece.group(3):
                output.append("\n")
                continue
            raw = b"".join(re.findall(rb"\(((?:\\.|[^\\)])*)\)", piece.group(1))) if piece.group(1) is not None else piece.group(2)
            output.append(re.sub(rb"\\([()\\])", rb"\1", raw).decode("latin-1"))
    text = "".join(output).strip()
    if not text:
        raise ValueError("This PDF contains no readable text. It is probably scanned")
    return text


def extract(path):
    path = Path(path)
    ending = path.suffix.lower()
    if path.stat().st_size > 80 << 20:
        raise ValueError("This file is too large to read")
    try:
        if ending == ".pdf":
            return pdf(path)
        if ending in (".docx", ".docm"):
            return word(path)
        if ending in (".xlsx", ".xlsm"):
            return excel(path)
        if ending == ".pptx":
            return slides(path)
        if ending in (".odt", ".ods", ".odp"):
            return opendocument(path)
        if ending in (".zip", ".whl", ".jar"):
            with zipfile.ZipFile(path) as box:
                return "\n".join(f"{item.filename}  {item.file_size} bytes" for item in box.infolist()[:500])
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError) as error:
        raise ValueError("This document is damaged and cannot be read") from error
    data = path.read_bytes()
    if b"\0" in data[:4000] and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise ValueError(f"{path.name} is not a text file")
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", "replace")
    return data.decode("utf-8", "replace")
