import array
import ctypes
import mmap
import os
import select
import socket
import struct
import threading
import time
from pathlib import Path

from .log import log

SCREEN, POINTER, KEYBOARD = "zwlr_screencopy_manager_v1", "zwlr_virtual_pointer_manager_v1", "zwp_virtual_keyboard_manager_v1"
LAYOUT = "zxdg_output_manager_v1"
COPYBOARDS = ("ext_data_control_manager_v1", "zwlr_data_control_manager_v1")
VERSIONS = {"wl_output": 4, "wl_seat": 1, "wl_shm": 1, SCREEN: 3, LAYOUT: 3, POINTER: 2, KEYBOARD: 1, "zwlr_foreign_toplevel_manager_v1": 3, **dict.fromkeys(COPYBOARDS, 1)}
FORMATS = {0: "BGRX", 1: "BGRX", 0x34324258: "RGBX", 0x34324241: "RGBX", 0x34324752: "BGR", 0x34324742: "RGB"}
DEEP = {0x30335258: False, 0x30335241: False, 0x30334258: True, 0x30334241: True}
TEXTS = ("text/plain;charset=utf-8", "UTF8_STRING", "text/plain", "TEXT", "STRING")
MASKS = {0xFFE1: 1, 0xFFE2: 1, 0xFFE3: 4, 0xFFE4: 4, 0xFFE9: 8, 0xFFEB: 64, 0xFE03: 128}
SPARE = range(210, 250)


class Gone(OSError):
    pass


def address():
    name = os.environ.get("WAYLAND_DISPLAY") or "wayland-0"
    return name if name.startswith("/") else os.path.join(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}", name)


class Connection:
    def __init__(self):
        self.lock = threading.RLock()
        self.socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.socket.settimeout(5)
        self.socket.connect(address())
        self.data, self.files = b"", []
        self.top, self.free = 1, []
        self.on = {1: self.told}
        self.offered = {}
        self.registry = self.new(self.listed)
        self.send(1, 1, self.registry)
        self.sync()

    def new(self, handler=None):
        if self.free:
            number = self.free.pop()
        else:
            self.top += 1
            number = self.top
        self.on[number] = handler or (lambda *_: None)
        return number

    def told(self, code, body):
        if code == 0:
            where, what, size = struct.unpack_from("=III", body)
            raise Gone(f"The desktop refused a request: {body[12:12 + size - 1].decode('utf-8', 'replace')} ({where}, {what})")
        number = struct.unpack("=I", body)[0]
        self.on.pop(number, None)
        self.free.append(number)

    def listed(self, code, body):
        if code == 0:
            number, size = struct.unpack_from("=II", body)
            self.offered.setdefault(body[8:8 + size - 1].decode(), []).append((number, struct.unpack("=I", body[-4:])[0]))

    def send(self, target, code, *values, file=None):
        body = b""
        for value in values:
            if isinstance(value, str):
                raw = value.encode() + b"\0"
                body += struct.pack("=I", len(raw)) + raw + b"\0" * (-len(raw) % 4)
            elif isinstance(value, float):
                body += struct.pack("=i", round(value * 256))
            else:
                body += struct.pack("=i" if value < 0 else "=I", value)
        message = struct.pack("=II", target, (len(body) + 8) << 16 | code) + body
        with self.lock:
            try:
                if file is None:
                    self.socket.sendall(message)
                else:
                    self.socket.sendmsg([message], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", [file]))])
            except OSError as error:
                raise Gone("The connection to the desktop ended") from error

    def bind(self, name, handler=None, which=0):
        number, version = self.offered[name][which]
        made = self.new(handler)
        self.send(self.registry, 0, number, name, min(version, VERSIONS[name]), made)
        return made

    def pump(self, patience=0.0):
        with self.lock:
            if select.select([self.socket], [], [], patience)[0]:
                try:
                    block, extra, _, _ = self.socket.recvmsg(1 << 16, socket.CMSG_SPACE(28 * 4))
                except OSError as error:
                    raise Gone("The connection to the desktop ended") from error
                if not block:
                    raise Gone("The connection to the desktop ended")
                for level, kind, content in extra:
                    if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:
                        self.files += array.array("i", content[:len(content) // 4 * 4])
                self.data += block
            while len(self.data) >= 8:
                target, mark = struct.unpack_from("=II", self.data)
                size = mark >> 16
                if len(self.data) < size:
                    break
                body, self.data = self.data[8:size], self.data[size:]
                self.on.get(target, lambda *_: None)(mark & 0xFFFF, body)

    def until(self, ready, limit=5.0):
        end = time.time() + limit
        while not ready():
            left = end - time.time()
            if left <= 0:
                return False
            self.pump(min(left, 0.2))
        return True

    def sync(self):
        done = []
        with self.lock:
            self.send(1, 0, self.new(lambda *_: done.append(True)))
            if not self.until(lambda: done, 10):
                raise Gone("The desktop does not answer")

    def close(self):
        for file in self.files:
            os.close(file)
        self.files = []
        self.socket.close()


def text(body, start=0):
    size = struct.unpack_from("=I", body, start)[0]
    return body[start + 4:start + 3 + size].decode("utf-8", "replace")


def offer(what):
    if isinstance(what, str):
        return dict.fromkeys(TEXTS, what.encode())
    links = [Path(path).as_uri() for path in what]
    return {"text/uri-list": "".join(f"{link}\r\n" for link in links).encode(), "x-special/gnome-copied-files": "\n".join(["copy", *links]).encode()}


def drained(pipe, limit=200000, patience=3):
    parts, until = [], time.time() + patience
    try:
        while time.time() < until and sum(map(len, parts)) < limit:
            if not select.select([pipe], [], [], 0.2)[0]:
                continue
            part = os.read(pipe, 65536)
            if not part:
                break
            parts.append(part)
    finally:
        os.close(pipe)
    return b"".join(parts).decode("utf-8", "replace")


def poured(pipe, data, patience=4):
    os.set_blocking(pipe, False)
    until = time.time() + patience
    try:
        while data and time.time() < until:
            if select.select([], [pipe], [], 0.2)[1]:
                data = data[os.write(pipe, data[:65536]):]
    except OSError as error:
        log("desktop", str(error))
    finally:
        os.close(pipe)
    return not data


def suits():
    try:
        link = Connection()
    except OSError:
        return False
    link.close()
    return all(name in link.offered for name in (SCREEN, POINTER, KEYBOARD))


class Letters:
    def __init__(self):
        x = self.x = ctypes.CDLL("libxkbcommon.so.0")
        pointer = ctypes.c_void_p
        x.xkb_context_new.restype = x.xkb_keymap_new_from_string.restype = x.xkb_keymap_get_as_string.restype = pointer
        x.xkb_keymap_new_from_string.argtypes = [pointer, ctypes.c_char_p, ctypes.c_int, ctypes.c_int]
        x.xkb_keymap_get_as_string.argtypes = [pointer, ctypes.c_int]
        x.xkb_keymap_key_get_syms_by_level.argtypes = [pointer, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, ctypes.POINTER(ctypes.POINTER(ctypes.c_uint32))]
        x.xkb_keymap_unref.argtypes = x.xkb_context_unref.argtypes = [pointer]
        x.xkb_context_set_log_level.argtypes = [pointer, ctypes.c_int]
        self.context = x.xkb_context_new(0)
        x.xkb_context_set_log_level(self.context, 0)
        self.extra = {}
        self.places = {}
        self.build()

    def build(self):
        names = "".join(f"<A{code}> = {code}; " for code in SPARE)
        keys = "".join(f"key <A{code}> {{ [ 0x{symbol:x} ] }}; " for symbol, code in self.extra.items())
        source = f'xkb_keymap {{ xkb_keycodes {{ include "evdev+aliases(qwerty)" {names} }}; xkb_types {{ include "complete" }}; xkb_compat {{ include "complete" }}; xkb_symbols {{ include "pc+us+inet(evdev)" {keys} }}; }};'
        made = self.x.xkb_keymap_new_from_string(self.context, source.encode(), 1, 0)
        if not made:
            raise OSError("The keyboard could not be prepared")
        whole = self.x.xkb_keymap_get_as_string(made, 1)
        self.text = ctypes.string_at(whole)
        ctypes.CDLL(None).free(ctypes.c_void_p(whole))
        found, symbols = {}, ctypes.POINTER(ctypes.c_uint32)()
        for level in (0, 1):
            for code in range(9, 256):
                if self.x.xkb_keymap_key_get_syms_by_level(made, code, 0, level, ctypes.byref(symbols)) == 1:
                    found.setdefault(symbols[0], (code, level))
        found[0xFE03] = found.get(0xFE03) or (108, 0)
        self.places = found
        self.x.xkb_keymap_unref(made)

    def add(self, wanted):
        fresh = [symbol for symbol in dict.fromkeys(wanted) if symbol not in self.places][:len(SPARE)]
        if not fresh:
            return False
        kept = dict(list(self.extra.items())[-max(0, len(SPARE) - len(fresh)):] if len(fresh) < len(SPARE) else [])
        free = [code for code in SPARE if code not in kept.values()]
        self.extra = {**kept, **dict(zip(fresh, free))}
        self.build()
        return True

    def close(self):
        self.x.xkb_context_unref(self.context)


def flat(data, size, stride, form):
    from PIL import Image, ImageChops
    if form in FORMATS:
        return Image.frombuffer("RGB", size, data, "raw", FORMATS[form], stride, 1).convert("RGB")
    low, second, third, high = Image.frombuffer("RGBA", size, data, "raw", "RGBA", stride, 1).split()
    one = ImageChops.add(low.point(lambda value: value >> 2), second.point(lambda value: (value & 3) << 6))
    two = ImageChops.add(second.point(lambda value: value >> 4), third.point(lambda value: (value & 15) << 4))
    three = ImageChops.add(third.point(lambda value: value >> 6), high.point(lambda value: (value & 63) << 2))
    return Image.merge("RGB", (one, two, three) if DEEP[form] else (three, two, one))


class Hands:
    direct = True

    def __init__(self, wanted=""):
        self.link = link = Connection()
        try:
            missing = [name for name in (SCREEN, POINTER, KEYBOARD, "wl_shm", "wl_seat", "wl_output") if name not in link.offered]
            if missing:
                raise OSError(f"This desktop does not offer {missing[0]}")
            self.outputs = []
            for which in range(len(link.offered["wl_output"])):
                about = {"name": "", "turn": 0, "size": (0, 0), "spot": (0, 0), "area": (0, 0)}
                about["id"] = link.bind("wl_output", self.described(about), which)
                self.outputs.append(about)
            self.seat, self.memory, self.camera = link.bind("wl_seat"), link.bind("wl_shm"), link.bind(SCREEN)
            pointers, keyboards = link.bind(POINTER), link.bind(KEYBOARD)
            layout = link.bind(LAYOUT) if LAYOUT in link.offered else 0
            for item in self.outputs if layout else ():
                link.send(layout, 1, link.new(self.situated(item)), item["id"])
            link.sync()
            self.output = next((item for item in self.outputs if wanted and item["name"] == wanted), None) or next((item for item in self.outputs if item["size"][0]), self.outputs[0])
            self.name = self.output["name"]
            self.pointer = link.new()
            link.send(pointers, 0, self.seat, self.pointer)
            self.board = link.new()
            link.send(keyboards, 0, self.seat, self.board)
            self.letters = Letters()
            self.held = 0
            self.lend()
            self.store = self.map = None
            self.buffer, self.layout = 0, ()
            self.offers, self.choice, self.served = {}, 0, []
            self.clips = self.device = 0
            self.tops = None
            kind = next((name for name in COPYBOARDS if name in link.offered), "")
            if kind:
                self.clips, self.device = link.bind(kind), link.new(self.chosen)
                link.send(self.clips, 1, self.device, self.seat)
            link.sync()
            self.width, self.height = self.image().size
            self.position = (self.width // 2, self.height // 2)
            self.place(*self.position)
            time.sleep(0.3)
        except BaseException:
            link.close()
            raise

    def described(self, about):
        def heard(code, body):
            if code == 0:
                about["turn"] = struct.unpack("=i", body[-4:])[0]
            elif code == 1 and struct.unpack_from("=I", body)[0] & 1:
                about["size"] = struct.unpack_from("=ii", body, 4)
            elif code == 4:
                about["name"] = text(body)
        return heard

    def situated(self, about):
        def heard(code, body):
            if code in (0, 1):
                about[("spot", "area")[code]] = struct.unpack("=ii", body)
        return heard

    def whole(self, x, y):
        known = [item for item in self.outputs if item["area"][0]]
        if self.output not in known:
            return x, y, self.width, self.height
        lows = [min(item["spot"][side] for item in known) for side in (0, 1)]
        sizes = [max(item["spot"][side] + item["area"][side] for item in known) - lows[side] for side in (0, 1)]
        spots = [self.output["spot"][side] - lows[side] + (value + 0.5) / full * self.output["area"][side] for side, value, full in ((0, x, self.width), (1, y, self.height))]
        return spots[0] * 16, spots[1] * 16, sizes[0] * 16, sizes[1] * 16

    def now(self):
        return int(time.monotonic() * 1000) & 0xFFFFFFFF

    def shared(self, size, data=None):
        file = os.memfd_create("atlas", os.MFD_CLOEXEC)
        os.ftruncate(file, size)
        if data:
            os.pwrite(file, data, 0)
        return file

    def lend(self):
        data = self.letters.text + b"\0"
        file = self.shared(len(data), data)
        try:
            self.link.send(self.board, 0, 1, len(data), file=file)
        finally:
            os.close(file)
        self.link.send(self.board, 2, self.held, 0, 0, 0)

    def prepare(self, form, width, height, stride):
        if self.layout == (form, width, height, stride):
            return
        self.forget()
        size = stride * height
        self.store = self.shared(size)
        self.map = mmap.mmap(self.store, size)
        pool, self.buffer = self.link.new(), self.link.new()
        self.link.send(self.memory, 0, pool, size, file=self.store)
        self.link.send(pool, 0, self.buffer, 0, width, height, stride, form)
        self.link.send(pool, 1)
        self.layout = (form, width, height, stride)

    def forget(self):
        if self.buffer:
            self.link.send(self.buffer, 0)
        if self.map is not None:
            self.map.close()
            os.close(self.store)
        self.buffer, self.map, self.store, self.layout = 0, None, None, ()

    def image(self):
        from PIL import Image
        with self.link.lock:
            told = {"flip": 0}

            def heard(code, body):
                if code == 0:
                    form, *rest = struct.unpack("=IIII", body)
                    if form in FORMATS or form in DEEP:
                        told.setdefault("kinds", []).append((form, *rest))
                elif code == 1:
                    told["flip"] = struct.unpack("=I", body)[0] & 1
                elif code in (2, 3, 6):
                    told[code] = True
            frame = self.link.new(heard)
            self.link.send(self.camera, 0, frame, 1, self.output["id"])
            older = self.link.offered[SCREEN][0][1] < 3
            try:
                if not self.link.until(lambda: 3 in told or 6 in told or older and "kinds" in told) or not told.get("kinds"):
                    raise OSError("The screen could not be captured")
                self.prepare(*told["kinds"][0])
                self.link.send(frame, 0, self.buffer)
                if not self.link.until(lambda: 2 in told or 3 in told, 4) or 3 in told:
                    raise OSError("The screen could not be captured. It may be switched off or locked")
                form, width, height, stride = self.layout
                picture = flat(bytes(self.map), (width, height), stride, form)
            finally:
                self.link.send(frame, 1)
        if told["flip"]:
            picture = picture.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        way = Image.Transpose
        for step in {0: (), 1: (way.ROTATE_270,), 2: (way.ROTATE_180,), 3: (way.ROTATE_90,), 4: (way.FLIP_LEFT_RIGHT,), 5: (way.FLIP_LEFT_RIGHT, way.ROTATE_90), 6: (way.FLIP_LEFT_RIGHT, way.ROTATE_180), 7: (way.FLIP_LEFT_RIGHT, way.ROTATE_270)}[self.output["turn"] & 7]:
            picture = picture.transpose(step)
        return picture

    def place(self, x, y):
        self.link.pump()
        self.link.send(self.pointer, 1, self.now(), *(max(0, round(value)) for value in self.whole(x, y)))
        self.link.send(self.pointer, 4)
        self.position = (x, y)

    def button(self, name, down):
        self.link.send(self.pointer, 2, self.now(), {"left": 0x110, "right": 0x111, "middle": 0x112}[name], int(down))
        self.link.send(self.pointer, 4)

    def wheel(self, amount, sideways=False):
        way = 1 if amount > 0 else -1
        for _ in range(abs(amount)):
            self.link.send(self.pointer, 5, 0)
            self.link.send(self.pointer, 7, self.now(), int(sideways), 15.0 * way, way)
            self.link.send(self.pointer, 4)
            time.sleep(0.03)

    def ready(self, symbols):
        if self.letters.add(symbols):
            self.lend()
            self.link.sync()
            time.sleep(0.06)

    def key(self, symbol, down):
        if symbol not in self.letters.places:
            self.ready([symbol])
        code, level = self.letters.places[symbol]
        mask = MASKS.get(symbol, 0)
        if mask and down:
            self.held |= mask
        if level and down:
            self.link.send(self.board, 2, self.held | 1, 0, 0, 0)
        self.link.send(self.board, 1, self.now(), code - 8, int(down))
        if mask and not down:
            self.held &= ~mask
        if mask or level and not down:
            self.link.send(self.board, 2, self.held, 0, 0, 0)
        if not down:
            self.link.pump()

    def chosen(self, code, body):
        number = struct.unpack("=I", body)[0] if body else 0
        if code == 0:
            kinds = self.offers[number] = []
            self.link.on[number] = lambda _, content: kinds.append(text(content))
        elif code == 1:
            self.choice = number
            self.served.append("chosen")
            for old in [item for item in self.offers if item not in (number, max(self.offers))]:
                self.offers.pop(old)
                self.link.on.pop(old, None)
                self.link.send(old, 1)

    def paste(self, what):
        if not self.device:
            return False
        kinds, given = offer(what), []

        def asked(code, body):
            if code == 0 and self.link.files:
                poured(self.link.files.pop(0), kinds.get(text(body), b""))
                given.append(time.time())
            elif code == 1:
                self.link.send(source, 1)
        source = self.link.new(asked)
        self.link.send(self.clips, 0, source)
        for kind in kinds:
            self.link.send(source, 0, kind)
        self.link.send(self.device, 0, source)
        self.link.sync()
        given.clear()
        time.sleep(0.12)
        for symbol, down in ((0xFFE3, True), (ord("v"), True), (ord("v"), False), (0xFFE3, False)):
            self.key(symbol, down)
            time.sleep(0.015)
        self.link.until(lambda: given and time.time() - given[-1] > 0.15, 1.5)
        self.link.send(self.device, 0, 0)
        self.link.sync()
        return bool(given)

    def copied(self, ask):
        if not self.device:
            raise OSError("This desktop does not share its clipboard. Read the text with elements or a screenshot instead")
        self.link.sync()
        self.served.clear()
        ask()
        if not self.link.until(lambda: self.served, 1.5):
            return ""
        kind = next((kind for kind in TEXTS if kind in self.offers.get(self.choice, ())), "")
        if not kind:
            return ""
        reading, writing = os.pipe()
        self.link.send(self.choice, 0, kind, file=writing)
        os.close(writing)
        return drained(reading)

    def windows(self):
        kind = "zwlr_foreign_toplevel_manager_v1"
        if self.tops is None:
            if kind not in self.link.offered:
                raise OSError("This desktop does not list its windows")
            self.tops = {}
            self.link.bind(kind, self.opened)
            self.link.sync()
        self.link.sync()
        return [{"app": item["app"], "title": item["title"], "active": 2 in item["state"], "node": number} for number, item in self.tops.items()]

    def opened(self, code, body):
        if code:
            return
        number = struct.unpack("=I", body)[0]
        about = self.tops[number] = {"app": "", "title": "", "state": ()}

        def heard(code, body):
            if code in (0, 1):
                about[("title", "app")[code]] = text(body)
            elif code == 4:
                about["state"] = struct.unpack(f"={len(body) // 4 - 1}I", body[4:])
            elif code == 6:
                self.tops.pop(number, None)
                self.link.on.pop(number, None)
                self.link.send(number, 7)
        self.link.on[number] = heard

    def ask(self, number, code, *values):
        if number not in (self.tops or ()):
            raise OSError("This window is no longer there")
        self.link.send(number, code, *values)
        self.link.sync()

    def close(self):
        try:
            for symbol, mask in MASKS.items():
                if self.held & mask:
                    self.key(symbol, False)
            self.link.sync()
            self.forget()
        except OSError:
            pass
        self.letters.close()
        self.link.close()
