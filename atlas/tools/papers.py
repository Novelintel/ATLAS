import re
import tempfile
from pathlib import Path

from .. import documents, undo
from ..office import edit_pdf, edit_sheet, edit_slides, edit_word, preview
from ..office.look import choose
from ..office.markup import blocks, plain
from ..office.package import store
from ..office.rework import END
from ..paths import sensitive
from ..permissions import require
from . import choice, tool
from .files import locate, present, reveal, short, write_file

KINDS = {".docx": "Word", ".xlsx": "Excel", ".pptx": "PowerPoint", ".pdf": "PDF"}
PLAIN = {".html", ".htm", ".css", ".js", ".ts", ".json", ".md", ".txt", ".py", ".sh", ".svg", ".xml", ".yaml", ".yml", ".toml", ".ini"}
MAKE = {"docx": ".docx", "word": ".docx", "xlsx": ".xlsx", "excel": ".xlsx", "pptx": ".pptx", "powerpoint": ".pptx", "pdf": ".pdf"}
INVENTED = re.compile(r"^[ \t]*!\[[^\]\n]*\]\(/?[\w -]+\)[ \t]*\n\s*(?=(?:```|:::|\[)?[ \t]*chart[\]:]?[ \t]*$)", re.M | re.I)


def counted(number, name):
    return f"{number} {name}{'' if number == 1 else 's'}"


def checked(run, content, folder):
    def resolve(match):
        target = match.group(2).strip().strip("<>")
        if re.match(r"(https?|data):", target):
            raise ValueError(f"Save the picture {target[:80]} on this computer first, then use its path")
        path = locate(run, target.removeprefix("file://"))
        if not path.exists() and not target.startswith(("/", "~")):
            path = folder / target
        if not path.is_file() or not documents.is_image(path):
            graph = re.search(r"chart|graph|diagram|plot|pie", match.group(0), re.I)
            raise ValueError(f"The picture {target} does not exist" + (". A chart is not a picture. Write it below the table as a block of these lines: ```chart, then type: pie, then title: ..., then ```" if graph else ""))
        require(run, "files_read", f"Read {short(path)}", forced=sensitive(path))
        return f"![{match.group(1)}](<{path}>)"

    pieces = re.split(r"(```.*?```)", INVENTED.sub("", str(content)), flags=re.S)
    pieces[::2] = [re.sub(r"!\[([^\]]*)\]\((<[^>]+>|[^)\s]+)(?:\s+\"[^\"]*\")?\)", resolve, piece) for piece in pieces[::2]]
    return "".join(pieces)


def worded(block):
    texts = [plain(part["runs"]) for part in [block, *block.get("items", [])] if part.get("runs")]
    texts += [cell for row in [block.get("head", []), *block.get("rows", [])] for cell in row] if block["kind"] == "table" else [block["text"]] if block["kind"] == "code" else []
    return sum(len(text.split()) for text in texts)


def inner(found):
    for block in found:
        yield block
        yield from inner(block.get("blocks", []))


def looked(content):
    found, counts = list(inner(blocks(content))), []
    for block in found:
        if block["kind"] == "chart" and not block["columns"] and not any(value is not None for item in block["series"] for value in item["values"]):
            raise ValueError(f"The chart {block['title']} has no numbers. Write one line for each series, for example Sales: 120, 150, 170".replace("  ", " "))
    for kind, name in (("table", "table"), ("chart", "chart"), ("image", "picture")):
        count = sum(block["kind"] == kind for block in found)
        if count:
            counts.append(counted(count, name))
    return found, counts


def told(made):
    lines = [f"Sheet {sheet['name']}: {', '.join(sheet['tables']) or 'no table'}" for sheet in made["sheets"]]
    if made["results"]:
        shown = [f"{spot} = {value}" for spot, value in made["results"].items()]
        lines.append(f"Calculated: {'; '.join(shown[:40])}" + (f" and {len(shown) - 40} more" if len(shown) > 40 else ""))
    if made["wrong"]:
        lines.append("These formulas give an error, correct them: " + "; ".join(f"{name} {spot} {formula} gives {problem}" for name, spot, formula, problem in made["wrong"][:12]))
    if made["open"]:
        lines.append(f"{counted(made['open'], 'formula')} will be calculated when the file is opened")
    return "\n".join(lines)


def swap(run, target, build):
    change = undo.before(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    result = build()
    undo.after(run, change)
    run.produced(target)
    return result


@tool("create_document", "Create a finished Word, Excel, PowerPoint or PDF file with a clean layout. The ending of path decides the kind: .docx, .xlsx, .pptx or .pdf. Write the content in Markdown: headings, **bold**, lists, tables, > quotes, ![text](/path/picture.png), [new page]. A chart is a ```chart block with the lines type: bar, line, area or pie, title: ..., labels: A, B, C and Name: 3, 5, 8 for each series, or only type: right below a table. Excel: one heading and one table per sheet. The table starts in A1 with the header in row 1, formulas such as =SUM(B2:B9) are calculated. PowerPoint: every heading starts a slide, a line Notes: ... becomes speaker notes.", {
    "path": lambda run: "File name inside the project folder, for example Report.docx" if getattr(run, "folder", "") else "Where to save it, for example ~/Documents/Report.docx", "content": "Complete content in Markdown", "title?": "Title in the file properties", "look?": choice("modern is sans serif, classic is serif", "modern", "classic"), "colour?": "Main colour, for example green or #3F7A56", "landscape?": {"type": "boolean", "description": "Wide pages"},
}, "files_write", lambda a: f"creating {short(a.get('path', ''))}")
def create_document(run, path, content, title="", look="modern", colour="", landscape=False):
    target = locate(run, path)
    kind = target.suffix.lower()
    if kind in PLAIN:
        return write_file(run, path, content)
    if kind not in KINDS:
        raise ValueError("The path must end with .docx, .xlsx, .pptx or .pdf")
    if target.is_dir():
        raise ValueError(f"{short(target)} is a folder")
    content = checked(run, content, target.parent)
    found, counts = looked(content)
    require(run, "files_write", f"{'Replace' if target.exists() else 'Create'} {short(target)}", content, forced=sensitive(target))
    style = choose(look, colour)
    made = {}

    def build():
        with tempfile.TemporaryDirectory(prefix="atlas-") as folder:
            fresh = Path(folder) / f"made{kind}"
            made.update(preview.compose(fresh, content, title or (target.stem if kind == ".xlsx" else ""), style, bool(landscape)))
            store(target, fresh.read_bytes())

    swap(run, target, build)
    present(run, target)
    size = told(made) if kind == ".xlsx" else counted(made["slides"], "slide") if kind == ".pptx" else counted(edit_pdf.count(target), "page") if kind == ".pdf" else counted(sum(map(worded, found)), "word")
    return f"Saved the {KINDS[kind]} file {target}\n{size}" + (f"\nIt contains {', '.join(counts)}" if counts else "")


@tool("edit_document", "Change an existing Word, Excel, PowerPoint or PDF file and keep its design. Read it first. replace: put text in place of find everywhere. find can also be whole lines, list points or table rows as read_file shows them. add: Word: Markdown after the heading, sentence or table row given in where, else at the end. Excel: a Markdown table with the new rows, they go below the table and above its total, or before row where, and ```chart blocks. A new name in sheet makes a new sheet. PowerPoint: new slides after slide number where, or list points or table rows for the slide where. remove: Word: the paragraph, table row or whole section given in where. Excel: rows such as 4-6. PowerPoint and PDF: slides or pages such as 2,5-7. cells: Excel cells such as {\"B5\": 12, \"C5\": \"=B5*2\"}. pages: PDF: keep only the pages in where, in that order. join: join the PDF files in files. convert: also save it in the format of save_as.", {
    "path": "The file", "action": choice("What to do", "replace", "add", "remove", "cells", "pages", "join", "convert"), "find?": "replace: the exact old text", "text?": "replace: the new text, always needed. add: the new content", "where?": "Place, see above", "sheet?": "Excel: name of the sheet, default is the first", "cells?": {"type": "object", "description": "cells: cell and new value or formula", "additionalProperties": True},
    "files?": {"type": "array", "items": {"type": "string"}, "description": "join: the PDF files in order"}, "save_as?": "Save the result here instead of changing the file. Needed for convert, for example ~/Report.pdf",
}, "files_write", lambda a: f"{'converting' if a.get('action') == 'convert' else 'joining' if a.get('action') == 'join' else 'editing'} {short(a.get('path', ''))}")
def edit_document(run, path, action, find="", text=None, where="", sheet="", cells=None, files=(), save_as=""):
    source = locate(run, path)
    target = locate(run, save_as) if save_as else source
    kind, where = source.suffix.lower(), str(where or "").strip()
    if action == "join":
        joined = [locate(run, item) for item in files or []]
        if len(joined) < 2 and source.is_file():
            joined = [source, *joined]
        if len(joined) < 2:
            raise ValueError("files needs at least two PDF files")
        for item in joined:
            if not item.is_file() or item.suffix.lower() != ".pdf":
                raise ValueError(f"{short(item)} is not a PDF file. Use convert first")
            require(run, "files_read", f"Read {short(item)}", forced=sensitive(item))
        require(run, "files_write", f"Join {len(joined)} PDF files into {short(target)}", "\n".join(short(item) for item in joined), forced=sensitive(target))
        total = swap(run, target, lambda: edit_pdf.join(joined, target))
        present(run, target)
        return f"Saved {target} with {counted(total, 'page')}"
    if not source.is_file():
        raise ValueError(f"{short(source)} does not exist")
    if action == "convert":
        ending = MAKE.get(str(text or "").strip().lower().lstrip("."))
        if not save_as and ending:
            target = source.with_suffix(ending)
        if target == source:
            raise ValueError("convert needs save_as with the new ending, for example ~/Report.pdf")
        require(run, "files_write", f"Save {short(source)} as {short(target)}", forced=sensitive(source) or sensitive(target))
        swap(run, target, lambda: preview.convert(source, target))
        present(run, target)
        return f"Saved {target}"
    if kind not in KINDS and kind != ".xlsm" or action == "cells" and kind not in (".xlsx", ".xlsm") or action == "pages" and kind != ".pdf":
        raise ValueError(f"{action} does not work with {kind or 'this kind of'} files" + ("" if kind in KINDS else ". Convert it to .docx, .xlsx or .pptx first, or use edit_file for text files"))
    if save_as and target.suffix.lower() != kind:
        raise ValueError("save_as must keep the ending. Use convert to change the format")
    if kind == ".pdf" and action in ("replace", "add"):
        raise ValueError("The text of a PDF cannot be changed. Read it and create a new file, or join it with another PDF")
    if action == "replace" and not find:
        raise ValueError("replace needs find with the exact old text")
    if action == "replace" and text is None:
        raise ValueError("replace needs text with the new text. Give an empty text to delete the old one")
    text = str(text or "")
    if action == "add" and not text:
        raise ValueError("add needs text")
    if action in ("remove", "pages") and not where:
        raise ValueError(f"{action} needs where")
    if action == "cells" and not (isinstance(cells, dict) and cells):
        raise ValueError("cells needs values such as {\"B5\": 12}")
    if action == "add":
        text = checked(run, text, source.parent)
    about = {"replace": f"- {find}\n+ {text}", "add": text, "remove": f"Remove {where}", "pages": f"Keep the pages {where}", "cells": "\n".join(f"{key}: {value}" for key, value in (cells or {}).items())}.get(action, "")
    require(run, "files_write", f"Change {short(source)}" if target == source else f"Save a changed copy of {short(source)} as {short(target)}", about, forced=sensitive(source) or sensitive(target))
    reveal(run, source)
    result = swap(run, target, lambda: act(source, target, kind, action, find, text, where, sheet, cells))
    present(run, target)
    return f"{result}\nSaved {target}"


def act(source, target, kind, action, find, text, where, sheet, cells):
    if action == "replace":
        if kind in (".docx", ".pptx"):
            editor = edit_word if kind == ".docx" else edit_slides
            lines = editor.exchange(source, find, text, target) if "\n" in find.strip() + text.strip() else ""
            done = 0 if lines else editor.replace(source, find, text, target)
            lines = lines or not done and editor.exchange(source, find, text, target)
            if lines:
                return lines
        else:
            done = edit_sheet.replace(source, find, text, sheet, target)
            found = edit_sheet.exchange(source, find, text, sheet, target) if not done and "|" in find else None
            if found:
                return report(*found)
        if done:
            return f"Replaced {counted(done, 'place')}"
        raise ValueError("The old text was not found. Read the file and copy whole lines exactly" + (". For numbers use cells, for new rows use add with text such as | Phone | 25 |" if kind in (".xlsx", ".xlsm") else ""))
    if kind == ".pdf":
        total = edit_pdf.count(source)
        chosen = edit_pdf.numbers(where, total)
        keep = chosen if action == "pages" else [number for number in range(1, total + 1) if number not in chosen]
        if not keep:
            raise ValueError("At least one page must stay")
        return f"The file has {counted(edit_pdf.keep(source, keep, target), 'page')} now"
    if kind == ".docx":
        if action == "add":
            return f"Added {counted(edit_word.add(source, text, where, target), 'part')}"
        return f"Removed {edit_word.remove(source, where, target)}"
    if kind == ".pptx":
        if action == "add":
            joined = edit_slides.join(source, text, where, target)
            if joined:
                return f"Added {counted(joined, 'line')}"
            place = int(re.sub(r"\D", "", where) or 0)
            made = edit_slides.add(source, text, place, target)
            return f"Added {counted(len(made), 'slide')}: {', '.join(map(str, made))}"
        return f"Removed {counted(edit_slides.remove(source, edit_pdf.numbers(where, len(edit_slides.order(edit_slides.Opened(source)))), target), 'slide')}"
    owner = edit_sheet.known(source, where) if re.search(r"[^\W\d]", where) else ""
    if owner or END.fullmatch(where):
        sheet, where = owner or sheet, ""
    if action == "remove" and not where:
        raise ValueError("remove needs where with the rows, for example 4-6")
    if action == "cells":
        done, wrong, results = edit_sheet.fill(source, cells, sheet, target)
        return report(f"Filled {', '.join(done[:30])}", wrong, results)
    return report(*(edit_sheet.rows(source, text, sheet, where, target) if action == "add" else edit_sheet.remove(source, where, sheet, target)))


def report(said, wrong, results):
    if results:
        said += f"\nCalculated: {'; '.join(f'{spot} = {value}' for spot, value in list(results.items())[:40])}"
    if wrong:
        said += f"\nThese formulas give an error: {'; '.join(wrong[:12])}"
    return said
