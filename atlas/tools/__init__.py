import inspect
import json

REGISTRY = {}


class Tool:
    def __init__(self, name, about, fields, group, label, run, when):
        self.name, self.about, self.fields, self.group, self.label, self.run, self.when = name, about, fields, group, label, run, when

    def schema(self, run=None):
        properties, needed = {}, []
        for key, field in self.fields.items():
            optional = key.endswith("?")
            key = key.rstrip("?")
            if callable(field):
                field = field(run)
            if isinstance(field, str):
                field = {"type": "string", "description": field}
            properties[key] = field
            if not optional:
                needed.append(key)
        return {"type": "function", "function": {"name": self.name, "description": self.about, "parameters": {"type": "object", "properties": properties, "required": needed}}}


def tool(name, about, fields=None, group=None, label=None, when=None):
    def wrap(function):
        REGISTRY[name] = Tool(name, about, fields or {}, group, label or (lambda args: name.replace("_", " ")), function, when)
        return function
    return wrap


def number(about, low=None, high=None):
    field = {"type": "integer", "description": about}
    if low is not None:
        field["minimum"] = low
    if high is not None:
        field["maximum"] = high
    return field


def choice(about, *options):
    return {"type": "string", "description": about, "enum": list(options)}


def label(name, args):
    item = REGISTRY.get(name)
    if not item:
        return name.replace("_", " ")
    try:
        return item.label(args or {})
    except Exception:
        return name.replace("_", " ")


def read_arguments(text):
    if not text or not text.strip():
        return {}
    try:
        value = json.loads(text)
    except ValueError:
        value = json.loads(text, strict=False)
    if not isinstance(value, dict):
        raise ValueError("The arguments must be an object")
    return value


def call(item, run, args):
    accepted = inspect.signature(item.run).parameters
    known = {key.rstrip("?"): not key.endswith("?") for key in item.fields}
    missing = [key for key, needed in known.items() if needed and args.get(key) in (None, "")]
    if missing:
        raise ValueError("Missing: " + ", ".join(missing))
    return item.run(run, **{key: value for key, value in args.items() if key in accepted and key in known})


def offered(run):
    from .. import permissions
    from ..store import store
    bot = store.get("bots", run.bot["id"]) or run.bot
    found = []
    for item in REGISTRY.values():
        if item.group and permissions.rule(bot, item.group) == "deny":
            continue
        if item.when and not item.when(run):
            continue
        found.append(item)
    return found


def load():
    from . import apps, browsing, computer, files, media, memory, terminal, web, work
    return apps, browsing, computer, files, media, memory, terminal, web, work
