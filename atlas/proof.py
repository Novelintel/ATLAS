import base64
import email.utils
import hashlib
import re
import secrets
import socket
import struct
import time

MARK = bytes.fromhex("3031300d060960864801650304020105000420")
TXT = 16


def servers():
    try:
        with open("/etc/resolv.conf", encoding="utf-8", errors="replace") as file:
            return re.findall(r"(?m)^\s*nameserver\s+([\d.]+|[0-9a-fA-F:]+)\s*$", file.read())[:3] or ["127.0.0.53"]
    except OSError:
        return ["127.0.0.53"]


def skip(data, place):
    while data[place]:
        if data[place] >= 192:
            return place + 2
        place += data[place] + 1
    return place + 1


def read(data, number):
    given, flags, questions, answers = struct.unpack(">HHHH", data[:8])
    if given != number or not flags & 0x8000:
        raise ValueError("This is not the answer")
    place, found = 12, []
    for _ in range(questions):
        place = skip(data, place) + 4
    for _ in range(answers):
        place = skip(data, place)
        kind, size = struct.unpack(">H6xH", data[place:place + 10])
        part, place = data[place + 10:place + 10 + size], place + 10 + size
        text = b""
        while kind == TXT and part:
            text, part = text + part[1:part[0] + 1], part[part[0] + 1:]
        if text:
            found.append(text.decode("ascii", "replace"))
    return bool(flags & 0x0200), found


def whole(link, count):
    data = b""
    while len(data) < count:
        piece = link.recv(count - len(data))
        if not piece:
            raise OSError("The name server closed the connection")
        data += piece
    return data


def lookup(name):
    labels = [part.encode("idna") if not part.isascii() else part.encode() for part in name.strip(".").split(".")]
    if not all(0 < len(part) < 64 for part in labels):
        return []
    for server in servers():
        number = secrets.randbelow(65536)
        asked = struct.pack(">HHHHHH", number, 0x0100, 1, 0, 0, 0) + b"".join(bytes([len(part)]) + part for part in labels) + b"\0" + struct.pack(">HH", TXT, 1)
        family = socket.AF_INET6 if ":" in server else socket.AF_INET
        try:
            with socket.socket(family, socket.SOCK_DGRAM) as link:
                link.settimeout(4)
                link.connect((server, 53))
                link.send(asked)
                cut, found = read(link.recv(4096), number)
            if cut:
                with socket.create_connection((server, 53), timeout=5) as link:
                    link.sendall(struct.pack(">H", len(asked)) + asked)
                    found = read(whole(link, struct.unpack(">H", whole(link, 2))[0]), number)[1]
            return found
        except (OSError, ValueError, struct.error, IndexError):
            continue
    return []


def tags(text):
    return {name.strip(): re.sub(r"\s+", "", value) for name, _, value in (part.partition("=") for part in text.split(";")) if name.strip()}


def split(data):
    head, _, body = data.partition(b"\r\n\r\n")
    return [(line.partition(b":")[0].strip().lower(), line) for line in re.split(rb"\r\n(?![ \t])", head) if b":" in line], body


def plain_head(line, relaxed):
    if not relaxed:
        return line
    name, _, value = line.partition(b":")
    return name.strip().lower() + b":" + re.sub(rb"[ \t]+", b" ", value.replace(b"\r\n", b"")).strip()


def plain_body(body, relaxed):
    if relaxed:
        body = b"\r\n".join(re.sub(rb"[ \t]+", b" ", line).rstrip(b" ") for line in body.split(b"\r\n"))
    body = re.sub(rb"(?:\r\n)+\Z", b"", body)
    return body + b"\r\n" if body or not relaxed else b""


def element(data, place=0):
    size, place = data[place + 1], place + 2
    if size & 0x80:
        count = size & 0x7F
        size, place = int.from_bytes(data[place:place + count], "big"), place + count
    return data[place:place + size], place + size


def key_of(data):
    inner, _ = element(data)
    if inner[0] == 0x30:
        _, after = element(inner)
        bits, _ = element(inner, after)
        inner, _ = element(bits[1:])
    first, after = element(inner)
    return int.from_bytes(first, "big"), int.from_bytes(element(inner, after)[0], "big")


def signed(data, signature, key):
    number, power = key_of(key)
    size = (number.bit_length() + 7) // 8
    if number.bit_length() < 1024 or len(signature) != size:
        return False
    wanted = MARK + hashlib.sha256(data).digest()
    return pow(int.from_bytes(signature, "big"), power, number).to_bytes(size, "big") == b"\0\1" + b"\xff" * (size - len(wanted) - 3) + b"\0" + wanted


def belongs(signer, domain):
    return "." in signer and (signer == domain or domain.endswith("." + signer) or signer.endswith("." + domain))


def holds(fields, body, line, domain, ask):
    text = line.partition(b":")[2]
    about = tags(text.decode("ascii", "replace"))
    signer, names = about.get("d", "").lower(), [name.lower().encode() for name in about.get("h", "").split(":")]
    if about.get("v") != "1" or about.get("a", "").lower() != "rsa-sha256" or "l" in about or not belongs(signer, domain) or b"from" not in names or about.get("x", "").isdigit() and int(about["x"]) < time.time():
        return False
    head_way, _, body_way = about.get("c", "simple/simple").lower().partition("/")
    if base64.b64decode(about["bh"]) != hashlib.sha256(plain_body(body, body_way == "relaxed")).digest():
        return False
    left, parts = list(fields), []
    for name in names:
        found = next((place for place in range(len(left) - 1, -1, -1) if left[place][0] == name), None)
        if found is not None:
            parts.append(plain_head(left.pop(found)[1], head_way == "relaxed") + b"\r\n")
    bare = line.partition(b":")[0] + b":" + re.sub(rb"((?:^|;)\s*b\s*=)[^;]*", rb"\1", text)
    content = b"".join(parts) + plain_head(bare, head_way == "relaxed")
    for record in ask(f"{about.get('s', '')}._domainkey.{signer}"):
        known = tags(record)
        if known.get("p") and known.get("k", "rsa") == "rsa" and known.get("v", "DKIM1") == "DKIM1" and signed(content, base64.b64decode(about["b"]), base64.b64decode(known["p"])):
            return True
    return False


def proven(raw, address, ask=lookup):
    fields, body = split(re.sub(rb"\r?\n", b"\r\n", raw))
    senders = [line for name, line in fields if name == b"from"]
    domain = address.rpartition("@")[2].lower()
    if len(senders) != 1 or not domain or len(email.utils.getaddresses([senders[0].partition(b":")[2].decode("utf-8", "replace")])) != 1:
        return False
    for name, line in fields:
        if name == b"dkim-signature":
            try:
                if holds(fields, body, line, domain, ask):
                    return True
            except (ValueError, KeyError, IndexError, OverflowError):
                continue
    return False
