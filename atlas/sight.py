import re
import time

from .bus import bus

SCREEN = ("screen", "desktop")


def tell(run, place):
    before, run.place = run.place, place
    kinds = [item["kind"] if item else "" for item in (before, place)]
    bus.emit("place", chat_id=run.chat_id, bot_id=run.bot["id"], place=place, moved=kinds[0] != kinds[1])


def mark(run, kind, **facts):
    if hasattr(run, "place"):
        before = run.place if run.place and run.place["kind"] == kind else {}
        tell(run, {"name": "", "address": "", "picture": "", "whole": False, "live": False, **before, **facts, "kind": kind, "at": time.time()})


def away(run, group=""):
    if getattr(run, "place", None) and group not in (*SCREEN, "browser", "accounts"):
        tell(run, None)


def window(text):
    found = re.search(r"^Elements of (.+):$", text, re.M) or re.search(r"\A(.+?) (?:is in front|now takes )", text)
    return found[1][:200] if found else ""


def screen(run, result, live=False):
    pictures = result.get("images") or [] if isinstance(result, dict) else []
    name = "" if pictures else window(str(result))
    mark(run, "screen", name=name, picture=pictures[-1] if pictures else "", whole=bool(pictures), live=live)


def unlive(run):
    if getattr(run, "place", None) and run.place["live"]:
        tell(run, {**run.place, "live": False})
