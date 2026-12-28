import calendar
import math
import re
import statistics
from datetime import date, datetime, timedelta

NAME = r"[^\W\d][\w.]*"
TOKEN = re.compile(
    r"\s*(?:(?P<text>\"(?:[^\"]|\"\")*\")|(?P<error>#(?:DIV/0!|N/A|NAME\?|NULL!|NUM!|REF!|VALUE!))|"
    rf"(?P<place>(?:(?:'(?:[^']|'')+'|{NAME})!)?(?:\$?[A-Za-z]{{1,3}}\$?[1-9]\d{{0,6}}(?::\$?[A-Za-z]{{1,3}}\$?[1-9]\d{{0,6}})?|\$?[A-Za-z]{{1,3}}:\$?[A-Za-z]{{1,3}}|\$?[1-9]\d{{0,6}}:\$?[1-9]\d{{0,6}})(?![\w(.]))|"
    rf"(?P<number>\d+(?:\.\d*)?(?:[eE][+-]?\d+)?|\.\d+)|(?P<name>{NAME})|(?P<sign><>|<=|>=|[-+*/^&=<>%(),;]))")
SPOT = re.compile(r"\$?([A-Za-z]{0,3})\$?(\d*)")
FOREIGN = {
    "SUMME": "SUM", "MITTELWERT": "AVERAGE", "WENN": "IF", "WENNFEHLER": "IFERROR", "WENNS": "IFS", "ZÄHLENWENN": "COUNTIF", "ZÄHLENWENNS": "COUNTIFS", "SUMMEWENN": "SUMIF", "SUMMEWENNS": "SUMIFS", "SVERWEIS": "VLOOKUP", "WVERWEIS": "HLOOKUP", "XVERWEIS": "XLOOKUP",
    "RUNDEN": "ROUND", "ABRUNDEN": "ROUNDDOWN", "AUFRUNDEN": "ROUNDUP", "ANZAHL": "COUNT", "ANZAHL2": "COUNTA", "HEUTE": "TODAY", "JETZT": "NOW", "UND": "AND", "ODER": "OR", "NICHT": "NOT", "PRODUKT": "PRODUCT", "SUMMENPRODUKT": "SUMPRODUCT", "VERGLEICH": "MATCH",
    "VERKETTEN": "CONCATENATE", "DATUM": "DATE", "JAHR": "YEAR", "MONAT": "MONTH", "TAG": "DAY", "WURZEL": "SQRT", "REST": "MOD", "POTENZ": "POWER", "LINKS": "LEFT", "RECHTS": "RIGHT", "TEIL": "MID", "LÄNGE": "LEN", "RMZ": "PMT", "RANG": "RANK",
    "SOMME": "SUM", "MOYENNE": "AVERAGE", "SI": "IF", "ARRONDI": "ROUND", "SUMA": "SUM", "PROMEDIO": "AVERAGE", "SOMMA": "SUM", "SE": "IF",
}
LATER = {"XLOOKUP", "IFS", "SWITCH", "TEXTJOIN", "CONCAT", "STDEV.S", "STDEV.P", "VAR.S", "VAR.P", "MAXIFS", "MINIFS", "XOR", "IFNA", "DAYS", "RANK.EQ", "PERCENTILE.INC", "QUARTILE.INC", "CEILING.MATH", "FLOOR.MATH", "ISFORMULA", "FORMULATEXT", "NUMBERVALUE", "ISOWEEKNUM"}
START = datetime(1899, 12, 30)
MORE = set("ACCRINT AGGREGATE ADDRESS ARABIC AREAS ASINH ATAN2 AVEDEV AVERAGEA BASE BIN2DEC BITAND CELL CHISQ.TEST CHOOSECOLS CHOOSEROWS CLEAN CODE CORREL COUPNUM COVARIANCE.P CUMIPMT CUMPRINC DAYS360 DB DDB DEC2BIN DEC2HEX DECIMAL DEVSQ DGET DOLLAR DOLLARDE DOLLARFR DSUM EFFECT ENCODEURL ERROR.TYPE EXPAND FILTER FIXED FORECAST FORECAST.LINEAR FORMULATEXT FREQUENCY GAMMA GCD GEOMEAN GETPIVOTDATA GROWTH HARMEAN HEX2DEC HSTACK HYPERLINK IFERROR INDIRECT INFO INTERCEPT IPMT IRR ISERR ISEVEN ISFORMULA ISLOGICAL ISNA ISNONTEXT ISODD ISPMT ISREF KURT LCM LINEST LOGEST MDETERM MINVERSE MIRR MMULT MODE.SNGL MULTINOMIAL NA NEGBINOM.DIST NOMINAL NORM.DIST NORM.INV NORM.S.DIST NPER NUMBERVALUE ODD OFFSET PEARSON PERCENTRANK PERCENTRANK.INC PERMUT PPMT PRICE QUOTIENT RAND RANDARRAY RANDBETWEEN RANK.AVG RATE RECEIVED REPLACE ROMAN RSQ SEC SEQUENCE SERIESSUM SHEET SHEETS SKEW SLN SLOPE SORT SORTBY SQRTPI STANDARDIZE STEYX SUMSQ SUMX2MY2 SYD T TAKE TDIST TEXTAFTER TEXTBEFORE TEXTSPLIT TIMEVALUE DATEVALUE TINV TOCOL TOROW TRANSPOSE TREND TRIMMEAN TYPE UNICHAR UNICODE UNIQUE VSTACK WEEKNUM WORKDAY WRAPROWS XIRR XMATCH XNPV YEARFRAC YIELD Z.TEST".split())
LATER |= {"FILTER", "UNIQUE", "SORT", "SORTBY", "SEQUENCE", "RANDARRAY", "XMATCH", "TEXTBEFORE", "TEXTAFTER", "TEXTSPLIT", "VSTACK", "HSTACK", "TAKE", "TOCOL", "TOROW", "CHOOSECOLS", "CHOOSEROWS", "EXPAND", "WRAPROWS", "FORECAST.LINEAR", "NORM.DIST", "NORM.INV", "NORM.S.DIST", "UNICHAR", "UNICODE", "BASE", "DECIMAL", "ARABIC", "PERCENTRANK.INC", "RANK.AVG", "MODE.SNGL", "COVARIANCE.P", "GAMMA", "SHEET", "SHEETS", "ENCODEURL", "BITAND", "SEC", "CHISQ.TEST", "NEGBINOM.DIST", "Z.TEST"}


class Problem(Exception):
    pass


class Unknown(Exception):
    pass


class Bad(str):
    pass


def column(name):
    place = 0
    for char in name.upper():
        place = place * 26 + ord(char) - 64
    return place


def letters(place):
    name = ""
    while place:
        place, rest = divmod(place - 1, 26)
        name = chr(65 + rest) + name
    return name


def spot(text):
    found = SPOT.fullmatch(text.strip())
    if not found or not found.group(1) or not found.group(2):
        raise ValueError(f"{text} is not a cell like B5")
    return column(found.group(1)), int(found.group(2))


def serial(moment):
    if not isinstance(moment, datetime):
        moment = datetime(moment.year, moment.month, moment.day)
    gap = moment - START
    value = gap.days + gap.seconds / 86400
    return int(value) if value == int(value) else value


def moment(value):
    try:
        return START + timedelta(seconds=round(float(value) * 86400))
    except (OverflowError, ValueError) as error:
        raise Problem("#NUM!") from error


def english(formula):
    text = formula.strip().lstrip("=").strip()
    pieces = re.split(r"(\"(?:[^\"]|\"\")*\"|'(?:[^']|'')*'!)", text)
    if any(";" in piece for piece in pieces[::2]):
        pieces[::2] = [re.sub(r"(?<=\d),(?=\d)", ".", piece).replace(";", ",") for piece in pieces[::2]]
    pieces[::2] = [re.sub(rf"({NAME})(?=\()", lambda match: FOREIGN.get(match.group(1).upper(), match.group(1).upper().removeprefix("_XLFN.").removeprefix("_XLWS.")), piece) for piece in pieces[::2]]
    return "".join(pieces)


def stored(formula):
    pieces = re.split(r"(\"(?:[^\"]|\"\")*\"|'(?:[^']|'')*'!)", formula)
    pieces[::2] = [re.sub(rf"(?<![\w.])({NAME})(?=\()", lambda match: "_xlfn." + match.group(1) if match.group(1) in LATER else match.group(1), piece) for piece in pieces[::2]]
    return "".join(pieces)


def tokens(text):
    found, at = [], 0
    text = text.rstrip()
    while at < len(text):
        match = TOKEN.match(text, at)
        if not match:
            raise Unknown(f"{text[at:at + 12]} is not understood")
        at = match.end()
        found.append((match.lastgroup, match.group(match.lastgroup)))
    return found


class Parser:
    LEVELS = (("=", "<>", "<", ">", "<=", ">="), ("&",), ("+", "-"), ("*", "/"), ("^",))

    def __init__(self, text, sheet):
        self.tokens, self.at, self.sheet = tokens(text), 0, sheet

    def next(self):
        return self.tokens[self.at] if self.at < len(self.tokens) else (None, None)

    def take(self, sign):
        if self.next() != ("sign", sign):
            raise Unknown(f"{sign} is missing in the formula")
        self.at += 1

    def whole(self):
        tree = self.level(0)
        if self.at < len(self.tokens):
            raise Unknown(f"{self.next()[1]} is not expected in the formula")
        return tree

    def level(self, depth):
        if depth == len(self.LEVELS):
            return self.front()
        left = self.level(depth + 1)
        while self.next()[0] == "sign" and self.next()[1] in self.LEVELS[depth]:
            sign = self.next()[1]
            self.at += 1
            left = ("two", sign, left, self.level(depth + 1))
        return left

    def front(self):
        kind, value = self.next()
        if kind == "sign" and value in "+-":
            self.at += 1
            inner = self.front()
            return ("minus", inner) if value == "-" else inner
        node = self.single()
        while self.next() == ("sign", "%"):
            self.at += 1
            node = ("two", "/", node, ("value", 100))
        return node

    def single(self):
        kind, value = self.next()
        self.at += 1
        if kind == "number":
            number = float(value)
            return ("value", int(number) if re.fullmatch(r"\d+", value) else number)
        if kind == "text":
            return ("value", value[1:-1].replace('""', '"'))
        if kind == "error":
            return ("error", value)
        if kind == "place":
            return self.place(value)
        if kind == "name":
            if self.next() == ("sign", "("):
                return self.call(value.upper())
            if value.upper() in ("TRUE", "FALSE", "WAHR", "FALSCH"):
                return ("value", value.upper() in ("TRUE", "WAHR"))
            raise Unknown(f"{value} is not known")
        if (kind, value) == ("sign", "("):
            inner = self.level(0)
            self.take(")")
            return inner
        raise Unknown("The formula is not complete")

    def call(self, name):
        self.take("(")
        given = []
        if self.next() != ("sign", ")"):
            while True:
                given.append(("value", None) if self.next() in (("sign", ","), ("sign", ")")) else self.level(0))
                if self.next() != ("sign", ","):
                    break
                self.at += 1
        self.take(")")
        return ("call", FOREIGN.get(name, name), given)

    def place(self, text):
        sheet, mark, rest = text.rpartition("!")
        sheet = sheet.strip("'").replace("''", "'") if mark else self.sheet
        first, _, last = rest.partition(":")
        one = SPOT.fullmatch(first)
        if not last:
            return ("cell", sheet, column(one.group(1)), int(one.group(2)))
        two = SPOT.fullmatch(last)
        across = sorted((column(one.group(1)), column(two.group(1)))) if one.group(1) else [1, 0]
        down = sorted((int(one.group(2)), int(two.group(2)))) if one.group(2) else [1, 0]
        return ("area", sheet, across[0], down[0], across[1], down[1])


def shown(value, pattern=""):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, str):
        return value
    pattern = (pattern or "General").split(";")[1 if value < 0 and pattern and pattern.count(";") and pattern.split(";")[1] else 0]
    if value < 0 and "(" in pattern:
        value = -value
    bare = re.sub(r'"[^"]*"|\\.|\[[^\]]*\]', "", pattern)
    if re.search(r"[yd]|h.*m|mm+", bare, re.I) and not re.search(r"[0#]", bare):
        now = moment(value)
        half = bool(re.search(r"am/pm", pattern, re.I))
        out, last = "", ""
        for quoted, sign, piece, rest in re.findall(r'"([^"]*)"|\\(.)|(am/pm|y+|d+|h+|s+|m+)|(\[[^\]]*\]|.)', pattern, re.I):
            low = piece.lower()
            if not piece:
                out += quoted or sign or ("" if rest.startswith("[") else rest)
                continue
            if low[0] == "m" and (last == "h" or re.search(re.escape(piece) + r"[:.]s", pattern[len(out):], re.I) and last not in ("d", "y")):
                out += f"{now.minute:02d}" if len(piece) > 1 else str(now.minute)
            elif low == "am/pm":
                out += "AM" if now.hour < 12 else "PM"
            else:
                hour = (now.hour % 12 or 12) if half else now.hour
                out += {"y": f"{now.year}" if len(piece) > 2 else f"{now.year % 100:02d}", "m": (str(now.month), f"{now.month:02d}", calendar.month_abbr[now.month], calendar.month_name[now.month])[min(len(piece), 4) - 1], "d": (str(now.day), f"{now.day:02d}", calendar.day_abbr[now.weekday()], calendar.day_name[now.weekday()])[min(len(piece), 4) - 1], "h": f"{hour:02d}" if len(piece) > 1 else str(hour), "s": f"{now.second:02d}"}[low[0]]
            last = low[0]
        return out
    match = re.search(r"[#0?][#0?,]*(?:\.([0#?]+))?", re.sub(r'"[^"]*"', lambda quoted: "\x01" * len(quoted.group()), pattern))
    if not match:
        if "general" not in pattern.lower() and pattern != "@":
            return re.sub(r'"([^"]*)"', r"\1", pattern)
        value = neat(value)
        return f"{value:.10g}" if isinstance(value, float) else str(value)
    if "%" in bare:
        value *= 100
    decimals = match.group(1) or ""
    text = f"{abs(rounded(value, len(decimals))):{',' if ',' in match.group().split('.')[0] else ''}.{len(decimals)}f}"
    for char in reversed(decimals):
        if char != "#" or not text.endswith("0"):
            break
        text = text[:-1]
    whole = re.match(r"[#0?,]*", match.group()).group().replace(",", "")
    text = text.rstrip(".") if decimals else text
    text = text.zfill(whole.count("0") + len(text) - len(text.split(".")[0])) if whole.count("0") > len(text.split(".")[0]) else text
    tidy = lambda part: re.sub(r'\[\$([^\-\]]*)[^\]]*\]', r"\1", re.sub(r'"([^"]*)"', r"\1", part)).replace("\\", "").replace("_)", "").replace("_-", "").replace("*", "")
    return ("-" if value < 0 and re.search(r"[1-9]", text) else "") + tidy(pattern[:match.start()]) + text + tidy(pattern[match.end():])


def rounded(value, places):
    size = 10 ** max(-300, min(300, places))
    scaled = abs(value) * size
    return math.copysign(math.floor(scaled + 0.5 + 1e-9 * max(1, scaled) * 1e-3), value) / size if abs(scaled) < 1e15 else value


def fits(rule):
    sign, wanted = "=", rule
    if isinstance(rule, str):
        match = re.match(r"(<=|>=|<>|<|>|=)?(.*)", rule, re.S)
        sign, wanted = match.group(1) or "=", match.group(2)
        try:
            wanted = float(wanted)
        except ValueError:
            pass
    if isinstance(wanted, str):
        shape = re.compile("".join({"*": ".*", "?": "."}.get(char, re.escape(char)) for char in wanted), re.I | re.S)
        same = lambda value: (value in (None, "") if wanted == "" else isinstance(value, str) and bool(shape.fullmatch(value)))
    else:
        same = lambda value: not isinstance(value, (str, type(None))) and value == wanted if wanted is not None else value in (None, "", 0)
    if sign in ("=", "<>"):
        return lambda value: same(value) == (sign == "=")
    kind = str if isinstance(wanted, str) else (int, float)
    tests = {"<": lambda value: value < wanted, ">": lambda value: value > wanted, "<=": lambda value: value <= wanted, ">=": lambda value: value >= wanted}
    return lambda value: isinstance(value, kind) and not isinstance(value, bool) and tests[sign](value)


class Book:
    def __init__(self, sheets):
        self.sheets, self.names = sheets, {name.lower(): name for name in sheets}
        self.known, self.busy, self.work = {}, set(), 0
        self.today = datetime.now()

    def value(self, sheet, across, down):
        key = (sheet, across, down)
        raw = self.sheets[sheet].get((across, down))
        if not (isinstance(raw, str) and raw.startswith("=") and len(raw) > 1):
            return raw
        if key not in self.known:
            if key in self.busy:
                raise Problem("#REF!")
            self.busy.add(key)
            try:
                found = self.see(Parser(english(raw), sheet).whole())
                found = found[0][0] if isinstance(found, list) else found
                if isinstance(found, complex) or isinstance(found, float) and not math.isfinite(found):
                    raise Problem("#NUM!")
                self.known[key] = found
            except Problem as problem:
                self.known[key] = Bad(problem)
            except (Unknown, RecursionError) as problem:
                self.known[key] = problem
            finally:
                self.busy.discard(key)
        found = self.known[key]
        if isinstance(found, Bad):
            raise Problem(str(found))
        if isinstance(found, Exception):
            raise Unknown(str(found))
        return 0 if found is None else found

    def sheet(self, name):
        if name.lower() not in self.names:
            raise Problem("#REF!")
        return self.names[name.lower()]

    def area(self, node):
        _, sheet, left, top, right, bottom = node
        sheet = self.sheet(sheet)
        cells = self.sheets[sheet]
        bottom = bottom or max((down for _, down in cells), default=1)
        right = right or max((across for across, _ in cells), default=1)
        self.work += (right - left + 1) * (bottom - top + 1)
        if (right - left + 1) * (bottom - top + 1) > 300_000 or self.work > 6_000_000:
            raise Unknown("This range is too large")
        return [[self.value(sheet, across, down) for across in range(left, right + 1)] for down in range(top, bottom + 1)]

    def see(self, node):
        kind = node[0]
        if kind == "value":
            return node[1]
        if kind == "error":
            raise Problem(node[1])
        if kind == "cell":
            return self.value(self.sheet(node[1]), node[2], node[3])
        if kind == "area":
            return self.area(node)
        if kind == "minus":
            return self.spread(lambda value: -self.number(value), self.see(node[1]))
        if kind == "two":
            return self.spread(lambda one, two: self.two(node[1], one, two), self.see(node[2]), self.see(node[3]))
        return self.call(node[1], node[2])

    def spread(self, work, *given):
        grids = [value for value in given if isinstance(value, list)]
        if not grids:
            return work(*given)
        high, wide = max(len(grid) for grid in grids), max(len(grid[0]) for grid in grids)
        pick = lambda value, down, across: value if not isinstance(value, list) else value[down if len(value) > 1 else 0][across if len(value[0]) > 1 else 0]
        try:
            return [[work(*(pick(value, down, across) for value in given)) for across in range(wide)] for down in range(high)]
        except IndexError:
            raise Problem("#N/A") from None

    def number(self, value):
        if isinstance(value, list):
            value = value[0][0]
        if value is None or value == "":
            return 0
        if isinstance(value, str):
            try:
                return float(value.replace(",", "")) if not value.strip().endswith("%") else float(value.strip()[:-1]) / 100
            except ValueError:
                raise Problem("#VALUE!") from None
        return int(value) if isinstance(value, bool) else value

    def text(self, value):
        return shown(value[0][0] if isinstance(value, list) else value)

    def truth(self, value):
        if isinstance(value, list):
            value = value[0][0]
        if isinstance(value, str):
            if value.upper() in ("TRUE", "FALSE"):
                return value.upper() == "TRUE"
            raise Problem("#VALUE!")
        return bool(value)

    def two(self, sign, one, two):
        if sign == "&":
            return self.text(one) + self.text(two)
        if sign in ("=", "<>", "<", ">", "<=", ">="):
            rank = lambda value: 2 if isinstance(value, bool) else 1 if isinstance(value, str) else 0
            blank = lambda value, other: ("" if isinstance(other, str) else False if isinstance(other, bool) else 0) if value is None else value
            one, two = blank(one, two), blank(two, one)
            left, right = [(rank(value), value.lower() if isinstance(value, str) else value) for value in (one, two)]
            return {"=": left == right, "<>": left != right, "<": left < right, ">": left > right, "<=": left <= right, ">=": left >= right}[sign]
        one, two = self.number(one), self.number(two)
        try:
            if sign == "/":
                result = one / two
            else:
                result = one + two if sign == "+" else one - two if sign == "-" else one * two if sign == "*" else float(one) ** two
        except ZeroDivisionError:
            raise Problem("#DIV/0!") from None
        except OverflowError:
            raise Problem("#NUM!") from None
        if isinstance(result, complex):
            raise Problem("#NUM!")
        return neat(result)

    def flat(self, nodes, loose=False):
        for node in nodes:
            value = self.see(node)
            if isinstance(value, list):
                yield from (cell for row in value for cell in row if loose or isinstance(cell, (int, float)) and not isinstance(cell, bool))
            else:
                yield value if loose else self.number(value)

    def chosen(self, pairs):
        keep = None
        for area, rule in pairs:
            grid = self.see(area)
            grid = grid if isinstance(grid, list) else [[grid]]
            rule = self.see(rule)
            test = fits(rule[0][0] if isinstance(rule, list) else rule)
            found = {(down, across) for down, row in enumerate(grid) for across, value in enumerate(row) if test(value)}
            keep = found if keep is None else keep & found
        return keep or set()

    def picked(self, node, keep):
        grid = self.see(node)
        grid = grid if isinstance(grid, list) else [[grid]]
        values = [grid[down][across] for down, across in sorted(keep) if down < len(grid) and across < len(grid[down])]
        return [value for value in values if isinstance(value, (int, float)) and not isinstance(value, bool)]

    def find(self, wanted, row, mode=0):
        if mode == 0:
            test = fits(wanted if isinstance(wanted, str) and not re.match(r"[<>=]", wanted) else wanted) if not isinstance(wanted, str) or not re.match(r"[<>=]", wanted) else lambda value: value == wanted
            return next((place for place, value in enumerate(row) if test(value)), None)
        found = None
        for place, value in enumerate(row):
            if value is None or isinstance(value, str) != isinstance(wanted, str):
                continue
            left, right = (value.lower(), wanted.lower()) if isinstance(value, str) else (value, wanted)
            if left <= right if mode > 0 else left >= right:
                if found is None or (left >= found[1] if mode > 0 else left <= found[1]):
                    found = (place, left)
        return found[0] if found else None

    def call(self, name, given):
        see, number = self.see, lambda place, other=0: self.number(self.see(given[place])) if len(given) > place else other
        try:
            work = getattr(self, "do_" + name.replace(".", "_"), None)
            if work:
                return work(given)
            if name in SIMPLE:
                return self.spread(lambda *values: SIMPLE[name](*(self.number(value) for value in values)), *(see(node) for node in given))
            if name in WORDS:
                return self.spread(lambda *values: WORDS[name](self, *values), *(see(node) for node in given))
            if name in MANY:
                return MANY[name](list(self.flat(given)))
        except (IndexError, TypeError):
            raise Problem("#VALUE!") from None
        except (ZeroDivisionError, statistics.StatisticsError):
            raise Problem("#DIV/0!") from None
        except (ValueError, OverflowError):
            raise Problem("#NUM!") from None
        raise Unknown(f"{name} is calculated when the file is opened")

    def do_IF(self, given):
        test = self.see(given[0])
        if isinstance(test, list):
            return self.spread(lambda check, one, two: one if self.truth(check) else two, test, self.see(given[1]), self.see(given[2]) if len(given) > 2 else False)
        return self.see(given[1]) if self.truth(test) else self.see(given[2]) if len(given) > 2 else False

    def do_IFS(self, given):
        for place in range(0, len(given) - 1, 2):
            if self.truth(self.see(given[place])):
                return self.see(given[place + 1])
        raise Problem("#N/A")

    def do_SWITCH(self, given):
        wanted = self.see(given[0])
        for place in range(1, len(given) - 1, 2):
            if self.two("=", wanted, self.see(given[place])):
                return self.see(given[place + 1])
        if len(given) % 2 == 0:
            return self.see(given[-1])
        raise Problem("#N/A")

    def do_CHOOSE(self, given):
        place = int(self.number(self.see(given[0])))
        if not 0 < place < len(given):
            raise Problem("#VALUE!")
        return self.see(given[place])

    def do_IFERROR(self, given):
        try:
            return self.see(given[0])
        except Problem:
            return self.see(given[1])

    def do_IFNA(self, given):
        try:
            return self.see(given[0])
        except Problem as problem:
            if str(problem) != "#N/A":
                raise
            return self.see(given[1])

    def do_ISERROR(self, given):
        try:
            self.see(given[0])
            return False
        except Problem:
            return True

    def do_AND(self, given):
        return all([self.truth(value) for value in self.flat(given, True) if value is not None])

    def do_OR(self, given):
        return any([self.truth(value) for value in self.flat(given, True) if value is not None])

    def do_XOR(self, given):
        return sum(self.truth(value) for value in self.flat(given, True)) % 2 == 1

    def do_COUNTA(self, given):
        return sum(1 for value in self.flat(given, True) if value is not None)

    def do_COUNTBLANK(self, given):
        return sum(1 for value in self.flat(given, True) if value in (None, ""))

    def do_COUNT(self, given):
        return sum(1 for value in self.flat(given, True) if isinstance(value, (int, float)) and not isinstance(value, bool))

    def do_COUNTIF(self, given):
        return len(self.chosen([(given[0], given[1])]))

    def do_COUNTIFS(self, given):
        return len(self.chosen(list(zip(given[::2], given[1::2]))))

    def do_SUMIF(self, given):
        return sum(self.picked(given[2] if len(given) > 2 else given[0], self.chosen([(given[0], given[1])])))

    def do_SUMIFS(self, given):
        return sum(self.picked(given[0], self.chosen(list(zip(given[1::2], given[2::2])))))

    def do_AVERAGEIF(self, given):
        return statistics.fmean(self.picked(given[2] if len(given) > 2 else given[0], self.chosen([(given[0], given[1])])))

    def do_AVERAGEIFS(self, given):
        return statistics.fmean(self.picked(given[0], self.chosen(list(zip(given[1::2], given[2::2])))))

    def do_MAXIFS(self, given):
        return max(self.picked(given[0], self.chosen(list(zip(given[1::2], given[2::2])))), default=0)

    def do_MINIFS(self, given):
        return min(self.picked(given[0], self.chosen(list(zip(given[1::2], given[2::2])))), default=0)

    def do_SUMPRODUCT(self, given):
        grids = [self.see(node) for node in given]
        total = self.spread(lambda *values: math.prod(value if isinstance(value, (int, float)) and not isinstance(value, bool) else 0 for value in values), *grids)
        return sum(cell for row in total for cell in row) if isinstance(total, list) else total

    def do_SUBTOTAL(self, given):
        name = {1: "AVERAGE", 2: "COUNT", 3: "COUNTA", 4: "MAX", 5: "MIN", 6: "PRODUCT", 7: "STDEV", 9: "SUM"}.get(int(self.number(self.see(given[0]))) % 100)
        if not name:
            raise Unknown("SUBTOTAL is calculated when the file is opened")
        return self.call(name, given[1:])

    def ranked(self, given, turn):
        values = sorted(self.flat(given[:1]), reverse=turn)
        place = int(self.number(self.see(given[1])))
        if not 0 < place <= len(values):
            raise Problem("#NUM!")
        return values[place - 1]

    def do_LARGE(self, given):
        return self.ranked(given, True)

    def do_SMALL(self, given):
        return self.ranked(given, False)

    def do_RANK(self, given):
        value, row = self.number(self.see(given[0])), list(self.flat(given[1:2]))
        if value not in row:
            raise Problem("#N/A")
        up = len(given) > 2 and self.number(self.see(given[2]))
        return 1 + sum(1 for other in row if (other < value if up else other > value))

    do_RANK_EQ = do_RANK

    def do_PERCENTILE(self, given):
        row, part = sorted(self.flat(given[:1])), self.number(self.see(given[1]))
        if not row or not 0 <= part <= 1:
            raise Problem("#NUM!")
        at = part * (len(row) - 1)
        low = int(at)
        return row[low] + (row[min(low + 1, len(row) - 1)] - row[low]) * (at - low)

    do_PERCENTILE_INC = do_PERCENTILE

    def do_QUARTILE(self, given):
        return self.do_PERCENTILE([given[0], ("two", "/", given[1], ("value", 4))])

    do_QUARTILE_INC = do_QUARTILE

    def do_VLOOKUP(self, given, turn=False):
        wanted, grid = self.see(given[0]), self.see(given[1])
        grid = [list(row) for row in zip(*grid)] if turn else grid
        place = int(self.number(self.see(given[2])))
        near = len(given) < 4 or self.truth(self.see(given[3]))
        if place < 1 or place > len(grid[0]):
            raise Problem("#REF!")
        row = self.find(wanted, [line[0] for line in grid], 1 if near else 0)
        if row is None:
            raise Problem("#N/A")
        return grid[row][place - 1]

    def do_HLOOKUP(self, given):
        return self.do_VLOOKUP(given, True)

    def do_XLOOKUP(self, given):
        wanted, keys, values = self.see(given[0]), self.see(given[1]), self.see(given[2])
        flat = [cell for row in keys for cell in row]
        mode = int(self.number(self.see(given[4]))) if len(given) > 4 else 0
        place = self.find(wanted, flat)
        if place is None and mode in (1, -1):
            place = self.find(wanted, flat, -mode)
        if place is None:
            if len(given) > 3 and given[3] != ("value", None):
                return self.see(given[3])
            raise Problem("#N/A")
        return [values[place]] if len(keys) > 1 else [[row[place]] for row in values]

    def do_MATCH(self, given):
        grid = self.see(given[1])
        place = self.find(self.see(given[0]), [cell for row in grid for cell in row], int(self.number(self.see(given[2]))) if len(given) > 2 else 1)
        if place is None:
            raise Problem("#N/A")
        return place + 1

    def do_INDEX(self, given):
        grid = self.see(given[0])
        grid = grid if isinstance(grid, list) else [[grid]]
        down = int(self.number(self.see(given[1])))
        across = int(self.number(self.see(given[2]))) if len(given) > 2 else 0
        if len(given) < 3 and len(grid) == 1:
            down, across = 1, down
        if down > len(grid) or across > len(grid[0]) or min(down, across) < 0:
            raise Problem("#REF!")
        rows = [grid[down - 1]] if down else grid
        found = [[row[across - 1]] for row in rows] if across else rows
        return found[0][0] if len(found) == 1 and len(found[0]) == 1 else found

    def do_CONCAT(self, given):
        return "".join(shown(value) for value in self.flat(given, True))

    do_CONCATENATE = do_CONCAT

    def do_TEXTJOIN(self, given):
        skip = self.truth(self.see(given[1]))
        return self.text(self.see(given[0])).join(shown(value) for value in self.flat(given[2:], True) if not (skip and value in (None, "")))

    def do_TODAY(self, _):
        return serial(self.today.date())

    def do_NOW(self, _):
        return serial(self.today.replace(microsecond=0))

    def shape(self, node):
        if node[0] == "cell":
            return node[2], node[3], 1, 1
        if node[0] == "area":
            grid = self.see(node)
            return node[2], node[3], len(grid[0]), len(grid)
        raise Problem("#VALUE!")

    def do_ROW(self, given):
        return self.shape(given[0])[1] if given else self.none("ROW")

    def do_COLUMN(self, given):
        return self.shape(given[0])[0] if given else self.none("COLUMN")

    def none(self, name):
        raise Unknown(f"{name} is calculated when the file is opened")

    def do_ROWS(self, given):
        return self.shape(given[0])[3]

    def do_COLUMNS(self, given):
        return self.shape(given[0])[2]

    def do_NPV(self, given):
        rate = self.number(self.see(given[0]))
        return sum(value / (1 + rate) ** place for place, value in enumerate(self.flat(given[1:]), 1))

    def do_NETWORKDAYS(self, given):
        first, last = (moment(self.number(self.see(node))).date() for node in given[:2])
        free = {moment(value).date() for value in self.flat(given[2:3])}
        turn = 1 if last >= first else -1
        return turn * sum(1 for step in range(abs((last - first).days) + 1) for now in [min(first, last) + timedelta(days=step)] if now.weekday() < 5 and now not in free)


def months(value, count, end=False):
    now = moment(value)
    place = now.year * 12 + now.month - 1 + int(count)
    year, month = divmod(place, 12)
    last = calendar.monthrange(year, month + 1)[1]
    return serial(date(year, month + 1, last if end else min(now.day, last)))


def day(year, month, now):
    year, month = int(year) + (1900 if year < 1900 else 0), int(month) - 1
    return serial(date(year + month // 12, month % 12 + 1, 1)) + int(now) - 1


def between(first, last, unit="D"):
    one, two = moment(first), moment(last)
    if two < one:
        raise Problem("#NUM!")
    whole = (two.year - one.year) * 12 + two.month - one.month - (two.day < one.day)
    unit = str(unit).upper()
    if unit in ("MD", "YD"):
        return int(serial(two)) - int(months(first, whole if unit == "MD" else whole // 12 * 12))
    found = {"D": (two - one).days, "M": whole, "Y": whole // 12, "YM": whole % 12}.get(unit)
    if found is None:
        raise Problem("#NUM!")
    return found


def weekday(value, kind=1):
    kind = int(kind)
    if kind not in (1, 2, 3) and not 11 <= kind <= 17:
        raise Problem("#NUM!")
    return (moment(value).weekday() - {1: 6, 2: 0, 3: 0}.get(kind, kind - 11)) % 7 + (kind != 3)


def power(one, two):
    result = float(one) ** two
    if isinstance(result, complex):
        raise Problem("#NUM!")
    return neat(result)


def choices(one, two):
    one, two = int(one), int(two)
    if min(two, one - two) > 1000:
        raise Problem("#NUM!")
    return math.comb(one, two)


def common(row):
    found = statistics.mode(row)
    if row.count(found) < 2:
        raise Problem("#N/A")
    return found


def repeated(text, count):
    if count < 0 or len(text) * count > 32767:
        raise Problem("#VALUE!")
    return text * int(count)


def payment(rate, count, now, later=0, early=0):
    if not rate:
        return -(now + later) / count
    grow = (1 + rate) ** count
    return -rate * (now * grow + later) / ((1 + rate * early) * (grow - 1))


def future(rate, count, pay, now=0, early=0):
    if not rate:
        return -(now + pay * count)
    grow = (1 + rate) ** count
    return -(now * grow + pay * (1 + rate * early) * (grow - 1) / rate)


def present(rate, count, pay, later=0, early=0):
    if not rate:
        return -(later + pay * count)
    grow = (1 + rate) ** count
    return -(later + pay * (1 + rate * early) * (grow - 1) / rate) / grow


def step(value, size=1, up=True):
    return 0 if not size else (math.ceil if up else math.floor)(round(value / abs(size), 10)) * abs(size)


def cut(value, places=0, up=False):
    size = 10 ** max(-300, min(300, int(places)))
    return math.copysign((math.ceil if up else math.floor)(round(abs(value) * size, 9)) / size, value)


def neat(value):
    return int(value) if isinstance(value, float) and abs(value) < 1e15 and value == int(value) else value


SIMPLE = {
    "ABS": abs, "SQRT": math.sqrt, "POWER": power, "MOD": lambda one, two: neat(one - two * math.floor(one / two)), "EXP": math.exp, "LN": math.log, "LOG": lambda value, base=10: math.log10(value) if base == 10 else math.log(value, base), "LOG10": math.log10, "PI": lambda: math.pi, "INT": math.floor,
    "ROUND": lambda value, places=0: neat(rounded(value, int(places))), "ROUNDUP": lambda value, places=0: neat(cut(value, places, True)), "ROUNDDOWN": lambda value, places=0: neat(cut(value, places)), "TRUNC": lambda value, places=0: neat(cut(value, places)), "SIGN": lambda value: (value > 0) - (value < 0),
    "CEILING": lambda value, size=1: neat(step(value, size)), "FLOOR": lambda value, size=1: neat(step(value, size, False)), "CEILING.MATH": lambda value, size=1: neat(step(value, size)), "FLOOR.MATH": lambda value, size=1: neat(step(value, size, False)), "MROUND": lambda value, size: neat(rounded(value / size, 0) * size), "EVEN": lambda value: int(math.copysign(math.ceil(abs(value) / 2) * 2, value)),
    "SIN": math.sin, "COS": math.cos, "TAN": math.tan, "ASIN": math.asin, "ACOS": math.acos, "ATAN": math.atan, "RADIANS": math.radians, "DEGREES": math.degrees, "FACT": lambda value: math.factorial(int(value)) if value <= 170 else math.exp(value), "COMBIN": choices,
    "DATE": day, "YEAR": lambda value: moment(value).year, "MONTH": lambda value: moment(value).month, "DAY": lambda value: moment(value).day, "HOUR": lambda value: moment(value).hour, "MINUTE": lambda value: moment(value).minute, "SECOND": lambda value: moment(value).second,
    "WEEKDAY": weekday, "ISOWEEKNUM": lambda value: moment(value).isocalendar()[1], "EDATE": months, "EOMONTH": lambda value, count: months(value, count, True), "DAYS": lambda last, first: neat(last - first), "TIME": lambda hours, minutes, seconds: (hours * 3600 + minutes * 60 + seconds) / 86400,
    "PMT": payment, "FV": future, "PV": present,
}
WORDS = {
    "NOT": lambda book, value: not book.truth(value), "LEN": lambda book, value: len(shown(value)), "UPPER": lambda book, value: shown(value).upper(), "LOWER": lambda book, value: shown(value).lower(), "PROPER": lambda book, value: shown(value).title(), "TRIM": lambda book, value: " ".join(shown(value).split()),
    "LEFT": lambda book, value, count=1: shown(value)[:int(book.number(count))], "RIGHT": lambda book, value, count=1: shown(value)[len(shown(value)) - min(len(shown(value)), int(book.number(count))):], "MID": lambda book, value, first, count: shown(value)[int(book.number(first)) - 1:int(book.number(first)) - 1 + int(book.number(count))],
    "SUBSTITUTE": lambda book, value, old, new: shown(value).replace(shown(old), shown(new)), "REPT": lambda book, value, count: repeated(shown(value), book.number(count)), "TEXT": lambda book, value, pattern: shown(value, pattern), "VALUE": lambda book, value: neat(book.number(value)), "FIND": lambda book, part, value, first=1: found(shown(part), shown(value), int(first)), "SEARCH": lambda book, part, value, first=1: found(shown(part).lower(), shown(value).lower(), int(first)),
    "ISBLANK": lambda book, value: value is None, "ISNUMBER": lambda book, value: isinstance(value, (int, float)) and not isinstance(value, bool), "ISTEXT": lambda book, value: isinstance(value, str), "N": lambda book, value: int(value) if isinstance(value, bool) else value if isinstance(value, (int, float)) else 0, "DATEDIF": lambda book, first, last, unit: between(book.number(first), book.number(last), unit), "CHAR": lambda book, value: chr(int(value)), "EXACT": lambda book, one, two: shown(one) == shown(two),
}
MANY = {
    "SUM": lambda row: neat(math.fsum(row)) if any(isinstance(value, float) for value in row) else sum(row), "AVERAGE": lambda row: neat(statistics.fmean(row)), "MIN": lambda row: min(row, default=0), "MAX": lambda row: max(row, default=0), "PRODUCT": lambda row: neat(math.prod(map(float, row))), "MEDIAN": lambda row: neat(statistics.median(row)), "STDEV": statistics.stdev, "STDEV.S": statistics.stdev, "STDEV.P": statistics.pstdev, "STDEVP": statistics.pstdev, "VAR": statistics.variance, "VAR.S": statistics.variance, "VAR.P": statistics.pvariance,
    "MODE": common,
}


def check(formula, sheet="Sheet"):
    try:
        tree = Parser(re.sub(r"\{[^{}]*\}", "1", english(formula)), sheet).whole()
    except Unknown as problem:
        raise ValueError(f"{formula} is not a formula Excel understands: {problem}. Text that starts with = needs an apostrophe in front") from None
    waiting = [tree]
    while waiting:
        node = waiting.pop()
        if node[0] == "call":
            if not (hasattr(Book, "do_" + node[1].replace(".", "_")) or node[1] in SIMPLE or node[1] in WORDS or node[1] in MANY or node[1] in MORE):
                raise ValueError(f"{node[1]} in {formula} is not a function in Excel")
            waiting += node[2]
        elif node[0] == "two":
            waiting += node[2:]
        elif node[0] == "minus":
            waiting.append(node[1])


def found(part, text, first):
    at = text.find(part, first - 1)
    if at < 0:
        raise Problem("#VALUE!")
    return at + 1
