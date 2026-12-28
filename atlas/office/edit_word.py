import re
from xml.etree import ElementTree

from . import look as looks
from . import sheet
from .markup import blocks as split
from .opened import XML, Opened, local, near
from .rework import END, MARK, SAME, boxes, insert, pieces, said, shown, spans
from .rework import exchange as trade
from .word import SPACE, TYPE, Body, New, level

MAIN = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W = "{" + MAIN + "}"


def swap(paragraph, old, new, breaks):
    parts = pieces(paragraph)
    whole = "".join(text for _, _, text in parts)
    count = 0
    for at, end in reversed(spans(whole, old)):
        place, first = 0, True
        for node, parent, text in parts:
            start, stop = place, place + len(text)
            place = stop
            if stop <= at or start >= end:
                continue
            if local(node) in ("tab", "br", "cr"):
                parent.remove(node)
                continue
            text = node.text or ""
            left, right = max(0, at - start), min(len(text), end - start)
            node.text = text[:left] + (new if first else "") + text[right:]
            node.set(f"{{{XML}}}space", "preserve")
            first = False
        count += 1
        parts = pieces(paragraph)
    if count and "\n" in new:
        for node, parent, text in pieces(paragraph):
            if local(node) == "t" and "\n" in (node.text or ""):
                breaks(node, parent)
    return count


def broken(node, parent):
    rows, spot = node.text.split("\n"), list(parent).index(node)
    node.text = rows[0]
    for row in rows[1:]:
        text = ElementTree.Element(node.tag, dict(node.attrib))
        text.text = row
        parent.insert(spot + 1, ElementTree.Element(node.tag[:-1] + "br"))
        parent.insert(spot + 2, text)
        spot += 2


class Old(New):
    def __init__(self, opened):
        self.opened, self.source = opened, opened.main()
        self.names, self.graphs = {}, 0
        found = opened.linked(self.source, "styles")
        self.sheet = found[0] if found else opened.add("word/styles.xml", f"<w:styles {SPACE}></w:styles>", f"{TYPE}.styles+xml")
        if not found:
            opened.link(self.source, "styles", self.sheet)
        for style in opened.tree(self.sheet):
            if local(style) == "style":
                name = near(style, "name")
                self.names[(name.get(W + "val") if name is not None else style.get(W + "styleId") or "").lower().replace(" ", "")] = style
        self.colour = self.tone()
        self.look, self.font, self.serif = {**looks.choose(), "colour": self.colour}, "Arial", False

    def tone(self):
        head = self.names.get("heading1")
        colour = near(head, "rPr", "color") if head is not None else None
        value = colour.get(W + "val") if colour is not None else ""
        if not re.fullmatch(r"[0-9A-Fa-f]{6}", value or "") or looks.light(value.upper()) > 0.6:
            return looks.choose()["colour"]
        return looks.steady(value.upper())

    def style(self, name):
        key = name.lower()
        if key not in self.names:
            for style in ElementTree.fromstring(self.styles()):
                if style.get(W + "styleId") == name:
                    self.opened.tree(self.sheet).append(style)
                    self.names[key] = style
        return self.names[key].get(W + "styleId") if key in self.names else name

    def link(self, kind, target, outside=False):
        return self.opened.link(self.source, kind, target, outside)

    def media(self, data, kind):
        return self.link("image", self.opened.add(self.opened.free("word/media/atlas{}." + kind), data))

    def graph(self, chart):
        count = 1
        while f"word/charts/chart{count}.xml" in self.opened.parts or f"word/embeddings/chart{count}.xlsx" in self.opened.parts:
            count += 1
        return self.link("chart", sheet.embedded(Attached(self.opened), "word", count, chart, self.look))

    def number(self, ordered, place, start):
        found = self.opened.linked(self.source, "numbering")
        name = found[0] if found else self.opened.add("word/numbering.xml", f"<w:numbering {SPACE}></w:numbering>", f"{TYPE}.numbering+xml")
        if not found:
            self.link("numbering", name)
        tree = self.opened.tree(name)
        shapes = [node for node in tree if local(node) == "abstractNum"]
        key = max([int(node.get(W + "abstractNumId") or 0) for node in shapes] + [-1]) + 1
        shape = ElementTree.fromstring(f'<w:abstractNum {SPACE} w:abstractNumId="{key}"><w:multiLevelType w:val="hybridMultilevel"/>{"".join(level(at, ordered, key, start if at == place else 1) for at in range(6))}</w:abstractNum>')
        tree.insert(list(tree).index(shapes[-1]) + 1 if shapes else 0, shape)
        numbers = [node for node in tree if local(node) == "num"]
        count = max([int(node.get(W + "numId") or 0) for node in numbers] + [0]) + 1
        tree.insert(list(tree).index(numbers[-1]) + 1 if numbers else list(tree).index(shape) + 1, ElementTree.fromstring(f'<w:num {SPACE} w:numId="{count}"><w:abstractNumId w:val="{key}"/></w:num>'))
        return count


class Attached:
    def __init__(self, opened):
        self.opened = opened

    def add(self, name, data, kind=""):
        return self.opened.add(name, data, kind)

    def link(self, source, kind, target, outside=False):
        return self.opened.link(source, kind, target, outside)


def texts(opened):
    main = opened.main()
    names = [main]
    for kind in ("header", "footer", "footnotes", "endnotes"):
        names += opened.linked(main, kind)
    return [name for name in dict.fromkeys(names) if name in opened.parts]


def replace(path, old, new, target=None):
    opened, count = Opened(path), 0
    for name in texts(opened):
        for paragraph in opened.tree(name).iter(W + "p"):
            count += swap(paragraph, old, new, broken)
    if count:
        opened.save(target)
    return count


def units(body, host):
    found = []

    def walk(holder):
        for node in holder:
            kind = local(node)
            if kind == "p" and said(node).strip():
                listed = near(node, "pPr", "numPr") is not None
                found.append({"node": node, "home": holder, "text": said(node), "kind": "head" if rank(node, host) or styled(node, host) in ("title", "subtitle") else "list" if listed else ""})
            elif kind == "tbl":
                found.extend({"node": row, "home": node, "above": holder, "row": [shown(cell) for cell in boxes(row)], "kind": "row"} for row in node if local(row) == "tr")
            elif kind in ("sdt", "sdtContent", "ins", "smartTag", "customXml", "moveTo"):
                walk(node)
    walk(body)
    return found


def drawn(host, body, text):
    drawer = Body(host, width(body))
    drawer.count = 1000 + sum(1 for node in body.iter() if local(node) == "docPr")
    return list(ElementTree.fromstring(f"<w:body {SPACE}>{drawer.draw(text)}</w:body>"))


def exchange(path, old, new, target=None):
    opened = Opened(path)
    body, host = near(opened.tree(opened.main()), "body"), Old(opened)

    def draw(lines):
        rows = [line["raw"] for line in lines]
        first = next((at for at, line in enumerate(lines) if line["kind"] == "row"), None)
        if first is not None:
            rows.insert(first + 1, "|" + "---|" * len(lines[first]["row"]))
        return drawn(host, body, split("\n".join(rows)))
    done = trade(units(body, host), old, new, draw)
    if done:
        opened.save(target)
    return done


def width(body):
    section = near(body, "sectPr")
    size, edge = (near(section, "pgSz"), near(section, "pgMar")) if section is not None else (None, None)
    try:
        return max(60, (int(size.get(W + "w")) - int(edge.get(W + "left")) - int(edge.get(W + "right"))) / 56.7)
    except (AttributeError, TypeError, ValueError):
        return 166


def styled(paragraph, host):
    style = near(paragraph, "pPr", "pStyle")
    return next((name for name, node in host.names.items() if node.get(W + "styleId") == style.get(W + "val")), "") if style is not None else ""


def rank(paragraph, host):
    outline = near(paragraph, "pPr", "outlineLvl")
    if outline is not None:
        return int(outline.get(W + "val") or 9) + 1
    found = re.fullmatch(r"heading(\d)", styled(paragraph, host))
    return int(found.group(1)) if found else 0


def boxless(text):
    return [part.strip() for part in text.split("|")]


def spot(body, wanted, host):
    wanted = MARK.sub("", wanted.translate(SAME)).strip()
    wanted = max(boxless(wanted), key=len) if "|" in wanted else wanted
    for whole in (True, False):
        for place, node in enumerate(body):
            for paragraph in ([node] if local(node) == "p" else node.iter(W + "p")):
                text = said(paragraph).translate(SAME)
                if text.strip() == wanted if whole else wanted.lower() in text.lower():
                    return place, node
    return None, None


def add(path, text, after="", target=None):
    opened = Opened(path)
    body = near(opened.tree(opened.main()), "body")
    host, after = Old(opened), "" if END.fullmatch(after) else after
    joined = insert(units(body, host), text, after)
    if joined:
        opened.save(target)
        return joined
    place = len(body)
    if len(body) and local(body[-1]) == "sectPr":
        place -= 1
    if after.lower() in ("start", "beginning", "top"):
        place = 0
    elif after:
        place, node = spot(body, after, host)
        if place is None:
            raise ValueError(f"{after} was not found in the document. Read it and copy the exact text")
        place += 1
        deep = rank(node, host) if local(node) == "p" else 0
        if deep:
            while place < len(body) and local(body[place]) != "sectPr" and not (local(body[place]) == "p" and 0 < rank(body[place], host) <= deep):
                place += 1
    fresh = split(text)
    title = host.names.get("title")
    if title is not None and any(near(node, "pPr", "pStyle") is not None and near(node, "pPr", "pStyle").get(W + "val") == title.get(W + "styleId") for node in body):
        fresh = [{**block, "level": max(1, block["level"] - 1)} if block["kind"] == "heading" else block for block in fresh]
    fresh = drawn(host, body, fresh)
    for node in reversed(fresh):
        body.insert(place, node)
    opened.save(target)
    return len(fresh)


def remove(path, wanted, target=None):
    opened = Opened(path)
    body = near(opened.tree(opened.main()), "body")
    host = Old(opened)
    place, node = spot(body, wanted, host)
    if place is None:
        raise ValueError(f"{wanted} was not found in the document. Read it and copy the exact text")
    if local(node) == "tbl":
        plain = max(boxless(MARK.sub("", wanted.translate(SAME))), key=len).lower()
        for row in list(node):
            if local(row) == "tr" and any(plain in said(paragraph).translate(SAME).lower() for paragraph in row.iter(W + "p")):
                node.remove(row)
                if not any(local(other) == "tr" for other in node):
                    body.remove(node)
                opened.save(target)
                return "the table row"
    deep, gone = rank(node, host) if local(node) == "p" else 0, [node]
    if deep:
        for other in list(body)[place + 1:]:
            if local(other) == "sectPr" or local(other) == "p" and 0 < rank(other, host) <= deep:
                break
            gone.append(other)
    kept = [part for item in gone for part in item.iter(W + "sectPr")]
    if kept:
        raise ValueError("This part holds a page setup and cannot be removed safely. Replace its text instead")
    for item in gone:
        body.remove(item)
    opened.save(target)
    return f"the section with {len(gone)} parts" if deep else "the paragraph"
