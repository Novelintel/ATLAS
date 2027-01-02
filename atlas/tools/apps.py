import json

from .. import connectors, mcp, system
from ..paths import sensitive
from ..permissions import is_payment, require
from ..store import store, vault
from . import shaped, tool
from .files import locate, receive, short


def linked(run):
    return bool((store.get("bots", run.bot["id"]) or {}).get("apps"))


@tool("app_info", "List what a connected app can do.", {"app": "Name or id", "action?": "Name of one action to see all its fields"}, None, lambda a: f"looking at {a.get('app', 'an app')}", linked)
def app_info(run, app, action=""):
    return connectors.describe(store.get("bots", run.bot["id"]), app, action)


def use_server(run, link, action, params):
    values = vault.get(f"apps:{link['id']}") or {}
    item = mcp.tool_of(mcp.servers.get(link["id"], values), link, action)
    params = shaped(params, item.get("inputSchema") or {})
    detail = json.dumps(params, ensure_ascii=False, indent=1)
    money = is_payment(action.replace("_", " "), detail)
    if money or getattr(run, "guest", None) or not mcp.reads(item):
        require(run, "apps", f"{link['name']}: {action}", detail, money=money)
    text, images = mcp.act(link, values, action, params, run.cancel)
    text = text if len(text) < 14000 else text[:14000] + " … [shortened, ask for less]"
    return {"text": text, "images": images} if images else text


@tool("app_action", "Use a connected app.", {"app": "Name or id", "action": "Name of the action", "params?": {"type": "object", "description": "Values for the action", "additionalProperties": True}}, "apps", lambda a: f"using {a.get('app', 'an app')}", linked)
def app_action(run, app, action, params=None):
    bot = store.get("bots", run.bot["id"])
    link, kind = connectors.find(bot, app)
    if isinstance(params, str):
        params = json.loads(params)
    if kind["auth"] == "mcp":
        return use_server(run, link, action, params or {})
    known = next((item for item in kind["actions"] if item["name"] == action), None)
    guest = getattr(run, "guest", None)
    if guest and known and known["path"].endswith(":send") and any(name and name in str((params or {}).get("to")).lower() for name in (guest["id"].lower(), guest["name"].lower())):
        raise ValueError(f"{guest['name']} gets your answer by itself, together with the files you created in this chat. Do not send a mail. Just write your answer")
    if known and (known["write"] or guest):
        require(run, "apps", f"{link['name']}: {known['about']}", json.dumps(params or {}, ensure_ascii=False, indent=1), money=known["money"])
    if known and known["path"].endswith(":files"):
        target = locate(run, (params or {}).get("folder") or system.downloads())
        files = connectors.act(bot, app, action, params)
        require(run, "files_write", f"Save {', '.join(name for name, _ in files)} from {link['name']} in {short(target)}", forced=sensitive(target))
        return receive(run, files, target)
    answer = connectors.act(bot, app, action, params)
    text = answer if isinstance(answer, str) else json.dumps(answer, ensure_ascii=False)
    return text if len(text) < 14000 else text[:14000] + " … [shortened, ask for less]"
