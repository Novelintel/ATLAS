import json
import subprocess
import sys
from pathlib import Path

from .. import process, runtime
from . import look as looks
from .markup import runs, titled

POINT = 72 / 25.4


def told(parts):
    return [[text, " ".join(sorted(marks)), link] for text, marks, link in parts]


def ready(blocks):
    out = []
    for block in blocks:
        kind = block["kind"]
        if kind in ("heading", "text"):
            block = {**block, "runs": told(block["runs"])}
        elif kind == "list":
            block = {**block, "items": [{**item, "runs": told(item["runs"])} for item in block["items"]]}
        elif kind == "table":
            block = {**block, "head": [told(runs(cell)) for cell in block["head"]], "rows": [[told(runs(cell)) for cell in row] for row in block["rows"]]}
        elif kind == "quote":
            block = {**block, "blocks": ready(block["blocks"])}
        out.append(block)
    return out


def palette(style):
    return {"look": style["look"], "colour": style["colour"], "pale": looks.mix(style["colour"], "FFFFFF", 0.55), "link": style["colour"] if looks.light(style["colour"]) > 0.03 else "1F5FA8", "series": looks.series(style["colour"])}


def work(job):
    worker = process.spawn([sys.executable, "-B", str(Path(__file__).with_name("page_worker.py"))], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=runtime.clean_environment())
    try:
        out, problem = worker.communicate(json.dumps(job).encode("utf-8"), timeout=150)
    except subprocess.TimeoutExpired:
        worker.kill()
        worker.communicate()
        raise ValueError("Drawing the pages took too long") from None
    if worker.returncode:
        raise ValueError((problem.decode("utf-8", "replace").strip().splitlines() or ["The pages could not be drawn"])[-1])
    return json.loads(out)


def write(path, blocks, title="", style=None, landscape=False):
    blocks, name = titled(blocks)
    size = [side * POINT for side in looks.page(landscape)]
    work({"do": "pdf", "out": str(path), "size": size, "title": title or name or Path(path).stem, "look": palette(style or looks.choose()), "blocks": ready(blocks)})
    return path
