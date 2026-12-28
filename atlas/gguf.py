import re
import struct
import urllib.request

SIMPLE = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f", 7: "<?", 10: "<Q", 11: "<q", 12: "<d"}


class Local:
    def __init__(self, path):
        self.handle = open(path, "rb")

    def read(self, size):
        data = self.handle.read(size)
        if len(data) < size:
            raise EOFError("Unexpected end of model file")
        return data

    def position_total(self):
        return self.handle.tell()

    def length(self):
        return self.handle.seek(0, 2)

    def close(self):
        self.handle.close()


class Remote:
    def __init__(self, url, chunk=4 << 20, limit=80 << 20):
        self.url, self.chunk, self.limit = url, chunk, limit
        self.buffer, self.position, self.loaded, self.size = b"", 0, 0, 0

    def read(self, size):
        while len(self.buffer) - self.position < size:
            if self.loaded >= self.limit:
                raise EOFError("Model header is too large")
            request = urllib.request.Request(self.url, headers={"User-Agent": "ATLAS", "Range": f"bytes={self.loaded}-{self.loaded + self.chunk - 1}"})
            with urllib.request.urlopen(request, timeout=30) as response:
                block = response.read(self.chunk)
                self.size = int((response.headers.get("Content-Range") or "/0").rsplit("/", 1)[-1] or 0)
            if not block:
                raise EOFError("Unexpected end of model file")
            self.buffer = self.buffer[self.position:] + block
            self.position = 0
            self.loaded += len(block)
        data = self.buffer[self.position:self.position + size]
        self.position += size
        return data

    def position_total(self):
        return self.loaded - len(self.buffer) + self.position

    def length(self):
        return self.size

    def close(self):
        self.buffer = b""


class Reader:
    def __init__(self, source):
        self.source = source

    def one(self, code):
        layout = SIMPLE[code]
        return struct.unpack(layout, self.source.read(struct.calcsize(layout)))[0]

    def text(self):
        size = self.one(10)
        if size > 64 << 20:
            raise ValueError("Broken model header")
        return self.source.read(size).decode("utf-8", "replace")

    def value(self, code, keep):
        if code == 8:
            return self.text()
        if code == 9:
            inner, count = self.one(4), self.one(10)
            if inner in SIMPLE:
                layout = SIMPLE[inner]
                raw = self.source.read(struct.calcsize(layout) * count)
                return list(struct.unpack("<" + str(count) + layout[1], raw)) if keep or count <= 4096 else count
            kept = []
            for _ in range(count):
                item = self.value(inner, keep)
                if keep:
                    kept.append(item)
            return kept if keep else count
        return self.one(code)


def shards(path):
    match = re.match(r"(.+)-(\d{5})-of-(\d{5})\.gguf$", str(path))
    if not match:
        return [str(path)]
    return [f"{match.group(1)}-{number:05d}-of-{match.group(3)}.gguf" for number in range(1, int(match.group(3)) + 1)]


def inspect(location):
    meta, found = {}, []
    for part in shards(location):
        more, tensors = scan(part)
        meta = {**more, **meta}
        found.extend(tensors)
    return summarise(meta, found)


def scan(location, tensors=True, total=0):
    remote = str(location).startswith(("http://", "https://"))
    source = Remote(location) if remote else Local(location)
    try:
        reader = Reader(source)
        if source.read(4) != b"GGUF":
            raise ValueError("This is not a GGUF model file")
        reader.one(4)
        tensor_count, pair_count = reader.one(10), reader.one(10)
        meta = {}
        for _ in range(pair_count):
            key = reader.text()
            code = reader.one(4)
            meta[key] = reader.value(code, not key.startswith("tokenizer.ggml."))
        found = []
        if tensors:
            entries = []
            for _ in range(tensor_count):
                name = reader.text()
                shape = [reader.one(10) for _ in range(reader.one(4))]
                reader.one(4)
                entries.append((reader.one(10), name, shape))
            entries.sort()
            header = source.position_total()
            end = max(entries[-1][0] + 1, (total or source.length()) - header) if entries else 0
            for index, (offset, name, shape) in enumerate(entries):
                following = entries[index + 1][0] if index + 1 < len(entries) else end
                found.append((name, following - offset, shape))
        return meta, found
    finally:
        source.close()


def summarise(meta, tensors):
    arch = meta.get("general.architecture", "")

    def own(key, fallback=0):
        return meta.get(f"{arch}.{key}", fallback)

    layers = int(own("block_count", 0) or 0)
    heads = own("attention.head_count", 1)
    heads_kv = own("attention.head_count_kv", heads)
    first_heads = next((value for value in heads if value), 1) if isinstance(heads, list) else (heads or 1)
    width = int(own("embedding_length", 0) or 0)
    key_size = int(own("attention.key_length", 0) or width // max(1, first_heads))
    value_size = int(own("attention.value_length", 0) or key_size)
    per_layer = [0] * layers
    experts = [0] * layers
    outside = lookup = entry = 0
    has_output = any(name == "output.weight" for name, _, _ in tensors)
    for name, size, _ in tensors:
        match = re.match(r"blk\.(\d+)\.(.+)", name)
        if match and int(match.group(1)) < layers:
            index, rest = int(match.group(1)), match.group(2)
            per_layer[index] += size
            if "_exps" in rest:
                experts[index] += size
        elif size > 4 << 30 or name.startswith("per_layer_token_embd"):
            lookup += size
        elif name == "token_embd.weight" and has_output:
            entry += size
        else:
            outside += size
    interval = int(own("full_attention_interval", 0) or 0)
    window = own("attention.sliding_window", 0)
    window = int(window) if isinstance(window, (int, float)) else 0
    pattern = own("attention.sliding_window_pattern", None)
    cells = sliding = 0
    for index in range(layers):
        if interval > 1 and (index + 1) % interval:
            continue
        count = heads_kv[index] if isinstance(heads_kv, list) and index < len(heads_kv) else heads_kv
        amount = int((count if isinstance(count, (int, float)) else 0) or 0) * (key_size + value_size)
        if isinstance(pattern, list) and index < len(pattern):
            slides = bool(pattern[index])
        elif isinstance(pattern, int) and pattern > 1:
            slides = bool((index + 1) % pattern)
        else:
            slides = False
        if window and slides:
            sliding += amount
        else:
            cells += amount
    template = meta.get("tokenizer.chat_template", "")
    template = template if isinstance(template, str) else ""
    return {
        "arch": arch, "name": meta.get("general.name", ""), "layers": layers, "context": int(own("context_length", 0) or 0),
        "cells": cells, "sliding": sliding, "window": window, "width": width, "per_layer": per_layer, "experts": experts,
        "outside": outside, "lookup": lookup, "entry": entry,
        "moe": bool(own("expert_count", 0)), "active": int(own("expert_used_count", 0) or 0) / max(1, int(own("expert_count", 0) or 0)), "tools": "tools" in template,
        "thinking": any(mark in template for mark in ("enable_thinking", "<think>", "reasoning_effort", "thinking")),
        "size": sum(per_layer) + outside + lookup + entry, "kind": meta.get("general.type", "model"),
    }
