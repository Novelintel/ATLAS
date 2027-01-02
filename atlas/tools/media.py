from pathlib import Path

from .. import documents
from ..paths import sensitive
from ..permissions import require
from . import choice, number, tool
from .files import locate, short


def has(kind):
    def check(run):
        from .. import studio
        return bool(studio.active(kind))
    return check


@tool("generate_image", "Create a picture from a description, or change an existing picture.", {"prompt": "Detailed description in English", "shape?": choice("Format", "square", "wide", "tall"), "source?": "Path of a picture to change"}, "media", lambda a: "creating a picture", has("image"))
def generate_image(run, prompt, shape="square", source=""):
    from .. import studio
    require(run, "media", "Create a picture", prompt)
    start = str(locate(run, source)) if source else ""
    target = studio.create("image", prompt, run.cancel, shape, start, tell=lambda text: run.show("tool", f"creating a picture, {text}"))
    return {"text": f"Created {target}. Your user already sees it in the chat.", "files": [str(target)], "images": [str(target)]}


@tool("generate_video", "Create a short video clip from a description. Takes several minutes.", {"prompt": "Detailed description in English", "seconds?": number("Length", 1, 5), "shape?": choice("Format", "wide", "tall", "square")}, "media", lambda a: "creating a video", has("video"))
def generate_video(run, prompt, seconds=2, shape="wide"):
    from .. import studio
    require(run, "media", "Create a video", prompt)
    target = studio.create("video", prompt, run.cancel, shape, seconds=seconds, tell=lambda text: run.show("tool", f"creating a video, {text}"))
    return {"text": f"Created {target}. Your user already sees it in the chat.", "files": [str(target)]}


@tool("transcribe", "Turn a sound or video file into text.", {"path": "File path"}, "files_read", lambda a: f"listening to {Path(a.get('path', '')).name}")
def transcribe(run, path):
    from ..voice import voice
    target = locate(run, path)
    require(run, "files_read", f"Listen to {target.name}", forced=sensitive(target))
    if not target.is_file():
        raise ValueError("This is a folder. Give one file" if target.is_dir() else "This file does not exist")
    result = {"text": voice.transcribe_file(target) or "No speech was found"}
    if documents.is_film(target):
        result["images"] = voice.frames(target)
    return result


@tool("show_file", "Show a picture, video or file to your user in the chat.", {"path": "File path"}, "files_read", lambda a: f"showing {Path(a.get('path', '')).name}")
def show_file(run, path):
    target = locate(run, path)
    guest = getattr(run, "guest", None)
    require(run, "files_read", f"{'Send' if guest else 'Show'} {short(target)}", forced=sensitive(target) or bool(guest))
    if not target.is_file():
        raise ValueError("This is a folder. Give one file" if target.is_dir() else "This file does not exist")
    return {"text": f"{guest['name']} gets the file with your answer" if guest else "Your user sees the file now", "files": [str(target)]}
