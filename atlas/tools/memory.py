from pathlib import Path

from .. import brain
from ..permissions import require
from ..store import store
from . import choice, tool
from .files import locate, sensitive


def own_sections(run):
    return [name for name in run.brain.all_sections() if name not in run.brain.sections] if run else []


@tool("remember", "Save something important in your Second Brain so you still know it in future chats. Use it when you learn facts about your user, a useful skill, knowledge or a lesson from a mistake.", {
    "section": lambda run: choice("Where it belongs. About you is everything about your user, About me is only about yourself, the assistant", "About me", "About you", "Skills", "Knowledge", "Lessons", "Tasks", *own_sections(run)), "title": "Short title. An existing title is replaced", "content": "What to remember, complete and clear",
}, None, lambda a: f"remembering {a.get('title', '')}")
def remember(run, section, title, content):
    kept = run.brain.find(title, run.brain.section(section))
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
        for note in layer.search(query, 6):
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


@tool("forget", "Delete a note from your Second Brain.", {"title": "Exact title"}, None, lambda a: f"forgetting {a.get('title', '')}")
def forget(run, title):
    for layer in run.brain.layers():
        note = layer.find(title)
        if note:
            layer.delete(note["id"])
            return f"Deleted {title}"
    raise ValueError("There is no note with this title")


@tool("share_skill", "Add a general skill, tip or lesson to the shared Second Brain so that all bots can use it. Never include names, addresses, private folders or anything about your user or yourself.", {
    "section": choice("Kind", "Skills", "Tips", "Lessons", "Knowledge"), "title": "Short title", "content": "Step by step and impersonal",
}, None, lambda a: f"sharing the skill {a.get('title', '')}")
def share_skill(run, section, title, content):
    brain.share(section, title, content)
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
