import re
from xml.etree import ElementTree

from . import look as looks
from . import sheet, slides
from .edit_word import Attached
from .markup import blocks as split
from .opened import Opened, local, near
from .rework import END, boxes, insert, said, shown, spans
from .rework import exchange as trade
from .word import picture

DRAW = "http://schemas.openxmlformats.org/drawingml/2006/main"
A, P = "{" + DRAW + "}", "{http://schemas.openxmlformats.org/presentationml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
WANTED = {"cover": ("title", "ctrTitle"), "section": ("secHead", "title"), "content": ("obj", "tx", "objTx", "twoObj"), "only": ("titleOnly", "obj", "tx")}


def order(opened):
    main = opened.main()
    holder = near(opened.tree(main), "sldIdLst")
    return [(node, opened.target(main, node.get(R + "id"))) for node in (holder if holder is not None else [])]


def swap(paragraph, old, new):
    parts = [node for node in paragraph.iter() if local(node) in ("t", "br")]
    count, whole = 0, "".join(node.text or "" if local(node) == "t" else "\n" for node in parts)
    for at, end in reversed(spans(whole, old)):
        place, first = 0, True
        for node in parts:
            text = node.text or "" if local(node) == "t" else "\n"
            start, stop = place, place + len(text)
            place = stop
            if stop <= at or start >= end or local(node) == "br":
                continue
            node.text = text[:max(0, at - start)] + (new if first else "") + text[min(len(text), end - start):]
            first = False
        count += 1
    return count


def replace(path, old, new, target=None):
    opened, count = Opened(path), 0
    for _, source in order(opened):
        for name in [source] + opened.linked(source, "notesSlide"):
            for paragraph in opened.tree(name).iter(A + "p"):
                count += swap(paragraph, old, new)
    if count:
        opened.save(target)
    return count


def units(tree):
    heads, found = [], []
    for shape in tree.iter():
        if local(shape) == "sp":
            mark, body = near(shape, "nvSpPr", "nvPr", "ph"), near(shape, "txBody")
            head = mark is not None and mark.get("type") in ("title", "ctrTitle")
            for node in body if body is not None and not (mark is not None and mark.get("type") == "sldNum") else []:
                if local(node) == "p" and said(node).strip():
                    (heads if head else found).append({"node": node, "home": body, "text": said(node), "kind": "head" if head else "list" if mark is not None and mark.get("type", "obj") in ("obj", "body") else ""})
        elif local(shape) == "tbl":
            found.extend({"node": row, "home": shape, "row": [shown(cell) for cell in boxes(row)], "kind": "row"} for row in shape if local(row) == "tr")
    return heads + found


def exchange(path, old, new, target=None):
    opened = Opened(path)
    done = next((done for _, source in order(opened) for done in [trade(units(opened.tree(source)), old, new)] if done), "")
    if done:
        opened.save(target)
    return done


def join(path, text, where="", target=None):
    opened = Opened(path)
    found = [source for _, source in order(opened)]
    number = re.fullmatch(r"\W*(?:after )?(?:slide |page )?(\d+)\W*", where, re.I)
    if number:
        found, where = found[max(0, int(number[1]) - 1):int(number[1])], ""
    where = "" if END.fullmatch(where) else where
    for source in found if where or number or len(found) == 1 else []:
        done = insert(units(opened.tree(source)), text, where, True)
        if done:
            opened.save(target)
            return done
    return 0


def theme(opened, main):
    source = next(iter(opened.linked(main, "slideMaster")), None)
    found = opened.linked(source, "theme") if source else []
    tones = {}
    for node in opened.tree(found[0]).iter() if found else []:
        if local(node) in ("dk2", "accent1", "hlink") and len(node):
            value = node[0].get("val") or node[0].get("lastClr") or ""
            if re.fullmatch(r"[0-9A-Fa-f]{6}", value):
                tones[local(node)] = value.upper()
    chosen = next((tones[name] for name in ("dk2", "accent1") if name in tones and 0.01 < looks.light(tones[name]) < 0.5), looks.choose()["colour"])
    return {**looks.choose(), "colour": looks.steady(chosen)}


def places(opened, layout, size):
    found = {}
    for source in [layout] + opened.linked(layout, "slideMaster"):
        for shape in opened.tree(source).iter(P + "sp"):
            holder = near(shape, "nvSpPr", "nvPr", "ph")
            frame = near(shape, "spPr", "xfrm")
            if holder is None or frame is None:
                continue
            kind = holder.get("type", "obj")
            role = "title" if kind in ("title", "ctrTitle") else "subtitle" if kind == "subTitle" else "body" if kind in ("obj", "body", "tbl", "chart", "pic") else ""
            if role and role not in found:
                off, ext = near(frame, "off"), near(frame, "ext")
                found[role] = ([int(off.get("x")) / 12700, int(off.get("y")) / 12700, int(ext.get("cx")) / 12700, int(ext.get("cy")) / 12700], holder)
    found.setdefault("title", ([size[0] * 0.06, size[1] * 0.06, size[0] * 0.88, size[1] * 0.13], None))
    found.setdefault("body", ([size[0] * 0.06, size[1] * 0.22, size[0] * 0.88, size[1] * 0.68], None))
    return found


def bare(xml):
    xml = re.sub(r' sz="\d+"', "", xml)
    return re.sub(r'(<a:rPr[^>]*>)<a:solidFill><a:srgbClr val="[0-9A-F]{6}"/></a:solidFill>', r"\1", xml)


def add(path, text, after=0, target=None):
    opened = Opened(path)
    main = opened.main()
    tree = opened.tree(main)
    style = theme(opened, main)
    ready = slides.plan(split(text), style)
    if not ready:
        raise ValueError("Start each new slide with a heading")
    first = bool(order(opened))
    if first and ready[0]["layout"] == "cover":
        ready[0]["layout"] = "section"
    size = near(tree, "sldSz")
    size = (int(size.get("cx")) / 12700, int(size.get("cy")) / 12700) if size is not None else (slides.WIDE, slides.HIGH)
    layouts = [source for master in opened.linked(main, "slideMaster") for source in opened.linked(master, "slideLayout")]
    if not layouts:
        raise ValueError("This presentation has no layouts to build on")
    kinds = {source: opened.tree(source).get("type", "") for source in layouts}
    holder = near(tree, "sldIdLst")
    if holder is None:
        holder = ElementTree.Element(P + "sldIdLst")
        tree.insert(list(tree).index(near(tree, "sldMasterIdLst")) + 1, holder)
    spot, made = after or len(holder), []
    counted = next((shape for _, source in reversed(order(opened)) for shape in opened.tree(source).iter(P + "sp") for mark in [near(shape, "nvSpPr", "nvPr", "ph")] if mark is not None and mark.get("type") == "sldNum"), None)
    zoom = min(size[0] / slides.WIDE, size[1] / slides.HIGH)
    for item in ready:
        layout = next((source for kind in WANTED[item["layout"]] for source in layouts if kinds[source] == kind), layouts[min(1, len(layouts) - 1)])
        spots = places(opened, layout, size)
        source = opened.add(opened.free("ppt/slides/slide{}.xml"), "<x/>", f"{slides.TYPE}.slide+xml")
        opened.link(source, "slideLayout", layout)
        link = lambda to, source=source: opened.link(source, "hyperlink", to, True)
        shapes, body = [], spots["body"][0]
        for place, part in enumerate(item["parts"], 2):
            part = dict(part)
            role = part.get("role", "")
            if role == "title" or role == "subtitle":
                box = spots.get(role, spots["body"])[0]
            else:
                x, y, wide, high = part["box"]
                box = [body[0] + (x - slides.BODY[0]) / slides.BODY[2] * body[2], body[1] + (y - slides.BODY[1]) / slides.BODY[3] * body[3], wide / slides.BODY[2] * body[2], high / slides.BODY[3] * body[3]]
            if part["kind"] == "image":
                share = min(box[2] / part["box"][2], box[3] / part["box"][3])
                box = [box[0] + (box[2] - part["box"][2] * share) / 2, box[1] + (box[3] - part["box"][3] * share) / 2, part["box"][2] * share, part["box"][3] * share]
            part["box"] = box
            if part["kind"] == "text":
                known = spots.get(role, (None, None))[1] if role != "subtitle" else spots.get("subtitle", spots["body"])[1]
                shape = slides.shape(place, part, item["layout"], link)
                if known is not None:
                    about = "".join(f' {key}="{known.get(key)}"' for key in ("type", "idx", "sz") if known.get(key))
                    shape = bare(re.sub(r"<p:ph[^>]*/>", f"<p:ph{about}/>", shape))
                    shape = re.sub(r'<a:bodyPr [^>]*>', "<a:bodyPr>", shape)
                    if role == "title" or box == body:
                        shape = re.sub(r"<p:spPr>.*?</p:spPr>", "<p:spPr/>", shape, count=1, flags=re.S)
                shapes.append(shape)
            elif part["kind"] == "table":
                part["size"] = max(9, round(part["size"] * zoom))
                part["sizes"] = [wide * box[2] / sum(part["sizes"]) for wide in part["sizes"]]
                shapes.append(slides.table(place, part, style, link))
            elif part["kind"] == "code":
                part["size"] = max(8, round(part["size"] * zoom, 1))
                shapes.append(slides.code(place, part))
            elif part["kind"] == "chart":
                count = 1
                while f"ppt/charts/chart{count}.xml" in opened.parts or f"ppt/embeddings/chart{count}.xlsx" in opened.parts:
                    count += 1
                shapes.append(slides.graph(place, part, opened.link(source, "chart", sheet.embedded(Attached(opened), "ppt", count, part["chart"], style))))
            else:
                data, kind, _ = picture(part["path"])
                shapes.append(slides.image(place, part, opened.link(source, "image", opened.add(opened.free("ppt/media/atlas{}." + kind), data))))
        opened.parts[source] = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<p:sld {slides.SPACE}><p:cSld><p:spTree>{slides.GROUP}{"".join(shapes)}</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>'.encode()
        if counted is not None:
            near(opened.tree(source), "cSld", "spTree").append(ElementTree.fromstring(re.sub(r'(<[\w:]*cNvPr [^>]*?id=")\d+', r"\g<1>900", ElementTree.tostring(counted, encoding="unicode"), count=1)))
        number = max([255] + [int(node.get("id")) for node in holder]) + 1
        holder.insert(spot, ElementTree.Element(P + "sldId", {"id": str(number), R + "id": opened.link(main, "slide", source)}))
        spot += 1
        made.append(spot)
    opened.save(target)
    return made


def remove(path, numbers, target=None):
    opened = Opened(path)
    main, known = opened.main(), order(opened)
    wrong = [number for number in numbers if not 0 < number <= len(known)]
    if wrong:
        raise ValueError(f"There is no slide {wrong[0]}. The presentation has {len(known)}")
    if len(set(numbers)) >= len(known):
        raise ValueError("A presentation needs at least one slide")
    holder = near(opened.tree(main), "sldIdLst")
    for number in set(numbers):
        node, source = known[number - 1]
        holder.remove(node)
        for note in opened.linked(source, "notesSlide"):
            opened.drop(note)
        opened.unlink(main, source)
        opened.drop(source)
        for group in list(opened.tree(main).iter()):
            for entry in [entry for entry in group if local(entry) == "sldId" and entry.get("id") == node.get("id")]:
                group.remove(entry)
    opened.save(target)
    return len(set(numbers))
