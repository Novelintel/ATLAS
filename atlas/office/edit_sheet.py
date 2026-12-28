import io
import re
from xml.etree import ElementTree

from . import charts
from . import look as looks
from . import sheet as sheets
from .formulas import Book, Problem, Unknown, check, column, english, letters, shown, spot, tokens
from .markup import GRID, TOTAL, chart, plain, runs
from .markup import cells as cut
from .markup import number as amount
from .opened import XML, Opened, each, local, near
from .rework import align, spans, written

MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
S = "{" + MAIN + "}"
AFTER = ("legacyDrawing", "legacyDrawingHF", "drawingHF", "picture", "oleObjects", "controls", "webPublishItems", "tableParts", "extLst")
BUILT = {1: "0", 2: "0.00", 3: "#,##0", 4: "#,##0.00", 5: '"$"#,##0', 6: '"$"#,##0', 7: '"$"#,##0.00', 8: '"$"#,##0.00', 9: "0%", 10: "0.00%", 11: "0.00E+00", 12: "0.00", 13: "0.00", 14: "dd/mm/yyyy", 15: "d-mmm-yy", 16: "d-mmm", 17: "mmm-yy", 18: "h:mm AM/PM", 19: "h:mm:ss AM/PM", 20: "h:mm", 21: "h:mm:ss", 22: "dd/mm/yyyy h:mm", 37: "#,##0", 38: "#,##0", 39: "#,##0.00", 40: "#,##0.00", 45: "mm:ss", 46: "h:mm:ss", 47: "mm:ss", 49: "@"}


def shifted(formula, home, target, at, count, relative=None, grow=False):
    pieces, out, last = tokens(formula), "", 0
    for kind, text in pieces:
        place = formula.index(text, last)
        out += formula[last:place]
        last = place + len(text)
        if kind != "place":
            out += text
            continue
        name, mark, rest = text.rpartition("!")
        owner = name.strip("'").replace("''", "'") if mark else home
        if relative:
            out += name + mark + ":".join(moved(part, relative) for part in rest.split(":"))
        elif owner.lower() != target.lower():
            out += text
        else:
            fresh = span(rest, at, count, grow)
            out += "#REF!" if fresh is None else name + mark + fresh
    return out + formula[last:]


def moved(part, by):
    found = re.fullmatch(r"(\$?)([A-Za-z]*)(\$?)(\d*)", part)
    across = found.group(2) if found.group(1) or not found.group(2) else letters(max(1, column(found.group(2)) + by[0]))
    down = found.group(4) if found.group(3) or not found.group(4) else str(max(1, int(found.group(4)) + by[1]))
    return found.group(1) + across + found.group(3) + down


def span(text, at, count, grow=False):
    parts = [re.fullmatch(r"(\$?[A-Za-z]*\$?)(\d*)", part) for part in text.split(":")]
    if any(not part or not part.group(2) for part in parts):
        return text
    rows = [int(part.group(2)) for part in parts]
    first, last = rows[0], rows[-1]
    if count > 0:
        first, last = (first + count if first >= at else first), (last + count if last >= at - (grow and last > first) else last)
    else:
        gone = -count
        if first >= at and last < at + gone:
            return None
        first = first if first < at else at if first < at + gone else first - gone
        last = last if last < at else at - 1 if last < at + gone else last - gone
    fresh = [first, last][:len(parts)]
    return ":".join(part.group(1) + str(row) for part, row in zip(parts, fresh))


class File:
    def __init__(self, path):
        self.opened = Opened(path)
        self.main = self.opened.main()
        book = self.opened.tree(self.main)
        self.names, self.sources = [], {}
        for node in near(book, "sheets"):
            source = self.opened.target(self.main, next((value for key, value in node.attrib.items() if key.endswith("}id")), ""))
            if source and "/worksheets/" in "/" + source:
                self.names.append(node.get("name"))
                self.sources[node.get("name")] = source
        if not self.names:
            raise ValueError("This file has no sheets")
        self.shared, self.styles = self.strings(), self.opened.linked(self.main, "styles")
        self.formats = {}

    def strings(self):
        found = self.opened.linked(self.main, "sharedStrings")
        return ["".join(node.text or "" for node in item.iter() if local(node) == "t" and not self.phonetic(item, node)) for item in self.opened.tree(found[0]) if local(item) == "si"] if found and found[0] in self.opened.parts else []

    def phonetic(self, item, node):
        return any(node in list(part) for part in item if local(part) == "rPh")

    def sheet(self, name=""):
        if not name:
            return self.names[0]
        found = next((known for known in self.names if known.lower() == str(name).strip().lower()), None)
        if not found:
            raise ValueError(f"There is no sheet called {name}. Sheets: {', '.join(self.names)}")
        return found

    def data(self, name):
        return near(self.opened.tree(self.sources[name]), "sheetData")

    def pattern(self, style):
        if not self.formats:
            self.formats[0] = ""
            if self.styles:
                tree = self.opened.tree(self.styles[0])
                own = {int(node.get("numFmtId")): node.get("formatCode") for node in each(tree, "numFmts")}
                for at, node in enumerate(each(tree, "cellXfs")):
                    key = int(node.get("numFmtId") or 0)
                    self.formats[at] = own.get(key) or BUILT.get(key, "")
        return self.formats.get(int(style or 0), "")

    def content(self, node):
        formula, value, kind = near(node, "f"), near(node, "v"), node.get("t")
        text = value.text if value is not None else None
        if kind == "s" and text and text.isdigit():
            text = self.shared[int(text)] if int(text) < len(self.shared) else ""
        elif kind == "inlineStr":
            text = "".join(part.text or "" for part in node.iter() if local(part) == "t")
        elif kind == "b" and text is not None:
            text = text == "1"
        elif text is not None and kind not in ("str", "e", "d"):
            try:
                number = float(text)
                text = int(number) if number == int(number) and abs(number) < 1e15 and "." not in text and "E" not in text.upper() else number
            except (ValueError, OverflowError):
                pass
        return ("=" + (formula.text or "") if formula is not None and formula.text else None), text, kind

    def told(self, item):
        text = shown(item["value"], self.pattern(item["style"])) if item["value"] is not None else "?"
        return f"{text} ({item['formula']})" if item["formula"] else text

    def stream(self, name):
        holder = None
        for event, node in ElementTree.iterparse(io.BytesIO(self.opened.parts[self.sources[name]]), ("start", "end")):
            if event == "start":
                holder = node if local(node) == "sheetData" else holder
            elif local(node) == "row" and holder is not None:
                yield node
                holder.clear()

    def cells(self, name):
        return dict(self.walk(name, self.data(name)))

    def walk(self, name, rows):
        groups, down = {}, 0
        for row in rows:
            down, across = int(row.get("r") or 0) or down + 1, 0
            for node in row:
                if local(node) != "c":
                    continue
                across, down = spot(node.get("r")) if node.get("r") else (across + 1, down)
                formula, value, kind = self.content(node)
                part = near(node, "f")
                if part is not None and part.get("t") == "shared":
                    if part.text:
                        groups[part.get("si")] = (across, down, part.text)
                    elif part.get("si") in groups:
                        first = groups[part.get("si")]
                        try:
                            formula = "=" + shifted(first[2], name, "", 0, 0, (across - first[0], down - first[1]))
                        except Unknown:
                            formula = None
                yield (across, down), {"formula": formula, "value": value, "kind": kind, "style": node.get("s"), "node": node}

    def loosen(self, name):
        known = self.cells(name)
        for item in known.values():
            part = near(item["node"], "f")
            if part is not None and part.get("t") == "shared" and item["formula"]:
                part.attrib.clear()
                part.text = item["formula"][1:]
        return known

    def row(self, name, down):
        data = self.data(name)
        place = 0
        for place, row in enumerate(data):
            number = int(row.get("r") or place + 1)
            if number == down:
                return row
            if number > down:
                break
        else:
            place = len(data)
        row = ElementTree.Element(S + "row", {"r": str(down)})
        data.insert(place, row)
        return row

    def cell(self, name, across, down):
        row, place = self.row(name, down), 0
        for place, node in enumerate(row):
            here = spot(node.get("r"))[0]
            if here == across:
                return node
            if here > across:
                break
        else:
            place = len(row)
        node = ElementTree.Element(S + "c", {"r": f"{letters(across)}{down}"})
        row.insert(place, node)
        return node

    def neighbour(self, name, across, down):
        known = {}
        for row in self.data(name):
            if int(row.get("r") or 0) in (1, down - 1, down):
                known |= {spot(node.get("r")): node.get("s") for node in row if node.get("r") and node.get("s")}
        if down > 2 and known.get((across, down - 1)) not in (None, known.get((across, 1))):
            return known[across, down - 1]
        left = known.get((across - 1, down))
        return self.styled(left, "") if left else None

    def put(self, name, place, text, style=None):
        across, down = place
        content, pattern = sheets.value(text) if isinstance(text, str) else (text, "")
        node = self.cell(name, across, down)
        old = near(node, "f")
        if old is not None and old.get("t") == "shared":
            self.loosen(name)
        if style is not None and not node.get("s"):
            node.set("s", style)
        if pattern and self.pattern(node.get("s")) in ("", "General"):
            node.set("s", self.styled(node.get("s"), pattern))
        fresh = ElementTree.fromstring(f'<x xmlns="{MAIN}">{sheets.cell(place, content, node.get("s") or 0)}</x>')[0]
        for part in list(node):
            node.remove(part)
        node.attrib.pop("t", None)
        if fresh.get("t"):
            node.set("t", fresh.get("t"))
        node.extend(list(fresh))

    def proper(self, text, name):
        if not hasattr(self, "words"):
            tables = [self.opened.tree(source) for sheet in self.names for source in self.opened.linked(self.sources[sheet], "table")]
            self.words = {str(node.get("name") or "").lower() for node in each(self.opened.tree(self.main), "definedNames")} | {str(table.get("displayName") or table.get("name") or "").lower() for table in tables}
        if not self.words.intersection(NAMED.findall(text.lower())):
            check(text, name)

    def tone(self, style):
        tree = self.opened.tree(self.styles[0]) if self.styles else None
        rows, fills = (near(tree, "cellXfs"), near(tree, "fills")) if tree is not None else (None, None)
        if rows is None or fills is None or int(style or 0) >= len(rows):
            return ""
        place = int(rows[int(style or 0)].get("fillId") or 0)
        mark = near(fills[place], "patternFill", "fgColor") if place < len(fills) else None
        found = (mark.get("rgb") or "")[-6:] if mark is not None else ""
        return found if re.fullmatch(r"[0-9A-Fa-f]{6}", found) and looks.light(found) < 0.5 else ""

    def region(self, name, first=0):
        cells = self.cells(name)
        filled = {down for (_, down), item in cells.items() if item["formula"] or item["value"] not in (None, "")}
        first = first or min(filled, default=1)
        last = first
        while last + 1 in filled:
            last += 1
        wide = max((across for (across, down), item in cells.items() if first <= down <= last and item["value"] not in (None, "")), default=1)

        def said(across, down):
            item = cells.get((across, down))
            if not item or item["value"] is None:
                return ""
            pattern = self.pattern(item["style"])
            return shown(item["value"], pattern) if sheets.dated(pattern) else str(item["value"])

        rows = [[said(across, down) for across in range(1, wide + 1)] for down in range(first, last + 1)]
        return {"kind": "table", "head": rows[0], "rows": rows[1:]}, first, next((down for down in sorted(filled) if down > last), 0)

    def dress(self):
        (table, first, _), found = self.region(self.names[0]), {}
        if sum(1 for item in table["head"] if item) < 2 or not table["rows"]:
            return found
        cells = self.cells(self.names[0])
        total = next((first + 1 + at for at, row in enumerate(table["rows"]) if at and TOTAL.match(row[0])), 0)
        for across in range(1, len(table["head"]) + 1):
            figure = isinstance((cells.get((across, first + 1)) or {}).get("value"), (int, float))
            for kind, down in (("head", first), ("body", first + 1), ("total", total)):
                style = (cells.get((across, down)) or {}).get("style")
                if style and (kind, figure) not in found:
                    found[kind, figure] = style if kind == "head" else self.styled(style, "")
        return found

    def plot(self, name, block, first=0):
        cells, made, start = self.cells(name), None, first
        while True:
            table, here, following = self.region(name, start)
            found = chart(block["lines"], table)
            if made is None or found["exact"]:
                made, home = found, here
            if first or found["exact"] or not following:
                break
            start = following
        first = home
        if not any(value is not None for item in made["series"] for value in item["values"]):
            raise ValueError(f"The sheet {name} has no numbers for this chart. Write one line for each series, for example Sales: 120, 150, 170")
        source, columns = self.sources[name], made["columns"]
        places, pattern = [("", "", "")] * len(made["series"]), ""
        if columns:
            get = lambda column, row: (cells.get((column + 1, row)) or {}).get("value")
            places, made = sheets.places_of(name, columns, first), sheets.live(made, get, first)
            pattern = self.pattern((cells.get((columns["values"][0] + 1, first + 1)) or {}).get("style"))
        drawing = next(iter(self.opened.linked(source, "drawing")), None)
        if not drawing:
            drawing = self.opened.add(self.opened.free("xl/drawings/drawing{}.xml"), f"<xdr:wsDr {sheets.DRAWN}/>", sheets.DRAWING)
            tree, link = self.opened.tree(source), self.opened.link(source, "drawing", drawing)
            spot = next((at for at, node in enumerate(tree) if local(node) in AFTER), len(tree))
            tree.insert(spot, ElementTree.Element(S + "drawing", {"{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id": link}))
        colour = looks.choose("modern", self.tone((cells.get((1, first)) or {}).get("style")))["colour"]
        part = self.opened.add(self.opened.free("xl/charts/chart{}.xml"), charts.xml(made, colour, places, pattern or "General"), charts.KIND)
        tree, link = self.opened.tree(drawing), self.opened.link(drawing, "chart", part)
        right, top, taken = max((across for across, _ in cells), default=0) + 1, 1, [0]
        for node in tree:
            start, end = near(node, "from"), near(node, "to")
            taken += [int(inner.get("id")) for inner in node.iter() if local(inner) == "cNvPr" and (inner.get("id") or "").isdigit()]
            if start is None or int(near(end if end is not None else start, "col").text) + 8 * (end is None) >= right:
                top = max(top, (int(near(end, "row").text) if end is not None else int(near(start, "row").text) + 16 if start is not None else 0) + 2)
        tree.append(ElementTree.fromstring(f"<x {sheets.DRAWN}>{sheets.anchor(right, top, max(taken) + 2, link, made.get('title'))}</x>")[0])
        return f"{letters(right + 1)}{top + 1}" + (f" from {letters(columns['labels'] + 1)}{first}:{letters(max(columns['values']) + 1)}{first + columns['rows']}" if columns else "")

    def styled(self, style, pattern):
        if not self.styles:
            return style or "0"
        tree = self.opened.tree(self.styles[0])
        formats = near(tree, "numFmts")
        key = 0 if not pattern else next((number for number, known in BUILT.items() if known == pattern and number < 14), None)
        if key is None:
            if formats is None:
                formats = ElementTree.Element(S + "numFmts", {"count": "0"})
                tree.insert(0, formats)
            key = next((int(node.get("numFmtId")) for node in formats if node.get("formatCode") == pattern), None)
            if key is None:
                key = max([163] + [int(node.get("numFmtId")) for node in formats]) + 1
                ElementTree.SubElement(formats, S + "numFmt", {"numFmtId": str(key), "formatCode": pattern})
                formats.set("count", str(len(formats)))
        rows = near(tree, "cellXfs")
        fresh = ElementTree.fromstring(ElementTree.tostring(rows[int(style or 0)]))
        fresh.set("numFmtId", str(key))
        fresh.set("applyNumberFormat", "1")
        for at, node in enumerate(rows):
            if node.attrib == fresh.attrib and ElementTree.tostring(node) == ElementTree.tostring(fresh):
                return str(at)
        rows.append(fresh)
        rows.set("count", str(len(rows)))
        self.formats = {}
        return str(len(rows) - 1)

    def shift(self, name, at, count, grow=False):
        for owner in self.names:
            for (_, down), item in self.loosen(owner).items():
                part = near(item["node"], "f")
                if part is None:
                    continue
                try:
                    if part.text:
                        part.text = shifted(part.text, owner, name, at, count, grow=grow and (owner != name or down >= at))
                except Unknown as problem:
                    raise ValueError(f"The formula {part.text} in {owner} cannot be moved safely") from problem
                if owner == name and part.get("ref"):
                    part.set("ref", span(part.get("ref"), at, count) or part.get("ref"))
        tree, data = self.opened.tree(self.sources[name]), self.data(name)
        for row in list(data):
            down = int(row.get("r"))
            if count < 0 and at <= down < at - count:
                data.remove(row)
            elif down >= at:
                row.set("r", str(down + count))
                for node in row:
                    if node.get("r"):
                        node.set("r", re.sub(r"\d+", str(down + count), node.get("r")))
        for node in tree.iter():
            if node is data or local(node) in ("c", "row", "f", "v", "dimension"):
                continue
            for key in ("ref", "sqref"):
                if node.get(key) and local(node) != "pane":
                    parts = [fresh for fresh in (span(part, at, count, grow and local(node) != "mergeCell") for part in node.get(key).split()) if fresh]
                    node.set(key, " ".join(parts) or node.get(key))
            if local(node) in ("formula", "formula1", "formula2") and node.text:
                try:
                    node.text = shifted(node.text, name, name, at, count)
                except Unknown:
                    pass
        merges = near(tree, "mergeCells")
        for item in list(merges) if merges is not None else []:
            if ":" not in item.get("ref") or len(set(item.get("ref").split(":"))) == 1:
                merges.remove(item)
        if merges is not None and not len(merges):
            tree.remove(merges)
        for source in self.opened.linked(self.sources[name], "table"):
            table = self.opened.tree(source)
            fresh = span(table.get("ref"), at, count, grow)
            if not fresh or int(re.findall(r"\d+", fresh)[1]) <= int(re.findall(r"\d+", fresh)[0]):
                raise ValueError("These rows cannot be removed because a table would be empty")
            for node in table.iter():
                if node.get("ref"):
                    node.set("ref", span(node.get("ref"), at, count, grow) or node.get("ref"))
        for source in self.opened.linked(self.sources[name], "drawing"):
            for node in self.opened.tree(source).iter():
                if local(node) == "row" and node.text and int(node.text) + 1 >= at:
                    node.text = str(max(at - 1, int(node.text) + count))
        for source in [part for part in self.opened.parts if re.match(r"xl/charts/chart[^/]*\.xml$", part)]:
            for holder in self.opened.tree(source).iter():
                node = near(holder, "f") if local(holder) in ("strRef", "numRef") else None
                if node is None or not node.text:
                    continue
                try:
                    fresh = shifted(node.text, "", name, at, count, grow=grow)
                except Unknown:
                    continue
                if fresh != node.text:
                    node.text = fresh
                    for kept in [part for part in holder if local(part).endswith("Cache")]:
                        holder.remove(kept)
        for node in each(self.opened.tree(self.main), "definedNames"):
            try:
                node.text = shifted(node.text or "", "", name, at, count, grow=grow)
            except Unknown:
                pass

    def finish(self, target=None):
        chain = self.opened.linked(self.main, "calcChain")
        for source in chain:
            self.opened.unlink(self.main, source)
            self.opened.drop(source)
        book = self.opened.tree(self.main)
        rule = near(book, "calcPr")
        if rule is None:
            rule = ElementTree.Element(S + "calcPr")
            before = [at for at, node in enumerate(book) if local(node) in ("workbookPr", "bookViews", "sheets", "functionGroups", "externalReferences", "definedNames")]
            book.insert(max(before) + 1, rule)
        rule.set("fullCalcOnLoad", "1")
        wrong = self.calculate()
        for name in self.names:
            tree, cells = self.opened.tree(self.sources[name]), self.cells(name)
            size = near(tree, "dimension")
            if size is not None and cells:
                size.set("ref", f"{letters(min(place[0] for place in cells))}{min(place[1] for place in cells)}:{letters(max(place[0] for place in cells))}{max(place[1] for place in cells)}")
        self.opened.save(target)
        return wrong

    def book(self):
        known = {name: self.cells(name) for name in self.names}
        return known, Book({name: {place: item["formula"] or item["value"] for place, item in cells.items() if item["formula"] or item["value"] is not None} for name, cells in known.items()})

    def calculate(self):
        known, book = self.book()
        wrong = []
        for name, cells in known.items():
            for (across, down), item in cells.items():
                if not item["formula"]:
                    continue
                node = item["node"]
                old = near(node, "v")
                try:
                    result = book.value(name, across, down)
                except Problem as problem:
                    result = problem
                    wrong.append(f"{name} {letters(across)}{down}: {problem}")
                except (Unknown, RecursionError):
                    if old is not None:
                        node.remove(old)
                    node.attrib.pop("t", None)
                    continue
                if old is None:
                    old = ElementTree.SubElement(node, S + "v")
                node.attrib.pop("t", None)
                if isinstance(result, bool):
                    node.set("t", "b")
                elif isinstance(result, Problem):
                    node.set("t", "e")
                elif isinstance(result, str):
                    node.set("t", "str")
                old.text = str(int(result)) if isinstance(result, bool) else str(result)
        return wrong


NAMED = re.compile(r"[^\W\d][\w.]*")


def known(path, text):
    wanted = str(text).strip("#'\" ").lower()
    return next((name for name in File(path).names if name.lower() == wanted), "")


def fill(path, cells, sheet="", target=None):
    file = File(path)
    name, done = file.sheet(sheet), []
    for key, text in cells.items():
        owner, mark, rest = str(key).rpartition("!")
        home = file.sheet(owner.strip("'")) if mark else name
        place = spot(rest)
        text = "" if text is None else text
        old, lost = file.cells(home).get(place), ""
        if isinstance(text, str) and text.startswith("=") and len(text) > 1:
            file.proper(text, home)
        elif old and old["formula"]:
            lost = f" (its formula {file.told(old).partition(' (')[2][:-1] or 'from before'} is gone, set it again if the cell should keep calculating)"
        file.put(home, place, text, file.neighbour(home, *place))
        done.append((f"{home} {rest.upper()}" if mark else rest.upper()) + lost)
    return done, file.finish(target), result(file, name, [key for key in cells if "!" not in str(key)])


def result(file, name, keys):
    cells = file.cells(name)
    found = {}
    for key in keys:
        item = cells.get(spot(str(key)))
        if item and item["formula"]:
            found[str(key).upper()] = shown(item["value"], file.pattern(item["style"])) if item["value"] is not None else "calculated when the file is opened"
    return found


def follow(formula, above, step, name):
    if not above:
        return formula
    try:
        same = "=" + shifted(english(above), name, "", 0, 0, (0, step))
        bare = lambda text: re.sub(r"\s+", "", re.sub(r"(?<=[A-Z])\d+", "#", english(text).upper()))
        return same if not formula or bare(formula) == bare(same) else formula
    except Unknown:
        return formula


def lined(text, wide):
    lines = str(text).strip().split("\n")
    if "```" in text or lines[0][:1] in ("[", "{") or any("|" in line and GRID.match(line) for line in lines):
        return text
    if "|" not in text:
        parts = [re.split(r"\t|;|,\s", line) for line in lines]
        if wide < 2 or any(len(part) != wide for part in parts):
            return text
        lines = [f"| {' | '.join(part.strip() for part in row)} |" for row in parts]
    first = next(at for at, line in enumerate(lines) if "|" in line)
    return "\n".join([*lines[:first + 1], "|" + "---|" * len(cut(lines[first])), *lines[first + 1:]])


def trimmed(table, wide, last=""):
    table = [row for row in table if str(row[0]).strip() or [str(item).strip() for item in row[1:]] != [letters(at) for at in range(1, len(row))]]
    numbers = [str(row[0]).strip() for row in table]
    numbers = numbers[1:] if numbers and not numbers[0] else numbers
    if not numbers or min(map(len, table)) <= wide or not all(item.isdigit() for item in numbers):
        return table
    start = int(numbers[0])
    return table if [int(item) for item in numbers] != list(range(start, start + len(numbers))) or last == str(start - 1) else [row[1:] for row in table]


def lines(file, name, where):
    found = re.fullmatch(r"\D*(\d+)(?:\s*(?:-|\u2013|to|:|and)\s*[A-Za-z ]*(\d+))?\D*", where)
    if found:
        first, last = int(found[1]), int(found[2] or found[1])
        if not 0 < first <= last:
            raise ValueError(f"{where} is not a range such as 4-6")
        return first, last
    texts = {(down, across): str(item["value"]).strip() for (across, down), item in file.cells(name).items() if item["value"] not in (None, "")}
    hits = [(len(text), -down) for (down, _), text in texts.items() if len(text) > 1 and re.search(rf"(?<!\w){re.escape(text)}(?!\w)", where, re.I)]
    if not hits:
        first = {}
        for (down, _), text in sorted(texts.items()):
            first.setdefault(down, text)
        raise ValueError(f"{where} is not a row or a range such as 4-6. Rows: {', '.join(f'{down} {text[:30]}' for down, text in list(first.items())[:40])}")
    return -max(hits)[1], -max(hits)[1]


def before(file, name, where):
    if not where:
        return 0
    first, last = lines(file, name, where)
    after = re.search(r"\b(after|below|under|beneath|behind|following)\b", where, re.I)
    named = not re.search(r"\d|\b(before|above|over)\b", where, re.I) and not TOTAL.search(where)
    return last + 1 if after or named else first


def alike(told, text):
    value, _, formula = told.partition(" (=")
    return text.lower() in {told.lower(), value.lower(), f"={formula[:-1]}".lower() if formula else value.lower()} or bool(amount(text)) and amount(text) == amount(value)


def exchange(path, old, new, sheet="", target=None):
    file = File(path)
    old, new = ([line["row"] for line in written(text) if line["kind"] == "row"] for text in (old, new))
    for name in [file.sheet(sheet)] if sheet else file.names:
        seen = {}
        for (across, down), item in file.cells(name).items():
            seen.setdefault(down, {})[across] = file.told(item) if item["formula"] or item["value"] not in (None, "") else ""
        wide = max((across for row in seen.values() for across, text in row.items() if text), default=0)
        wanted, fresh = trimmed(old, wide), trimmed(new, wide)
        fits = lambda down: all(alike(seen.get(down + step, {}).get(across, ""), row[across - 1] if across <= len(row) else "") for step, row in enumerate(wanted) for across in range(1, max(wide, len(row)) + 1))
        start = next((down for down in sorted(seen) if wanted and fits(down)), 0)
        if start:
            break
    else:
        return None
    head = [seen[min(down for down, row in seen.items() if any(row.values()))].get(across, "") for across in range(1, wide + 1)]
    if len(fresh) > 1 and same(fresh[0], head) and not same(wanted[0], head):
        fresh = fresh[1:]
    down, added, kept, count = start, set(), {}, {"changed": 0, "added": 0, "removed": 0}
    named = lambda rows: [{"kind": "row", "row": row} for row in rows]
    for one, two in align(named(wanted), named(fresh)):
        if two is None:
            file.shift(name, down, -1)
            count["removed"] += 1
            continue
        if one is None:
            insert(file, name, [fresh[two]], down, True)
            added.add(down)
            count["added"] += 1
        else:
            kept[down] = wanted[one]
        down += 1
    cells = file.cells(name)
    for down, row in enumerate(fresh, start):
        touched = False
        for across, text in enumerate(row, 1):
            item = cells.get((across, down))
            now = file.told(item) if item and (item["formula"] or item["value"] not in (None, "")) else ""
            text = re.sub(r"^.* \((=.*)\)$", r"\1", text)
            if alike(now, text) or down in added and not text or down in kept and kept[down][across - 1:across] == row[across - 1:across]:
                continue
            if text.startswith("="):
                file.proper(text, name)
            file.put(name, (across, down), text, file.neighbour(name, across, down))
            touched = True
        count["changed"] += touched and down not in added
    said = ", ".join(f"{amount} row{'s' if amount != 1 else ''} {what}" for what, amount in count.items() if amount) or "Nothing had to change"
    wrong = file.finish(target)
    return f"{name}: {said}", wrong, result(file, name, [f"{letters(across)}{down}" for down in range(start, start + len(fresh)) for across in range(1, wide + 1)])


def rows(path, text, sheet="", where="", target=None):
    file = File(path)
    parts = sheets.parse(lined(text, len(file.region(file.sheet(sheet) if sheet.lower() in [known.lower() for known in file.names] else file.names[0])[0]["head"])), {"kind": "table", "head": [""], "rows": []})
    table, graphs = [row for part in parts for table in part["tables"] for row in table], [block for part in parts for _, block in part["charts"]]
    title = str(sheet).strip() or next((part["name"] for part in parts if part["name"]), "")
    name = next((known for known in file.names if known.lower() == title.lower()), None)
    if not name and title:
        first = file.region(file.names[0], 0)[0]["head"]
        titles = [str(item).strip().lower() for item in table[0]] if table else []
        if sheet or titles and titles != [item.lower() for item in first[:len(titles)]] and not any(amount(item) for item in titles):
            if not table:
                file.sheet(title)
            return fresh(file, parts, title, target)
    name = name or file.names[0]
    said, keys = [], []
    if table:
        words, keys = insert(file, name, table, before(file, name, where))
        said.append(words)
    if graphs:
        file.calculate()
        said += [f"Chart added to {name} at {file.plot(name, block)}" for block in graphs]
    wrong = file.finish(target)
    return "\n".join(said), wrong, result(file, name, keys)


def same(row, other):
    return [str(item).strip().lower() for item in row] == [str(item).strip().lower() for item in other[:len(row)]]


def insert(file, name, table, place, whole=False):
    cells = file.cells(name)
    said = lambda across, down: str((cells.get((across, down)) or {}).get("value") or "").strip()
    filled = {down for (_, down), item in cells.items() if item["formula"] or item["value"] not in (None, "")}
    first = min(filled, default=1)
    last = first
    while last + 1 in filled:
        last += 1
    table = trimmed(table, max((across for across, down in cells if down in filled and first <= down <= last and said(across, down)), default=0), said(1, last))
    if not whole and filled and table and same(table[0], [said(across, first) for across in range(1, len(table[0]) + 1)]):
        table = table[1:]
    if not table:
        raise ValueError("This text has no new row. Write the row below the header, for example | Phone | 25 |")
    at = place or (first if not filled else last if last > first + 1 and TOTAL.match(said(1, last)) else last + 1)
    source = at - 1 if at - 1 > first else at if at <= last and not TOTAL.match(said(1, at)) else 0
    wide = max([across for across, down in cells if down == source] + [len(row) for row in table]) if source else max((len(row) for row in table), default=0)
    if filled:
        file.shift(name, at, len(table), True)
    for step, row in enumerate(table):
        for across in range(1, wide + 1):
            text, old = str(row[across - 1]).strip() if across <= len(row) else "", cells.get((across, source))
            if old and old["formula"] and (not text or text.startswith("=")):
                text = follow(text, old["formula"], at + step - source, name)
            if text.startswith("="):
                file.proper(text, name)
            if text or old and old["style"]:
                file.put(name, (across, at + step), text, old["style"] if old else None)
    keys = [f"{letters(across)}{at + step}" for step in range(len(table)) for across in range(1, wide + 1)]
    return f"{len(table)} row{'s' if len(table) != 1 else ''} added to {name} at row {at}{'' if len(table) == 1 else f' to {at + len(table) - 1}'}", keys


def fresh(file, found, title, target):
    opened = file.opened
    parts = [part for part in found if part["tables"]]
    taken = {name.lower() for name in file.names}
    book = opened.tree(file.main)
    made, starts, dress = [], {}, file.dress()
    lines = near(opened.tree(file.sources[file.names[0]]), "sheetFormatPr")
    tall = f'<sheetFormatPr defaultRowHeight="{float(lines.get("defaultRowHeight") or 15)}" customHeight="1"/>' if lines is not None else ""
    for part in parts:
        name = sheets.tidy(title if len(parts) == 1 else part["name"] or title, taken)
        source = opened.add(opened.free("xl/worksheets/sheet{}.xml"), f'<worksheet {sheets.SPACE}><sheetPr><pageSetUpPr fitToPage="1"/></sheetPr>{tall}<sheetData/><pageMargins left="0.6" right="0.6" top="0.7" bottom="0.7" header="0.3" footer="0.3"/><pageSetup orientation="portrait" fitToHeight="0"/></worksheet>', f"{sheets.TYPE}.worksheet+xml")
        link = opened.link(file.main, "worksheet", source)
        holder = near(book, "sheets")
        number = max(int(node.get("sheetId")) for node in holder) + 1
        ElementTree.SubElement(holder, S + "sheet", {"name": name, "sheetId": str(number), "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id": link})
        file.names.append(name)
        file.sources[name] = source
        down, widths = 0, {}
        for at, table in enumerate(part["tables"]):
            starts[id(part), at] = (name, down + 1)
            figure = lambda text: bool(amount(text)) or str(text).strip().startswith("=")
            headed, wide = len(table) > 1 and not any(figure(item) for item in table[0]), max((len(row) for row in table), default=0)
            columns = [any(across < len(row) and figure(row[across]) for row in table[1:]) for across in range(wide)]
            for step, row in enumerate(table):
                down += 1
                kind = "head" if headed and not step else "total" if step and TOTAL.match(re.sub(r"\*", "", str(row[0] if row else ""))) else "body"
                for across, item in enumerate(row, 1):
                    style = dress.get((kind, columns[across - 1])) or dress.get((kind, False))
                    if str(item).strip() or style:
                        if str(item).startswith("="):
                            file.proper(str(item), name)
                        file.put(name, (across, down), str(item), style)
                        widths[across] = max(widths.get(across, 8), min(60, len(plain(runs(str(item))))))
            down += 1
        tree = opened.tree(source)
        columns = ElementTree.fromstring(f'<cols xmlns="{MAIN}">{"".join(f"<col min={chr(34)}{at}{chr(34)} max={chr(34)}{at}{chr(34)} width={chr(34)}{wide * 1.1 + 3:.1f}{chr(34)} customWidth={chr(34)}1{chr(34)}/>" for at, wide in sorted(widths.items()))}</cols>')
        tree.insert(next(at for at, node in enumerate(tree) if local(node) == "sheetData"), columns)
        made.append(name)
    graphs = [(home, part, block) for part in found for home, block in part["charts"]]
    if graphs:
        file.calculate()
    for home, part, block in graphs:
        file.plot(*(lambda place: (place[0], block, place[1]))(starts.get((id(home[0]), home[1])) if home else starts.get((id(part), 0), (made[0], 1))))
    return f"New sheet {', '.join(made)}" + (f" with {len(graphs)} chart{'' if len(graphs) == 1 else 's'}" if graphs else ""), file.finish(target), {}


def remove(path, where, sheet="", target=None):
    file = File(path)
    name = file.sheet(sheet)
    first, last = lines(file, name, where)
    file.shift(name, first, first - last - 1)
    return f"Removed row {first}{f' to {last}' if last > first else ''} of {name}", file.finish(target), {}


def replace(path, old, new, sheet="", target=None):
    file, count = File(path), 0
    for name in [file.sheet(sheet)] if sheet else file.names:
        for item in file.cells(name).values():
            found = spans(item["value"], old) if isinstance(item["value"], str) and not item["formula"] else []
            if not found:
                continue
            count, text = count + len(found), item["value"]
            for start, end in reversed(found):
                text = text[:start] + new + text[end:]
            node = item["node"]
            for part in list(node):
                node.remove(part)
            node.set("t", "inlineStr")
            ElementTree.SubElement(ElementTree.SubElement(node, S + "is"), S + "t", {f"{{{XML}}}space": "preserve"}).text = text
    if count:
        file.finish(target)
    return count
