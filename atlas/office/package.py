import io
import os
import posixpath
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape as _escape

HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
KINDS = {"png": "image/png", "jpeg": "image/jpeg", "jpg": "image/jpeg", "gif": "image/gif", "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "rels": "application/vnd.openxmlformats-package.relationships+xml", "xml": "application/xml"}


def clean(text):
    return "".join(char for char in str(text) if char in "\t\n" or ord(char) >= 32 and not 0xD800 <= ord(char) <= 0xDFFF and ord(char) not in (0xFFFE, 0xFFFF))


def escape(text):
    return _escape(clean(text), {'"': "&quot;"})


def store(path, data):
    target = Path(os.path.realpath(path))
    fresh = target.with_name(target.name + ".atlas-part")
    fresh.write_bytes(data)
    if target.exists():
        os.chmod(fresh, target.stat().st_mode & 0o777)
    os.replace(fresh, target)
    return path


class Package:
    def __init__(self):
        self.parts, self.kinds, self.links = {}, {}, {}

    def add(self, name, data, kind=""):
        self.parts[name] = data if isinstance(data, bytes) else (HEAD + data).encode("utf-8")
        if kind:
            self.kinds[name] = kind
        return name

    def link(self, source, kind, target, outside=False):
        known = self.links.setdefault(source, [])
        entry = (kind if "://" in kind else f"{OFFICE}/{kind}", target if outside or not source else posixpath.relpath(target, posixpath.dirname(source)), outside)
        if entry not in known:
            known.append(entry)
        return f"rId{known.index(entry) + 1}"

    def about(self, main, title=""):
        self.link("", "officeDocument", main)
        self.link("", "http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties", self.add("docProps/core.xml", f'<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>{escape(title)}</dc:title></cp:coreProperties>', "application/vnd.openxmlformats-package.core-properties+xml"))
        self.link("", "extended-properties", self.add("docProps/app.xml", '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"><Application>ATLAS</Application></Properties>', "application/vnd.openxmlformats-officedocument.extended-properties+xml"))

    def packed(self):
        endings = {name.rsplit(".", 1)[-1].lower() for name in self.parts} | {"rels", "xml"}
        types = "".join(f'<Default Extension="{ending}" ContentType="{KINDS[ending]}"/>' for ending in sorted(endings) if ending in KINDS)
        types += "".join(f'<Override PartName="/{name}" ContentType="{kind}"/>' for name, kind in self.kinds.items())
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as box:
            box.writestr("[Content_Types].xml", f'{HEAD}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">{types}</Types>')
            for source, links in self.links.items():
                folder, name = posixpath.split(source)
                rows = "".join(f'<Relationship Id="rId{place}" Type="{kind}" Target="{escape(target)}"{" TargetMode=" + chr(34) + "External" + chr(34) if outside else ""}/>' for place, (kind, target, outside) in enumerate(links, 1))
                box.writestr(posixpath.join(folder, "_rels", name + ".rels"), f'{HEAD}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{rows}</Relationships>')
            for name, data in self.parts.items():
                box.writestr(name, data)
        return output.getvalue()

    def save(self, path):
        return store(path, self.packed())
