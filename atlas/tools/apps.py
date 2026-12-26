import json

from .. import connectors
from ..permissions import require
from ..store import store
from . import tool


def linked(run):
    return bool((store.get("bots", run.bot["id"]) or {}).get("apps"))


@tool("app_info", "List what a connected app can do.", {"app": "Name or id"}, None, lambda a: f"looking at {a.get('app', 'an app')}", linked)
def app_info(run, app):
    return connectors.describe(store.get("bots", run.bot["id"]), app)


@tool("app_action", "Use a connected app.", {"app": "Name or id", "action": "Name of the action", "params?": {"type": "object", "description": "Values for the action", "additionalProperties": True}}, "apps", lambda a: f"using {a.get('app', 'an app')}", linked)
def app_action(run, app, action, params=None):
    bot = store.get("bots", run.bot["id"])
    link, kind = connectors.find(bot, app)
    if isinstance(params, str):
        params = json.loads(params)
    known = next((item for item in kind["actions"] if item["name"] == action), None)
    if known and known["write"]:
        require(run, "apps", f"{link['name']}: {known['about']}", json.dumps(params or {}, ensure_ascii=False, indent=1), money=known["money"])
    answer = connectors.act(bot, app, action, params)
    text = answer if isinstance(answer, str) else json.dumps(answer, ensure_ascii=False)
    return text if len(text) < 14000 else text[:14000] + " … [shortened, ask for less]"
