import copy
import re
from difflib import SequenceMatcher
from xml.etree import ElementTree

from .markup import GRID, TOTAL, plain, runs
from .markup import cells as cut
from .opened import XML, local, near

SAME = str.maketrans({"\u00a0": " ", "\u202f": " ", "\u2019": "'", "\u2018": "'", "\u201c": '"', "\u201d": '"', "\u201e": '"', "\u2013": "-", "\u2014": "-", "\u2011": "-", "\u00ad": "-"})
MARK = re.compile(r"^\s*(#{1,6}\s+(?:Slide \d+:?\s*)?|[-*+\u2022]\s+(?:\[[ xX]\]\s+)?|\d+[.)]\s+|>\s+)")
AMOUNT = re.compile(r"\d{1,3}(?:[.,]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?")
END = re.compile(r"\W*((at|to) )?(the )?(very )?(end|bottom)( of the (document|file|text|page|list|table|slide|presentation))?\W*", re.I)
SHOWN = re.compile(r"\s*(\[(Picture|Chart)\b.*\]|Notes: .*|```.*)?\s*$")


def spans(text, wanted):
    text, wanted = text.translate(SAME), wanted.translate(SAME)
    found = [match.span() for match in re.finditer(re.escape(wanted), text)] if wanted else []
    numbers = [match.span() for match in re.finditer(r"\d+(?:[.,]\d+)*", text) if AMOUNT.fullmatch(match[0])] + [match.span() for match in re.finditer(r"\d+", text)]
    return [(start, end) for start, end in found if not any(a < start < b or a < end < b for a, b in numbers)] if wanted[:1].isdigit() or wanted[-1:].isdigit() else found


def bare(text):
    return " ".join(str(text).replace(" / ", " ").translate(SAME).split())


def written(text):
    found = []
    for raw in str(text).split("\n"):
        if SHOWN.match(raw) or "|" in raw and GRID.match(raw):
            continue
        mark = MARK.match(raw)
        if "|" in raw:
            found.append({"row": [plain(runs(cell)) for cell in cut(raw)], "raw": raw, "kind": "row"})
        else:
            words = plain(runs(raw[mark.end():] if mark else raw)).strip()
            if words:
                found.append({"text": words, "raw": raw, "kind": "head" if mark and "#" in mark[1] else "list" if mark and mark[1].strip() != ">" else ""})
    return found


def key(line):
    if line["kind"] != "row":
        return bare(MARK.sub("", line["text"]))
    row = [bare(cell) for cell in line["row"]]
    while row and not row[-1]:
        row.pop()
    return tuple(row)


def align(old, new):
    names = [[bare(line["row"][0]).lower() or key(line) if line["kind"] == "row" else key(line) for line in lines] for lines in (old, new)]
    pairs = []
    for tag, a, b, c, d in SequenceMatcher(None, *names, autojunk=False).get_opcodes():
        both = [(one, two) for one, two in zip(range(a, b), range(c, d)) if (old[one]["kind"] == "row") == (new[two]["kind"] == "row")] if tag in ("equal", "replace") else []
        pairs += both + [(one, None) for one in range(a, b) if one not in dict(both)] + [(None, two) for two in range(c, d) if two not in {second for _, second in both}]
    return pairs


def pieces(paragraph):
    found = []

    def walk(node):
        for child in node:
            kind = local(child)
            if kind == "t":
                found.append((child, node, child.text or ""))
            elif kind in ("tab", "br", "cr") and (local(node) == "r" or kind == "br"):
                found.append((child, node, "\t" if kind == "tab" else "\n"))
            elif kind not in ("txbxContent", "del", "Fallback", "pPr", "rPr"):
                walk(child)
    walk(paragraph)
    return found


def said(node):
    return "".join(text for _, _, text in pieces(node))


def boxes(row):
    return [cell for cell in row if local(cell) == "tc"] or [cell for part in row for cell in part.iter() if local(cell) == "tc"]


def paragraphs(cell):
    return [node for node in cell.iter() if local(node) == "p"]


def shown(cell):
    return "\n".join(said(paragraph) for paragraph in paragraphs(cell)).strip()


def rewrite(paragraph, text):
    parts = pieces(paragraph)
    old, space = "".join(part for _, _, part in parts), paragraph.tag[:-1]
    if bare(old) == bare(text):
        return
    if not any(local(node) == "t" for node, _, _ in parts):
        look, end = near(paragraph, "pPr", "rPr"), near(paragraph, "endParaRPr")
        run = ElementTree.Element(space + "r")
        if look is not None or end is not None:
            run.append(copy.deepcopy(look if look is not None else end))
            run[0].tag = space + "rPr"
        ElementTree.SubElement(run, space + "t", {f"{{{XML}}}space": "preserve"} if end is None and "wordprocessingml" in space else {}).text = text
        paragraph.insert(len(paragraph) if end is None else list(paragraph).index(end), run)
        return
    start = next((at for at, (one, two) in enumerate(zip(old, text)) if one != two), min(len(old), len(text)))
    rest = next((at for at, (one, two) in enumerate(zip(reversed(old[start:]), reversed(text[start:]))) if one != two), min(len(old), len(text)) - start)
    fresh, stop, place = text[start:len(text) - rest], len(old) - rest, 0
    for node, parent, part in parts:
        left, right = max(0, start - place), min(len(part), stop - place)
        here = left <= len(part) and right >= 0 and local(node) == "t"
        if here and (fresh or left < right):
            node.text = part[:left] + (fresh or "") + part[max(left, right):]
            if "wordprocessingml" in space:
                node.set(f"{{{XML}}}space", "preserve")
            fresh = ""
        elif local(node) != "t" and left < right:
            parent.remove(node)
        place += len(part)


def fill(row, texts):
    for cell, text in zip(boxes(row), texts):
        if bare(shown(cell)) != bare(text):
            first, *more = paragraphs(cell)
            rewrite(first, text)
            for other in more:
                next(node for node in cell.iter() if other in list(node)).remove(other)


def double(node):
    fresh = copy.deepcopy(node)
    for part in fresh.iter():
        for name in [name for name in part.attrib if name.endswith(("}paraId", "}textId"))]:
            del part.attrib[name]
        for inner in [inner for inner in part if local(inner) in ("sectPr", "tblHeader", "extLst")]:
            part.remove(inner)
    for paragraph in [fresh] if local(fresh) == "p" else [part for cell in boxes(fresh) for part in paragraphs(cell)]:
        run = next((part for part in paragraph if local(part) == "r" and near(part, "t") is not None), None)
        for part in list(paragraph):
            if part is not run and local(part) not in ("pPr", "endParaRPr"):
                paragraph.remove(part)
        for part in list(run) if run is not None else []:
            if local(part) not in ("rPr", "t"):
                run.remove(part)
    return fresh


def model(table, near_to):
    rows = [row for row in table if local(row) == "tr"]
    at = rows.index(near_to)
    usual = [row for place, row in enumerate(rows) if place and not TOTAL.match(shown(boxes(row)[0]) if boxes(row) else "")]
    return min(usual, key=lambda row: abs(rows.index(row) - at) * 2 + (rows.index(row) > at), default=near_to)


def suits(unit, line):
    if len(boxes(unit["node"])) != len(line["row"]):
        raise ValueError(f"The table has {len(boxes(unit['node']))} columns, but the new row has {len(line['row'])}")


def join(table, row, texts, after=True):
    fresh = double(model(table, row))
    fill(fresh, texts)
    table.insert(list(table).index(row) + after, fresh)
    return fresh


def literal(unit, line):
    return plain(runs(line["raw"])).strip() if MARK.match(unit["text"]) else line["text"]


def exchange(units, old, new, draw=None):
    old, new, keys = written(old), written(new), [key(unit) for unit in units]
    if len(old) == len(new) > 1 and not any(line["kind"] for line in old + new):
        one, two = ({"kind": "row", "row": [line["text"] for line in lines]} for lines in (old, new))
        old, new = ([one], [two]) if key(one) in keys else (old, new)
    wanted = [key(line) for line in old]
    places, at = [], 0
    while old and at + len(old) <= len(units):
        hit = keys[at:at + len(old)] == wanted
        places += [at] * hit
        at += len(old) if hit else 1
    count = {"changed": 0, "added": 0, "removed": 0}
    for start in reversed(places):
        trade(units, start, old, new, draw, count)
    return (", ".join(f"{amount} line{'s' if amount != 1 else ''} {what}" for what, amount in count.items() if amount) or "Nothing had to change") if places else ""


def trade(units, start, old, new, draw, count):
    chosen, last, waiting, gone = units[start:start + len(old)], None, [], []
    head = next((unit for unit in units if unit["home"] is chosen[0]["home"]), None) if chosen[0]["kind"] == "row" else None
    if head and len(new) > 1 and new[0]["kind"] == "row" and key(new[0]) == key(head) != key(old[0]):
        new = new[1:]

    def flush():
        if waiting:
            unit = last or chosen[0]
            node, home = (unit["node"], unit["home"]) if unit["kind"] != "row" else (unit["home"], unit["above"])
            for step, part in enumerate(draw(waiting), list(home).index(node) + bool(last)):
                home.insert(step, part)
            waiting.clear()

    def add(line):
        beside = [unit for unit in (last, *chosen) if unit and unit["node"] in list(unit["home"])]
        spot = last or chosen[0]
        if spot["kind"] == "list" and not any(item["kind"] for item in old + new):
            line = {**line, "kind": "list"}
        if line["kind"] == "row":
            unit = next((unit for unit in beside if unit["kind"] == "row"), None)
            if unit and spot["kind"] == "row":
                return {**unit, "node": join(unit["home"], unit["node"], line["row"], bool(last))}
        elif spot["kind"] != "row" and not waiting:
            like = next((unit for unit in beside if unit["kind"] == line["kind"]), None) or (None if draw else next((unit for unit in beside if unit["kind"] != "row"), None))
            if like:
                fresh = double(like["node"])
                rewrite(fresh, literal(like, line))
                spot["home"].insert(list(spot["home"]).index(spot["node"]) + bool(last), fresh)
                return {**spot, "node": fresh, "kind": line["kind"], "text": line["text"]}
        if not draw:
            raise ValueError("This text does not fit here. Use add for a new slide")
        waiting.append(line)
        return last

    for one, two in align(old, new):
        if one is None:
            last = add(new[two])
            count["added"] += 1
            continue
        flush()
        unit = chosen[one]
        if two is None:
            gone.append(unit)
            count["removed"] += 1
            continue
        if unit["kind"] == "row":
            suits(unit, new[two])
            fill(unit["node"], new[two]["row"])
        else:
            rewrite(unit["node"], literal(unit, new[two]))
        count["changed"] += key(old[one]) != key(new[two])
        last = unit
    flush()
    for unit in gone:
        if any(local(part) == "sectPr" for part in unit["node"].iter()):
            raise ValueError("This part holds a page setup and cannot be removed safely. Replace its text instead")
        if sum(local(part) == local(unit["node"]) for part in unit["home"]) > 1 or local(unit["home"]) == "body":
            unit["home"].remove(unit["node"])
        elif unit["kind"] != "row":
            rewrite(unit["node"], "")
        elif "above" in unit and local(unit["above"]) == "body":
            unit["above"].remove(unit["home"])
        else:
            fill(unit["node"], [""] * len(boxes(unit["node"])))


def insert(units, text, where="", loose=False):
    lines, spot = written(text), bare(MARK.sub("", where)).lower()
    kinds = {line["kind"] for line in lines}
    if lines and (kinds == {"list"} or loose and kinds <= {"list", ""}):
        lists = [unit for unit in units if unit["kind"] == "list"]
        chosen = next((unit for unit in lists if spot and spot in bare(unit["text"]).lower()), None) or (lists[-1] if loose and lists and not spot else None)
        for line in reversed(lines) if chosen else []:
            fresh = double(chosen["node"])
            rewrite(fresh, literal(chosen, line))
            chosen["home"].insert(list(chosen["home"]).index(chosen["node"]) + 1, fresh)
        return len(lines) if chosen else 0
    if kinds != {"row"}:
        return 0
    first = bare(cut(where)[0]).lower() if "|" in where else spot
    rows = [unit for unit in units if unit["kind"] == "row"]
    chosen = next((unit for unit in rows if first and any(bare(cell).lower() == first for cell in unit["row"])), None) or next((unit for unit in rows if first and first in " ".join(map(bare, unit["row"])).lower()), None)
    if not chosen and (where or len({id(unit["home"]) for unit in rows}) != 1):
        return 0
    mine = [unit for unit in rows if unit["home"] is (chosen or rows[0])["home"]]
    if key(lines[0]) == key(mine[0]):
        lines = lines[1:]
    elif any("|" in raw and GRID.match(raw) for raw in text.split("\n")):
        return 0
    if not lines:
        return 0
    for line in lines:
        suits(mine[0], line)
    chosen = chosen or mine[-1]
    after = not TOTAL.match(chosen["row"][0]) or chosen is mine[0]
    for line in reversed(lines) if after else lines:
        join(chosen["home"], chosen["node"], line["row"], after)
    return len(lines)
