import csv
import io
import json
import math
import re
from datetime import datetime

from . import charts
from . import look as looks
from .formulas import Book, Parser, Problem, Unknown, check, english, letters, serial, shown, stored
from .markup import blocks as split
from .markup import TOTAL, moment, number, plain, runs
from .package import Package, escape

SPACE = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
DRAWN = 'xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart"'
DRAWING = "application/vnd.openxmlformats-officedocument.drawing+xml"
TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml"


def value(text):
    text = str(text).strip()
    if text.startswith("'="):
        return "\u200b" + text[1:], ""
    if text.startswith("=") and len(text) > 1:
        return text, ""
    bare = re.sub(r"^\*\*(.*)\*\*$", r"\1", text).strip()
    if bare.startswith("=") and len(bare) > 1:
        return bare, ""
    found = number(bare)
    if found:
        return found
    when = moment(bare)
    if when:
        return serial(when), "yyyy-mm-dd hh:mm" if isinstance(when, datetime) else "yyyy-mm-dd" if bare[4:5] == "-" else "dd.mm.yyyy"
    if bare.upper() in ("TRUE", "FALSE"):
        return bare.upper() == "TRUE", ""
    return plain(runs(text)), ""


def tidy(name, taken):
    name = re.sub(r"[\[\]:*?/\\]", " ", name).strip().strip("'")[:31].strip() or "Sheet"
    fresh, count = name, 1
    while fresh.lower() in taken:
        count += 1
        fresh = f"{name[:28]} {count}"
    taken.add(fresh.lower())
    return fresh


def grid(text):
    sample = text.strip()
    if sample[:1] in "[{":
        try:
            data = json.loads(sample)
        except ValueError:
            data = None
        if data:
            data = data.get("sheets", [data]) if isinstance(data, dict) else data if data and isinstance(data[0], dict) and "rows" in data[0] else [{"name": "", "rows": data}]
            sheets = []
            for item in data:
                rows = item.get("rows") or []
                if rows and isinstance(rows[0], dict):
                    heads = list(dict.fromkeys(key for row in rows for key in row))
                    rows = [heads] + [[row.get(key, "") for key in heads] for row in rows]
                sheets.append({"name": item.get("name") or "", "tables": [[["" if cell is None else str(cell) for cell in row] for row in rows]], "charts": [], "notes": []})
            return sheets
    lines = [line for line in sample.splitlines() if line.strip()]
    mark = next((mark for mark in ("\t", ";", ",") if len(lines) > 1 and all(line.count(mark) for line in lines[:5]) and lines[0].count(mark) == lines[1].count(mark)), None)
    if mark and "|" not in lines[0] and not lines[0].startswith("#"):
        return [{"name": "", "tables": [list(csv.reader(io.StringIO(sample), delimiter=mark))], "charts": [], "notes": []}]
    return None


def parse(text, known=None):
    ready = grid(text)
    if ready:
        return ready
    sheets, name, title, home = [], "", "", None

    def now():
        if not sheets or sheets[-1]["name"] != name:
            sheets.append({"name": name, "tables": [], "charts": [], "notes": []})
        return sheets[-1]

    found = split(text, known)
    for at, block in enumerate(found):
        if block["kind"] == "heading":
            following = next((item for item in found[at + 1:] if item["kind"] not in ("text", "list", "quote", "rule")), None)
            if following and following["kind"] == "heading" and not sheets:
                title = plain(block["runs"])
                continue
            name = plain(block["runs"])
        elif block["kind"] == "table":
            sheet = now()
            sheet["tables"].append([block["head"]] + block["rows"] if any(block["head"]) else block["rows"])
            home = (sheet, len(sheet["tables"]) - 1)
        elif block["kind"] == "chart":
            now()["charts"].append((home if block["columns"] else None, block))
        elif block["kind"] == "code" and grid(block["text"]):
            now()["tables"] += [table for sheet in grid(block["text"]) for table in sheet["tables"]]
        elif block["kind"] in ("text", "list", "quote", "code"):
            words = plain(block["runs"]) if block["kind"] == "text" else block["text"] if block["kind"] == "code" else "\n".join("\u2022 " + plain(item["runs"]) for item in block["items"]) if block["kind"] == "list" else "\n".join(plain(item["runs"]) for item in block["blocks"] if "runs" in item)
            if sheets or name:
                now()["notes"].append(words)
            elif words.strip():
                title = title or words
    sheets = [sheet for sheet in sheets if sheet["tables"] or sheet["notes"] or sheet["charts"]]
    if not any(sheet["tables"] or known and sheet["charts"] for sheet in sheets):
        raise ValueError("A spreadsheet needs a table. Write it as a Markdown table, one heading per sheet")
    if title and not sheets[0]["name"]:
        sheets[0]["name"] = title
    return sheets


class Looks:
    def __init__(self, style):
        self.style, self.formats, self.kinds = style, [], [("", "", "", False)]

    def number(self, pattern):
        plain_ones = {"": 0, "0": 1, "0.00": 2, "#,##0": 3, "#,##0.00": 4, "0%": 9, "0.00%": 10, "@": 49}
        if pattern in plain_ones:
            return plain_ones[pattern]
        if pattern not in self.formats:
            self.formats.append(pattern)
        return 164 + self.formats.index(pattern)

    def get(self, kind="", pattern="", side="", wrap=False):
        key = (kind, pattern, side, wrap)
        if key not in self.kinds:
            self.kinds.append(key)
        return self.kinds.index(key)

    def xml(self):
        fonts = [("262626", False), ("FFFFFF", True), ("262626", True), ("5B5B58", False)]
        rows = []
        for kind, pattern, side, wrap in self.kinds:
            font = {"head": 1, "total": 2, "bold": 2, "note": 3}.get(kind, 0)
            place = f'<alignment{f" horizontal={chr(34)}{side}{chr(34)}" if side else ""}{" indent=" + chr(34) + "1" + chr(34) if side == "left" else ""} vertical="{"top" if wrap else "center"}"{" wrapText=" + chr(34) + "1" + chr(34) if wrap else ""}/>'
            rows.append(f'<xf numFmtId="{self.number(pattern)}" fontId="{font}" fillId="{2 if kind == "head" else 0}" borderId="{ {"cell": 1, "total": 2}.get(kind, 0)}" xfId="0" applyNumberFormat="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1">{place}</xf>')
        formats = "".join(f'<numFmt numFmtId="{164 + at}" formatCode="{escape(pattern)}"/>' for at, pattern in enumerate(self.formats))
        edge = lambda side, tone, thick="thin": f'<{side} style="{thick}"><color rgb="FF{tone}"/></{side}>'
        return f'''<styleSheet {SPACE}>{f'<numFmts count="{len(self.formats)}">{formats}</numFmts>' if formats else ""}<fonts count="{len(fonts)}">{"".join(f'<font>{"<b/>" if bold else ""}<sz val="10.5"/><color rgb="FF{tone}"/><name val="{self.style["font"]}"/><family val="2"/></font>' for tone, bold in fonts)}</fonts><fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FF{self.style["colour"]}"/><bgColor indexed="64"/></patternFill></fill></fills><borders count="3"><border><left/><right/><top/><bottom/><diagonal/></border><border><left/><right/><top/>{edge("bottom", "DEDED9")}<diagonal/></border><border><left/><right/>{edge("top", self.style["colour"])}{edge("bottom", self.style["colour"])}<diagonal/></border></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="{len(rows)}">{"".join(rows)}</cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>'''


def cell(place, content, style, result=None):
    spot = f'{letters(place[0])}{place[1]}'
    if isinstance(content, str) and content.startswith("=") and len(content) > 1:
        formula = escape(stored(english(content)))
        if isinstance(result, bool):
            return f'<c r="{spot}" s="{style}" t="b"><f>{formula}</f><v>{int(result)}</v></c>'
        if isinstance(result, Problem):
            return f'<c r="{spot}" s="{style}" t="e"><f>{formula}</f><v>{escape(str(result))}</v></c>'
        if isinstance(result, str):
            return f'<c r="{spot}" s="{style}" t="str"><f>{formula}</f><v>{escape(result)}</v></c>'
        return f'<c r="{spot}" s="{style}"><f>{formula}</f>{"" if result is None else f"<v>{result}</v>"}</c>'
    if content is None or content == "":
        return f'<c r="{spot}" s="{style}"/>'
    if isinstance(content, bool):
        return f'<c r="{spot}" s="{style}" t="b"><v>{int(content)}</v></c>'
    if isinstance(content, int) or isinstance(content, float) and math.isfinite(content):
        return f'<c r="{spot}" s="{style}"><v>{content!r}</v></c>'
    return f'<c r="{spot}" s="{style}" t="inlineStr"><is><t xml:space="preserve">{escape(str(content)[:32700])}</t></is></c>'


def dated(pattern):
    return bool(re.search(r"[yd]", re.sub(r'"[^"]*"', "", pattern)))


def guess(node, home, formats, names):
    see = lambda inner: guess(inner, home, formats, names)
    kind = node[0]
    if kind == "minus":
        return see(node[1])
    if kind in ("cell", "area"):
        sheet, left, top = names.get(str(node[1]).lower(), home), node[2], node[3]
        spots = [(left, top)] if kind == "cell" else [(across, down) for across in range(left, (node[4] or left) + 1) for down in range(top, min(node[5] or 400, top + 400) + 1)][:2000]
        return next((formats[sheet, across, down] for across, down in spots if (sheet, across, down) in formats), "")
    if kind == "two":
        sign, one, two = node[1], see(node[2]), see(node[3])
        if sign in "+-":
            return "" if sign == "-" and dated(one) and dated(two) else one or two
        if sign == "*":
            return "" if one and two and "%" not in one + two else next((pattern for pattern in (one, two) if pattern and "%" not in pattern), "")
        return one if sign == "/" and "%" not in one and (not two or "%" in two) else ""
    if kind != "call" or not node[2]:
        return "yyyy-mm-dd" if kind == "call" and node[1] == "TODAY" else ""
    name, given = node[1], node[2]
    if name in ("DATE", "EDATE", "EOMONTH"):
        return "yyyy-mm-dd"
    if name in ("SUM", "AVERAGE", "MIN", "MAX", "MEDIAN", "ABS", "ROUND", "ROUNDUP", "ROUNDDOWN", "LARGE", "SMALL", "IFERROR", "PERCENTILE", "SUMIFS", "AVERAGEIFS", "MAXIFS", "MINIFS", "INDEX", "PMT", "FV", "PV"):
        return see(given[2] if name in ("PMT", "FV", "PV") and len(given) > 2 else given[0])
    if name in ("SUMIF", "AVERAGEIF"):
        return see(given[2] if len(given) > 2 else given[0])
    if name in ("IF", "XLOOKUP") and len(given) > 2:
        return see(given[1]) or see(given[2]) if name == "IF" else see(given[2])
    if name == "SUBTOTAL" and len(given) > 1:
        return see(given[1])
    return ""


def patterns(cells, formats, names):
    waiting = {}
    for (name, across, down), raw in cells.items():
        if not (isinstance(raw, str) and raw.startswith("=")) or formats.get((name, across, down)):
            continue
        head = str(cells.get((name, across, 1)) or "")
        if "/" in raw and not re.search(r"\b100\b", raw) and ("%" in head or re.search(r"\b(percent|share|margin|growth|rate|anteil|prozent|marge|wachstum)\b", head, re.I)):
            formats[name, across, down] = "0.0%"
        else:
            waiting[name, across, down] = Parser(english(raw), name).whole()
    for _ in range(4):
        for key, tree in list(waiting.items()):
            pattern = guess(tree, key[0], formats, names)
            if pattern:
                formats[key] = pattern
                del waiting[key]


def write(path, text, title="", style=None, landscape=False):
    style = style or looks.choose()
    sheets, taken = parse(text) if isinstance(text, str) else text, set()
    for sheet in sheets:
        sheet["title"] = tidy(sheet["name"] or (title if len(sheets) == 1 else "") or "Sheet", taken)
    names = {sheet["name"].lower(): sheet["title"] for sheet in sheets} | {sheet["title"].lower(): sheet["title"] for sheet in sheets}
    cells, formats, heads, totals, spans = {}, {}, set(), set(), {}
    for sheet in sheets:
        down = 1
        for at, table in enumerate(sheet["tables"]):
            spans[sheet["title"], at] = (down, len(table), max((len(row) for row in table), default=0))
            for step, row in enumerate(table):
                headed = step == 0 and len(table) > 1 and not any(value(item)[1] or isinstance(value(item)[0], (int, float)) and not re.fullmatch(r"\s*(19|20)\d\d\s*", item) for item in row if str(item).strip())
                if headed:
                    heads.add((sheet["title"], down))
                elif row and TOTAL.match(re.sub(r"\*", "", str(row[0]))):
                    totals.add((sheet["title"], down))
                for across, item in enumerate(row, 1):
                    content, pattern = (plain(runs(str(item))), "") if headed else value(item)
                    if content != "":
                        cells[sheet["title"], across, down] = content
                        if isinstance(content, str) and content.startswith("="):
                            check(content, sheet["title"])
                        if pattern:
                            formats[sheet["title"], across, down] = pattern
                down += 1
            down += 1
        sheet["end"] = down
    patterns(cells, formats, names)
    book = Book({sheet["title"]: {} for sheet in sheets})
    book.names |= names
    for (name, across, down), content in cells.items():
        book.sheets[name][across, down] = content
    results, wrong, open_ones = {}, [], 0
    for (name, across, down), content in cells.items():
        if isinstance(content, str) and content.startswith("="):
            try:
                results[name, across, down] = book.value(name, across, down)
            except Problem as problem:
                results[name, across, down] = problem
                wrong.append((name, f"{letters(across)}{down}", content, str(problem)))
            except (Unknown, RecursionError):
                open_ones += 1
            if isinstance(results.get((name, across, down)), float) and not formats.get((name, across, down)):
                formats[name, across, down] = "#,##0.00"
    package, styles = Package(), Looks(style)
    styles.get()
    rows_of = {}
    for (name, across, down) in cells:
        rows_of.setdefault(name, {}).setdefault(down, []).append(across)
    entries, drawings = "", 0
    for place, sheet in enumerate(sheets, 1):
        name, source = sheet["title"], f"xl/worksheets/sheet{place}.xml"
        filled, widths = rows_of.get(name, {}), {}
        body = []
        for down in range(1, sheet["end"]):
            table = next(((first, wide) for (owner, _), (first, high, wide) in spans.items() if owner == name and first <= down < first + high), None)
            if not table:
                continue
            line, tall = [], 1
            for across in range(1, table[1] + 1):
                key = (name, across, down)
                content, pattern, result = cells.get(key), formats.get(key, ""), results.get(key)
                visible = shown(str(result) if isinstance(result, Problem) else result if result is not None else content, pattern) if content is not None else ""
                numeric = isinstance(result if result is not None else content, (int, float)) and not isinstance(content, bool)
                long = len(visible) > 60 and not numeric
                size = max(len(part) for part in visible.split("\n"))
                widths[across] = max(widths.get(across, 0), 48 if long else size * (1.12 if (name, down) in heads or (name, down) in totals else 1))
                tall = max(tall, sum(max(1, -(-len(part) // 50)) for part in visible.split("\n")) if not numeric else 1)
                kind = "head" if (name, down) in heads else "total" if (name, down) in totals else "cell"
                side = ("right" if any(isinstance(results.get((name, across, below), cells.get((name, across, below))), (int, float)) for below in range(down + 1, down + 4)) else "left") if kind == "head" else "left" if visible and not numeric and not isinstance(content, bool) else ""
                line.append(cell((across, down), content, styles.get(kind, pattern, side, long or "\n" in visible), result))
            high = max(21 if (name, down) in heads else 0, tall * 14.5 + 3 if tall > 1 else 0)
            body.append(f'<row r="{down}"{f" ht={chr(34)}{high}{chr(34)} customHeight={chr(34)}1{chr(34)}" if high else ""}>{"".join(line)}</row>')
        down = sheet["end"]
        for note in sheet["notes"]:
            for part in note.split("\n"):
                body.append(f'<row r="{down}">{cell((1, down), part if not part.startswith("=") else " " + part, styles.get("note"))}</row>')
                down += 1
        columns = "".join(f'<col min="{across}" max="{across}" width="{min(60, max(9, wide * 1.08 + 3)):.1f}" customWidth="1"/>' for across, wide in sorted(widths.items()))
        only = [(first, high, wide) for (owner, _), (first, high, wide) in spans.items() if owner == name]
        framed = len(only) == 1 and (name, 1) in heads
        view = f'<sheetViews><sheetView{" tabSelected=" + chr(34) + "1" + chr(34) if place == 1 else ""} workbookViewId="0" showGridLines="{int(not framed)}">{"<pane ySplit=" + chr(34) + "1" + chr(34) + " topLeftCell=" + chr(34) + "A2" + chr(34) + " activePane=" + chr(34) + "bottomLeft" + chr(34) + " state=" + chr(34) + "frozen" + chr(34) + "/>" if framed else ""}</sheetView></sheetViews>'
        last = only[0][1] - (1 if framed and (name, only[0][1]) in totals else 0) if only else 0
        sift = f'<autoFilter ref="A1:{letters(only[0][2])}{last}"/>' if framed and last > 6 else ""
        drawing = ""
        if sheet["charts"]:
            drawings += 1
            drawing = f'<drawing r:id="{package.link(source, "drawing", draw(package, drawings, sheet, spans, cells, results, formats, style, widths))}"/>'
        wide = sum(min(60, max(9, size * 1.08 + 3)) for size in widths.values())
        package.add(source, f'<worksheet {SPACE}><sheetPr><pageSetUpPr fitToPage="1"/></sheetPr>{view}<sheetFormatPr defaultRowHeight="16.5" customHeight="1"/>{f"<cols>{columns}</cols>" if columns else ""}<sheetData>{"".join(body)}</sheetData>{sift}<pageMargins left="0.6" right="0.6" top="0.7" bottom="0.7" header="0.3" footer="0.3"/><pageSetup paperSize="{1 if looks.paper() == "letter" else 9}" orientation="{"landscape" if landscape or wide > 95 else "portrait"}" fitToHeight="0"/>{drawing}</worksheet>', f"{TYPE}.worksheet+xml")
        entries += f'<sheet name="{escape(name)}" sheetId="{place}" r:id="{package.link("xl/workbook.xml", "worksheet", source)}"/>'
    package.link("xl/workbook.xml", "styles", package.add("xl/styles.xml", styles.xml(), f"{TYPE}.styles+xml"))
    filters = "".join(f'<definedName name="_xlnm.Print_Titles" localSheetId="{at}">{escape(quoted(sheet["title"]))}!$1:$1</definedName>' for at, sheet in enumerate(sheets) if (sheet["title"], 1) in heads)
    package.add("xl/workbook.xml", f'<workbook {SPACE}><bookViews><workbookView activeTab="0"/></bookViews><sheets>{entries}</sheets>{f"<definedNames>{filters}</definedNames>" if filters else ""}<calcPr calcId="191029" fullCalcOnLoad="1"/></workbook>', f"{TYPE}.sheet.main+xml")
    package.about("xl/workbook.xml", title or sheets[0]["title"])
    package.save(path)
    return {"sheets": [{"name": sheet["title"], "tables": [f'A{first}:{letters(max(1, wide))}{first + high - 1}' for (owner, _), (first, high, wide) in spans.items() if owner == sheet["title"]]} for sheet in sheets], "results": {f"{quoted(name) + '!' if len(sheets) > 1 else ''}{letters(across)}{down}": shown(str(result) if isinstance(result, Problem) else result, formats.get((name, across, down), "")) for (name, across, down), result in results.items()}, "wrong": wrong, "open": open_ones}


def quoted(name):
    return name if re.fullmatch(r"[^\W\d]\w*", name) and not re.fullmatch(r"[A-Za-z]{1,3}\d+", name) else "'" + name.replace("'", "''") + "'"


def places_of(title, columns, first):
    rows, name = columns["rows"], quoted(title)
    where = lambda column, top, bottom: f"{name}!${letters(column + 1)}${top}" + (f":${letters(column + 1)}${bottom}" if bottom != top else "")
    return [(where(column, first, first), where(columns["labels"], first + 1, first + rows), where(column, first + 1, first + rows)) for column in columns["values"]]


def live(chart, get, first):
    columns = chart["columns"]
    number = lambda found: found if isinstance(found, (int, float)) and not isinstance(found, bool) else None
    return {**chart, "series": [{"name": str(get(column, first) or item["name"]), "values": [number(get(column, first + 1 + row)) for row in range(columns["rows"])]} for item, column in zip(chart["series"], columns["values"])]}


def anchor(column, row, number, link, title):
    return f'<xdr:twoCellAnchor><xdr:from><xdr:col>{column}</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>{row}</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:from><xdr:to><xdr:col>{column + 8}</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>{row + 16}</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:to><xdr:graphicFrame macro=""><xdr:nvGraphicFramePr><xdr:cNvPr id="{number}" name="Chart {number - 1}" descr="{escape(title or "Chart")}"/><xdr:cNvGraphicFramePr/></xdr:nvGraphicFramePr><xdr:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/></xdr:xfrm><a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/chart"><c:chart r:id="{link}"/></a:graphicData></a:graphic></xdr:graphicFrame><xdr:clientData/></xdr:twoCellAnchor>'


def draw(package, count, sheet, spans, cells, results, formats, style, widths):
    source, parts = f"xl/drawings/drawing{count}.xml", []
    right = max(widths, default=0) + 1
    for at, (home, chart) in enumerate(sheet["charts"]):
        if home:
            owner, columns = home[0]["title"], chart["columns"]
            first = spans[owner, home[1]][0]
            places = places_of(owner, columns, first)
            chart = live(chart, lambda column, row: (lambda key: results.get(key, cells.get(key)))((owner, column + 1, row)), first)
            pattern = formats.get((owner, columns["values"][0] + 1, first + 1), "") if columns["values"] else ""
        else:
            places, pattern = [("", "", "")] * len(chart["series"]), ""
        name = package.add(f"xl/charts/chart{count}_{at + 1}.xml", charts.xml(chart, style["colour"], places, pattern or "General"), charts.KIND)
        link = package.link(source, "chart", name)
        parts.append(anchor(right, at * 18 + 1, at + 2, link, chart.get("title")))
    return package.add(source, f"<xdr:wsDr {DRAWN}>{''.join(parts)}</xdr:wsDr>", DRAWING)


def embedded(package, folder, count, chart, style):
    small, rows = Package(), [["", *(item["name"] for item in chart["series"])]] + [[label, *(item["values"][at] for item in chart["series"])] for at, label in enumerate(chart["labels"])]
    body = "".join(f'<row r="{down}">{"".join(cell((across, down), content, 0) for across, content in enumerate(row, 1) if content not in (None, ""))}</row>' for down, row in enumerate(rows, 1))
    small.link("xl/workbook.xml", "worksheet", small.add("xl/worksheets/sheet1.xml", f"<worksheet {SPACE}><sheetData>{body}</sheetData></worksheet>", f"{TYPE}.worksheet+xml"))
    small.link("xl/workbook.xml", "styles", small.add("xl/styles.xml", Looks(style).xml(), f"{TYPE}.styles+xml"))
    small.add("xl/workbook.xml", f'<workbook {SPACE}><sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets></workbook>', f"{TYPE}.sheet.main+xml")
    small.about("xl/workbook.xml", chart.get("title") or "Chart")
    name, last = f"{folder}/charts/chart{count}.xml", len(chart["labels"]) + 1
    book = package.link(name, "package", package.add(f"{folder}/embeddings/chart{count}.xlsx", small.packed()))
    places = [(f"Sheet1!${letters(at)}$1", f"Sheet1!$A$2:$A${last}", f"Sheet1!${letters(at)}$2:${letters(at)}${last}") for at in range(2, len(chart["series"]) + 2)]
    return package.add(name, charts.xml(chart, style["colour"], places, outside=book, size=1000 if folder == "word" else 1200), charts.KIND)
