import re
from pathlib import Path

from .. import brain, past, skills
from ..paths import sensitive
from ..permissions import require
from ..store import store
from . import choice, number, space, tool
from .files import locate, short


def own_sections(run):
    return [name for name in run.brain.all_sections() if name not in run.brain.sections] if run else []


@tool("remember", "Save something important in your Second Brain so you still know it in future chats. Use it when you learn facts about your user, a useful skill, knowledge or a lesson from a mistake.", {
    "section": lambda run: choice("Where it belongs. About you is everything about your user, About me is only about yourself, the assistant", "About me", "About you", "Skills", "Knowledge", "Lessons", "Tasks", *own_sections(run)), "title": "Short title. An existing title is replaced", "content": "What to remember, complete and clear",
}, None, lambda a: f"remembering {a.get('title', '')}")
def remember(run, section, title, content):
    section = run.brain.section(section)
    kept = run.brain.find(title, section)
    if kept and len(kept["body"]) > len(content) * 2 and content not in kept["body"]:
        content = f"{kept['body']}\n- {content}"
    run.brain.save(section, title, content, by="bot")
    return f"Saved in Second Brain under {section}: {title}"


def sees(run):
    return bool((store.get("models", run.model) or {}).get("vision"))


@tool("remember_picture", "Keep a picture in your Second Brain so that you recognise what it shows later, for example the icon or window of an app, a logo, a device or a place. Without a path the newest picture of this chat is used. Cut out only the part that matters.", {
    "title": "What it shows, short", "content": "How to recognise it and what it is good for. Name people only if your user told you who they are", "path?": "Image file, leave it out for the newest picture in this chat",
    "left?": {"type": "number", "description": "Part to keep, 0 left to 1000 right"}, "top?": {"type": "number", "description": "0 top to 1000 bottom"}, "right?": {"type": "number", "description": "0 to 1000"}, "bottom?": {"type": "number", "description": "0 to 1000"},
}, None, lambda a: f"remembering how {a.get('title', 'it')} looks", sees)
def remember_picture(run, title, content, path="", left=0, top=0, right=1000, bottom=1000):
    if path:
        source = locate(run, path)
        require(run, "files_read", f"Look at {source.name}", forced=sensitive(source))
    else:
        source = next((image for row in reversed(store.messages(run.chat_id)) for image in reversed(row.get("images") or [])), None)
    if not source or not Path(source).is_file():
        raise ValueError("There is no picture in this chat")
    box = (left, top, right, bottom)
    run.brain.save("Pictures", title, content, by="bot", image=brain.shrink(source, box if box != (0, 0, 1000, 1000) else None)[0])
    return f"The picture is saved in your Second Brain: {title}"


@tool("recall", "Search your Second Brain and the shared Second Brain.", {"query": "What you are looking for"}, None, lambda a: f"looking up {a.get('query', '')}")
def recall(run, query):
    own, images = [], []
    for layer in run.brain.layers() + [brain.shared()]:
        found = layer.search(query, 6)
        layer.was_read(found[:4] if layer.key == "shared" else found, run.bot["id"])
        for note in found:
            if layer.key != "shared":
                own.append(note)
            if layer.picture(note) and sees(run) and len(images) < 3:
                images.append((note["title"], str(layer.picture(note))))
    common = brain.shared().search(query, 4)
    parts = [f"[{note['section']}] {note['title']}\n{note['body'][:1800]}" for note in own] + [f"[Shared {note['section']}] {note['title']}\n{note['body'][:1200]}" for note in common]
    if parts:
        text = "\n\n".join(parts)
        return {"text": text + "\n\nPictures shown in this order: " + ", ".join(title for title, _ in images), "images": [path for _, path in images]} if images else text
    return "Nothing found. Notes you have: " + ", ".join(note["title"] for layer in run.brain.layers() for note in layer.notes()[:60])


@tool("read_chats", "Read what was written in earlier chats, word for word: your other chats with your user, and everything that was written in your groups. Use it when they refer to something from an earlier chat and neither this chat nor your notes tell you enough. Without anything you get the list of chats.", {
    "query?": "A few words to search for", "chat?": "Title or id of one chat, to read it", "day?": "Only from this day: today, yesterday, a weekday or a date like 2026-01-31", "skip?": number("Leave out this many of the newest messages to read older ones", 0),
}, None, lambda a: "looking through earlier chats")
def read_chats(run, query="", chat="", day="", skip=0):
    return past.read(run, query, chat, day, skip, space(run, 5000, 16000, 0.3))


@tool("forget", "Delete a note from your Second Brain.", {"title": "Exact title"}, None, lambda a: f"forgetting {a.get('title', '')}")
def forget(run, title):
    for layer in run.brain.layers():
        note = layer.find(title) or layer.find(re.sub(r"^\[[^\]]*\]\s*", "", title))
        if note:
            layer.delete(note["id"])
            return f"Deleted {note['title']}"
    raise ValueError("There is no note with this title. Notes you have: " + ", ".join(note["title"] for layer in run.brain.layers() for note in layer.notes()[:60]))


@tool("use_skill", "Read the complete instructions of one of your skills. Do this before you start a job that one of them fits.", {"name": "Name of the skill from the list"}, None, lambda a: f"reading the skill {a.get('name', '')}", lambda run: bool(run and skills.known(run.brain)))
def use_skill(run, name):
    found = skills.find(run.brain, name)
    if not found:
        raise ValueError("There is no skill with this name. You have: " + ", ".join(note["title"] for _, note in skills.known(run.brain)[:60]))
    layer, note = found
    run.skills[note["title"]] = layer
    layer.was_read([note], run.bot["id"])
    return skills.read(layer, note)[:24000]


@tool("add_skill", "Get ready-made instructions for a kind of job (a skill, which is a folder with a SKILL.md) and keep them. Your user sees them first and decides.", {
    "source": "GitHub project, link to a folder or file there, other web address, or a file or folder on this computer", "name?": "Which one, if there are several",
}, "profile", lambda a: f"getting the skill {a.get('name') or a.get('source', '')}")
def add_skill(run, source, name=""):
    from .web import public
    if source.strip().startswith(("/", "~", ".")) or not source.strip().startswith("http") and locate(run, source).exists():
        target = locate(run, source)
        require(run, "files_read", f"Read {short(target)}", forced=sensitive(target))
        found, wanted = skills.gather(skills.folder(target), short(target)), None
    else:
        found, wanted = skills.fetch(source, public)
    kept = skills.keep(found, name or wanted)
    if len(kept["skills"]) > 1:
        return "There are several skills. Call add_skill again with the name of the right one:\n" + "\n".join(f"- {item['title']}: {item['about'][:200]}" for item in kept["skills"][:80])
    item = kept["skills"][0]
    parts = [item["about"], *(f"Careful: {text}." for text in item["warnings"]), "Files: " + ", ".join(file["name"] for file in item["files"][:30]) if item["files"] else "", item["text"]]
    require(run, "profile", f"Add the skill {item['title']} from {item['source']}", "\n\n".join(part for part in parts if part), forced=True)
    title = skills.add(kept["token"], item["number"], run.brain.key)
    return f"The skill {title} is saved. Read it with use_skill before you use it"


@tool("share_skill", "Add a general skill, tip or lesson to the shared Second Brain so that all bots can use it. Never include names, addresses, private folders or anything about your user or yourself.", {
    "section": choice("Kind", "Skills", "Tips", "Lessons", "Knowledge"), "title": "Short title", "content": "Step by step and impersonal",
}, None, lambda a: f"sharing the skill {a.get('title', '')}")
def share_skill(run, section, title, content):
    brain.share(section, title, content, run.bot["id"])
    return "Shared with all bots"


@tool("update_profile", "Change your own bio or persona when your user asks you to.", {"field": choice("What to change", "bio", "personality", "goals", "skills", "knowledge", "context", "style"), "text": "New text"}, "profile", lambda a: f"updating my {a.get('field', 'profile')}")
def update_profile(run, field, text):
    from .. import bots
    require(run, "profile", f"Change its {field}", text)
    bot = bots.get(run.bot["id"])
    if field == "bio":
        bots.update(bot["id"], {"bio": text})
    else:
        bots.update(bot["id"], {"persona": {**bot["persona"], field: text}})
    return f"Your {field} is updated"
