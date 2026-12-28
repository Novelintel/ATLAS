import io
import posixpath
import re
import threading
import zipfile
from xml.etree import ElementTree

from .package import KINDS, OFFICE, clean, store

RELATIONS = "http://schemas.openxmlformats.org/package/2006/relationships"
TYPES = "http://schemas.openxmlformats.org/package/2006/content-types"
XML = "http://www.w3.org/XML/1998/namespace"
LOCK = threading.Lock()


def local(node):
    return node.tag.rsplit("}", 1)[-1] if isinstance(node.tag, str) else ""


def space(node):
    return node.tag[1:].split("}")[0] if isinstance(node.tag, str) and node.tag.startswith("{") else ""


def near(node, *names):
    for name in names:
        node = next((inner for inner in node if local(inner) == name), None)
        if node is None:
            return None
    return node


def each(node, *names):
    found = near(node, *names)
    return [] if found is None else list(found)


class Opened:
    def __init__(self, path):
        self.path, self.parts, self.trees, self.spaces = path, {}, {}, {}
        try:
            with zipfile.ZipFile(path) as box:
                if sum(item.file_size for item in box.infolist()) > 600 << 20:
                    raise ValueError("This document is too large to change")
                for item in box.infolist():
                    if item.flag_bits & 1:
                        raise ValueError("This document has a password")
                    self.parts[item.filename] = box.read(item)
        except zipfile.BadZipFile as error:
            raise ValueError("This document is damaged or has a password") from error
        if "[Content_Types].xml" not in self.parts:
            raise ValueError("This is not a Word, Excel or PowerPoint file")

    def tree(self, name):
        if name not in self.trees:
            data = self.parts[name]
            if len(data) > 120 << 20:
                raise ValueError("This document is too large to change")
            if b"<!ENTITY" in data[:4000]:
                raise ValueError("This document contains unsafe content")
            start = re.search(rb"<[A-Za-z][^>]*>", data, re.S)
            self.spaces[name] = {prefix.decode(): uri.decode() for prefix, uri in re.findall(rb"xmlns:([\w.-]+)\s*=\s*[\"']([^\"']+)[\"']", start.group() if start else b"")}
            main = re.search(rb"\sxmlns\s*=\s*[\"']([^\"']+)[\"']", start.group() if start else b"")
            self.spaces[name][""] = main.group(1).decode() if main else ""
            self.trees[name] = ElementTree.fromstring(data)
        return self.trees[name]

    def written(self, name):
        root, spaces = self.trees[name], dict(self.spaces[name])
        plain = spaces.pop("", "")
        with LOCK:
            for prefix, uri in spaces.items():
                if not re.fullmatch(r"ns\d+", prefix):
                    ElementTree.register_namespace(prefix, uri)
            text = clean(ElementTree.tostring(root, encoding="unicode"))
        head = re.match(r"<[^>]*>", text, re.S).group()
        fresh = head
        if plain:
            known = re.search(rf'\sxmlns:([\w.-]+)="{re.escape(plain)}"', head)
            if known:
                prefix = known.group(1)
                text = re.sub(rf"(</?){re.escape(prefix)}:", r"\1", text)
                head = re.match(r"<[^>]*>", text, re.S).group()
                fresh = head.replace(f'xmlns:{prefix}="', 'xmlns="') if not re.search(rf"\s{re.escape(prefix)}:\w", text) else head[:-1].rstrip("/") + f' xmlns="{plain}"' + ("/>" if head.endswith("/>") else ">")
        missing = "".join(f' xmlns:{prefix}="{uri}"' for prefix, uri in spaces.items() if f"xmlns:{prefix}=" not in fresh)
        if missing:
            fresh = fresh[:-2] + missing + "/>" if fresh.endswith("/>") else fresh[:-1] + missing + ">"
        return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' + fresh + text[len(head):]).encode("utf-8")

    def relations(self, source):
        folder, name = posixpath.split(source)
        path = posixpath.join(folder, "_rels", name + ".rels")
        if path not in self.parts:
            self.parts[path] = f'<Relationships xmlns="{RELATIONS}"/>'.encode()
        return self.tree(path)

    def target(self, source, link):
        for item in self.relations(source):
            if item.get("Id") == link and item.get("TargetMode") != "External":
                return self.resolve(source, item.get("Target"))
        return None

    def resolve(self, source, target):
        return target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join(posixpath.dirname(source), target))

    def linked(self, source, kind):
        return [self.resolve(source, item.get("Target")) for item in self.relations(source) if item.get("Type", "").endswith("/" + kind) and item.get("TargetMode") != "External"]

    def link(self, source, kind, target, outside=False):
        rows = self.relations(source)
        address = target if outside else posixpath.relpath(target, posixpath.dirname(source))
        kind = kind if "://" in kind else f"{OFFICE}/{kind}"
        for item in rows:
            if (item.get("Type"), item.get("Target")) == (kind, address):
                return item.get("Id")
        taken, count = {item.get("Id") for item in rows}, len(rows) + 1
        while f"rId{count}" in taken:
            count += 1
        ElementTree.SubElement(rows, f"{{{RELATIONS}}}Relationship", {"Id": f"rId{count}", "Type": kind, "Target": address, **({"TargetMode": "External"} if outside else {})})
        return f"rId{count}"

    def free(self, pattern):
        count = 1
        while pattern.format(count) in self.parts:
            count += 1
        return pattern.format(count)

    def add(self, name, data, kind=""):
        self.parts[name] = data if isinstance(data, bytes) else ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' + data).encode("utf-8")
        types, ending = self.tree("[Content_Types].xml"), name.rsplit(".", 1)[-1].lower()
        if kind:
            ElementTree.SubElement(types, f"{{{TYPES}}}Override", {"PartName": "/" + name, "ContentType": kind})
        elif ending in KINDS and not any(local(item) == "Default" and item.get("Extension", "").lower() == ending for item in types):
            types.insert(0, ElementTree.Element(f"{{{TYPES}}}Default", {"Extension": ending, "ContentType": KINDS[ending]}))
        return name

    def drop(self, name):
        folder, short = posixpath.split(name)
        for path in (name, posixpath.join(folder, "_rels", short + ".rels")):
            self.parts.pop(path, None)
            self.trees.pop(path, None)
        types = self.tree("[Content_Types].xml")
        for item in list(types):
            if item.get("PartName") == "/" + name:
                types.remove(item)

    def unlink(self, source, target):
        rows = self.relations(source)
        for item in list(rows):
            if item.get("TargetMode") != "External" and self.resolve(source, item.get("Target", "")) == target:
                rows.remove(item)

    def main(self):
        return next(iter(self.linked("", "officeDocument")), "")

    def packed(self):
        for name in self.trees:
            if name in self.parts:
                self.parts[name] = self.written(name)
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as box:
            for name in sorted(self.parts, key=lambda name: name != "[Content_Types].xml"):
                box.writestr(name, self.parts[name])
        return output.getvalue()

    def save(self, path=None):
        return store(path or self.path, self.packed())
