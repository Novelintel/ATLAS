import re
import time

from . import bots, brain, permissions
from .library import fold, library, stem
from .log import trace
from .store import settings, store

READS = {
    "chats": ("Chats", "Find something you talked about, or sum it up"),
    "notes": ("Second Brain", "What your bots remember about you and their work"),
    "bots": ("Bots and routines", "Their settings, permissions, connected apps and routines. Never passwords or keys"),
    "tasks": ("Tasks", "What is running, what is done and why something failed"),
    "files": ("Your files", "The text of files in the folders you chose under Settings, Your files"),
}
SIZES = {"chats": 3600, "notes": 2600, "bots": 2200, "tasks": 1800, "files": 3000}
SAID = set("""a about an and any are as at be been bot bots by can chat chats conversation could day did do does file files find for from had has have help how i in is it its last let list look me message messages my
note notes of on or our please question remember said saved say search show sum summarise summarize talk talked task tasks tell that the their them there they thing things this to today told up was we were what when where which who why with write wrote yesterday you your
der die das ein eine und ist was wie wo wann wer mit von für mein meine ich du mir mich über hat habe haben war zeig finde sag worüber woruber geredet gesprochen gestern heute letzte letzten letzter dem den im in zu""".split())


def allowed():
    kept = settings.get("support_reads") or []
    return [key for key in READS if key in kept]


def allow(key, on):
    if key not in READS:
        raise ValueError("This does not exist")
    settings.set("support_reads", [item for item in READS if (item in allowed() if item != key else on)])


def keys(text):
    return list(dict.fromkeys(stem(word) for word in re.findall(r"[^\W_]+", fold(text)) if len(word) > 1 and word not in SAID))[:12]


def likes(text):
    return list(dict.fromkeys("%" + (re.sub(r"[^\x00-\x7f]", "_", word) if not word.isascii() else stem(word)) + "%" for word in re.findall(r"[^\W_]+", text.lower()) if len(word) > 1 and fold(word) not in SAID and word not in SAID))[:12]


def day(moment):
    return time.strftime("%d %b %Y %H:%M", time.localtime(moment or 0))


def part(text, wanted, size):
    text = re.sub(r"\s+", " ", str(text)).strip()
    if len(text) <= size:
        return text
    low = text.lower()
    spot = min((place for place in (low.find(word) for word in wanted) if place >= 0), default=0)
    start = max(0, min(spot - size // 4, len(text) - size))
    return ("… " if start else "") + text[start:start + size] + (" …" if start + size < len(text) else "")


def owner(bot_id):
    return (store.get("bots", bot_id) or {}).get("name") or (f"the group {store.get('teams', bot_id)['name']}" if store.get("teams", bot_id) else "a deleted bot")


def chats(wanted, text):
    listed = store.all("chats", order="updated desc", limit=12)
    lines, links = ["Latest chats:"] + [f'- "{chat["title"]}" with {owner(chat["bot_id"])}, {day(chat["updated"])}' for chat in listed], []
    last = next(iter(store.all("messages", "role='user' and coalesce(json_extract(data,'$.hidden'),0)=0 and chat_id in (select id from chats)", order="created desc", limit=1)), None)
    if last:
        home = store.get("chats", last["chat_id"])
        lines.append(f'The last message the user wrote to a bot: "{part(last["content"], wanted, 300)}", in "{home["title"]}" with {owner(home["bot_id"])}, {day(last["created"])}')
    crowd = [bot for bot in bots.listing() if stem(fold(bot["name"])) in wanted]
    names = {f"%{stem(bot['name'].lower())}%" for bot in crowd}
    late = []
    rows, forms = [], [form for form in likes(text) if form not in names]
    if crowd or not forms:
        recent = [chat for chat in store.all("chats", order="updated desc", limit=200) if not crowd or any(chat["bot_id"] == bot["id"] for bot in crowd)][:4]
        lines.append(f"\nLatest messages with {' and '.join(bot['name'] for bot in crowd) or 'the bots'}:")
        for chat in recent:
            said = [row for row in store.all("messages", "chat_id=? and role in ('user','assistant') and json_extract(data,'$.content')!='' and coalesce(json_extract(data,'$.hidden'),0)=0", (chat["id"],), order="seq desc", limit=4)][::-1]
            lines += [f'- "{chat["title"]}", {day(row.get("created"))}, {"the user" if row["role"] == "user" else owner(row.get("who") or chat["bot_id"])}: {part(row["content"], wanted, 260)}' for row in said]
        late = [{"name": chat["title"], "icon": "chat", "go": f"chat/{chat['id']}"} for chat in recent[:2]] if crowd else []
    if forms:
        test = " or ".join(["json_extract(messages.data,'$.content') like ? or chats.title like ?"] * len(forms))
        with store.lock:
            rows = store.db.execute(f"select messages.id, messages.chat_id, messages.seq, messages.role, messages.created, json_extract(messages.data,'$.content'), chats.title, chats.bot_id, json_extract(messages.data,'$.who') from messages join chats on chats.id=messages.chat_id where messages.role in ('user','assistant') and coalesce(json_extract(messages.data,'$.hidden'),0)=0 and ({test}) order by messages.created desc limit 600", [form for form in forms for _ in "ab"]).fetchall()
    rated = []
    for row in rows:
        said, named = fold(row[5] or ""), fold(row[6] or "")
        if said:
            rated.append((sum((word in said) + 0.6 * (word in named) for word in wanted), row[4] or 0, row))
    rated.sort(key=lambda item: (-item[0], -item[1]))
    best, count, picked = rated[0][0] if rated else 0, {}, []
    for score, _, row in rated:
        if score >= best * 0.6 and count.get(row[1], 0) < 3 and len(picked) < 7:
            count[row[1]] = count.get(row[1], 0) + 1
            picked.append((score, row))
    if picked:
        lines.append("\nMessages that fit the question:")
    for score, row in picked:
        who = "the user" if row[3] == "user" else owner(row[8] or row[7])
        lines.append(f'- Chat "{row[6]}" with {owner(row[7])}, {day(row[4])}, {who} wrote: {part(row[5], wanted, 480)}')
        if row[3] == "user":
            after = next(iter(store.all("messages", "chat_id=? and seq>? and role='assistant' and json_extract(data,'$.content')!=''", (row[1], row[2]), order="seq", limit=1)), None)
            if after:
                lines.append(f"  {owner(after.get('who') or row[7])} answered: {part(after['content'], wanted, 320)}")
        if score >= len(forms) * 0.4 and not any(link["go"] == f"chat/{row[1]}" for link in links):
            links.append({"name": row[6], "icon": "chat", "go": f"chat/{row[1]}"})
    return lines, (links or late)[:3]


def notes(wanted, text):
    homes = [("brain", "all bots share it", brain.shared())] + [(f"bot/{bot['id']}/brain", bot["name"], brain.of_bot(bot["id"])) for bot in bots.listing()] + [(f"group/{team['id']}/brain", f"the group {team['name']}", brain.of_team(team)) for team in store.all("teams")]
    lines, links, rated, about = [], [], [], []
    for go, name, home in homes:
        all_notes = home.notes()
        if all_notes:
            lines.append(f"- {'Shared Second Brain' if go == 'brain' else 'Second Brain of ' + name}: {len(all_notes)} notes")
        rated += [(note["score"], go, name, note) for note in home.search(text, 5, notes=all_notes)] if wanted else []
        about += [f"- {name} knows about the user: {note['title']}: {part(note['body'], (), 160)}" for note in all_notes if note["section"] == "About you"][:5]
    rated.sort(key=lambda item: -item[0])
    rated = [item for item in rated[:6] if item[0] > rated[0][0] * 0.35]
    lines += ["\nNotes that fit the question:"] if rated else []
    for _, go, name, note in rated:
        lines.append(f'- "{note["title"]}" ({note["section"]}, {name}, {day(note["updated"])}): {part(note["body"], wanted, 480)}')
        if note["section"] != "About me":
            links.append({"name": note["title"], "icon": "brain", "go": go})
    return lines + ([""] + about[:12] if len(rated) < 3 else []), links[:3]


def crew(wanted, text):
    lines, links = [], []
    models = {model["id"]: model["name"] for model in store.all("models")}
    for bot in bots.listing()[:12]:
        rights = {}
        for group, value in (bot.get("permissions") or {}).items():
            rights.setdefault({"allow": "alone", "ask": "asks first", "off": "off"}.get(value, str(value)), []).append(permissions.NAMES.get(group, group))
        plans = store.all("routines", "bot_id=?", (bot["id"],))
        named = lambda kind: ", ".join(str(item.get("name") or item.get("kind") or "") for item in bot.get(kind) or [])[:200]
        lines.append(f"- {bot['name']}: {part(bot.get('bio') or 'no bio', (), 120)}. Model: {models.get(bot.get('model'), 'the default model')}. " + ". ".join(
            [f"Permissions, {word}: {', '.join(names)}" for word, names in rights.items()] + [f"{word}: {named(kind)}" for word, kind in (("Apps", "apps"), ("Messaging", "channels"), ("Accounts", "accounts")) if bot.get(kind)]
            + [f"Routine {item['title']!r}: {item['text']}{', next ' + day(item['next_run']) if item.get('enabled') and item.get('next_run') else ', paused'}" for item in plans[:8]]))
        if stem(fold(bot["name"])) in wanted:
            links.append({"name": bot["name"], "icon": "user", "go": f"bot/{bot['id']}/about"})
    lines += [f"- Group {team['name']}: {', '.join(owner(bot_id) for bot_id in team['members']) or 'no bots'}" for team in store.all("teams")]
    return lines, links[:3]


def work(wanted, text):
    found = store.all("tasks", order="updated desc", limit=12)
    lines = [f'- "{task["title"]}" by {owner(task["bot_id"])}, {task["state"]}, {day(task["updated"])}{". Reason: " + part(task["reason"], (), 220) if task.get("reason") else ""}{". Now: " + part(task["activity"], (), 80) if task["state"] == "running" and task.get("activity") else ""}' for task in found] or ["There are no tasks."]
    return lines, [{"name": "Tasks", "icon": "tasks", "go": "tasks"}] if any(word in fold(task["title"]) for task in found for word in wanted) else []


def papers(wanted, text):
    if not library.folders():
        return ["The user chose no folders yet. That is done under Settings, Your files."], []
    found = library.search(text, most=5, size=2800) if wanted else []
    lines = [f"- {item['name']}{', ' + str(item['place']) if item['place'] else ''}: {part(item['text'], (), 900)}" for item in found] or ["No file fits the question."]
    links = {item["path"]: {"name": item["name"], "icon": "file", "open": item["path"]} for item in found}
    return lines, list(links.values())[:3]


WAYS = {"chats": chats, "notes": notes, "bots": crew, "tasks": work, "files": papers}


def gather(text, before="", share=1.0):
    if not keys(text):
        text = before
    wanted = keys(text)
    blocks, links = [], []
    for key in allowed():
        try:
            lines, found = WAYS[key](wanted, text)
        except Exception:
            trace(f"support {key}")
            continue
        blocks.append(f"### {READS[key][0]}\n" + "\n".join(lines)[:int(SIZES[key] * share)])
        links += found
    return "\n\n".join(blocks), links[:6]
