from .hardware import hardware

GIB = 1024 ** 3
MIB = 1024 ** 2
STEPS = (65536, 49152, 32768, 24576, 16384, 12288, 8192, 4096)
CACHE = {"f16": 2.0, "q8_0": 1.0625}
QUICK = 1e9
PLACES = 3


def available(measure=None):
    state = measure or hardware.snapshot()
    gpus = [gpu for gpu in state["gpus"] if gpu["total"] >= 1.5 * GIB]
    dedicated = [gpu for gpu in gpus if not gpu["shared"]]
    return state, dedicated or gpus


def threads(state):
    cores = state["fast_cores"]
    return max(1, cores - 1 if cores > 6 else cores)


def scratch(info, context, gpus):
    return (240 + 6 * context / 1024 + info["width"] / 64) * MIB * len(gpus)


def share(budget, eyes=0):
    parts = [max(0, part - (eyes if place == 0 else 0)) for place, part in enumerate(budget)]
    return [round(part / sum(parts), 3) for part in parts] if len(parts) > 1 and sum(parts) else None


def pace(core, experts, active, kept, room, drive):
    used = experts * active
    missing = lambda held: used * max(0, 1 - held / experts) / (1 + 7 * min(1, held / experts))
    missed, far = missing(kept), missing(kept + room)
    return 1 / (0.004 + (core + used - missed) / (190 * GIB) + (missed - far) / (10 * GIB) + far / max(drive, QUICK))


def plan(info, vision=0, measure=None, **wishes):
    measure = measure or hardware.snapshot()
    usual, wide = (lay(info, vision, measure, places, **wishes) for places in (PLACES - 1, PLACES))
    same = usual and wide and all(usual[key] == wide[key] for key in ("context", "cache", "gpu_layers", "expert_layers", "vision_on_gpu", "pool"))
    return wide if same else usual


def lay(info, vision, measure, places, limit=0, budget=None, tight=0, sight=False, pooled=True, drive=0):
    state, gpus = available(measure)
    margin = (450 + 350 * tight) * MIB
    reserve = 2.0 * GIB
    ram = max(0, state["memory"]["free"] - reserve - info["entry"])
    if budget is None:
        budget = [max(0, gpu["free"] - margin) for gpu in gpus]
    vram = sum(budget)
    trained = info["context"] or 32768
    top = min(trained, limit or 65536)
    steps = [step for step in STEPS if step <= top] or [top]
    if limit and limit not in steps and limit <= trained:
        steps.insert(0, limit)
    shared = (380 + info["width"] / 8) * MIB if gpus else 0
    body = info["size"] - info["lookup"] - info["entry"]
    base = {
        "threads": threads(state), "threads_batch": state["cores"], "split": share(budget), "lookup": info["lookup"],
        "gpu_names": [gpu["name"] for gpu in gpus], "layers": info["layers"], "shared": bool(gpus and gpus[0]["shared"]), "places": places,
    }

    def cache(context, kind):
        return (info["cells"] * context + info["sliding"] * min(context, info["window"] * (places - 1) + 1024)) * CACHE[kind]

    if vram > 1 * GIB:
        large = [step for step in steps if step >= 32768]
        small = [step for step in steps if min(16384, top) <= step < 32768]
        order = [(large, True), (large, False), (small, True), (small, False)]
        if sight:
            order.insert(1, ([step for step in small if step >= 24576], True))
        if limit in steps:
            order = [([limit], True), ([limit], False)] + order
        for group, eyes_on_gpu in order:
            if eyes_on_gpu and not vision:
                continue
            eyes = vision * 1.1 + 200 * MIB if eyes_on_gpu else 0
            for context in group:
                for kind in ("f16", "q8_0"):
                    need = body + cache(context, kind) + scratch(info, context, gpus) + eyes
                    if need <= vram:
                        return finish({**base, "split": share(budget, eyes)}, info, context, kind, info["layers"] + 1, 0, eyes_on_gpu, need, info["entry"], state)
        experts, drive = sum(info["experts"]), drive or state.get("drive", 0)
        if experts and pooled and not base["shared"]:
            core = body - experts
            for eyes, least in ([(vision * 1.1 + 200 * MIB, 0.25 * GIB if sight else GIB)] if vision else []) + [(0, 0.25 * GIB)]:
                rest = experts + (vision if vision and not eyes else 0)
                pool = "memory" if rest <= ram else "drive" if drive >= QUICK and ram >= GIB else ""
                for context in [step for step in steps if (step >= min(16384, top) if eyes else True) and step <= max(32768, limit)] or steps[-1:]:
                    for kind in ("f16", "q8_0"):
                        need = core + cache(context, kind) + scratch(info, context, gpus) + eyes
                        if pool and vram - need >= least:
                            speed = pace(core, experts, info.get("active") or 0.08, vram - need, ram, drive)
                            result = finish({**base, "split": share(budget, eyes)}, info, context, kind, info["layers"] + 1, info["layers"], bool(eyes), min(vram, need + experts), rest if pool == "memory" else rest - experts, state)
                            return {**result, "pool": pool, "margin": 600 + 400 * tight, "speed": round(min(speed, 200), 1)}
        if info["moe"]:
            for context in [step for step in steps if step <= 32768] or steps[-1:]:
                for kind in ("f16", "q8_0"):
                    fixed = cache(context, kind) + shared + body
                    moved = 0
                    for count in range(1, info["layers"] + 1):
                        moved += info["experts"][count - 1]
                        if fixed - moved <= vram:
                            if moved + vision <= ram:
                                return finish(base, info, context, kind, info["layers"] + 1, count, False, fixed - moved, moved + vision, state)
                            break
        for context in [step for step in steps if step <= 16384] or steps[-1:]:
            room = vram - shared - cache(context, "q8_0")
            layers = 0
            used = info["outside"]
            for size in reversed(info["per_layer"]):
                if used + size > room:
                    break
                used += size
                layers += 1
            left = body - used if layers else body
            if layers and left + vision <= ram:
                return finish(base, info, context, "q8_0", layers, 0, False, used + shared + cache(context, "q8_0"), left + vision, state)
    for context in [step for step in steps if step <= 16384] or steps[-1:]:
        need = body + cache(context, "q8_0") + vision + 0.4 * GIB
        if need <= ram:
            return finish(base, info, context, "q8_0", 0, 0, False, 0, need, state)
    return None


def finish(base, info, context, kind, gpu_layers, expert_layers, eyes_on_gpu, vram, ram, state):
    everything = gpu_layers > info["layers"] and not expert_layers
    active = info["size"] - info["lookup"] - info["entry"]
    if info["moe"] and sum(info["experts"]):
        active = active - sum(info["experts"]) * 0.92
    if everything:
        speed = (90 if base["shared"] else 190) * GIB / max(active, 1)
    else:
        share = 0 if not gpu_layers else (1 - expert_layers / max(1, info["layers"]) if expert_layers else gpu_layers / max(1, info["layers"]))
        slow = active * (1 - share) / (32 * GIB)
        fast = active * share / (190 * GIB)
        speed = 1 / max(slow + fast, 1e-6)
    return {
        **base, "context": context, "cache": kind, "gpu_layers": gpu_layers, "expert_layers": expert_layers,
        "vision_on_gpu": eyes_on_gpu, "vram": int(vram), "ram": int(ram), "full_gpu": everything, "pool": "",
        "speed": round(min(speed, 200), 1),
    }


def describe(result):
    if not result:
        return "This model does not fit into the memory of this computer."
    names = " + ".join(result["gpu_names"]) or "GPU"
    if result["full_gpu"]:
        text = f"Runs completely on {names}"
    elif result.get("pool"):
        text = f"Core and most used experts on {names}, the other experts " + ("in memory" if result["pool"] == "memory" else "come from the drive")
    elif result["expert_layers"]:
        text = f"Core layers on {names}, experts of {result['expert_layers']} layers in memory"
    elif result["gpu_layers"]:
        text = f"{result['gpu_layers']} of {result['layers']} layers on {names}, the rest on the processor"
    else:
        text = f"Runs on the processor with {result['threads']} threads"
    return f"{text}, {result['context'] // 1024}k context"
