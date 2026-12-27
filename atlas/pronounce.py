import re
import unicodedata

ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = "- - twenty thirty forty fifty sixty seventy eighty ninety".split()
STEPS = ((10 ** 12, "trillion"), (10 ** 9, "billion"), (10 ** 6, "million"), (1000, "thousand"), (100, "hundred"))
RANKS = {"one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth", "nine": "ninth", "twelve": "twelfth"}
MONTHS = "January February March April May June July August September October November December".split()
MONEY = {"$": ("dollar", "cent"), "€": ("euro", "cent"), "£": ("pound", "penny"), "¥": ("yen", "sen")}
UNITS = {
    "km": "kilometer", "cm": "centimeter", "mm": "millimeter", "m": "meter", "kg": "kilogram", "g": "gram", "mg": "milligram", "l": "liter", "ml": "milliliter", "KB": "kilobyte", "MB": "megabyte", "GB": "gigabyte", "TB": "terabyte",
    "GHz": "gigahertz", "MHz": "megahertz", "Hz": "hertz", "W": "watt", "kW": "kilowatt", "kWh": "kilowatt hour", "V": "volt", "min": "minute", "h": "hour", "s": "second", "ms": "millisecond", "km/h": "kilometer per hour", "mph": "mile per hour",
    "°C": "degree celsius", "°F": "degree fahrenheit", "°": "degree", "%": "percent",
}
SHORT = (
    (r"\be\.g\.", "for example"), (r"\bi\.e\.", "that is"), (r"\betc\.", "et cetera"), (r"\bvs\.?(?=\s)", "versus"), (r"\bDr\.", "Doctor"), (r"\bMrs\.", "Missis"), (r"\bMr\.", "Mister"), (r"\bMs\.", "Miss"), (r"\bProf\.", "Professor"),
    (r"\bapprox\.", "approximately"), (r"\bNo\.(?=\s*\d)", "number"), (r"\ba\.m\.", "AM"), (r"\bp\.m\.", "PM"),
)
SIGNS = {"&": " and ", "@": " at ", "+": " plus ", "=": " equals ", "/": " ", "\\": " ", "_": " ", "~": " about ", "<": " less than ", ">": " greater than ", "→": ", ", "×": " times ", "²": " squared", "³": " cubed", "°": " degrees "}
LETTERS = {
    "a": "ˈeɪ", "b": "bˈiː", "c": "sˈiː", "d": "dˈiː", "e": "ˈiː", "f": "ˈɛf", "g": "dʒˈiː", "h": "ˈeɪtʃ", "i": "ˈaɪ", "j": "dʒˈeɪ", "k": "kˈeɪ", "l": "ˈɛl", "m": "ˈɛm", "n": "ˈɛn", "o": "ˈoʊ", "p": "pˈiː", "q": "kjˈuː", "r": "ˈɑːɹ",
    "s": "ˈɛs", "t": "tˈiː", "u": "jˈuː", "v": "vˈiː", "w": "dˈʌbəljˌuː", "x": "ˈɛks", "y": "wˈaɪ", "z": "zˈiː",
}
SPELLED = {"US", "IT", "UK", "EU", "AI", "PC", "TV", "ID", "IP", "UI", "OS", "AM", "PM", "VR", "GB", "USA", "SMS"}
KNOWN = {"whatsapp": "wˈʌts ˈæp", "github": "ɡˈɪthˌʌb", "youtube": "jˈuːtuːb", "wifi": "wˈaɪfaɪ", "ubuntu": "uːbˈuːntuː", "wayland": "wˈeɪlənd", "gnome": "ɡnˈoʊm", "signal": "sˈɪɡnəl", "ok": "ˌoʊkˈeɪ", "json": "dʒˈeɪsən", "txt": "tˈɛkst"}
VOWEL = "aeiouy"
RULES = [(re.compile(pattern), sound) for pattern, sound in (
    (r"augh(?=t)", "ɔː"), (r"ough(?=t)", "ɔː"), (r"ough", "oʊ"), (r"eigh", "eɪ"), (r"igh", "aɪ"), (r"tion\b", "ʃən"), (r"(?<=[aeiou])sion\b", "ʒən"), (r"sion\b", "ʃən"), (r"[ct]ious\b", "ʃəs"), (r"ous\b", "əs"), (r"ture\b", "tʃɚ"),
    (r"^sch|sch(?=[mnlw])", "ʃ"), (r"tch", "tʃ"), (r"ch(?=[rl])", "k"), (r"ch", "tʃ"), (r"sh", "ʃ"), (r"th", "θ"), (r"ph", "f"), (r"^wh", "w"), (r"^wr", "ɹ"), (r"^kn", "n"), (r"^gn", "n"), (r"^ps", "s"), (r"^x", "z"), (r"mb\b", "m"),
    (r"ck", "k"), (r"qu", "kw"), (r"q", "k"), (r"x", "ks"), (r"dg(?=e)", "dʒ"), (r"ng\b", "ŋ"), (r"ng(?=[aou])", "ŋɡ"), (r"n(?=k)", "ŋ"), (r"cc(?=[ei])", "ks"), (r"cc", "k"), (r"sc(?=[eiy])", "s"), (r"c(?=[eiy])", "s"), (r"c", "k"),
    (r"gg", "ɡ"), (r"gh\b", ""), (r"gh", "ɡ"), (r"g(?=[ey])", "dʒ"), (r"g", "ɡ"), (r"jj?", "dʒ"), (r"ss", "s"), (r"(?<=[aeiou])s(?=[aeiouy])", "z"), (r"(?<=[bdglmnrvw])s\b", "z"), (r"s", "s"), (r"zz", "z"), (r"wh", "w"),
    (r"bb?", "b"), (r"dd?", "d"), (r"ff?", "f"), (r"kk?", "k"), (r"(?<=[^aeiouyrlw])le\b", "əl"), (r"ll?", "l"), (r"mm?", "m"), (r"nn?", "n"), (r"pp?", "p"), (r"tt?", "t"), (r"vv?", "v"), (r"z", "z"),
    (r"are\b", "ɛɹ"), (r"ire\b", "aɪɚ"), (r"ure\b", "jʊɹ"), (r"ere\b", "ɪɹ"), (r"ore\b", "oːɹ"), (r"arr?(?![aeiouy])", "ɑːɹ"), (r"(er|ir|ur|yr)r?\b", "ɚ"), (r"(er|ir|ur|yr)r?(?![aeiouy])", "ɜː"), (r"orr?(?![aeiouy])", "oːɹ"), (r"rr?h?", "ɹ"),
    (r"ay|ai|ei(?=n)|ey(?=\w)", "eɪ"), (r"ee|ea|ie(?=\w)|ei", "iː"), (r"(ie|ey)\b", "i"), (r"oy|oi", "ɔɪ"), (r"ow\b|oa", "oʊ"), (r"ow|ou", "aʊ"), (r"oo|ew|ue\b|eu|ui", "uː"), (r"au|aw", "ɔː"), (r"w", "w"), (r"h(?=[aeiouy])", "h"), (r"h", ""),
    (r"^y(?=[aeiou])|(?<=[aeiou])y(?=[aeiou])", "j"), (r"a(?=[^aeiouywx]e\b)", "eɪ"), (r"[iy](?=[^aeiouywx]e\b)", "aɪ"), (r"o(?=[^aeiouywx]e\b)", "oʊ"), (r"u(?=[^aeiouywx]e\b)", "uː"), (r"e(?=[^aeiouywx]e\b)", "iː"),
    (r"(?<=[^aeiouy])e\b", "\0"), (r"a\b", "ə"), (r"o\b", "oʊ"), (r"u\b", "uː"), (r"y\b", "\1"), (r"i\b", "i"), (r"e\b", "i"),
    (r"a(?=[^aeiouy][aeiouy])", "ɑː"), (r"e(?=[^aeiouy][aeiouy])", "ɛ"), (r"[iy](?=[^aeiouy][aeiouy])", "iː"), (r"o(?=[^aeiouy][aeiouy])", "oʊ"), (r"u(?=[^aeiouy][aeiouy])", "uː"), (r"i(?=[aou])", "i"), (r"[eou](?=[aeiou])", "oʊ"), (r"a(?=[iou])", "ɑː"),
    (r"a", "æ"), (r"e", "ɛ"), (r"[iy]", "ɪ"), (r"o", "ɑː"), (r"u", "ʌ"),
)]
SOUND = re.compile(r"aɪɚ|eɪ|aɪ|oʊ|aʊ|ɔɪ|oːɹ|ɑːɹ|iː|uː|ɑː|ɔː|ɜː|[æɛɪʌəɚʊiu]")
BROAD = tuple((re.compile(old), new) for old, new in (
    (r"oːɹ(?![ˈˌ]?[aeiouæɛɪʌəɚʊɑɔɐᵻ])", "ɔː"), (r"oːɹ", "ɔːɹ"), (r"ɑːɹɹ?(?![ˈˌ]?[aeiouæɛɪʌəɚʊɑɔɐᵻ])", "\0"), (r"ɑːɹ+", "\0ɹ"), (r"ɛɹ(?![ˈˌ]?[aeiouæɛɪʌəɚʊɑɔɐᵻ])", "eə"), (r"ɪɹ(?![ˈˌ]?[aeiouæɛɪʌəɚʊɑɔɐᵻ])", "iə"),
    (r"ʊɹ(?![ˈˌ]?[aeiouæɛɪʌəɚʊɑɔɐᵻ])", "ʊə"), (r"ɚ(?=[ˈˌ]?[aeiouæɛɪʌəʊɑɔɐᵻ])", "əɹ"), (r"ɜː(?=[ˈˌ]?[aeiouæɛɪʌəʊɑɔɐᵻ])", "ɜːɹ"), (r"ɚ", "ə"), (r"oʊ", "əʊ"), (r"ɑː", "ɒ"), (r"æ", "a"), (r"ɾ", "t"), (r"\0", "ɑː"),
))
FOLD = (("aɪɚ", "Iəɹ"), ("eɪ", "A"), ("aɪ", "I"), ("oʊ", "O"), ("aʊ", "W"), ("ɔɪ", "Y"), ("dʒ", "ʤ"), ("tʃ", "ʧ"), ("ɜː", "ɜɹ"), ("ɚ", "əɹ"), ("oːɹ", "ɔɹ"), ("ː", ""))
FOLD_GB = (("aɪɚ", "Iə"), ("eɪ", "A"), ("aɪ", "I"), ("oʊ", "Q"), ("aʊ", "W"), ("ɔɪ", "Y"), ("dʒ", "ʤ"), ("tʃ", "ʧ"), ("ɑːɹ", "ɑː"), ("ɚ", "ə"), ("oːɹ", "ɔː"), ("ɑː", "ɒ"))


def cardinal(number):
    if number < 20:
        return ONES[number]
    if number < 100:
        return TENS[number // 10] + (f" {ONES[number % 10]}" if number % 10 else "")
    for size, name in STEPS:
        if number >= size:
            rest = number % size
            return f"{cardinal(number // size)} {name}" + (f" {'and ' if size == 100 else ''}{cardinal(rest)}" if rest else "")
    return ""


def ordinal(number):
    start, _, last = cardinal(number).rpartition(" ")
    last = RANKS.get(last) or (last[:-1] + "ieth" if last.endswith("y") else last + "th")
    return f"{start} {last}".strip()


def year(number):
    high, low = divmod(number, 100)
    if number % 1000 < 10:
        return cardinal(number).replace(" and ", " ")
    return f"{cardinal(high)} {'hundred' if not low else f'oh {ONES[low]}' if low < 10 else cardinal(low)}"


def digits(text):
    return " ".join(ONES[int(letter)] for letter in text)


def count(text):
    whole, _, part = text.replace(",", "").partition(".")
    if len(whole) > 15 or len(whole) > 1 and whole[0] == "0":
        said = digits(whole)
    else:
        said = cardinal(int(whole or 0))
    return said + (f" point {digits(part)}" if part else "")


def plural(name, text):
    if text in ("1", "1.0") or name.endswith(("percent", "hertz", "yen", "sen")):
        return name
    first, _, rest = name.partition(" ")
    if first == "kilowatt" and rest:
        return "kilowatt hours"
    return f"{'pence' if first == 'penny' else first + 's'} {rest}".strip()


def written(text):
    text = unicodedata.normalize("NFC", text).replace("’", "'").replace("‘", "'").replace("\u00a0", " ").replace("−", "-")
    for pattern, full in SHORT:
        text = re.sub(pattern, full, text)

    def day(found):
        place = int(found[2])
        return f"{MONTHS[place - 1]} {ordinal(int(found[3]))} {year(int(found[1]))}" if 0 < place < 13 and 0 < int(found[3]) < 32 else found[0]

    def clock(found):
        hour, minute = int(found[1]), int(found[2])
        if hour > 24 or minute > 59:
            return f"{cardinal(hour)} to {cardinal(minute)}"
        half = f" {found[3].upper()}" if found[3] else ""
        if not minute:
            return cardinal(hour) + (half or " o'clock")
        return f"{cardinal(hour)} {'oh ' if minute < 10 else ''}{cardinal(minute)}{half}"

    def money(found):
        sign, amount = MONEY[found[1] or found[4]], found[2] or found[3]
        whole, _, part = amount.replace(",", "").partition(".")
        said = f"{count(whole)} {plural(sign[0], whole)}"
        return said + (f" and {cardinal(int(part))} {plural(sign[1], str(int(part)))}" if len(part) == 2 and int(part) else f" {digits(part)}" if part and int(part) else "")

    text = text.replace("~/", "")
    text = re.sub(r"\b(\d{4})-(\d\d)-(\d\d)\b", day, text)
    text = re.sub(r"(?<![\w.)])-(?=\d)", "minus ", text)
    text = re.sub(r"\b(\d{1,2}):(\d\d)(?::\d\d)?(?:\s*([aApP][mM])\b)?", clock, text)
    text = re.sub(r"([$€£¥])\s?(\d[\d,]*(?:\.\d+)?)|(\d[\d,]*(?:\.\d+)?)\s?([$€£¥])", money, text)
    text = re.sub(r"\b(\d+)(st|nd|rd|th)\b", lambda found: ordinal(int(found[1])) if len(found[1]) < 13 else found[0], text)
    text = re.sub(r"(\d+(?:\.\d+){2,})", lambda found: " point ".join(count(part) for part in found[1].split(".")), text)
    text = re.sub(rf"(\d[\d,]*(?:\.\d+)?)\s?({'|'.join(re.escape(unit) for unit in sorted(UNITS, key=len, reverse=True))})(?![\w/])", lambda found: f"{count(found[1])} {plural(UNITS[found[2]], found[1])}", text)
    text = re.sub(r"(?<=\d)\s?[-–]\s?(?=\d)", " to ", text)
    text = re.sub(r"(?<![\w.,])(1[1-9]|20)(\d\d)(?![\w]|[.,]\d)", lambda found: year(int(found[0])), text)
    text = re.sub(r"\d[\d,]*(?:\.\d+)?", lambda found: f" {count(found[0].rstrip(','))}{',' if found[0].endswith(',') else ''} ", text)
    text = re.sub(r"(?<=\w)\.(?=\w)", " dot ", text)
    for sign, name in SIGNS.items():
        text = text.replace(sign, name)
    return text


def guess(word):
    parts, place = [], 0
    while place < len(word):
        for pattern, sound in RULES:
            found = pattern.match(word, place)
            if found and found.end() > place:
                parts.append(sound)
                place = found.end()
                break
        else:
            place += 1
    text = "".join(parts)
    alone = not SOUND.search(text)
    text = text.replace("\0", "iː" if alone else "").replace("\1", "aɪ" if alone else "i")
    cores = [found.start() for found in SOUND.finditer(text)]
    if not cores:
        return ""
    stress = cores[0 if len(cores) < 3 else -2 if word[-1] in "aoiu" else -3]
    return f"{text[:stress]}ˈ{text[stress:]}"


class Reader:
    def __init__(self, path, accent=""):
        self.accent = accent
        self.words = {}
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                if line.startswith("#"):
                    continue
                name, mark, sounds = line.rstrip("\n").partition(" || ")
                if mark:
                    if " " not in name:
                        self.words.setdefault(name.lower(), " ".join(part.replace(" ", "") for part in sounds.split("   ")))
                else:
                    name, _, sounds = line.strip().partition(" ")
                    self.words.setdefault(name.lower(), sounds.replace(" ", ""))

    def fold(self, sounds):
        if self.accent == "broad":
            for pattern, new in BROAD:
                sounds = pattern.sub(new, sounds)
        for old, new in {"us": FOLD, "gb": FOLD_GB}.get(self.accent, ()):
            sounds = sounds.replace(old, new)
        return sounds

    def spell(self, word):
        return " ".join(self.fold(LETTERS[letter]) for letter in word.lower() if letter in LETTERS)

    def known(self, word):
        return self.fold(self.words[word]) if self.accent == "broad" else self.words[word]

    def say(self, word):
        plain = word.lower()
        if word in SPELLED or len(word) == 1 and plain in LETTERS and plain not in "ai":
            return self.spell(word)
        if plain in self.words:
            return self.known(plain)
        bare = "".join(letter for letter in unicodedata.normalize("NFKD", plain.replace("ß", "ss")) if not unicodedata.combining(letter))
        if bare in self.words:
            return self.known(bare)
        if bare in KNOWN:
            return self.fold(KNOWN[bare])
        humps = re.findall(r"[A-Z]*[a-z']+|[A-Z]+", word)
        if len(humps) > 1 and "".join(humps) == word:
            return " ".join(self.say(part) for part in humps)
        base, _, ending = bare.partition("'")
        if ending and base:
            return self.say(base) + {"s": self.tail(base), "ll": "əl", "re": "ə" if self.accent else "ɚ", "ve": "v", "d": "d", "m": "m", "t": "t"}.get(ending, "")
        base = re.sub(r"[^a-z]", "", bare)
        if not base:
            return ""
        if word.isupper() and len(base) < 6 or not re.search(r"[aeiouy]", base):
            return self.spell(base)
        if base.endswith("s") and base[:-1] in self.words and len(base) > 3:
            return self.known(base[:-1]) + self.tail(base[:-1])
        found = max(((min(cut, len(base) - cut), cut) for cut in range(3, len(base) - 2) if base[:cut] in self.words and base[cut:] in self.words), default=None)
        if found and len(base) > 6:
            return f"{self.known(base[:found[1]])} {self.known(base[found[1]:])}"
        return self.fold(guess(base))

    def tail(self, base):
        return "ᵻz" if re.search(r"(s|z|x|sh|ch|ce|ge)$", base) else "s" if re.search(r"(p|t|k|f|ph|th|pe|te|ke)$", base) else "z"

    def read(self, text, longest=300):
        parts = re.findall(r"[^\W\d_]+(?:'[^\W\d_]+)*|[.,;:!?…—–()\-]", written(text))
        lines, line, gap = [], "", ""
        for place, part in enumerate(parts):
            if not part[0].isalpha():
                mark = {"…": ".", "—": ",", "–": ",", "(": ",", ")": ","}.get(part, part)
                if line and mark != "-" and line[-1] not in ".,;:!?":
                    line += mark
                    if len(line) > longest * 0.6:
                        lines.append(line)
                        line = ""
                continue
            sounds = self.say(part)
            if not sounds:
                continue
            after = parts[place + 1] if place + 1 < len(parts) and parts[place + 1][0].isalpha() else ""
            if after and part.lower() in ("a", "an", "the", "to"):
                open_next = bool(re.match(r"[ˈˌ]?[aeiouæɛɪʌəɚʊɑɔɒɜɐAIOQWY]", self.say(after)))
                sounds = {"a": "ɐ", "an": "ɐn", "the": "ði" if open_next else "ðə", "to": "tʊ" if open_next else "tə"}[part.lower()]
            if len(line) + len(sounds) > longest:
                lines.append(line)
                line = ""
            line += (" " if line else "") + sounds
        if line:
            lines.append(line)
        return [line if line[-1] in ".!?" else line.rstrip(",;:") + "." for line in lines]
