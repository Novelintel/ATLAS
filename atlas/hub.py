import hashlib
import json
import math
import os
import re
import shutil
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import gguf, net, online, paths, planner, runtime
from .bus import bus
from .hardware import hardware
from .jobs import jobs
from .log import trace
from .store import loads, settings, store, vault

API = "https://huggingface.co/api/models"
EXPAND = "".join(f"&expand[]={name}" for name in ("gguf", "downloads", "likes", "createdAt", "pipeline_tag", "gated"))
TRUSTED = {"unsloth", "bartowski", "ggml-org", "lmstudio-community", "qwen", "google", "nvidia", "meta-models", "mistralai", "microsoft", "ibm-granite", "ornith-ai", "nanbeige", "liquidai", "openai", "zai-org", "deepseek-ai", "tencent", "huggingfacetb"}
AVOID = re.compile(r"uncensor|ablit|heretic|obliterat|unbound|aggressive|nsfw|roleplay|draft|dflash|dspark|mtp-|embed|rerank|guard|coder|-base|persona|distill|merge|asr|tts|ocr|preview|medgemma|-med-|math", re.I)
SIDE = re.compile(r"(^|/)(mtp|dflash|dspark|draft|imatrix|mmproj)|mmproj|imatrix|/mtp-|dflash|dspark|-mtp\.gguf", re.I)
QUANT = re.compile(r"((?:UD-)?(?:IQ|TQ|Q)\d(?:_[A-Z0-9]+)*|BF16|F16|F32|MXFP4\w*|NVFP4|FP\d+)", re.I)
VISION_TAGS = ("image-text-to-text", "any-to-any", "image-text-to-video", "video-text-to-text")


def _get(url):
    return net.request(url, timeout=20)


def headers():
    token = (settings.get("hf_token") or "").strip()
    return {"Authorization": f"Bearer {token}"} if token else {}


def shape(item):
    info = item.get("gguf") or {}
    name = item["id"].split("/")[-1]
    total = info.get("total") or 0
    numbers = re.search(r"(?<![\w.])(?:[A-Za-z]+-)?(?:E)?(\d+(?:\.\d+)?)B(?![a-z])", name.replace("_", "-"))
    billions = float(numbers.group(1)) if numbers else total / 1e9
    experts = re.search(r"A(\d+(?:\.\d+)?)B", name)
    return {
        "repo": item["id"], "author": item["id"].split("/")[0], "name": re.sub(r"[-_.]?GGUF$", "", name, flags=re.I),
        "downloads": item.get("downloads") or 0, "likes": item.get("likes") or 0, "created": (item.get("createdAt") or "")[:10],
        "arch": info.get("architecture") or "", "context": info.get("context_length") or 0,
        "tools": "tools" in (info.get("chat_template") or ""), "vision": item.get("pipeline_tag") in VISION_TAGS,
        "billions": round(billions, 1), "active": float(experts.group(1)) if experts else None, "gated": bool(item.get("gated")),
    }


def search(text="", sort="trending", limit=40):
    order = {"trending": "trendingScore", "downloads": "downloads", "likes": "likes", "new": "createdAt"}.get(sort, "trendingScore")
    text = text.strip()
    link = re.search(r"huggingface\.co/([^/\s]+/[^/\s?#]+)", text)
    if link:
        text = link.group(1)
    query = f"{API}?filter=gguf&limit={limit}&sort={order}{EXPAND}"
    if text:
        query += "&search=" + urllib.parse.quote(text)
    found = [shape(item) for item in _get(query)]
    kept = [item for item in found if item["arch"] not in ("clip", "controlvector", "dflash")]
    return kept


def files(repo):
    info = net.request(f"{API}/{urllib.parse.quote(repo)}?blobs=true", headers=headers(), timeout=20)
    groups, eyes = {}, []
    for entry in info.get("siblings", []):
        name = entry["rfilename"]
        if not name.endswith(".gguf"):
            continue
        record = {"file": name, "size": entry.get("size") or 0, "sha256": (entry.get("lfs") or {}).get("sha256", "")}
        if "mmproj" in name.lower():
            eyes.append(record)
            continue
        if SIDE.search(name):
            continue
        base = re.sub(r"-\d{5}-of-\d{5}\.gguf$", ".gguf", name)
        group = groups.setdefault(base, {"id": base, "files": [], "size": 0, "lookup": 0})
        group["files"].append(record)
    result = []
    for base, group in groups.items():
        group["files"].sort(key=lambda record: record["file"])
        sizes = [record["size"] for record in group["files"]]
        group["size"] = sum(sizes)
        match = QUANT.findall(base.split("/")[-1])
        group["quant"] = match[-1] if match else base.split("/")[-1].removesuffix(".gguf")
        result.append(group)
    largest = max((group["size"] for group in result), default=0)
    result = [group for group in result if "lora" not in group["id"].lower() or group["size"] > largest / 5]
    result.sort(key=lambda group: group["size"])
    words = {group["id"]: list(dict.fromkeys(re.split(r"[/_-]+", group["id"].removesuffix(".gguf")))) for group in result}
    for group in result:
        same = set.intersection(*(set(words[other["id"]]) for other in result if other["quant"] == group["quant"]))
        group["note"] = " ".join(word for word in words[group["id"]] if word not in same)[:40]
    ranked = sorted(eyes, key=lambda record: next((place for place, mark in enumerate(("Q8", "F16", "BF16", "Q4", "F32")) if mark in record["file"].upper()), 9) if "BF16" not in record["file"].upper() else 2)
    return {"repo": repo, "quants": result, "vision": ranked[0] if ranked else None, "card": (info.get("cardData") or {}).get("license") or ""}


def rough(model, group, eyes, measure):
    size = group["size"]
    lookup = 0
    if "qwen4" in (model["arch"] or "") and len(group["files"]) > 1:
        lookup = group["files"][-1]["size"]
        size -= lookup
    layers = 40
    moe = bool(model["active"]) or "moe" in model["arch"]
    experts = [int(size * 0.88 / layers)] * layers if moe else [0] * layers
    info = {
        "layers": layers, "context": model["context"] or 32768, "cells": int(22000 + 900 * min(model["billions"], 40)), "sliding": 0, "window": 0,
        "width": 3072, "per_layer": [int(size * 0.94 / layers)] * layers, "experts": experts, "outside": int(size * 0.06), "lookup": lookup,
        "entry": 0, "moe": moe, "active": 0.06, "size": size + lookup,
    }
    return planner.plan(info, eyes["size"] if eyes else 0, measure)


def quality(model, group):
    size = group["size"]
    if "qwen4" in (model["arch"] or "") and len(group["files"]) > 1:
        size -= group["files"][-1]["size"]
    bits = size * 8 / max(model["billions"] * 1e9, 1)
    for floor, value in ((6.0, 1.0), (5.0, 0.99), (4.4, 0.97), (3.9, 0.93), (3.4, 0.86), (2.9, 0.76), (2.4, 0.62), (0, 0.42)):
        if bits >= floor:
            return value
    return 0.4


def judge(model, listing, measure):
    best = None
    for group in listing["quants"]:
        if re.search(r"BF16|F16|F32|FP4|_0_|Q4_0|Q4_1", group["quant"], re.I):
            continue
        plan = rough(model, group, listing["vision"], measure)
        if not plan or plan["speed"] < 7 or plan["context"] < 12288:
            continue
        power = model["billions"] ** 0.6 * model["active"] ** 0.4 if model["active"] else model["billions"]
        try:
            age = (time.time() - time.mktime(time.strptime(model["created"], "%Y-%m-%d"))) / 31557600
        except ValueError:
            age = 1
        score = math.log2(max(power, 0.3) + 1) - 0.9 * min(age, 2) + 0.12 * math.log10(model["downloads"] + 10)
        score += 0.45 if listing["vision"] else 0
        score *= quality(model, group)
        score *= min(1, plan["speed"] / 24) ** 0.45
        score *= 1 if plan["full_gpu"] or not measure["gpus"] else 0.9
        if best is None or score > best["score"]:
            best = {"score": score, "group": group, "plan": plan}
    return best


def space():
    measure = hardware.snapshot(paths.DATA)
    for gpu in measure["gpus"]:
        gpu["free"] = max(gpu["free"], int(gpu["total"] * 0.9)) if not gpu["shared"] else gpu["free"]
    return {**measure, "drive": hardware.drive(paths.MODELS)}


def recommend(count=4):
    measure = space()
    queries = [
        f"{API}?filter=gguf&pipeline_tag={tag}&sort={sort}&limit=60{EXPAND}"
        for tag in ("image-text-to-text", "text-generation") for sort in ("trendingScore", "downloads")
    ] + [f"{API}?filter=gguf&author=unsloth&sort=downloads&limit=60{EXPAND}"]
    seen = {}
    with ThreadPoolExecutor(8) as pool:
        for found in pool.map(_get, queries):
            for item in found:
                model = shape(item)
                if model["author"].lower() in TRUSTED and not AVOID.search(model["repo"]) and model["tools"] and model["arch"] and not model["gated"] and 0.5 < model["billions"] < 130:
                    seen[model["repo"]] = model
        memory = sum(gpu["total"] for gpu in measure["gpus"] if not gpu["shared"]) + measure["memory"]["total"]
        fitting = [model for model in seen.values() if model["billions"] * 0.35e9 < memory]
        fitting.sort(key=lambda model: -(math.log10(model["downloads"] + 10) + min(model["billions"], 30) / 12 + (0.5 if model["created"] > time.strftime("%Y-%m-%d", time.localtime(time.time() - 200 * 86400)) else 0)))

        def look(model):
            try:
                listing = files(model["repo"])
                verdict = judge(model, listing, measure)
                return (model, listing, verdict) if verdict else None
            except Exception:
                trace("recommend")
                return None
        rated = [item for item in pool.map(look, fitting[:26]) if item]
    rated.sort(key=lambda item: -item[2]["score"])
    result, families = [], set()
    for model, listing, verdict in rated:
        family = re.sub(r"[^a-z0-9]", "", model["name"].lower())
        if family in families:
            continue
        families.add(family)
        plan = verdict["plan"]
        reasons = ["Fits fully on your graphics card" if plan["full_gpu"] else "Shared between graphics card, memory and drive" if plan["pool"] == "drive" else "Shared between graphics card and memory" if plan["gpu_layers"] else "Runs on your processor"]
        if plan["lookup"]:
            reasons.append(f"{plan['lookup'] / 1e9:.0f} GB stay on the disk")
        reasons.append("understands images" if listing["vision"] else "text only")
        reasons.append("can use tools")
        result.append({
            **model, "quant": verdict["group"]["quant"], "group": verdict["group"]["id"], "size": verdict["group"]["size"] + (listing["vision"]["size"] if listing["vision"] else 0),
            "speed": plan["speed"], "vision": bool(listing["vision"]), "reasons": reasons, "score": round(verdict["score"], 2),
        })
        if len(result) >= count:
            break
    return result


def detail(repo):
    found = [shape(item) for item in _get(f"{API}?search={urllib.parse.quote(repo)}&limit=5{EXPAND}") if item["id"].lower() == repo.lower()]
    listing = files(repo)
    model = found[0] if found else shape({"id": repo})
    measure = space()
    best = judge(model, listing, measure)
    for group in listing["quants"]:
        plan = rough(model, group, listing["vision"], measure)
        group["fits"] = "no" if not plan else "gpu" if plan["full_gpu"] else "drive" if plan["pool"] == "drive" else "mixed" if plan["gpu_layers"] else "cpu"
        group["speed"] = plan["speed"] if plan else 0
        group["best"] = bool(best and best["group"]["id"] == group["id"])
    return {**model, **listing, "vision_file": listing["vision"], "vision": bool(listing["vision"])}


def model_id(repo, group):
    return paths.safe_name(repo.replace("/", "__") + "__" + group.split("/")[-1].removesuffix(".gguf"), limit=160)


def pull(job, folder, wanted, keep=None):
    total = sum(item["size"] for item in wanted)
    need = sum(net.missing(folder / item["file"].split("/")[-1], item["size"]) for item in wanted if not (keep and keep(item)))
    free = shutil.disk_usage(paths.MODELS).free
    if need * 1.02 > free:
        raise ValueError(f"Not enough disk space. {need / 1e9:.1f} GB needed, {free / 1e9:.1f} GB free")
    job.stage = "Model"
    done = 0
    for item in wanted:
        target = folder / item["file"].split("/")[-1]
        old = keep(item) if keep else None
        if old and not target.exists():
            reuse(old, target)
        if not (target.exists() and target.stat().st_size == item["size"]):
            url = f"https://huggingface.co/{item['repo']}/resolve/main/{urllib.parse.quote(item['file'])}"
            net.fetch(url, target, item["size"], item["sha256"], jobs.tracker(job, done, total), job.cancel)
        done += item["size"]
    return total


def choose(repo, group_id, quant=""):
    listing = files(repo)
    group = next((item for item in listing["quants"] if item["id"] == group_id), None) or next((item for item in listing["quants"] if quant and item["quant"] == quant), None)
    if not group:
        raise ValueError("This version no longer exists on Hugging Face")
    parts = [{**item, "repo": repo} for item in group["files"]]
    eyes = {**listing["vision"], "repo": repo} if listing["vision"] else None
    return group, parts, eyes


def source(group, parts, eyes):
    return {"group": group["id"], "files": [{key: item[key] for key in ("file", "size", "sha256")} for item in parts + ([eyes] if eyes else [])]}


def download(repo, group_id):
    key = model_id(repo, group_id)
    label = re.sub(r"[-_.]?GGUF$", "", repo.split("/")[-1], flags=re.I)
    return jobs.start(f"model:{key}", label, fetcher(repo, group_id, key, label), dropper(key), {"repo": repo, "group": group_id})


def dropper(key):
    def drop():
        shutil.rmtree(paths.MODELS / f"{key}.new", ignore_errors=True)
        if not store.get("models", key):
            shutil.rmtree(paths.MODELS / key, ignore_errors=True)
    return drop


def heal():
    for old in paths.MODELS.glob("*.old"):
        folder = old.with_name(old.name.removesuffix(".old"))
        if folder.exists():
            shutil.rmtree(old, ignore_errors=True)
        else:
            old.replace(folder)


def reuse(old, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(old, target)
    except OSError:
        shutil.copyfile(old, target)


def fetcher(repo, group_id, key, label):
    def work(job):
        runtime.ensure_llama(job)
        group, parts, eyes = choose(repo, group_id)
        folder = paths.MODELS / key
        total = pull(job, folder, parts + ([eyes] if eyes else []))
        job.stage = "Reading model"
        jobs.show(job)
        register(key, label, folder / parts[0]["file"].split("/")[-1], folder / eyes["file"].split("/")[-1] if eyes else None, repo, group["quant"], total, source(group, parts, eyes))
    return work


def restore():
    from . import studio
    heal()
    for key, note in loads.everything().items():
        kind, _, name = key.partition(":")
        if kind == "model" and note.get("update"):
            if store.get("models", name):
                jobs.pause(key, note["label"], updater(name), dropper(name))
        elif kind == "model":
            jobs.pause(key, note["label"], fetcher(note["repo"], note["group"], name, note["label"]), dropper(name))
        elif kind == "studio" and name in studio.PACKS:
            jobs.pause(key, note["label"], studio.fetcher(name), lambda name=name: studio.remove(name))


def changed(model, parts, eyes):
    known = {item["file"].split("/")[-1]: item for item in (model.get("source") or {}).get("files", [])}
    fresh = []
    for item in parts + ([eyes] if eyes else []):
        old = known.get(item["file"].split("/")[-1])
        if not old or (old["sha256"] != item["sha256"] if old.get("sha256") and item["sha256"] else old["size"] != item["size"]):
            fresh.append(item)
    return fresh


def check_updates():
    found = []

    def look(model):
        try:
            _, parts, eyes = choose(model["repo"], (model.get("source") or {}).get("group"), model.get("quant"))
        except ValueError:
            return {"id": model["id"], "name": model["name"], "state": "gone"}
        fresh = changed(model, parts, eyes)
        store.change("models", model["id"], update=sum(item["size"] for item in fresh))
        return {"id": model["id"], "name": model["name"], "state": "new" if fresh else "current", "size": sum(item["size"] for item in fresh)}
    mine = [model for model in store.all("models") if model["kind"] == "local"]
    linked = [model for model in mine if model.get("repo")]
    with ThreadPoolExecutor(6) as pool:
        found += pool.map(look, linked)
    found += [{"id": model["id"], "name": model["name"], "state": "local"} for model in mine if not model.get("repo")]
    settings.set("engine_latest", runtime.newest())
    bus.emit("models")
    return {"models": found, "engine": runtime.engine_view()}


def update(key):
    model = store.get("models", key)
    if not model or not model.get("repo"):
        raise ValueError("ATLAS does not know where this model came from. Delete it and download it again to get updates")
    return jobs.start(f"model:{key}", f"{model['name']} update", updater(key), dropper(key), {"update": True})


def updater(key):
    def work(job):
        from .engine import Cancel, engine
        model = store.get("models", key)
        group, parts, eyes = choose(model["repo"], (model.get("source") or {}).get("group"), model.get("quant"))
        fresh = {item["file"] for item in changed(model, parts, eyes)}
        folder, place = paths.MODELS / key, paths.MODELS / f"{key}.new"

        def keep(item):
            old = folder / item["file"].split("/")[-1]
            return old if item["file"] not in fresh and old.exists() and old.stat().st_size == item["size"] else None
        wanted = parts + ([eyes] if eyes else [])
        total = pull(job, place, wanted, keep)
        first = parts[0]["file"].split("/")[-1]
        job.stage = "Checking the new files"
        jobs.show(job)
        if gguf.inspect(place / first)["kind"] != "model":
            raise ValueError("The new files are not usable. The installed version stays")
        busy = engine.alive() and engine.model == key
        if busy:
            job.stage = "Waiting until no bot uses the model"
            jobs.show(job)
            engine.borrow(Cancel())
        try:
            old = folder.with_name(f"{key}.old")
            shutil.rmtree(old, ignore_errors=True)
            if folder.exists():
                folder.replace(old)
            place.replace(folder)
            shutil.rmtree(old, ignore_errors=True)
            register(key, model["name"], folder / first, folder / eyes["file"].split("/")[-1] if eyes else None, model["repo"], group["quant"], total, source(group, parts, eyes))
        finally:
            if busy:
                engine.give_back()
    return work


def register(key, label, path, eyes=None, repo="", quant="", size=0, origin=None):
    info = gguf.inspect(path)
    if info["kind"] != "model" or not info["layers"]:
        raise ValueError("This file is not a chat model")
    model = {
        "id": key, "kind": "local", "name": label, "path": str(path), "eyes": str(eyes) if eyes else "", "repo": repo, "quant": quant,
        "size": size or info["size"], "vision": bool(eyes), "tools": info["tools"], "thinking": info["thinking"], "arch": info["arch"], "context": info["context"], "source": origin or {}, "update": 0, "own": paths.MODELS in Path(path).parents,
    }
    (paths.DATA / "headers").mkdir(exist_ok=True)
    (paths.DATA / "headers" / f"{key}.json").write_text(json.dumps(info))
    store.put("models", model)
    if not settings.get("default_model"):
        settings.set("default_model", key)
    bus.emit("models")
    return model


def add_local(path):
    path = Path(path).expanduser()
    if not path.is_file() or path.suffix.lower() != ".gguf":
        raise ValueError("Choose a .gguf file")
    eyes = next(iter(sorted(path.parent.glob("*mmproj*.gguf"))), None)
    return add_file(path, path.stem, eyes, sum(os.path.getsize(part) for part in gguf.shards(path) if os.path.isfile(part)))


def add_file(path, label, eyes, size):
    key = paths.safe_name("local__" + label.replace("/", "-").replace(":", "-"), limit=150)
    old = store.get("models", key)
    if old and os.path.realpath(old["path"]) != os.path.realpath(path):
        key += "-" + hashlib.sha256(os.path.realpath(path).encode()).hexdigest()[:6]
    return register(key, label, path, eyes, size=size)


def add_external(name, url, key="", model="", vision=False):
    if not re.match(r"https?://", url):
        raise ValueError("The address has to start with http:// or https://")
    identity = paths.safe_name("engine__" + name)
    if key:
        vault.set(f"engine:{identity}", key)
    item = store.put("models", {
        "id": identity, "kind": "external", "name": name, "url": url.rstrip("/").removesuffix("/v1"), "model": model, "vision": vision,
        "tools": True, "thinking": True, "context": 32768, "size": 0, "arch": "", "quant": "", "repo": "",
    })
    if not settings.get("default_model"):
        settings.set("default_model", identity)
    bus.emit("models")
    return item


def header(key):
    return json.loads((paths.DATA / "headers" / f"{key}.json").read_text())


def remove(key):
    model = store.get("models", key)
    if not model:
        return
    folder = paths.MODELS / key
    if folder.is_dir():
        shutil.rmtree(folder)
    (paths.DATA / "headers" / f"{key}.json").unlink(missing_ok=True)
    store.delete("models", "id=?", (key,))
    provider = model.get("provider")
    if model["kind"] == "external" and not any(other.get("provider") == provider for other in store.all("models") if provider):
        vault.set(f"online:{provider}" if provider else f"engine:{key}", None)
    if settings.get("default_model") == key:
        left = online.listing()
        settings.set("default_model", left[0]["id"] if left else "")
    bus.emit("models")
