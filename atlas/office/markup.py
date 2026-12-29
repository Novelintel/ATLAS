import json
import re
from datetime import date, datetime

FENCE = re.compile(r"^\s*(`{3,}|~{3,})\s*([\w+#.-]*)")
HEAD = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*$")
RULE = re.compile(r"^\s*([-*_])(\s*\1){2,}\s*$")
ITEM = re.compile(r"^(\s*)([-*+•]|\d{1,4}[.)])\s+(.*)$")
GRID = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")
IMAGE = re.compile(r"^\s*!\[([^\]]*)\]\(<?([^)>]+?)>?(?:\s+\"[^\"]*\")?\)\s*$")
BREAK = re.compile(r"^\s*(\f|\\(new|clear)page|\\pagebreak|<!--\s*page\s*break\s*-->|\[(new page|page break)\])\s*$", re.I)
GRAPH = re.compile(r"^\s*(?::::\s*|\[|<)?chart(?:\]|>|:)?\s*$", re.I)
FACT = re.compile(r"^\s*(?:-\s+)?(?:type|title|labels|categories|series|values|data|unit|x|y)\s*:", re.I)
SIDE = re.compile(r"^\s*<(center|right)>(.*?)(?:</\1>)?\s*$", re.I)
INLINE = re.compile(
    r"(?P<tick>`+)(?P<code>.*?[^`])(?P=tick)(?!`)|\*\*\*(?P<both>[^\s*][^*]*?)\*\*\*|\*\*(?P<strong>.+?)\*\*(?!\*)|__(?P<heavy>[^_]+?)__|(?<![\w*])\*(?P<em>[^\s*][^*]*?)\*(?!\w)|(?<!\w)_(?P<lean>[^\s_][^_]*?)_(?!\w)|~~(?P<gone>[^~]+?)~~|"
    r"!?\[(?P<name>[^\]]*)\]\(<?(?P<to>[^)\s>]+)>?(?:\s+\"[^\"]*\")?\)|(?P<url>https?://[^\s<>()\[\]]+[^\s<>()\[\].,;:!?'\"])|<(?P<tag>u|b|i|s|sub|sup|strong|em)>(?P<inner>.*?)</(?P=tag)>|(?P<line><br\s*/?>)|\\(?P<plain>[\\`*_{}\[\]()#+.!|<>~$-])",
    re.S | re.I)
TOTAL = re.compile(r"\W*(grand total|total|sum|average|mean|gesamt|gesamtsumme|summe|insgesamt|durchschnitt|mittelwert|totale|total g[eé]n[eé]ral|moyenne)\b", re.I)
TAGS = {"u": "under", "b": "bold", "strong": "bold", "i": "italic", "em": "italic", "s": "strike", "sub": "low", "sup": "high"}


def runs(text, style=frozenset(), link=""):
    found, last = [], 0

    def put(piece, more=(), to=""):
        if piece:
            found.append((piece, style | frozenset(more), to or link))

    for match in INLINE.finditer(text):
        put(text[last:match.start()])
        last = match.end()
        part = match.groupdict()
        if part["code"] is not None:
            put(part["code"].strip() or part["code"], ("code",))
        elif part["both"]:
            found += runs(part["both"], style | {"bold", "italic"}, link)
        elif part["strong"] or part["heavy"]:
            found += runs(part["strong"] or part["heavy"], style | {"bold"}, link)
        elif part["em"] or part["lean"]:
            found += runs(part["em"] or part["lean"], style | {"italic"}, link)
        elif part["gone"]:
            found += runs(part["gone"], style | {"strike"}, link)
        elif part["to"]:
            found += runs(part["name"] or part["to"], style, part["to"])
        elif part["url"]:
            put(part["url"], (), part["url"])
        elif part["tag"]:
            found += runs(part["inner"], style | {TAGS[part["tag"].lower()]}, link)
        elif part["line"]:
            put("\n")
        elif part["plain"]:
            put(part["plain"])
    put(text[last:])
    joined = []
    for piece, marks, to in found:
        if joined and joined[-1][1:] == (marks, to):
            joined[-1] = (joined[-1][0] + piece, marks, to)
        else:
            joined.append((piece, marks, to))
    return joined


def plain(parts):
    return "".join(piece for piece, _, _ in parts)


def titled(blocks):
    heads = [block for block in blocks if block["kind"] == "heading"]
    if not heads:
        return blocks, ""
    name = plain(heads[0]["runs"])
    if blocks[0] is not heads[0] or heads[0]["level"] != 1 or sum(1 for block in heads if block["level"] == 1) > 1:
        return blocks, name
    return [{**block, "level": block["level"] - 1} if block["kind"] == "heading" else block for block in blocks], name


def flow(lines):
    text = ""
    short = all(len(line.strip()) < 62 for line in lines[:-1])
    for place, line in enumerate(lines):
        if place:
            text += "\n" if short or lines[place - 1].endswith(("  ", "\\")) else " "
        text += line.strip().removesuffix("\\")
    return text


def cells(line):
    line = re.sub(r"(?<!\\)\|\s*$", "", re.sub(r"^\s*\|", "", line))
    return [cell.strip().replace("\\|", "|") for cell in re.split(r"(?<!\\)\|", line)]


def table(lines):
    sides = ["center" if cell.startswith(":") and cell.endswith(":") else "right" if cell.endswith(":") else "" for cell in cells(lines[1])]
    head = cells(lines[0])
    rows = [cells(line) for line in lines[2:]]
    wide = max(len(row) for row in [head, *rows])
    fill = lambda row: row + [""] * (wide - len(row))
    sides += [""] * (wide - len(sides))
    for place in range(wide):
        values = [row[place] for row in rows if place < len(row) and row[place]]
        if not sides[place] and values and all(number(value) for value in values):
            sides[place] = "right"
    return {"kind": "table", "head": fill(head), "rows": [fill(row) for row in rows], "sides": sides[:wide]}


def items(lines):
    found, depths = [], []
    for line in lines:
        match = ITEM.match(line)
        if not match:
            if found and line.strip():
                found[-1]["text"] += " " + line.strip()
            continue
        depth = len(match.group(1).replace("\t", "    "))
        while depths and depths[-1] > depth:
            depths.pop()
        if not depths or depths[-1] < depth - 1:
            depths.append(depth)
        ordered = match.group(2)[0].isdigit()
        box = re.match(r"^\[([ xX])\]\s+(.*)$", match.group(3))
        found.append({"level": min(len(depths) - 1, 5), "ordered": ordered, "number": int(match.group(2)[:-1]) if ordered else 0, "done": None if not box else box.group(1) != " ", "text": box.group(2) if box else match.group(3)})
    counts = {}
    for item in found:
        for deeper in [level for level in counts if level > item["level"]]:
            del counts[deeper]
        if item["ordered"]:
            counts[item["level"]] = counts[item["level"]] + 1 if item["level"] in counts else item["number"]
            item["number"] = counts[item["level"]]
        item["runs"] = runs(item.pop("text"))
    return {"kind": "list", "items": found}


def blocks(text, before=None):
    lines = str(text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out, place = [], 0
    while place < len(lines):
        line = lines[place]
        named = GRAPH.match(line) and re.match(r"\s*(`{3,}|~{3,})\s*\n(.*)", "\n".join(lines[place + 1:place + 3]))
        if named and FACT.match(named.group(2)):
            place += 1
            line = named.group(1) + "chart"
        fence = FENCE.match(line)
        if fence:
            body = []
            place += 1
            while place < len(lines) and not lines[place].strip().startswith(fence.group(1)):
                body.append(lines[place])
                place += 1
            place += 1
            inner = [row for row in body if row.strip()]
            if fence.group(2).lower() == "chart" or inner and GRAPH.match(inner[0]) and FACT.match(inner[1] if inner[1:] else ""):
                out.append(chart(body, lately(out) or before))
                if named and place < len(lines) and lines[place].strip() == fence.group(1) and not any(FENCE.match(row) for row in lines[place + 1:]):
                    place += 1
            else:
                out.append({"kind": "code", "language": fence.group(2), "text": "\n".join(body)})
            continue
        if not line.strip() and not BREAK.match(line):
            place += 1
            continue
        if BREAK.match(line):
            out.append({"kind": "break"})
            place += 1
            continue
        head = HEAD.match(line)
        if head:
            out.append({"kind": "heading", "level": len(head.group(1)), "runs": runs(head.group(2))})
            place += 1
            continue
        if RULE.match(line):
            out.append({"kind": "rule"})
            place += 1
            continue
        if GRAPH.match(line) and FACT.match(next((row for row in lines[place + 1:place + 3] if row.strip()), "")):
            end = place + 1
            while end < len(lines) and (FACT.match(lines[end]) or re.match(r"\s+\S|\s*-\s+\S|\s*[\[{}\]|]|[^:|.]{1,60}:\s*[-\d\[€$£]", lines[end]) or not lines[end].strip() and end + 1 < len(lines) and FACT.match(lines[end + 1])):
                end += 1
            out.append(chart(lines[place + 1:end], lately(out) or before))
            place = end + (end < len(lines) and re.fullmatch(r"\s*(?::::|\[/chart\]|</chart>)\s*", lines[end], re.I) is not None)
            continue
        if "|" in line and place + 1 < len(lines) and "-" in lines[place + 1] and "|" in lines[place + 1] and GRID.match(lines[place + 1]):
            end = place + 2
            while end < len(lines) and "|" in lines[end] and lines[end].strip():
                end += 1
            out.append(table(lines[place:end]))
            place = end
            continue
        image = IMAGE.match(line)
        if image:
            out.append({"kind": "image", "path": image.group(2).strip(), "about": image.group(1)})
            place += 1
            continue
        side = SIDE.match(line)
        if side:
            out.append({"kind": "text", "runs": runs(side.group(2)), "side": side.group(1).lower()})
            place += 1
            continue
        if re.match(r"^\s*>", line):
            body = []
            while place < len(lines) and re.match(r"^\s*>", lines[place]):
                body.append(re.sub(r"^\s*>\s?", "", lines[place]))
                place += 1
            out.append({"kind": "quote", "blocks": blocks("\n".join(body))})
            continue
        if ITEM.match(line):
            body, first = [], ITEM.match(line)
            while place < len(lines):
                now, following = lines[place], lines[place + 1] if place + 1 < len(lines) else ""
                fresh = ITEM.match(following)
                if not now.strip() and fresh and len(fresh.group(1)) <= len(first.group(1)) and fresh.group(2)[0].isdigit() != first.group(2)[0].isdigit():
                    break
                if FENCE.match(now) or not (ITEM.match(now) or re.match(r"^\s{2,}\S", now) or not now.strip() and (ITEM.match(following) or re.match(r"^\s{2,}\S", following) and not FENCE.match(following))):
                    break
                body.append(now)
                place += 1
            out.append(items(body))
            continue
        body = [line]
        place += 1
        while place < len(lines) and lines[place].strip() and not (FENCE.match(lines[place]) or HEAD.match(lines[place]) or RULE.match(lines[place]) or ITEM.match(lines[place]) or IMAGE.match(lines[place]) or BREAK.match(lines[place]) or SIDE.match(lines[place]) or re.match(r"^\s*>", lines[place]) or "|" in lines[place] and place + 1 < len(lines) and "|" in lines[place + 1] and GRID.match(lines[place + 1])):
            body.append(lines[place])
            place += 1
        out.append({"kind": "text", "runs": runs(flow(body)), "side": ""})
    return out


def lately(out):
    return next((block for block in reversed(out) if block["kind"] == "table"), None)


CURRENCY = {"€": "€", "$": "$", "£": "£", "¥": "¥", "₹": "₹", "EUR": "€", "USD": "$", "GBP": "£", "CHF": "CHF", "zł": "zł", "kr": "kr"}


def digits(text):
    text = text.replace("\u00a0", "").replace("\u202f", "").replace("'", "").replace("\u2212", "-")
    if not re.fullmatch(r"[+-]?(\d[\d.,]*|[.,]\d+)", text):
        return None
    bare = text.lstrip("+-")
    if re.match(r"0\d", bare) or len(re.sub(r"\D", "", bare)) > 15 or text.startswith("+"):
        return None
    if "." in bare and "," in bare:
        last = max(bare.rfind("."), bare.rfind(","))
        text = text[: len(text) - len(bare)] + re.sub(r"[.,]", "", bare[:last]) + "." + bare[last + 1:]
    elif "," in bare:
        text = text.replace(",", "") if re.fullmatch(r"\d{1,3}(,\d{3})+", bare) else text.replace(",", ".") if bare.count(",") == 1 else None
    elif bare.count(".") > 1:
        text = text.replace(".", "") if re.fullmatch(r"\d{1,3}(\.\d{3})+", bare) else None
    if text is None:
        return None
    value = float(text)
    return int(value) if "." not in text else value


def number(text):
    text = str(text).strip().replace("**", "")
    if not text or not re.search(r"\d", text):
        return None
    unit = ""
    if text.endswith("%"):
        value = digits(text[:-1].strip())
        return None if value is None else (value / 100, "0%" if value == int(value) else "0.0%")
    for mark, sign in CURRENCY.items():
        for front in (True, False):
            if text.startswith(mark) if front else text.endswith(mark):
                rest = text[len(mark):] if front else text[: -len(mark)]
                unit, text = (f'"{sign}"#,##0' if front and len(sign) == 1 else f'"{sign} "#,##0', f'#,##0" {sign}"')[not front], rest.strip()
                break
        if unit:
            break
    value = digits(text)
    if value is None:
        return None
    if unit:
        return value, unit.replace("#,##0", "#,##0.00") if isinstance(value, float) or re.search(r"[.,]\d\d$", text) else unit
    grouped = bool(re.search(r"\d[.,'\u00a0\u202f]\d{3}(\D|$)", text)) and abs(value) >= 1000
    places = len(re.search(r"[.,](\d+)$", text).group(1)) if isinstance(value, float) and re.search(r"[.,](\d+)$", text) else 0
    return value, ("#,##0" if grouped else "0" if places else "") + (("." + "0" * min(places, 6)) if places else "")


def moment(text):
    text = str(text).strip()
    for pattern, shape in ((r"\d{4}-\d{2}-\d{2}", "%Y-%m-%d"), (r"\d{1,2}\.\d{1,2}\.\d{4}", "%d.%m.%Y"), (r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}", "%Y-%m-%d %H:%M")):
        if re.fullmatch(pattern, text):
            try:
                found = datetime.strptime(text.replace("T", " "), shape)
                return found if "%H" in shape else date(found.year, found.month, found.day)
            except ValueError:
                return None
    return None


def flat(value):
    return ", ".join(str(item).replace(",", ".") if isinstance(item, float) else str(item) for item in value) if isinstance(value, list) else str(value)


def facts_of(lines):
    text = "\n".join(lines).strip()
    if text.startswith("{"):
        try:
            found = json.loads(text)
            data = found.get("data") if isinstance(found.get("data"), dict) else found
            series = data.get("datasets") or data.get("series") or []
            rows = [f"{item.get('label') or item.get('name') or 'Values'}: {flat(item.get('data') or item.get('values') or [])}" for item in series if isinstance(item, dict)]
            return [f"{key}: {flat(value)}" for key, value in {**found, **data}.items() if not isinstance(value, dict) and value is not data and key not in ("datasets", "series")] + rows
        except (ValueError, AttributeError):
            pass
    out, name, open_key, inside = [], "", False, False
    for line in lines:
        if "|" in line:
            out.append(line)
            continue
        bare = line.strip()
        dash = re.match(r"-\s+(.*)", bare)
        bare = dash.group(1) if dash else bare
        key, mark, value = bare.partition(":")
        key, value = key.strip().strip("\"'"), value.strip()
        if not mark:
            if dash and open_key and out:
                out[-1] += ("" if out[-1].endswith(": ") else ", ") + bare
            continue
        open_key = False
        if key.lower() in ("series", "datasets") and not value or key.lower() == "data" and not value and not inside:
            inside = True
        elif inside and key.lower() in ("name", "label"):
            name = value.strip("\"'")
        elif inside and key.lower() in ("values", "data", "y"):
            out.append(f"{name or 'Values'}: {value}")
            open_key = not value
        else:
            out.append(f"{ {'categories': 'labels', 'x': 'labels', 'y': 'values', 'data': 'values'}.get(key.lower(), key)}: {value}")
            open_key = not value
    return out


def counted(source, first):
    cut = next((at for at, row in enumerate(source["rows"]) if TOTAL.match(row[first])), 0)
    return source["rows"][:cut] if cut else source["rows"]


def tied(found, source):
    count = len(found["labels"])
    names, wide = [label.strip().lower() for label in found["labels"]], range(len(source["head"]))
    value = lambda text: (number(text) or (None,))[0]
    for first in wide:
        rows = source["rows"][:count]
        if not count or [plain(runs(row[first])).strip().lower() for row in rows] != names:
            continue
        chosen = []
        for item in found["series"]:
            at = next((at for at in wide if at != first and at not in chosen and [value(row[at]) for row in rows] == item["values"]), None)
            if at is None:
                return None
            chosen.append(at)
        return {"labels": first, "values": chosen, "rows": count} if chosen else None
    return None


def chart(lines, before=None):
    facts, rows, grid = {}, [], []
    for line in facts_of(lines):
        if "|" in line:
            grid.append(line)
            continue
        key, mark, value = line.partition(":")
        if mark and key.strip():
            name, value = key.strip(), re.sub(r"^\[|\]$", "", value.strip())
            if name.lower() in ("type", "title", "labels", "values", "unit"):
                facts[name.lower()] = value.strip()
            else:
                rows.append((name, value))
    split = lambda text: [part.strip().strip("\"'") for part in re.split(r"[;|]|,\s+|,(?!\d)" if re.search(r"[;|]|,\s", text) else ",", text) if part.strip()]
    numbers = lambda text: [found[0] if found else None for found in (number(part) for part in split(text))]
    if facts.get("values") and all(value is not None for value in numbers(facts["values"])):
        rows.append((facts.get("title") or "Values", facts.pop("values")))
    if len(rows) > 1 and not facts.get("labels") and all(len(split(value)) == 1 and number(value) for _, value in rows):
        facts["labels"], rows = "; ".join(name.replace(";", ",") for name, _ in rows), [(facts.get("title") or "Values", "; ".join(value for _, value in rows))]
    source = table(grid) if len(grid) > 2 and GRID.match(grid[1]) else before
    kind = next((name for name in ("bar", "line", "area", "pie", "scatter") if name in facts.get("type", "").lower().replace("column", "bar").replace("donut", "pie").replace("doughnut", "pie")), "bar")
    result = {"kind": "chart", "type": kind, "title": facts.get("title", ""), "unit": facts.get("unit", ""), "labels": [], "series": [], "columns": None, "exact": False, "lines": list(lines)}
    if rows:
        result["labels"] = split(facts.get("labels", ""))
        named = next((row for row in rows if not any(number(part) for part in split(row[1]))), None)
        if not result["labels"] and named and len(rows) > 1:
            result["labels"] = split(named[1])
            rows.remove(named)
        result["series"] = [{"name": name.strip("\"'"), "values": numbers(value)} for name, value in rows]
    elif source:
        head = [plain(runs(cell)).strip() for cell in source["head"]]
        place = lambda name: next((at for at, cell in enumerate(head) if cell.lower() == name.lower()), None)
        result["exact"] = all(place(name) is not None for name in split(facts.get("labels", "")) + split(facts.get("values", "")))
        first = place(facts.get("labels", "")) or 0
        chosen = [at for at in (place(name) for name in split(facts.get("values", ""))) if at is not None] or [at for at in range(len(head)) if at != first and any(number(row[at]) or row[at].startswith("=") for row in source["rows"])]
        usable = counted(source, first)
        result["labels"] = [plain(runs(row[first])) for row in usable]
        result["series"] = [{"name": head[at], "values": [found[0] if found else None for found in (number(row[at]) for row in usable)]} for at in chosen]
        if source is before:
            result["columns"] = {"labels": first, "values": chosen, "rows": len(usable)}
    longest = max((len(item["values"]) for item in result["series"]), default=0)
    result["labels"] = (result["labels"] + [str(at + 1) for at in range(len(result["labels"]), longest)])[:max(longest, len(result["labels"]))]
    for item in result["series"]:
        item["values"] += [None] * (len(result["labels"]) - len(item["values"]))
    if rows and before:
        result["columns"] = tied(result, before)
        result["exact"] = bool(result["columns"])
    return result
