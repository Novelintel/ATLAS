import email
import email.policy
import posixpath
import re
import shutil
import subprocess
import tempfile
import time
import urllib.parse
import zipfile
import zlib
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree

from . import code

PAPERS = {".docx", ".docm", ".doc", ".odt", ".xlsx", ".xlsm", ".xls", ".ods", ".pptx", ".ppt", ".odp", ".pdf"}
IMAGES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tiff"}
SOUNDS = {".wav", ".mp3", ".ogg", ".oga", ".opus", ".flac", ".m4a", ".aac", ".wma"}
OLD = {".doc": ".docx", ".rtf": ".docx", ".xls": ".xlsx", ".ppt": ".pptx"}
FILMS = {".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4v"}

kept = {}


class Scanned(ValueError):
    pass


class Reader(HTMLParser):
    BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "section", "article", "pre", "table", "ul", "ol", "blockquote"}
    SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "form", "iframe", "header", "aside", "template"}

    def __init__(self, base="", links=True):
        super().__init__()
        self.base, self.links, self.parts, self.skip, self.title, self.in_title, self.link = base, links, [], 0, "", False, None

    def handle_starttag(self, tag, attributes):
        if tag in self.SKIP:
            self.skip += 1
        elif tag == "title":
            self.in_title = True
        elif not self.skip:
            if tag in self.BLOCK:
                self.parts.append("\n")
            if tag in ("h1", "h2", "h3", "h4"):
                self.parts.append("#" * int(tag[1]) + " ")
            if tag == "li":
                self.parts.append("- ")
            if tag == "a" and self.links:
                target = dict(attributes).get("href") or ""
                self.link = urllib.parse.urljoin(self.base, target) if target and not target.startswith(("#", "javascript")) else None
                self.mark = len(self.parts)

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag == "title":
            self.in_title = False
        elif not self.skip:
            if tag == "a" and self.link:
                words = "".join(self.parts[self.mark:]).strip()
                if len(words) > 24:
                    self.parts.append(f" ({self.link})")
                self.link = None
            if tag in self.BLOCK:
                self.parts.append("\n")

    def handle_data(self, data):
        if self.in_title:
            self.title += data
        elif not self.skip:
            self.parts.append(re.sub(r"\s+", " ", data))

    def text(self):
        text = "".join(self.parts)
        return re.sub(r"\n\s*\n+", "\n\n", re.sub(r"[ \t]+", " ", text)).strip()


def web(data):
    reader = Reader(links=False)
    reader.feed(data.decode("utf-8", "replace") if isinstance(data, bytes) else data)
    return reader.title.strip(), reader.text()


def is_image(path):
    return Path(path).suffix.lower() in IMAGES


def is_sound(path):
    return Path(path).suffix.lower() in SOUNDS


def is_film(path):
    return Path(path).suffix.lower() in FILMS


def _local(node):
    return node.tag.rsplit("}", 1)[-1] if isinstance(node.tag, str) else ""


def _read(box, name):
    if box.getinfo(name).file_size > 150 << 20:
        raise ValueError("This document is too large to read")
    return box.read(name)


def _tree(box, name):
    data = _read(box, name)
    if b"<!ENTITY" in data[:4000]:
        raise ValueError("This document contains unsafe content")
    return ElementTree.fromstring(data)


def _get(node, name):
    return next((value for key, value in node.attrib.items() if key.rsplit("}", 1)[-1] == name), "")


def table_row(cells):
    return "| " + " | ".join(cell.replace("\n", " / ").replace("|", "\\|").strip() for cell in cells) + " |"


def _words(paragraph):
    text, inside = "", []

    def walk(node):
        nonlocal text
        for child in node:
            kind = _local(child)
            if kind in ("del", "Fallback"):
                continue
            if kind == "txbxContent":
                inside.append(child)
            elif kind == "t":
                text += child.text or ""
            elif kind == "tab" and _local(node) == "r":
                text += "\t"
            elif kind in ("br", "cr"):
                text += "\n"
            else:
                walk(child)

    walk(paragraph)
    return text, inside


def word(path):
    with zipfile.ZipFile(path) as box:
        names, names_of = set(box.namelist()), {}
        if "word/styles.xml" in names:
            for style in _tree(box, "word/styles.xml"):
                title = next((_get(node, "val") for node in style if _local(node) == "name"), "")
                names_of[_get(style, "styleId")] = title.lower()
        lines = []

        def show(holder):
            for node in holder:
                kind = _local(node)
                if kind == "p":
                    text, inside = _words(node)
                    about = {_local(item): item for part in node if _local(part) == "pPr" for item in part}
                    style = names_of.get(_get(about["pStyle"], "val"), "") if "pStyle" in about else ""
                    level = re.fullmatch(r"heading (\d)", style)
                    if text.strip():
                        listed = "numPr" in about and next((int(_get(item, "val") or 0) for item in about["numPr"] if _local(item) == "ilvl"), 0)
                        mark = "# " if style == "title" else "#" * int(level.group(1)) + " " if level else "  " * listed + "- " if "numPr" in about else ""
                        text = mark + text
                    lines.append(text)
                    for part in inside:
                        show(part)
                elif kind == "tbl":
                    rows = []
                    for row in node:
                        if _local(row) == "tr":
                            rows.append(["\n".join(_words(paragraph)[0] for paragraph in cell.iter() if _local(paragraph) == "p") for cell in row.iter() if _local(cell) == "tc" and cell in _cells(row)])
                    for place, row in enumerate(rows):
                        lines.append(table_row(row))
                        if place == 0:
                            lines.append("|" + "---|" * len(row))
                    lines.append("")
                elif kind in ("sdt", "sdtContent", "ins", "smartTag", "customXml", "moveTo"):
                    show(node)

        show(next(node for node in _tree(box, "word/document.xml") if _local(node) == "body"))
        for title, start in (("Header", "word/header"), ("Footer", "word/footer"), ("Footnotes", "word/footnotes"), ("Comments", "word/comments")):
            texts = [_words(node)[0] for name in sorted(names) if re.fullmatch(re.escape(start) + r"\d*\.xml", name) for node in _tree(box, name).iter() if _local(node) == "p"]
            texts = [text for text in dict.fromkeys(texts) if text.strip() and not text.strip().isdigit()]
            if texts:
                lines += ["", f"[{title}] " + " / ".join(texts)]
        return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _cells(row):
    found = []
    for node in row:
        if _local(node) == "tc":
            found.append(node)
        elif _local(node) in ("sdt", "sdtContent", "customXml"):
            found += _cells(node)
    return found


def excel(path):
    from .office import edit_sheet
    from .office.formulas import letters
    file = edit_sheet.File(path)
    output = []
    for name in file.names:
        rows = {}
        for (across, down), item in file.walk(name, file.stream(name)):
            if item["formula"] or item["value"] not in (None, ""):
                row = rows.setdefault(down, [])
                row += [""] * (across - len(row))
                row[across - 1] = file.told(item)
        output.append(f"## {name}")
        if not rows:
            output.append("(empty)")
            continue
        wide = max(map(len, rows.values()))
        fits = max(60, 3_000_000 // len(rows))
        if wide > fits:
            output.append(f"[Only the first {fits} of {wide} columns are shown]")
            wide = fits
        output += [table_row([""] + [letters(across) for across in range(1, wide + 1)]), "|" + "---|" * (wide + 1)]
        output += [table_row([str(down)] + (rows[down] + [""] * (wide - len(rows[down])))[:wide]) for down in sorted(rows)]
        output.append("")
    return "\n".join(output).strip()


def slides(path):
    with zipfile.ZipFile(path) as box:
        names = set(box.namelist())

        def linked(source, kind):
            folder, name = source.rsplit("/", 1)
            path = f"{folder}/_rels/{name}.rels"
            return {item.get("Id"): posixpath.normpath(posixpath.join(folder, item.get("Target"))).lstrip("/") if not item.get("Target").startswith("/") else item.get("Target")[1:] for item in _tree(box, path) if item.get("Type", "").endswith("/" + kind)} if path in names else {}

        known = linked("ppt/presentation.xml", "slide")
        order = [known.get(next((value for key, value in node.attrib.items() if key.endswith("}id")), "")) for node in _tree(box, "ppt/presentation.xml").iter() if _local(node) == "sldId" and any(key.endswith("}id") for key in node.attrib)]
        output = []
        for place, source in enumerate([name for name in order if name in names], 1):
            title, body = "", []
            for shape in _tree(box, source).iter():
                kind = _local(shape)
                if kind == "sp":
                    holder = next((_get(node, "type") for node in shape.iter() if _local(node) == "ph"), "none")
                    rows = []
                    for paragraph in (node for node in shape.iter() if _local(node) == "p"):
                        text = "".join(node.text or "" if _local(node) == "t" else "\n" if _local(node) == "br" else "" for node in paragraph.iter())
                        level = next((int(_get(node, "lvl") or 0) for node in paragraph if _local(node) == "pPr"), 0)
                        if text.strip():
                            rows.append("  " * level + ("- " if holder in ("", "obj", "body") else "") + text)
                    if holder in ("title", "ctrTitle") and not title:
                        title = " ".join(rows)
                    elif holder != "sldNum":
                        body += rows
                elif kind == "tbl":
                    for at, row in enumerate(node for node in shape if _local(node) == "tr"):
                        cells = ["".join(node.text or "" for node in cell.iter() if _local(node) == "t") for cell in row if _local(cell) == "tc"]
                        body += [table_row(cells)] + (["|" + "---|" * len(cells)] if not at else [])
                elif kind in ("pic", "chart"):
                    about = next((_get(node, "descr") for node in shape.iter() if _local(node) == "cNvPr"), "")
                    body.append(f"[{'Picture' if kind == 'pic' else 'Chart'}{': ' + about if about else ''}]")
            output += [f"## Slide {place}{': ' + title if title else ''}", *body]
            for note in linked(source, "notesSlide").values():
                if note in names:
                    texts = ["".join(node.text or "" for node in paragraph.iter() if _local(node) == "t") for shape in _tree(box, note).iter() if _local(shape) == "sp" and any(_get(node, "type") == "body" for node in shape.iter() if _local(node) == "ph") for paragraph in shape.iter() if _local(paragraph) == "p"]
                    if any(text.strip() for text in texts):
                        output.append("Notes: " + " ".join(text for text in texts if text.strip()))
            output.append("")
        return "\n".join(output).strip()


def opendocument(path):
    with zipfile.ZipFile(path) as box:
        output = []

        def show(holder):
            for node in holder:
                kind = _local(node)
                if kind == "h":
                    output.append("#" * min(6, int(_get(node, "outline-level") or 1)) + " " + "".join(node.itertext()))
                elif kind == "p":
                    output.append("".join(node.itertext()))
                elif kind == "table":
                    if _get(node, "name"):
                        output.append(f"## {_get(node, 'name')}")
                    for row in (item for item in node.iter() if _local(item) == "table-row"):
                        cells = []
                        for cell in row:
                            if _local(cell) in ("table-cell", "covered-table-cell"):
                                text = " ".join("".join(part.itertext()) for part in cell if _local(part) in ("p", "h"))
                                cells += [text] * (min(200, int(_get(cell, "number-columns-repeated") or 1)) if text else 1 if _get(cell, "number-columns-repeated") in ("", "1") else min(20, int(_get(cell, "number-columns-repeated"))))
                        while cells and not cells[-1]:
                            cells.pop()
                        if cells:
                            output.append(table_row(cells))
                else:
                    show(node)

        show(_tree(box, "content.xml"))
        return "\n".join(output)


def book(path):
    with zipfile.ZipFile(path) as box:
        names = set(box.namelist())
        start = next(_get(node, "full-path") for node in _tree(box, "META-INF/container.xml").iter() if _local(node) == "rootfile")
        about = _tree(box, start)
        parts = {_get(node, "id"): posixpath.normpath(posixpath.join(posixpath.dirname(start), urllib.parse.unquote(_get(node, "href")))) for node in about.iter() if _local(node) == "item"}
        title = next((node.text for node in about.iter() if _local(node) == "title" and node.text), "")
        output = [f"# {title}"] if title else []
        for node in about.iter():
            name = parts.get(_get(node, "idref")) if _local(node) == "itemref" else None
            if name in names:
                output.append(web(_read(box, name))[1])
        return "\n\n".join(part for part in output if part)


def mail(path):
    message = email.message_from_bytes(Path(path).read_bytes(), policy=email.policy.default)
    body = message.get_body(("plain", "html"))
    text = code.written(body.get_payload(decode=True) or b"", body.get_content_charset()) if body else ""
    if body and body.get_content_type() == "text/html":
        text = web(text)[1]
    lines = [f"{name}: {message[name]}" for name in ("From", "To", "Cc", "Date", "Subject") if message[name]]
    lines += [f"Attachment: {part.get_filename()}" for part in message.iter_attachments() if part.get_filename()]
    return "\n".join(lines) + "\n\n" + text.strip()


def pdf(path):
    if shutil.which("pdftotext"):
        result = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", str(path), "-"], capture_output=True, timeout=90)
        text = result.stdout.decode("utf-8", "replace").strip()
        if text:
            return text
        if b"assword" in result.stderr:
            raise ValueError("This PDF is locked with a password")
    data = Path(path).read_bytes()
    output = []
    for match in re.finditer(rb"stream\r?\n(.*?)endstream", data, re.S):
        block = match.group(1)
        try:
            block = zlib.decompressobj().decompress(block, 60 << 20)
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
        raise Scanned("This PDF contains no readable text. It is probably scanned. A model that understands images can read it")
    return text


def old(path, ending):
    from .office import preview
    if not preview.program():
        raise ValueError(f"Reading {path.suffix} files needs LibreOffice, which is not installed")
    with tempfile.TemporaryDirectory(prefix="atlas-") as folder:
        return extract(preview.office(path, ending, Path(folder) / f"read{ending}"))


def extract(path):
    path, begun = Path(path), time.monotonic()
    info = path.stat()
    mark = (str(path), info.st_mtime_ns, info.st_size)
    text = kept.get(mark)
    if text is None:
        text = drawn(path, info.st_size)
        if time.monotonic() - begun > 0.4 and len(text) < 32_000_000:
            kept.clear()
            kept[mark] = text
    return text


def drawn(path, size):
    ending = path.suffix.lower()
    if size > 80 << 20:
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
        if ending in OLD:
            return old(path, OLD[ending])
        if ending == ".epub":
            return book(path)
        if ending == ".eml":
            return mail(path)
        if ending in (".zip", ".whl", ".jar"):
            with zipfile.ZipFile(path) as box:
                return "\n".join(f"{item.filename}  {item.file_size} bytes" for item in box.infolist()[:500])
    except (zipfile.BadZipFile, KeyError, IndexError, StopIteration, ElementTree.ParseError) as error:
        raise ValueError("This document is damaged and cannot be read") from error
    data = path.read_bytes()
    if not code.plain(data):
        raise ValueError(f"{path.name} is not a text file")
    return code.decoded(data)[0]
