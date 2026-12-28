from ..library import library
from ..permissions import require
from ..store import settings
from . import tool
from .files import locate


@tool("search_library", "Search the text of your user's own files: papers, notes, contracts, invoices, spreadsheets, saved emails, code. It covers the folders they chose and is much faster than opening files one by one. It matches words, so give the important words plus others that could stand in the files instead, also in the language of the files.", {
    "query": "Words to look for, for example: rent contract notice period Kündigungsfrist Mietvertrag", "folder?": "Only search inside this folder",
}, "files_read", lambda a: f"searching your files for {a.get('query', '')}", lambda run: bool(settings.get("library")))
def search_library(run, query, folder=""):
    require(run, "files_read", f"Search your files for {query}")
    library.fresh()
    inside = str(locate(run, folder)) if folder else ""
    found = library.search(query, inside)
    note = " The files are still being read for the first time, so something may be missing." if library.reading() and library.now.get("total", 0) > 20 else ""
    if not found:
        return f"Nothing was found. Try other words, or words in another language.{note}"
    parts = [f"{item['name']} ({item['place']})\nFile: {item['path']}, more with read_file from line {item['line']}\n{item['text']}" for item in found]
    return {"text": "\n\n---\n\n".join(parts) + f"\n\n---\nName the file and the place you take something from, for example: ({found[0]['name']}, {found[0]['place']}). If the answer is not in here, search again with other words or say so.{note}", "sources": [{key: item[key] for key in ("path", "name", "place")} for item in found]}
