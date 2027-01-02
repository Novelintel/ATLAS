import inspect
import json
import re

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


def space(run, least, most, share):
    from ..engine import engine
    return int(max(least, min(most, engine.limit(getattr(run, "model", "")) * share)))


def simple(text):
    return re.sub(r"[\W_]+", "", str(text)).lower()


def fitted(value, field):
    kind = field.get("type", "string")
    if kind == "string":
        value = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        return next((option for option in field.get("enum", ()) if value != option and simple(value) == simple(option)), value)
    if not isinstance(value, str):
        return int(value) if kind == "integer" and isinstance(value, float) and value.is_integer() else value
    text = value.strip()
    if kind == "boolean":
        return text.lower() in ("true", "yes", "on", "1")
    if kind in ("integer", "number"):
        if not re.fullmatch(r"[+-]?\d+(\.\d+)?", text):
            return value
        return int(float(text)) if float(text).is_integer() else float(text)
    if kind not in ("array", "object"):
        return value
    try:
        ready = json.loads(text)
    except ValueError:
        ready = None
    if kind == "object":
        return ready if isinstance(ready, dict) else value
    return ready if isinstance(ready, list) else [part.strip() for part in text.split(",") if part.strip()]


def shaped(values, schema):
    fields, needed = schema.get("properties") or {}, schema.get("required") or []
    known = lambda key: isinstance(fields.get(key), dict) and isinstance(fields[key].get("type"), str)
    return {key: fitted(value, fields[key]) if known(key) and value is not None else value for key, value in values.items() if value is not None or key in needed}


def call(item, run, args):
    accepted = inspect.signature(item.run).parameters
    known = {key.rstrip("?"): (field, not key.endswith("?")) for key, field in item.fields.items()}
    missing = [key for key, (_, needed) in known.items() if needed and (args.get(key) is None or args[key] == "" and accepted[key].default is inspect.Parameter.empty)]
    if missing:
        raise ValueError("Missing: " + ", ".join(missing))
    given = {}
    for key, value in args.items():
        if key not in accepted or key not in known or value is None:
            continue
        field, needed = known[key]
        options = field.get("enum") if isinstance(field, dict) else None
        field = field(run) if callable(field) else field
        field = field if isinstance(field, dict) else {}
        kind = field.get("type", "string")
        if value == "" and kind != "string":
            continue
        given[key] = fitted(value, field)
        if kind in ("integer", "number") and not isinstance(given[key], (int, float)):
            raise ValueError(f"{key} has to be a number")
        if options and given[key] not in options:
            if needed:
                raise ValueError(f"{key} has to be one of these: {', '.join(options)}")
            del given[key]
    return item.run(run, **given)


def steady(item):
    return not item.when and not any(callable(field) for field in item.fields.values())


def offered(run):
    from .. import permissions, trust
    from ..store import store
    bot = store.get("bots", run.bot["id"]) or run.bot
    found = []
    for item in REGISTRY.values():
        if item.group and permissions.rule(bot, item.group) == "deny":
            continue
        if item.when and not item.when(run):
            continue
        if getattr(run, "guest", None) and item.name in trust.ALONE:
            continue
        found.append(item)
    return sorted(found, key=steady, reverse=True)


def load():
    from . import apps, browsing, computer, files, library, media, memory, papers, terminal, web, work
    return apps, browsing, computer, files, library, media, memory, papers, terminal, web, work
