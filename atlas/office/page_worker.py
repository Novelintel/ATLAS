import ctypes
import io
import json
import math
import os
import re
import sys
from ctypes import POINTER, Structure, byref, c_char_p, c_double, c_int, c_ubyte, c_ulong, c_void_p
from html import escape

from PIL import Image, ImageChops, ImageOps

SCALE = 1024
MARGIN = 62


class Rect(Structure):
    _fields_ = [("x", c_int), ("y", c_int), ("width", c_int), ("height", c_int)]


def library(*names):
    for name in names:
        try:
            return ctypes.CDLL(name)
        except OSError:
            continue
    raise RuntimeError(f"{names[0]} is missing")


C = library("libcairo.so.2")
P = library("libpango-1.0.so.0")
Q = library("libpangocairo-1.0.so.0")
G = library("libgobject-2.0.so.0")


def bind(source, name, result, *kinds):
    function = getattr(source, name)
    function.restype, function.argtypes = result, kinds
    return function


for name, result, kinds in (
    ("cairo_pdf_surface_create", c_void_p, (c_char_p, c_double, c_double)), ("cairo_pdf_surface_set_metadata", None, (c_void_p, c_int, c_char_p)), ("cairo_pdf_surface_add_outline", c_int, (c_void_p, c_int, c_char_p, c_char_p, c_int)),
    ("cairo_image_surface_create", c_void_p, (c_int, c_int, c_int)), ("cairo_image_surface_create_for_data", c_void_p, (c_void_p, c_int, c_int, c_int, c_int)), ("cairo_format_stride_for_width", c_int, (c_int, c_int)),
    ("cairo_surface_set_mime_data", c_int, (c_void_p, c_char_p, c_void_p, c_ulong, c_void_p, c_void_p)), ("cairo_surface_destroy", None, (c_void_p,)), ("cairo_surface_finish", None, (c_void_p,)), ("cairo_surface_status", c_int, (c_void_p,)),
    ("cairo_create", c_void_p, (c_void_p,)), ("cairo_destroy", None, (c_void_p,)), ("cairo_show_page", None, (c_void_p,)), ("cairo_save", None, (c_void_p,)), ("cairo_restore", None, (c_void_p,)), ("cairo_translate", None, (c_void_p, c_double, c_double)), ("cairo_scale", None, (c_void_p, c_double, c_double)),
    ("cairo_set_source_rgba", None, (c_void_p, c_double, c_double, c_double, c_double)), ("cairo_set_source_surface", None, (c_void_p, c_void_p, c_double, c_double)), ("cairo_paint", None, (c_void_p,)), ("cairo_rectangle", None, (c_void_p, c_double, c_double, c_double, c_double)), ("cairo_fill", None, (c_void_p,)), ("cairo_stroke", None, (c_void_p,)),
    ("cairo_set_line_width", None, (c_void_p, c_double)), ("cairo_set_line_cap", None, (c_void_p, c_int)), ("cairo_set_line_join", None, (c_void_p, c_int)), ("cairo_move_to", None, (c_void_p, c_double, c_double)), ("cairo_line_to", None, (c_void_p, c_double, c_double)), ("cairo_arc", None, (c_void_p, c_double, c_double, c_double, c_double, c_double)), ("cairo_arc_negative", None, (c_void_p, c_double, c_double, c_double, c_double, c_double)), ("cairo_close_path", None, (c_void_p,)), ("cairo_new_sub_path", None, (c_void_p,)),
    ("cairo_font_options_create", c_void_p, ()), ("cairo_font_options_set_hint_metrics", None, (c_void_p, c_int)), ("cairo_font_options_set_hint_style", None, (c_void_p, c_int)), ("cairo_font_options_set_antialias", None, (c_void_p, c_int)), ("cairo_tag_begin", None, (c_void_p, c_char_p, c_char_p)), ("cairo_tag_end", None, (c_void_p, c_char_p)),
):
    bind(C, name, result, *kinds)
for name, result, kinds in (
    ("pango_layout_set_markup", None, (c_void_p, c_char_p, c_int)), ("pango_layout_set_width", None, (c_void_p, c_int)), ("pango_layout_set_wrap", None, (c_void_p, c_int)), ("pango_layout_set_alignment", None, (c_void_p, c_int)), ("pango_layout_set_font_description", None, (c_void_p, c_void_p)), ("pango_layout_set_ellipsize", None, (c_void_p, c_int)), ("pango_layout_set_height", None, (c_void_p, c_int)),
    ("pango_layout_get_size", None, (c_void_p, POINTER(c_int), POINTER(c_int))), ("pango_layout_get_iter", c_void_p, (c_void_p,)), ("pango_layout_iter_free", None, (c_void_p,)), ("pango_layout_iter_next_line", c_int, (c_void_p,)), ("pango_layout_iter_get_line_readonly", c_void_p, (c_void_p,)), ("pango_layout_iter_get_line_extents", None, (c_void_p, POINTER(Rect), POINTER(Rect))), ("pango_layout_iter_get_baseline", c_int, (c_void_p,)),
    ("pango_layout_index_to_pos", None, (c_void_p, c_int, POINTER(Rect))), ("pango_layout_get_text", c_char_p, (c_void_p,)), ("pango_font_description_from_string", c_void_p, (c_char_p,)), ("pango_font_description_free", None, (c_void_p,)), ("pango_context_list_families", None, (c_void_p, POINTER(POINTER(c_void_p)), POINTER(c_int))), ("pango_font_family_get_name", c_char_p, (c_void_p,)), ("pango_layout_get_context", c_void_p, (c_void_p,)),
):
    bind(P, name, result, *kinds)
for name, result, kinds in (("pango_cairo_create_layout", c_void_p, (c_void_p,)), ("pango_cairo_show_layout_line", None, (c_void_p, c_void_p)), ("pango_cairo_context_set_resolution", None, (c_void_p, c_double)), ("pango_cairo_context_set_font_options", None, (c_void_p, c_void_p))):
    bind(Q, name, result, *kinds)
bind(G, "g_object_unref", None, c_void_p)
bind(G, "g_free", None, c_void_p)


SMOOTH = C.cairo_font_options_create()
C.cairo_font_options_set_hint_metrics(SMOOTH, 1)
C.cairo_font_options_set_hint_style(SMOOTH, 1)
C.cairo_font_options_set_antialias(SMOOTH, 2)


def tone(colour):
    return [int(colour[at:at + 2], 16) / 255 for at in (0, 2, 4)]


def markup(parts, size, link="1F5FA8"):
    out = ""
    unit = lambda part: round(size * part * SCALE)
    around = (("code", f'<span font_family="{Canvas.mono}" size="{unit(0.92)}" background="#F0F0ED">', "</span>"), ("low", f'<span size="{unit(0.7)}" rise="{unit(-0.18)}">', "</span>"), ("high", f'<span size="{unit(0.7)}" rise="{unit(0.34)}">', "</span>"), ("strike", "<s>", "</s>"), ("under", "<u>", "</u>"), ("italic", "<i>", "</i>"), ("bold", "<b>", "</b>"))
    for text, marks, to in parts:
        piece = escape(text, False)
        for mark, before, after in around:
            if mark in marks:
                piece = before + piece + after
        out += f'<span foreground="#{link}" underline="single">{piece}</span>' if to else piece
    return out


class Canvas:
    mono = "monospace"
    kept = []

    def __init__(self, surface):
        self.cr = C.cairo_create(surface)

    def close(self):
        C.cairo_destroy(self.cr)

    def ink(self, colour, strength=1.0):
        C.cairo_set_source_rgba(self.cr, *tone(colour), strength)

    def box(self, x, y, wide, high, colour, round_=0):
        self.ink(colour)
        if round_:
            round_ = min(round_, wide / 2, high / 2)
            C.cairo_new_sub_path(self.cr)
            for across, down, turn in ((x + wide - round_, y + round_, -90), (x + wide - round_, y + high - round_, 0), (x + round_, y + high - round_, 90), (x + round_, y + round_, 180)):
                C.cairo_arc(self.cr, across, down, round_, math.radians(turn), math.radians(turn + 90))
            C.cairo_close_path(self.cr)
        else:
            C.cairo_rectangle(self.cr, x, y, wide, high)
        C.cairo_fill(self.cr)

    def line(self, points, colour, wide=1.0):
        self.ink(colour)
        C.cairo_set_line_width(self.cr, wide)
        C.cairo_set_line_cap(self.cr, 1)
        C.cairo_set_line_join(self.cr, 1)
        for place, (x, y) in enumerate(points):
            (C.cairo_line_to if place else C.cairo_move_to)(self.cr, x, y)
        C.cairo_stroke(self.cr)

    def text(self, content, font, size, wide=0, side="left", spacing=0.0, bold=False, lines=0):
        return Text(self, content, font, size, wide, side, spacing, bold, lines)

    def word(self, x, y, text, font, size, colour="262626", side="left", bold=False, wide=0):
        layout = self.text(escape(str(text), False), font, size, wide, side, bold=bold, lines=1 if wide else 0)
        if not wide and side != "left":
            x -= layout.wide if side == "right" else layout.wide / 2
        layout.draw(x, y, colour)
        return layout

    def picture(self, path, x, y, wide, high):
        with Image.open(path) as image:
            image = ImageOps.exif_transpose(image)
            clear = image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info
            image = image.convert("RGBA" if clear else "RGB")
        limit = 1800
        if max(image.size) > limit:
            image.thumbnail((limit, limit))
        across, down = image.size
        stride = C.cairo_format_stride_for_width(0 if clear else 1, across)
        if clear:
            alpha = image.getchannel("A")
            red, green, blue = (ImageChops.multiply(part, alpha) for part in image.split()[:3])
            raw = Image.merge("RGBA", (blue, green, red, alpha)).tobytes()
        else:
            red, green, blue = image.split()
            raw = Image.merge("RGBA", (blue, green, red, Image.new("L", image.size, 255))).tobytes()
        held = (c_ubyte * len(raw)).from_buffer_copy(raw)
        surface = C.cairo_image_surface_create_for_data(held, 0 if clear else 1, across, down, stride)
        Canvas.kept.append(held)
        if not clear:
            output = io.BytesIO()
            image.save(output, "JPEG", quality=88)
            data = output.getvalue()
            packed = (c_ubyte * len(data)).from_buffer_copy(data)
            Canvas.kept.append(packed)
            C.cairo_surface_set_mime_data(surface, b"image/jpeg", packed, len(data), None, None)
        C.cairo_save(self.cr)
        C.cairo_translate(self.cr, x, y)
        C.cairo_scale(self.cr, wide / across, high / down)
        C.cairo_set_source_surface(self.cr, surface, 0, 0)
        C.cairo_paint(self.cr)
        C.cairo_restore(self.cr)
        C.cairo_surface_destroy(surface)


class Text:
    def __init__(self, canvas, content, font, size, wide, side, spacing, bold, lines):
        self.canvas = canvas
        self.layout = Q.pango_cairo_create_layout(canvas.cr)
        context = P.pango_layout_get_context(self.layout)
        Q.pango_cairo_context_set_resolution(context, 72)
        Q.pango_cairo_context_set_font_options(context, SMOOTH)
        shape = P.pango_font_description_from_string(f"{font} {'Bold ' if bold else ''}{size}".encode())
        P.pango_layout_set_font_description(self.layout, shape)
        P.pango_font_description_free(shape)
        if wide:
            P.pango_layout_set_width(self.layout, int(wide * SCALE))
            P.pango_layout_set_wrap(self.layout, 2)
            P.pango_layout_set_alignment(self.layout, {"left": 0, "": 0, "center": 1, "right": 2}[side])
        if lines:
            P.pango_layout_set_height(self.layout, -lines)
            P.pango_layout_set_ellipsize(self.layout, 3)
        P.pango_layout_set_markup(self.layout, content.encode("utf-8"), -1)
        across, down = c_int(), c_int()
        P.pango_layout_get_size(self.layout, byref(across), byref(down))
        self.wide, self.high, self.rows = across.value / SCALE, down.value / SCALE, []
        walk = P.pango_layout_get_iter(self.layout)
        while True:
            rect = Rect()
            P.pango_layout_iter_get_line_extents(walk, None, byref(rect))
            top, tall, base = rect.y / SCALE, rect.height / SCALE, P.pango_layout_iter_get_baseline(walk) / SCALE
            place = (len(self.rows) * spacing * size, spacing * size) if spacing else (top, tall)
            self.rows.append((P.pango_layout_iter_get_line_readonly(walk), rect.x / SCALE, *place, place[0] + base - top + (place[1] - tall) / 2, top))
            if not P.pango_layout_iter_next_line(walk):
                break
        P.pango_layout_iter_free(walk)
        if spacing:
            self.high = len(self.rows) * spacing * size

    def __del__(self):
        if self.layout:
            G.g_object_unref(self.layout)
            self.layout = None

    def draw(self, x, y, colour="262626"):
        self.canvas.ink(colour)
        for line, across, _, _, base, _ in self.rows:
            C.cairo_move_to(self.canvas.cr, x + across, y + base)
            Q.pango_cairo_show_layout_line(self.canvas.cr, line)

    def spots(self, parts):
        found, at = [], 0
        level = lambda y: min(self.rows, key=lambda row: abs(row[5] - y))
        for text, _, to in parts:
            size = len(text.encode("utf-8"))
            if to and size:
                first, last = Rect(), Rect()
                P.pango_layout_index_to_pos(self.layout, at, byref(first))
                P.pango_layout_index_to_pos(self.layout, at + size - len(text[-1:].encode("utf-8")), byref(last))
                one, two = level(first.y / SCALE), level(last.y / SCALE)
                found.append((to, first.x / SCALE, one[2], (last.x + last.width) / SCALE, two[2], two[3]))
            at += size
        return found


def families():
    surface = C.cairo_image_surface_create(0, 1, 1)
    canvas = Canvas(surface)
    layout = Q.pango_cairo_create_layout(canvas.cr)
    listed, count = POINTER(c_void_p)(), c_int()
    P.pango_context_list_families(P.pango_layout_get_context(layout), byref(listed), byref(count))
    names = {P.pango_font_family_get_name(listed[place]).decode("utf-8", "replace") for place in range(count.value)}
    G.g_object_unref(layout)
    canvas.close()
    C.cairo_surface_destroy(surface)
    return names


def font(look):
    have = families()
    chosen = next((name for name in (("Noto Serif", "Liberation Serif", "Source Serif 4", "DejaVu Serif") if look == "classic" else ("Noto Sans", "Inter", "Open Sans", "Liberation Sans", "Cantarell", "Ubuntu", "DejaVu Sans")) if name in have), "Serif" if look == "classic" else "Sans")
    Canvas.mono = next((name for name in ("Liberation Mono", "Noto Sans Mono", "DejaVu Sans Mono") if name in have), "monospace")
    return chosen


def pretty(value):
    if value is None:
        return ""
    if abs(value) >= 1e9:
        return f"{value / 1e9:.1f}".rstrip("0").rstrip(".") + "B"
    if abs(value) >= 1e6:
        return f"{value / 1e6:.1f}".rstrip("0").rstrip(".") + "M"
    return f"{value:,.0f}" if value == int(value) or abs(value) >= 1000 else f"{value:.2f}".rstrip("0").rstrip(".")


def ticks(low, high, count=5):
    span = (high - low) or 1
    rough = span / count
    size = 10 ** math.floor(math.log10(rough))
    step = next(size * part for part in (1, 2, 2.5, 5, 10) if size * part >= rough * 0.999)
    first = math.floor(low / step + 1e-9) * step
    found = []
    while first <= high + step * 0.999:
        found.append(round(first, 10))
        if first >= high - 1e-9:
            break
        first += step
    return found


def chart(canvas, block, x, y, wide, high, look):
    face, tones = look["font"], look["series"]
    data = [item for item in block["series"] if any(value is not None for value in item["values"])][:8]
    grey, faint = "5B5B58", "E3E3DF"
    if block.get("title"):
        canvas.word(x, y, block["title"], face, 11.5, "262626", bold=True, wide=wide)
        y, high = y + 24, high - 24
    if not data:
        canvas.word(x + wide / 2, y + high / 2, "No numbers", face, 10, grey, "center")
        return
    if block["type"] == "pie":
        return pie(canvas, block, data[0], x, y, wide, high, look)
    if len(data) > 1:
        across = x
        for place, item in enumerate(data):
            name = canvas.text(escape(item["name"], False), face, 9)
            if across + name.wide + 22 > x + wide and across > x:
                across, y, high = x, y + 16, high - 16
            canvas.box(across, y + 3, 9, 9, tones[place % len(tones)], 2)
            name.draw(across + 14, y, grey)
            across += name.wide + 32
        y, high = y + 22, high - 22
    values = [value for item in data for value in item["values"] if value is not None]
    low, top = min(values), max(values)
    if block["type"] in ("bar", "area") or low > 0 and low < top * 0.6:
        low = min(0, low)
    top = max(top, 0) if block["type"] in ("bar", "area") else top
    marks = ticks(low, top)
    low, top = marks[0], marks[-1]
    unit = block.get("unit") or ""
    labels = [canvas.text(escape(pretty(mark) + (f" {unit}" if unit and unit != "%" else unit), False), face, 8.5) for mark in marks]
    left = x + max(label.wide for label in labels) + 8
    room = x + wide - left
    count = max(1, len(block["labels"]))
    slot = room / count
    names = [canvas.text(escape(str(name), False), face, 8.5) for name in block["labels"]]
    skip = max(1, math.ceil((max((name.wide for name in names), default=0) + 8) / slot)) if names else 1
    bottom = y + high - 18
    level = lambda value: bottom - (value - low) / ((top - low) or 1) * (bottom - y - 6)
    for mark, label in zip(marks, labels):
        at = level(mark)
        canvas.line([(left, at), (x + wide, at)], "B9B9B4" if mark == 0 else faint, 0.8)
        label.draw(left - 8 - label.wide, at - label.high / 2, grey)
    for place, name in enumerate(names):
        if place % skip == 0:
            name.draw(left + slot * (place + 0.5) - name.wide / 2, bottom + 5, grey)
    base = level(max(low, min(0, top)))
    if block["type"] == "bar":
        group = min(slot * 0.72, 64 * len(data))
        bar = group / len(data)
        for order, item in enumerate(data):
            for place, value in enumerate(item["values"][:count]):
                if value is None:
                    continue
                at = left + slot * (place + 0.5) - group / 2 + bar * order
                edge = level(value)
                canvas.box(at + 1, min(edge, base), max(1, bar - 2), max(0.6, abs(base - edge)), tones[order % len(tones)], 0)
                if len(data) == 1 and slot > 26 and count <= 14:
                    canvas.word(left + slot * (place + 0.5), min(edge, base) - 13, pretty(value), face, 8, grey, "center")
        return
    for order, item in enumerate(data):
        colour = tones[order % len(tones)]
        points = [(left + slot * (place + 0.5), level(value)) for place, value in enumerate(item["values"][:count]) if value is not None]
        if block["type"] == "area" and len(points) > 1:
            canvas.ink(colour, 0.16)
            C.cairo_move_to(canvas.cr, points[0][0], base)
            for across, down in points:
                C.cairo_line_to(canvas.cr, across, down)
            C.cairo_line_to(canvas.cr, points[-1][0], base)
            C.cairo_close_path(canvas.cr)
            C.cairo_fill(canvas.cr)
        if block["type"] != "scatter":
            canvas.line(points, colour, 2)
        if block["type"] == "scatter" or len(points) <= 24:
            for across, down in points:
                canvas.ink("FFFFFF")
                C.cairo_arc(canvas.cr, across, down, 4.2, 0, 2 * math.pi)
                C.cairo_fill(canvas.cr)
                canvas.ink(colour)
                C.cairo_arc(canvas.cr, across, down, 3, 0, 2 * math.pi)
                C.cairo_fill(canvas.cr)


def pie(canvas, block, item, x, y, wide, high, look):
    pairs = [(str(name), value) for name, value in zip(block["labels"], item["values"]) if value and value > 0]
    if len(pairs) > 7:
        pairs = sorted(pairs, key=lambda pair: -pair[1])
        pairs = pairs[:6] + [("+ " + str(len(pairs) - 6), sum(value for _, value in pairs[6:]))]
    total = sum(value for _, value in pairs) or 1
    radius = min(high / 2 - 6, wide * 0.24)
    middle = (x + wide * 0.28, y + high / 2)
    turn = -math.pi / 2
    for place, (_, value) in enumerate(pairs):
        after = turn + value / total * 2 * math.pi
        canvas.ink(look["series"][place % len(look["series"])])
        C.cairo_new_sub_path(canvas.cr)
        C.cairo_arc(canvas.cr, *middle, radius, turn, after)
        C.cairo_arc_negative(canvas.cr, *middle, radius * 0.56, after, turn)
        C.cairo_close_path(canvas.cr)
        C.cairo_fill(canvas.cr)
        if len(pairs) > 1:
            canvas.line([(middle[0] + math.cos(turn) * radius * 0.55, middle[1] + math.sin(turn) * radius * 0.55), (middle[0] + math.cos(turn) * (radius + 1), middle[1] + math.sin(turn) * (radius + 1))], "FFFFFF", 2)
        turn = after
    down = middle[1] - len(pairs) * 10
    left = x + wide * 0.58
    for place, (name, value) in enumerate(pairs):
        canvas.box(left, down + 3, 9, 9, look["series"][place % len(look["series"])], 2)
        canvas.word(left + 15, down, name, look["font"], 9.5, "333333", wide=wide * 0.26)
        canvas.word(x + wide, down, f"{value / total * 100:.0f} %", look["font"], 9.5, "5B5B58", "right")
        down += 20


class Pages:
    def __init__(self, job):
        self.look = job["look"]
        self.look["font"] = font(self.look["look"])
        self.wide, self.high = job["size"]
        self.left, self.room = MARGIN, self.wide - 2 * MARGIN
        self.number, self.y, self.body, self.parents = 0, MARGIN, 10.5, {0: 0}
        self.surface = C.cairo_pdf_surface_create(job["out"].encode(), self.wide, self.high)
        if job.get("title"):
            C.cairo_pdf_surface_set_metadata(self.surface, 0, job["title"].encode("utf-8"))
        self.canvas = Canvas(self.surface)
        self.open()

    def open(self):
        if self.number:
            self.shut()
        self.number += 1
        self.y = MARGIN

    def shut(self):
        if self.number > 1:
            self.canvas.word(self.wide - MARGIN, self.high - 40, self.number, self.look["font"], 8.5, "80807C", "right")
        C.cairo_show_page(self.canvas.cr)

    def finish(self):
        self.shut()
        end(self.surface, self.canvas)
        return {"pages": self.number}

    @property
    def bottom(self):
        return self.high - MARGIN

    def need(self, high):
        if self.y + high > self.bottom and self.y > MARGIN + 1:
            self.open()

    def put(self, parts, x, wide, size=None, side="left", bold=False, colour="262626", spacing=1.4, after=7, keep=0):
        size = size or self.body
        layout = self.canvas.text(markup(parts, size, self.look["link"]), self.look["font"], size, wide, side or "left", spacing, bold)
        lines = layout.rows
        self.need(min(layout.high, (lines[0][3] * min(2, len(lines)))) + keep)
        shift, first = self.y, 0
        spots = layout.spots(parts)
        for place, (line, across, down, high, base, _) in enumerate(lines):
            if shift + down + high > self.bottom + 2 and place > first:
                self.links(spots, x, shift, down)
                self.open()
                shift, first = self.y - down, place
            self.canvas.ink(colour)
            C.cairo_move_to(self.canvas.cr, x + across, shift + base)
            Q.pango_cairo_show_layout_line(self.canvas.cr, line)
        self.links(spots, x, shift, 1e9, lines[first][2])
        self.y = shift + layout.high + after
        return layout

    def links(self, spots, x, shift, limit, start=0):
        for place, spot in enumerate(list(spots)):
            to, across, down, end, last, high = spot
            if down >= limit or down < start:
                continue
            spots.remove(spot)
            if not re.match(r"(https?|mailto):", to):
                continue
            areas = [(across, down, end - across, high)] if abs(last - down) < 1 and end > across else [(across, down, 60, high), (0, last, max(20, end), high)]
            rects = " ".join(f"{x + left:.1f} {shift + top:.1f} {wide:.1f} {tall:.1f}" for left, top, wide, tall in areas)
            address = to.replace("\\", "%5C").replace("'", "%27")
            C.cairo_tag_begin(self.canvas.cr, b"Link", f"uri='{address}' rect=[{rects}]".encode("utf-8"))
            C.cairo_tag_end(self.canvas.cr, b"Link")

    def draw(self, blocks):
        for block in blocks:
            getattr(self, "on_" + block["kind"])(block)

    def on_heading(self, block):
        level = block["level"]
        size, before, after = {0: (23, 0, 12), 1: (16, 16, 6), 2: (13, 12, 5), 3: (11.5, 10, 4)}.get(level, (10.5, 8, 3))
        if self.y > MARGIN + 1:
            self.y += before
        self.need(size * 1.4 + 44)
        name = "".join(text for text, _, _ in block["runs"])
        parent = next((self.parents[up] for up in range(level - 1, -1, -1) if up in self.parents and up), 0)
        self.parents = {up: value for up, value in self.parents.items() if up < level}
        self.parents[level] = C.cairo_pdf_surface_add_outline(self.surface, parent, name.encode("utf-8"), f"page={self.number} pos=[{self.left} {self.y:.0f}]".encode(), 1)
        self.put(block["runs"], self.left, self.room, size, "left", True, self.look["colour"] if level < 3 else "2B2B2B", 1.12, after)

    def on_text(self, block, x=0, colour="262626"):
        self.put(block["runs"], self.left + x, self.room - x, None, block.get("side") or "left", colour=colour)

    def on_list(self, block):
        for item in block["items"]:
            deep = 18 * (item["level"] + 1)
            self.need(self.body * 2.8 + 1)
            mark = ("\u2612" if item["done"] else "\u2610") if item["done"] is not None else f"{(item['number'], chr(96 + (item['number'] - 1) % 26 + 1), item['number'])[item['level'] % 3]}." if item["ordered"] else ("\u2022", "\u25e6", "\u25aa")[item["level"] % 3]
            top = self.y
            layout = self.canvas.text(mark, self.look["font"], self.body, spacing=1.4)
            layout.draw(self.left + deep - 16 if not item["ordered"] else self.left + deep - 5 - layout.wide, top, "262626")
            self.put(item["runs"], self.left + deep, self.room - deep, after=2.5)
        self.y += 6

    def on_quote(self, block):
        start, page = self.y, self.number
        for inner in block["blocks"]:
            if inner["kind"] == "text":
                self.on_text(inner, 14, "4A4A48")
            else:
                self.draw([inner])
        self.canvas.box(self.left, start if page == self.number else MARGIN, 2.6, max(4, self.y - 7 - (start if page == self.number else MARGIN)), self.look["pale"])
        self.y += 7

    def on_code(self, block):
        rows = block["text"].expandtabs(4).split("\n")
        self.need(30)
        self.y += 2
        for place, row in enumerate(rows):
            layout = self.canvas.text(escape(row, False) or " ", Canvas.mono, 8.8, self.room - 20, "left", 1.2)
            if self.y + layout.high + 8 > self.bottom:
                self.open()
            self.canvas.box(self.left, self.y - (5 if not place else 0), self.room, layout.high + (5 if not place else 0) + (6 if place == len(rows) - 1 else 0.6), "F4F4F2")
            layout.draw(self.left + 10, self.y)
            self.y += layout.high
        self.y += 16

    def on_rule(self, _):
        self.need(16)
        self.canvas.line([(self.left, self.y + 5), (self.left + self.room, self.y + 5)], "C9C9C4", 0.8)
        self.y += 17

    def on_break(self, _):
        self.open()

    def on_image(self, block):
        with Image.open(block["path"]) as image:
            size = ImageOps.exif_transpose(image).size
        wide = min(self.room, block.get("wide", size[0] * 0.75))
        high = wide * size[1] / size[0]
        most = min(self.bottom - MARGIN, 520)
        if high > most:
            wide, high = wide * most / high, most
        self.need(high)
        self.canvas.picture(block["path"], self.left + (self.room - wide) / 2, self.y, wide, high)
        self.y += high + 12

    def on_chart(self, block):
        self.need(230)
        chart(self.canvas, block, self.left, self.y, self.room, 215, self.look)
        self.y += 232

    def on_table(self, block):
        count = len(block["head"])
        size = 9.5 if count < 7 else 8.5 if count < 11 else 7
        pad = 6 if count < 9 else 3.5
        measure = lambda parts, bold=False: self.canvas.text(markup(parts, size), self.look["font"], size, bold=bold).wide
        grid = [block["head"], *block["rows"][:200]]
        natural = [max([measure(row[place], at == 0) for at, row in enumerate(grid)] + [8]) + 2 * pad + 1 for place in range(count)]
        least = [min(wide, max(28, max([max((measure([(word, marks, "")], at == 0) for text, marks, _ in row[place] for word in text.split()), default=0) for at, row in enumerate(grid[:60])] + [0]) + 2 * pad + 1)) for place, wide in enumerate(natural)]
        if sum(natural) <= self.room:
            spare = self.room - sum(natural)
            sizes = [wide + spare * wide / sum(natural) for wide in natural]
        else:
            least = [wide * min(1, self.room / sum(least)) for wide in least]
            spare, extra = self.room - sum(least), sum(wide - small for wide, small in zip(natural, least)) or 1
            sizes = [small + spare * (wide - small) / extra for wide, small in zip(natural, least)]

        def row(cells, head):
            layouts = [self.canvas.text(markup(cell, size, "FFFFFF" if head else self.look["link"]), self.look["font"], size, max(8, sizes[place] - 2 * pad), block["sides"][place] or "left", 1.15, head) for place, cell in enumerate(cells)]
            high = min(max(layout.high for layout in layouts) + 2 * pad - 2, self.bottom - MARGIN - 30)
            if self.y + high > self.bottom:
                self.open()
                if not head and any(block["head"]):
                    row(block["head"], True)
            if head:
                self.canvas.box(self.left, self.y, self.room, high, self.look["colour"])
            across = self.left
            for place, layout in enumerate(layouts):
                layout.draw(across + pad, self.y + pad - 1, "FFFFFF" if head else "262626")
                across += sizes[place]
            self.y += high
            if not head:
                self.canvas.line([(self.left, self.y), (self.left + self.room, self.y)], "D9D9D4", 0.6)

        self.need(60)
        if any(block["head"]):
            row(block["head"], True)
        for cells in block["rows"]:
            row(cells, False)
        self.y += 14


def slide(canvas, item, look, wide, high, count):
    canvas.box(0, 0, wide, high, item.get("back") or "FFFFFF")
    for part in item["parts"]:
        x, y, across, down = part["box"]
        if part["kind"] == "image":
            canvas.picture(part["path"], x, y, across, down)
        elif part["kind"] == "chart":
            C.cairo_save(canvas.cr)
            C.cairo_translate(canvas.cr, x, y)
            C.cairo_scale(canvas.cr, 1.4, 1.4)
            chart(canvas, part["chart"], 0, 0, across / 1.4, down / 1.4, look)
            C.cairo_restore(canvas.cr)
        elif part["kind"] == "code":
            canvas.box(x, y, across, down, "F4F4F2")
            canvas.text(escape(part["text"], False), Canvas.mono, part["size"]).draw(x + 12, y + 10)
        elif part["kind"] == "table":
            top = y
            for at, (row, tall) in enumerate(zip([part["head"], *part["rows"]], part["tall"])):
                if at == 0:
                    canvas.box(x, top, across, tall, look["colour"])
                left = x
                for cell, size, side in zip(row, part["sizes"], part["sides"]):
                    layout = canvas.text(markup(cell, part["size"], "FFFFFF" if at == 0 else look["link"]), look["font"], part["size"], max(10, size - 16), side or "left", 1.1, at == 0)
                    layout.draw(left + 8, top + (tall - layout.high) / 2, "FFFFFF" if at == 0 else "262626")
                    left += size
                top += tall
                if at:
                    canvas.line([(x, top), (x + across, top)], "D5D5D0", 0.6)
        else:
            drawn, total = [], 0
            for line in part["lines"]:
                left = 24 * (line["level"] + 1) if line["mark"] else 0
                layout = canvas.text(markup(line["runs"], line["size"], look["link"]), look["font"], line["size"], across - left, line.get("side") or "left", 1.2, line.get("bold", False))
                drawn.append((line, left, layout))
                total += layout.high + line["size"] * 0.4
            top = y if part["anchor"] == "top" else y + down - total if part["anchor"] == "bottom" else y + (down - total) / 2
            for line, left, layout in drawn:
                if line["mark"]:
                    counted = line["mark"][0].isdigit()
                    canvas.word(x + left - (7 if counted else 20), top, line["mark"], look["font"], line["size"], line["colour"], "right" if counted else "left")
                layout.draw(x + left, top, line["colour"])
                top += layout.high + line["size"] * 0.4
    if not item.get("back"):
        canvas.word(wide - 56, 504, count, look["font"], 10, "80807C", "right")


def end(surface, canvas):
    canvas.close()
    C.cairo_surface_finish(surface)
    state = C.cairo_surface_status(surface)
    C.cairo_surface_destroy(surface)
    if state:
        raise RuntimeError(f"The PDF could not be written ({state})")


def work(job):
    os.umask(0o077)
    if job["do"] == "pdf":
        pages = Pages(job)
        pages.draw(job["blocks"])
        return pages.finish()
    job["look"]["font"] = font(job["look"]["look"])
    wide, high = job["size"]
    surface = C.cairo_pdf_surface_create(job["out"].encode(), wide, high)
    canvas = Canvas(surface)
    for place, item in enumerate(job["slides"], 1):
        slide(canvas, item, job["look"], wide, high, place)
        C.cairo_show_page(canvas.cr)
    end(surface, canvas)
    return {"pages": len(job["slides"])}


if __name__ == "__main__":
    print(json.dumps(work(json.load(sys.stdin))))
