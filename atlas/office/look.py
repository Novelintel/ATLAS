import locale
import math
import os
import re

LOOKS = {"modern": {"font": "Arial", "colour": "2F5D8A"}, "classic": {"font": "Times New Roman", "colour": "2B2B2B"}}
SERIES = ("2F5D8A", "AE8523", "8B3E09", "6F93DF", "B0607A", "6B7A2A", "B97BBF", "4E8F6A")
BLIND = (((0.152286, 1.052583, -0.204868), (0.114503, 0.786281, 0.099216), (-0.003882, -0.048116, 1.051998)), ((0.367322, 0.860646, -0.227968), (0.280085, 0.672501, 0.047413), (-0.01182, 0.04294, 0.968881)))
NAMES = {"blue": "2F5D8A", "green": "3F7A56", "red": "A8453D", "orange": "C2701E", "yellow": "A8841C", "purple": "6B5597", "pink": "A84F78", "teal": "2A7A78", "brown": "7D5A3C", "grey": "565C63", "gray": "565C63", "black": "2B2B2B", "sand": "8A6A2A", "moss": "55753F", "slate": "4A6583", "plum": "7C4F7C", "clay": "A0573A", "brick": "A04A42", "ink": "3A3F45"}
LETTER = {"US", "CA", "MX", "PH", "CO", "VE", "CL", "PR", "GT", "CR", "PA", "DO", "SV", "HN", "NI"}


def place():
    for name in ("LC_ALL", "LC_PAPER", "LANG"):
        found = re.match(r"([a-z]{2,3})_([A-Z]{2})", os.environ.get(name) or "")
        if found:
            return found.group(1), found.group(2)
    try:
        found = re.match(r"([a-z]{2,3})_([A-Z]{2})", locale.getlocale()[0] or "")
    except ValueError:
        found = None
    return (found.group(1), found.group(2)) if found else ("en", "GB")


def paper():
    zone = os.path.realpath("/etc/localtime").partition("zoneinfo/")[2]
    return "letter" if place()[1] in LETTER and re.match(r"America/|US/|Canada/|Mexico/|Pacific/Honolulu|Asia/Manila|Etc/|UTC|$", zone) else "a4"


def page(landscape=False):
    wide, high = (215.9, 279.4) if paper() == "letter" else (210.0, 297.0)
    return (high, wide) if landscape else (wide, high)


def colour(text, fallback):
    text = str(text or "").strip().lower().lstrip("#")
    if re.fullmatch(r"[0-9a-f]{3}", text):
        text = "".join(char * 2 for char in text)
    return text.upper() if re.fullmatch(r"[0-9a-f]{6}", text) else NAMES.get(text, fallback)


def mix(one, two, part):
    return "".join(f"{round(int(one[at:at + 2], 16) * (1 - part) + int(two[at:at + 2], 16) * part):02X}" for at in (0, 2, 4))


def light(tone):
    red, green, blue = (int(tone[at:at + 2], 16) / 255 for at in (0, 2, 4))
    return 0.2126 * red ** 2.2 + 0.7152 * green ** 2.2 + 0.0722 * blue ** 2.2


def steady(tone):
    while light(tone) > 0.2:
        tone = mix(tone, "000000", 0.12)
    return tone


def seen(tone, eye=None):
    parts = [(value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4) for value in (int(tone[at:at + 2], 16) / 255 for at in (0, 2, 4))]
    red, green, blue = parts if eye is None else (min(1, max(0, sum(weight * part for weight, part in zip(row, parts)))) for row in eye)
    long, middle, short = (part ** (1 / 3) for part in (0.4122214708 * red + 0.5363325363 * green + 0.0514459929 * blue, 0.2119034982 * red + 0.6806995451 * green + 0.1073969566 * blue, 0.0883024619 * red + 0.2817188376 * green + 0.6299787005 * blue))
    return 0.2104542553 * long + 0.793617785 * middle - 0.0040720468 * short, 1.9779984951 * long - 2.428592205 * middle + 0.4505937099 * short, 0.0259040371 * long + 0.7827717662 * middle - 0.808675766 * short


def apart(one, two):
    return min(math.dist(seen(one, eye), seen(two, eye)) * 100 / least for eye, least in ((None, 15), (BLIND[0], 8), (BLIND[1], 8)))


def series(first):
    if first in SERIES:
        return [first] + [tone for tone in SERIES if tone != first] if first != SERIES[0] else list(SERIES)
    row, left = [first], [tone for tone in SERIES if apart(first, tone) >= 0.8]
    while left:
        tone = next((tone for tone in left if apart(row[-1], tone) >= 1), None) or max(left, key=lambda tone: apart(row[-1], tone))
        row.append(tone)
        left.remove(tone)
    return row


def choose(look="modern", tone=""):
    style = LOOKS.get(look) or LOOKS["modern"]
    return {"look": look if look in LOOKS else "modern", "font": style["font"], "colour": steady(colour(tone, style["colour"]))}
