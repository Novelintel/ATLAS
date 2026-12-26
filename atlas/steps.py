import difflib
import re
import time
from pathlib import Path

from .log import trace
from .store import store

WATCHED = {"terminal", "browser", "desktop", "apps", "messages", "routines", "media", "tasks", "files_write"}
SENSITIVE = {"apps", "messages"}
FINAL = re.compile(
    r"\b(send|submit|post|publish|share|reply|comment|confirm|order|buy|pay|book|reserve|delete|remove|sign ?up|register|apply|create|save|upload|transfer|"
    r"senden|absenden|abschicken|veröffentlichen|bestätigen|bestellen|buchen|löschen|erstellen|speichern|enviar|publicar|confirmar|eliminar|envoyer|publier|confirmer|supprimer|invia|pubblica|conferma)\b|^Upload |^Press enter", re.I)


class Repeated(Exception):
    pass


def counts(group, summary, money=False):
    if money:
        return True
    if group not in WATCHED:
        return False
    if group in ("browser", "desktop"):
        return bool(FINAL.search(summary)) and not summary.startswith("Open ")
    if group == "files_write":
        return summary.startswith("Add to ")
    return True


def careful(step):
    return step["money"] or step["group"] in SENSITIVE or step["group"] in ("browser", "desktop")


def same(step, group, summary, detail):
    if step["group"] != group or step["summary"] != summary:
        return False
    if step["detail"] == detail:
        return True
    if group not in SENSITIVE or not detail:
        return False
    return difflib.SequenceMatcher(None, step["detail"][:2000], detail[:2000]).ratio() > 0.86


def begin(run, group, summary, detail="", money=False):
    if not run.task_id or not counts(group, summary, money):
        return
    detail = str(detail or "")[:4000]
    step = store.put("steps", {"task_id": run.task_id, "state": "begun", "group": group, "summary": summary, "detail": detail, "money": bool(money), "time": time.time(), "call_id": getattr(run, "call_id", "")})
    run.open_steps.append(step["id"])


def settle(run, state, result=""):
    waiting, run.open_steps = run.open_steps, []
    for key in waiting:
        try:
            step = store.change("steps", key, state=state, result=str(result)[:700])
            if step and state == "unsure":
                run.earlier.append(step)
        except Exception:
            trace("steps")


def attach(run, pid):
    for key in run.open_steps:
        store.change("steps", key, pid=pid, born=born(pid))


def born(pid):
    try:
        return Path(f"/proc/{int(pid)}/stat").read_text().rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError, ValueError):
        return ""


def still_running(step):
    return bool(step.get("pid") and step.get("born") and born(step["pid"]) == step["born"])


def load(task_id):
    found = store.all("steps", "task_id=?", (task_id,))
    for step in found:
        if step["state"] == "begun":
            step.update(store.change("steps", step["id"], state="unsure") or {})
    return [step for step in found if step["state"] in ("done", "unsure")]


def told(step):
    when = time.strftime("%H:%M", time.localtime(step["time"]))
    if step["state"] == "done":
        return f"This was already done at {when}, before the interruption, so it was not done again: {step['summary']}." + (f"\nResult from then: {step.get('result')}" if step.get("result") else "")
    if still_running(step):
        return f"This was started at {when} and is still running on the computer (process {step['pid']}), so it was not started again: {step['summary']}. Wait for it with: while kill -0 {step['pid']} 2>/dev/null; do sleep 2; done"
    return f"This was started at {when} and the interruption came in the middle, so it may have happened or not: {step['summary']}. It was not done again. Check the real state first."


def check(run, group, summary, detail="", money=False):
    if not run.earlier or not counts(group, summary, money):
        return False
    detail = str(detail or "")[:4000]
    step = next((step for step in run.earlier if same(step, group, summary, detail)), None)
    if not step:
        return False
    if not step.get("warned"):
        step["warned"] = True
        end = " If your check shows that it is missing, call it once more. Your user is asked first." if careful(step) else " If it really has to run again, call it once more."
        raise Repeated(told(step) + end)
    run.earlier.remove(step)
    return careful(step)


def summary(task_id):
    found = load(task_id)
    done = [step for step in found if step["state"] == "done"][-25:]
    unsure = [step for step in found if step["state"] == "unsure"][-8:]
    parts = []
    if done:
        parts.append("Already done, do not repeat:\n" + "\n".join(f"- {step['summary']}{': ' + ' '.join(step['detail'].split())[:90] if step['detail'] else ''}" for step in done))
    if unsure:
        parts.append("Interrupted in the middle, check whether it happened before you do anything:\n" + "\n".join(f"- {told(step)}" for step in unsure))
    return "\n\n".join(parts), found


def forget(task_id):
    store.delete("steps", "task_id=?", (task_id,))


def clean():
    store.delete("steps", "created<?", (time.time() - 30 * 86400,))
