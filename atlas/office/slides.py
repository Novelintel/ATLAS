import math
import re
from pathlib import Path

from PIL import Image, ImageOps

from . import pages, sheet
from . import look as looks
from .markup import blocks as split
from .markup import plain, runs
from .package import Package, escape
from .word import picture

SPACE = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
TYPE = "application/vnd.openxmlformats-officedocument.presentationml"
WIDE, HIGH, EDGE = 960, 540, 56
TITLE, BODY = (EDGE, 34, WIDE - 2 * EDGE, 62), (EDGE, 112, WIDE - 2 * EDGE, 378)
COVER, UNDER = (72, 150, 800, 150), (72, 312, 760, 110)
LEVEL = 24
VISUAL = ("table", "chart", "image", "code")


def lines_of(block):
    if block["kind"] == "text":
        return [{"runs": block["runs"], "level": 0, "mark": "", "side": block.get("side", "")}]
    if block["kind"] == "list":
        return [{"runs": item["runs"], "level": item["level"], "mark": ("\u2612" if item["done"] else "\u2610") if item["done"] is not None else f"{item['number']}." if item["ordered"] else "\u2022"} for item in block["items"]]
    if block["kind"] == "heading":
        return [{"runs": block["runs"], "level": 0, "mark": "", "bold": True}]
    if block["kind"] == "quote":
        return [{**line, "quote": True} for inner in block["blocks"] if inner["kind"] not in VISUAL for line in lines_of(inner)]
    return []


def cut(blocks):
    found, now, ruled = [], None, any(block["kind"] == "rule" for block in blocks)
    for block in blocks:
        if block["kind"] in ("rule", "break"):
            now = None
            continue
        if now is None or block["kind"] == "heading" and block["level"] < 3 and (now["title"] or now["blocks"]) and not (ruled and not now["title"]):
            now = {"title": None, "level": 0, "blocks": [], "notes": []}
            found.append(now)
        if block["kind"] == "heading" and not now["title"]:
            now["title"], now["level"] = block["runs"], block["level"]
            continue
        if block["kind"] == "text":
            words = plain(block["runs"])
            if re.match(r"\s*(speaker )?notes?\s*:", words, re.I):
                now["notes"].append(re.sub(r"^\s*(speaker )?notes?\s*:\s*", "", words, flags=re.I))
                continue
            if now["notes"]:
                now["notes"].append(words)
                continue
        now["blocks"].append(block)
    return [item for item in found if item["title"] or item["blocks"]]


def height(lines, wide, size):
    total = 0
    for line in lines:
        room = max(60, wide - (line["level"] + 1) * LEVEL if line["mark"] else wide)
        big = size - min(line["level"], 2) * 2
        for part in plain(line["runs"]).split("\n"):
            total += max(1, math.ceil(len(part) * big * 0.51 / room)) * big * 1.2
        total += size * 0.42
    return total


def fit(lines, wide, high, most=22, least=14):
    for size in range(most, least - 1, -1):
        if height(lines, wide, size) <= high:
            return size, lines, []
    count = len(lines)
    while count > 1 and height(lines[:count], wide, least) > high:
        count -= 1
    while count > 1 and count < len(lines) and lines[count - 1]["mark"] == "" and lines[count]["mark"]:
        count -= 1
    return least, lines[:count], lines[count:]


def table_part(block, box):
    x, y, wide, high = box
    count = len(block["head"])
    for size in range(16, 9, -1):
        row = size * 1.2 + 13
        weight = [max(5, min(34, max([len(plain(runs(line[at]))) for line in [block["head"], *block["rows"]]] + [0]))) ** 0.85 for at in range(count)]
        sizes = [wide * part / sum(weight) for part in weight]
        tall = [max(math.ceil(len(plain(runs(cell))) * size * 0.52 / max(20, sizes[at] - 16)) or 1 for at, cell in enumerate(line)) * size * 1.2 + 13 for line in block["rows"]]
        if row + sum(tall) <= high:
            return {"kind": "table", "box": [x, y, wide, row + sum(tall)], "size": size, "head": block["head"], "rows": block["rows"], "sides": block["sides"], "sizes": sizes, "tall": [row, *tall]}, None
    keep, used = 0, row
    while keep < len(tall) and used + tall[keep] <= high:
        used += tall[keep]
        keep += 1
    keep = max(1, keep)
    return {"kind": "table", "box": [x, y, wide, row + sum(tall[:keep])], "size": size, "head": block["head"], "rows": block["rows"][:keep], "sides": block["sides"], "sizes": sizes, "tall": [row, *tall[:keep]]}, {**block, "rows": block["rows"][keep:]} if keep < len(block["rows"]) else None


def visual(block, box):
    x, y, wide, high = box
    if block["kind"] == "table":
        return table_part(block, box)
    if block["kind"] == "chart":
        return {"kind": "chart", "box": list(box), "chart": block}, None
    if block["kind"] == "code":
        rows = block["text"].expandtabs(4).split("\n")
        size = max(9, min(16, (high - 24) / max(1, len(rows)) / 1.25, (wide - 28) / max(1, max(len(row) for row in rows)) / 0.6))
        keep = max(1, int((high - 24) / (size * 1.25)))
        return {"kind": "code", "box": [x, y, wide, min(high, len(rows[:keep]) * size * 1.25 + 24)], "size": round(size, 1), "text": "\n".join(rows[:keep])}, {**block, "text": "\n".join(rows[keep:])} if len(rows) > keep else None
    with Image.open(block["path"]) as image:
        size = ImageOps.exif_transpose(image).size
    part = min(wide / size[0], high / size[1])
    across, down = size[0] * part, size[1] * part
    return {"kind": "image", "box": [x + (wide - across) / 2, y + (high - down) / 2, across, down], "path": block["path"], "about": block.get("about", "")}, None


def plan(blocks, style):
    found, out = cut(blocks), []
    tint = looks.mix(style["colour"], "FFFFFF", 0.9)
    for place, item in enumerate(found):
        words = [block for block in item["blocks"] if block["kind"] not in VISUAL]
        seen = [block for block in item["blocks"] if block["kind"] in VISUAL]
        lines = [line for block in words for line in lines_of(block)]
        small = item["title"] and not seen and len(lines) <= 3 and all(not line["mark"] for line in lines) and sum(len(plain(line["runs"])) for line in lines) < 220
        if small and (place == 0 or item["level"] == 1 and len(found) > 2):
            first = place == 0
            title = plain(item["title"])
            big = 46 if first else 38
            while len(title) * big * 0.53 > COVER[2] * (3 if first else 2) and big > 24:
                big -= 2
            out.append({"layout": "cover" if first else "section", "back": style["colour"] if first else tint, "notes": item["notes"], "parts": [
                {"kind": "text", "role": "title", "box": list(COVER), "anchor": "bottom", "lines": [{"runs": item["title"], "level": 0, "mark": "", "size": big, "bold": True, "colour": "FFFFFF" if first else style["colour"]}]},
                *([{"kind": "text", "role": "subtitle", "box": list(UNDER), "anchor": "top", "lines": [{**line, "size": 20, "colour": looks.mix(style["colour"], "FFFFFF", 0.85) if first else "4A4A48"} for line in lines]}] if lines else [])]})
            continue
        turn = 0
        while True:
            turn += 1
            parts, title = [], item["title"] or []
            top = BODY[1] if title else 56
            area = [EDGE, top, WIDE - 2 * EDGE, BODY[1] + BODY[3] - top]
            if title:
                name = title + ([(f" ({turn})", frozenset(), "")] if turn > 1 else [])
                parts.append({"kind": "text", "role": "title", "box": list(TITLE), "anchor": "middle", "lines": [{"runs": name, "level": 0, "mark": "", "size": 30 if len(plain(name)) < 50 else 26 if len(plain(name)) < 64 else 21, "bold": True, "colour": style["colour"]}]})
            wide = seen and seen[0]["kind"] in ("table", "code") and (len(seen[0].get("head", ())) > 3 or seen[0]["kind"] == "code")
            rest = []
            if lines and seen:
                if wide or sum(len(plain(line["runs"])) for line in lines) < 130 and len(lines) < 3:
                    tall = min(area[3] * 0.45, height(lines, area[2], 18) + 6)
                    text, below = [area[0], area[1], area[2], tall], [area[0], area[1] + tall + 10, area[2], area[3] - tall - 10]
                else:
                    text, below = [area[0], area[1], area[2] * 0.46, area[3]], [area[0] + area[2] * 0.5, area[1], area[2] * 0.5, area[3]]
                size, kept, rest = fit(lines, text[2], text[3], 20, 13)
                parts.append({"kind": "text", "role": "body", "box": text, "anchor": "top", "lines": sized(kept, size, style)})
            elif lines:
                size, kept, rest = fit(lines, area[2], area[3])
                parts.append({"kind": "text", "role": "body", "box": area, "anchor": "top", "lines": sized(kept, size, style)})
            lines, left = rest, []
            if seen:
                space = below if len(parts) > (1 if title else 0) else area
                together = seen[:2]
                beside = len(together) == 2 and space[2] > 700
                gap = 20
                boxes = [space] if len(together) == 1 else [[space[0], space[1], (space[2] - gap) / 2, space[3]], [space[0] + (space[2] + gap) / 2, space[1], (space[2] - gap) / 2, space[3]]] if beside else [[space[0], space[1], space[2], (space[3] - gap) / 2], [space[0], space[1] + (space[3] + gap) / 2, space[2], (space[3] - gap) / 2]]
                for block, box in zip(together, boxes):
                    part, more = visual(block, box)
                    parts.append(part)
                    if more:
                        left.append(more)
                seen = left + seen[len(together):]
            out.append({"layout": "content" if any(part.get("role") == "body" for part in parts) else "only", "back": None, "notes": item["notes"] if turn == 1 else [], "parts": parts})
            if not lines and not seen or turn > 40:
                break
    return out


def sized(lines, size, style):
    return [{**line, "size": size - min(line["level"], 2) * 2, "bold": line.get("bold", False), "colour": "5B5B58" if line.get("quote") else "262626"} for line in lines]


def emu(value):
    return round(value * 12700)


def frame(box):
    return f'<a:off x="{emu(box[0])}" y="{emu(box[1])}"/><a:ext cx="{emu(box[2])}" cy="{emu(box[3])}"/>'


def fill(colour):
    return f'<a:solidFill><a:srgbClr val="{colour}"/></a:solidFill>'


def words(parts, line, link, mono="Courier New"):
    out = ""
    for text, marks, to in parts:
        look = f' b="{int(line.get("bold", False) or "bold" in marks)}"' + (' i="1"' if "italic" in marks else "") + (' u="sng"' if "under" in marks or to else "") + (' strike="sngStrike"' if "strike" in marks else "") + (f' baseline="{-25000 if "low" in marks else 30000}"' if marks & {"low", "high"} else "")
        inner = fill(line.get("colour") or "262626") + (f'<a:latin typeface="{mono}"/><a:cs typeface="{mono}"/>' if "code" in marks else "") + (f'<a:hlinkClick r:id="{link(to)}"/>' if to and re.match(r"(https?|mailto):", to) else "")
        for at, piece in enumerate(text.split("\n")):
            out += ("<a:br/>" if at else "") + (f'<a:r><a:rPr lang="{looks.place()[0]}-{looks.place()[1]}" sz="{round(line["size"] * 100)}"{look}>{inner}</a:rPr><a:t>{escape(piece)}</a:t></a:r>' if piece else "")
    return out


def paragraph(line, link):
    side = {"center": ' algn="ctr"', "right": ' algn="r"'}.get(line.get("side") or "", "")
    if line["mark"]:
        left = (line["level"] + 1) * LEVEL * 12700
        mark = f'<a:buFont typeface="+mj-lt"/><a:buAutoNum type="arabicPeriod"{f" startAt={chr(34)}{line['mark'][:-1]}{chr(34)}" if line["mark"] != "1." else ""}/>' if line["mark"][0].isdigit() else f'<a:buFont typeface="Arial"/><a:buChar char="{line["mark"]}"/>'
        about = f'<a:pPr marL="{left}" indent="{-LEVEL * 12700}" lvl="{min(line["level"], 8)}"{side}>{mark}</a:pPr>'
    else:
        about = f'<a:pPr marL="0" indent="0"{side}><a:buNone/></a:pPr>'
    return f'<a:p>{about}{words(line["runs"], line, link)}</a:p>'


HOLDERS = {"cover": {"title": "ctrTitle", "subtitle": "subTitle"}, "section": {"title": "title", "subtitle": "body"}, "content": {"title": "title", "body": ""}, "only": {"title": "title"}}
ANCHORS = {"top": "t", "middle": "ctr", "bottom": "b"}


def holder(layout, role):
    kind = HOLDERS[layout].get(role)
    return None if kind is None else f'<p:ph{f" type={chr(34)}{kind}{chr(34)}" if kind else ""}{" idx=" + chr(34) + "1" + chr(34) if role != "title" else ""}/>'


def shape(place, part, layout, link):
    role = part.get("role", "")
    kept = holder(layout, role)
    body = "".join(paragraph(line, link) for line in part["lines"]) or "<a:p/>"
    name = {"title": "Title", "subtitle": "Subtitle", "body": "Content"}.get(role, "Text")
    return f'<p:sp><p:nvSpPr><p:cNvPr id="{place}" name="{name} {place}"/><p:cNvSpPr{"><a:spLocks noGrp=" + chr(34) + "1" + chr(34) + "/></p:cNvSpPr>" if kept else " txBox=" + chr(34) + "1" + chr(34) + "/>"}<p:nvPr>{kept or ""}</p:nvPr></p:nvSpPr><p:spPr><a:xfrm>{frame(part["box"])}</a:xfrm>{"" if kept else "<a:prstGeom prst=" + chr(34) + "rect" + chr(34) + "><a:avLst/></a:prstGeom>"}</p:spPr><p:txBody><a:bodyPr wrap="square" lIns="0" tIns="0" rIns="0" bIns="0" anchor="{ANCHORS[part.get("anchor", "top")]}"><a:normAutofit/></a:bodyPr><a:lstStyle/>{body}</p:txBody></p:sp>'


def table(place, part, style, link):
    rows = []
    for at, row in enumerate([part["head"], *part["rows"]]):
        head, cells = at == 0, []
        if head and not any(row):
            continue
        for column, text in enumerate(row):
            line = {"size": part["size"], "bold": head, "colour": "FFFFFF" if head else "262626"}
            side = {"center": ' algn="ctr"', "right": ' algn="r"'}.get(part["sides"][column], "")
            under = f'<a:lnB w="6350">{fill("D5D5D0")}</a:lnB>' if not head else '<a:lnB w="0"><a:noFill/></a:lnB>'
            cells.append(f'<a:tc><a:txBody><a:bodyPr/><a:lstStyle/><a:p><a:pPr{side}/>{words(runs(text), line, link)}</a:p></a:txBody><a:tcPr marL="101600" marR="101600" marT="76200" marB="76200" anchor="ctr"><a:lnL w="0"><a:noFill/></a:lnL><a:lnR w="0"><a:noFill/></a:lnR><a:lnT w="0"><a:noFill/></a:lnT>{under}{fill(style["colour"]) if head else "<a:noFill/>"}</a:tcPr></a:tc>')
        rows.append(f'<a:tr h="{emu(part["tall"][at])}">{"".join(cells)}</a:tr>')
    grid = "".join(f'<a:gridCol w="{emu(size)}"/>' for size in part["sizes"])
    return f'<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="{place}" name="Table {place}"/><p:cNvGraphicFramePr><a:graphicFrameLocks noGrp="1"/></p:cNvGraphicFramePr><p:nvPr/></p:nvGraphicFramePr><p:xfrm>{frame(part["box"])}</p:xfrm><a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/table"><a:tbl><a:tblPr firstRow="1"/><a:tblGrid>{grid}</a:tblGrid>{"".join(rows)}</a:tbl></a:graphicData></a:graphic></p:graphicFrame>'


def code(place, part):
    line = {"size": part["size"], "colour": "262626"}
    rows = "".join(f'<a:p><a:pPr marL="0" indent="0"><a:buNone/></a:pPr>{words([(row, frozenset({"code"}), "")], line, None)}</a:p>' for row in part["text"].split("\n"))
    return f'<p:sp><p:nvSpPr><p:cNvPr id="{place}" name="Code {place}"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr><p:spPr><a:xfrm>{frame(part["box"])}</a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom>{fill("F4F4F2")}</p:spPr><p:txBody><a:bodyPr wrap="square" lIns="152400" tIns="127000" rIns="152400" bIns="127000"><a:normAutofit/></a:bodyPr><a:lstStyle/>{rows}</p:txBody></p:sp>'


def graph(place, part, link):
    return f'<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="{place}" name="Chart {place}" descr="{escape(part["chart"].get("title") or "Chart")}"/><p:cNvGraphicFramePr/><p:nvPr/></p:nvGraphicFramePr><p:xfrm>{frame(part["box"])}</p:xfrm><a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/chart"><c:chart xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" r:id="{link}"/></a:graphicData></a:graphic></p:graphicFrame>'


def image(place, part, link):
    return f'<p:pic><p:nvPicPr><p:cNvPr id="{place}" name="Picture {place}" descr="{escape(part.get("about", ""))}"/><p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr><p:nvPr/></p:nvPicPr><p:blipFill><a:blip r:embed="{link}"/><a:stretch><a:fillRect/></a:stretch></p:blipFill><p:spPr><a:xfrm>{frame(part["box"])}</a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>'


GROUP = '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'


def back(colour):
    return f'<p:bg><p:bgPr>{fill(colour)}<a:effectLst/></p:bgPr></p:bg>' if colour else ""


def counter(place, colour="80807C"):
    return f'<p:sp><p:nvSpPr><p:cNvPr id="{place}" name="Slide Number {place}"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr><p:nvPr><p:ph type="sldNum" sz="quarter" idx="12"/></p:nvPr></p:nvSpPr><p:spPr><a:xfrm>{frame((WIDE - EDGE - 80, 502, 80, 20))}</a:xfrm></p:spPr><p:txBody><a:bodyPr lIns="0" tIns="0" rIns="0" bIns="0" anchor="ctr"/><a:lstStyle/><a:p><a:pPr algn="r"/><a:fld id="{{6F2B7C5A-0B5F-4C27-9D3A-3E4B5A6C7D8E}}" type="slidenum"><a:rPr lang="en-US" sz="1000">{fill(colour)}</a:rPr><a:t>\u2039#\u203a</a:t></a:fld></a:p></p:txBody></p:sp>'


def theme(style):
    tones = (looks.series(style["colour"]) + list(looks.SERIES))[:6]
    accents = "".join(f'<a:accent{at}><a:srgbClr val="{tone}"/></a:accent{at}>' for at, tone in enumerate(tones, 1))
    ink = '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
    font = lambda name: f'<a:{name}><a:latin typeface="{style["font"]}"/><a:ea typeface=""/><a:cs typeface=""/></a:{name}>'
    return f'<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="ATLAS"><a:themeElements><a:clrScheme name="ATLAS"><a:dk1><a:srgbClr val="262626"/></a:dk1><a:lt1><a:srgbClr val="FFFFFF"/></a:lt1><a:dk2><a:srgbClr val="{style["colour"]}"/></a:dk2><a:lt2><a:srgbClr val="{looks.mix(style["colour"], "FFFFFF", 0.9)}"/></a:lt2>{accents}<a:hlink><a:srgbClr val="{pages.palette(style)["link"]}"/></a:hlink><a:folHlink><a:srgbClr val="6F7F86"/></a:folHlink></a:clrScheme><a:fontScheme name="ATLAS">{font("majorFont")}{font("minorFont")}</a:fontScheme><a:fmtScheme name="ATLAS"><a:fillStyleLst>{ink * 3}</a:fillStyleLst><a:lnStyleLst>{"".join(f"<a:ln w={chr(34)}{size}{chr(34)}>{ink}</a:ln>" for size in (6350, 12700, 19050))}</a:lnStyleLst><a:effectStyleLst>{"<a:effectStyle><a:effectLst/></a:effectStyle>" * 3}</a:effectStyleLst><a:bgFillStyleLst>{ink * 3}</a:bgFillStyleLst></a:fmtScheme></a:themeElements></a:theme>'


def layouts(style):
    tint = looks.mix(style["colour"], "FFFFFF", 0.9)
    empty = lambda role, box, size, colour, anchor, bold=False: {"kind": "text", "role": role, "box": box, "anchor": anchor, "lines": [{"runs": [({"title": "Title", "subtitle": "Subtitle", "body": "Text"}[role], frozenset(), "")], "level": 0, "mark": "", "size": size, "colour": colour, "bold": bold}]}
    return (
        ("cover", "title", "Title Slide", style["colour"], [empty("title", COVER, 46, "FFFFFF", "bottom", True), empty("subtitle", UNDER, 20, looks.mix(style["colour"], "FFFFFF", 0.85), "top")]),
        ("section", "secHead", "Section Header", tint, [empty("title", COVER, 38, style["colour"], "bottom", True), empty("subtitle", UNDER, 20, "4A4A48", "top")]),
        ("content", "obj", "Title and Content", None, [empty("title", TITLE, 30, style["colour"], "middle", True), empty("body", BODY, 20, "262626", "top")]),
        ("only", "titleOnly", "Title Only", None, [empty("title", TITLE, 30, style["colour"], "middle", True)]),
    )


def write(path, text, title="", style=None, landscape=True):
    style = style or looks.choose()
    ready = plan(split(text) if isinstance(text, str) else text, style)
    if not ready:
        raise ValueError("A presentation needs slides. Start each slide with a heading")
    package, main, master = Package(), "ppt/presentation.xml", "ppt/slideMasters/slideMaster1.xml"
    package.link(main, "slideMaster", master)
    names = {}
    for at, (key, kind, name, ground, parts) in enumerate(layouts(style), 1):
        source = package.add(f"ppt/slideLayouts/slideLayout{at}.xml", f'<p:sldLayout {SPACE} type="{kind}" preserve="1"><p:cSld name="{name}">{back(ground)}<p:spTree>{GROUP}{"".join(shape(place, part, key, None) for place, part in enumerate(parts, 2))}{counter(9) if not ground else ""}</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sldLayout>', f"{TYPE}.slideLayout+xml")
        package.link(source, "slideMaster", master)
        package.link(master, "slideLayout", source)
        names[key] = source
    levels = "".join(f'<a:lvl{at}pPr marL="{at * LEVEL * 12700}" indent="{-LEVEL * 12700}" algn="l"><a:lnSpc><a:spcPct val="105000"/></a:lnSpc><a:spcBef><a:spcPts val="0"/></a:spcBef><a:spcAft><a:spcPts val="800"/></a:spcAft><a:buFont typeface="Arial"/><a:buChar char="\u2022"/><a:defRPr sz="{max(1400, 2200 - at * 200)}">{fill("262626")}<a:latin typeface="+mn-lt"/></a:defRPr></a:lvl{at}pPr>' for at in range(1, 6))
    layout_ids = "".join(f'<p:sldLayoutId id="{2147483649 + at}" r:id="rId{at}"/>' for at in range(1, 5))
    content = layouts(style)[2][4]
    package.add(master, f'<p:sldMaster {SPACE}><p:cSld>{back("FFFFFF")}<p:spTree>{GROUP}{"".join(shape(place, part, "content", None).replace("<p:ph idx=", "<p:ph type=" + chr(34) + "body" + chr(34) + " idx=") for place, part in enumerate(content, 2))}{counter(9)}</p:spTree></p:cSld><p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/><p:sldLayoutIdLst>{layout_ids}</p:sldLayoutIdLst><p:txStyles><p:titleStyle><a:lvl1pPr algn="l"><a:lnSpc><a:spcPct val="95000"/></a:lnSpc><a:buNone/><a:defRPr sz="3000" b="1">{fill(style["colour"])}<a:latin typeface="+mj-lt"/></a:defRPr></a:lvl1pPr></p:titleStyle><p:bodyStyle>{levels}</p:bodyStyle><p:otherStyle><a:lvl1pPr><a:defRPr sz="1800">{fill("262626")}<a:latin typeface="+mn-lt"/></a:defRPr></a:lvl1pPr></p:otherStyle></p:txStyles></p:sldMaster>', f"{TYPE}.slideMaster+xml")
    package.link(master, "theme", package.add("ppt/theme/theme1.xml", theme(style), "application/vnd.openxmlformats-officedocument.theme+xml"))
    noted, ids, media, graphs = "", "", 0, 0
    if any(item["notes"] for item in ready):
        keeper = package.add("ppt/notesMasters/notesMaster1.xml", f'<p:notesMaster {SPACE}><p:cSld>{back("FFFFFF")}<p:spTree>{GROUP}<p:sp><p:nvSpPr><p:cNvPr id="2" name="Slide"/><p:cNvSpPr><a:spLocks noGrp="1" noRot="1" noChangeAspect="1"/></p:cNvSpPr><p:nvPr><p:ph type="sldImg"/></p:nvPr></p:nvSpPr><p:spPr><a:xfrm><a:off x="685800" y="1143000"/><a:ext cx="5486400" cy="3086100"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:sp><p:sp><p:nvSpPr><p:cNvPr id="3" name="Notes"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr><p:nvPr><p:ph type="body" idx="1"/></p:nvPr></p:nvSpPr><p:spPr><a:xfrm><a:off x="685800" y="4400550"/><a:ext cx="5486400" cy="3600450"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr><p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:rPr lang="en-US"/><a:t>Notes</a:t></a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld><p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/></p:notesMaster>', f"{TYPE}.notesMaster+xml")
        package.link(keeper, "theme", package.add("ppt/theme/theme2.xml", theme(style), "application/vnd.openxmlformats-officedocument.theme+xml"))
        noted = f'<p:notesMasterIdLst><p:notesMasterId r:id="{package.link(main, "notesMaster", keeper)}"/></p:notesMasterIdLst>'
    for at, item in enumerate(ready, 1):
        source, shapes = f"ppt/slides/slide{at}.xml", []
        package.link(source, "slideLayout", names[item["layout"]])
        link = lambda target, source=source: package.link(source, "hyperlink", target, True)
        for place, part in enumerate(item["parts"], 2):
            if part["kind"] == "text":
                shapes.append(shape(place, part, item["layout"], link))
            elif part["kind"] == "table":
                shapes.append(table(place, part, style, link))
            elif part["kind"] == "code":
                shapes.append(code(place, part))
            elif part["kind"] == "chart":
                graphs += 1
                shapes.append(graph(place, part, package.link(source, "chart", sheet.embedded(package, "ppt", graphs, part["chart"], style))))
            else:
                data, kind, _ = picture(part["path"])
                media += 1
                shapes.append(image(place, part, package.link(source, "image", package.add(f"ppt/media/picture{media}.{kind}", data))))
        package.add(source, f'<p:sld {SPACE}><p:cSld><p:spTree>{GROUP}{"".join(shapes)}{counter(len(item["parts"]) + 2) if not item["back"] else ""}</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>', f"{TYPE}.slide+xml")
        ids += f'<p:sldId id="{255 + at}" r:id="{package.link(main, "slide", source)}"/>'
        if item["notes"]:
            note = package.add(f"ppt/notesSlides/notesSlide{at}.xml", f'<p:notes {SPACE}><p:cSld><p:spTree>{GROUP}<p:sp><p:nvSpPr><p:cNvPr id="2" name="Slide"/><p:cNvSpPr><a:spLocks noGrp="1" noRot="1" noChangeAspect="1"/></p:cNvSpPr><p:nvPr><p:ph type="sldImg"/></p:nvPr></p:nvSpPr><p:spPr/></p:sp><p:sp><p:nvSpPr><p:cNvPr id="3" name="Notes"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr><p:nvPr><p:ph type="body" idx="1"/></p:nvPr></p:nvSpPr><p:spPr/><p:txBody><a:bodyPr/><a:lstStyle/>{"".join(f"<a:p><a:r><a:rPr lang={chr(34)}en-US{chr(34)}/><a:t>{escape(row)}</a:t></a:r></a:p>" for row in item["notes"])}</p:txBody></p:sp></p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:notes>', f"{TYPE}.notesSlide+xml")
            package.link(note, "notesMaster", "ppt/notesMasters/notesMaster1.xml")
            package.link(note, "slide", source)
            package.link(source, "notesSlide", note)
    package.link(main, "theme", "ppt/theme/theme1.xml")
    package.add(main, f'<p:presentation {SPACE} saveSubsetFonts="1"><p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>{noted}<p:sldIdLst>{ids}</p:sldIdLst><p:sldSz cx="{WIDE * 12700}" cy="{HIGH * 12700}"/><p:notesSz cx="6858000" cy="9144000"/></p:presentation>', f"{TYPE}.presentation.main+xml")
    package.about(main, title or plain(next((item["parts"][0]["lines"][0]["runs"] for item in ready if item["parts"][0].get("role") == "title"), [])) or Path(path).stem)
    package.save(path)
    return ready


def told(ready):
    out = []
    for item in ready:
        parts = []
        for part in item["parts"]:
            part = dict(part)
            if part["kind"] == "text":
                part["lines"] = [{**line, "runs": pages.told(line["runs"])} for line in part["lines"]]
            elif part["kind"] == "table":
                part["head"], part["rows"] = [pages.told(runs(cell)) for cell in part["head"]], [[pages.told(runs(cell)) for cell in row] for row in part["rows"]]
            parts.append(part)
        out.append({"back": item["back"], "parts": parts})
    return out


def print_out(target, ready, style=None):
    pages.work({"do": "deck", "out": str(target), "size": [WIDE, HIGH], "look": pages.palette(style or looks.choose()), "slides": told(ready)})
    return target
