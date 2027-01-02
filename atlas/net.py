import hashlib
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .errors import explain

AGENT = "ATLAS-Desktop"


class Cancelled(Exception):
    pass


class Offline(Exception):
    pass


class Checked(urllib.request.HTTPRedirectHandler):
    def __init__(self, allowed=None):
        self.allowed = allowed

    def redirect_request(self, call, file, code, message, headers, address):
        if self.allowed and not self.allowed(address):
            raise ValueError("This page leads to an address inside your own network, so it was not opened")
        fresh = super().redirect_request(call, file, code, message, headers, address)
        if fresh and urllib.parse.urlsplit(address).netloc != urllib.parse.urlsplit(call.full_url).netloc:
            fresh.headers.pop("Authorization", None)
        return fresh


def request(url, method=None, headers=None, data=None, form=None, timeout=30, raw=False, limit=20 << 20, allowed=None):
    head = {"User-Agent": AGENT, "Accept": "application/json", **(headers or {})}
    body = None
    if data is not None:
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        head.setdefault("Content-Type", "application/json")
    elif form is not None:
        body = urllib.parse.urlencode(form).encode()
        head["Content-Type"] = "application/x-www-form-urlencoded"
    call = urllib.request.Request(url, data=body, headers=head, method=method)
    with urllib.request.build_opener(Checked(allowed)).open(call, timeout=timeout) as response:
        content = response.read(limit)
        if raw:
            return content, response.headers
    if not content:
        return {}
    try:
        return json.loads(content)
    except ValueError:
        return {"text": content.decode("utf-8", "replace")}


def multipart(url, fields, files, headers=None, timeout=120):
    mark = "atlas" + os.urandom(12).hex()
    body = b""
    for key, value in fields.items():
        body += f'--{mark}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
    for key, (name, content, kind) in files.items():
        name = name.replace('"', "")
        body += f'--{mark}\r\nContent-Disposition: form-data; name="{key}"; filename="{name}"\r\nContent-Type: {kind}\r\n\r\n'.encode() + content + b"\r\n"
    body += f"--{mark}--\r\n".encode()
    return request(url, "POST", {**(headers or {}), "Content-Type": f"multipart/form-data; boundary={mark}"}, body, timeout=timeout)


def missing(target, size):
    if os.path.exists(target) and os.path.getsize(target) == size:
        return 0
    part = f"{target}.part"
    return max(0, size - os.path.getsize(part)) if os.path.exists(part) else size


def fetch(url, target, size=0, sha256="", progress=None, cancel=None):
    part = str(target) + ".part"
    os.makedirs(os.path.dirname(part), exist_ok=True)
    failures = 0
    while True:
        done = os.path.getsize(part) if os.path.exists(part) else 0
        if size and done > size:
            os.remove(part)
            done = 0
        if size and done == size:
            break
        try:
            headers = {"User-Agent": AGENT}
            if done:
                headers["Range"] = f"bytes={done}-"
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as response:
                fresh = response.status != 206
                if fresh:
                    done = 0
                length = int(response.headers.get("Content-Length") or 0)
                size = size or done + length
                with open(part, "wb" if fresh else "ab") as handle:
                    started, mark, last = time.time(), done, 0
                    while True:
                        if cancel and cancel.is_set():
                            raise Cancelled()
                        block = response.read(1 << 20)
                        if not block:
                            break
                        handle.write(block)
                        done += len(block)
                        now = time.time()
                        if progress and now - last > 0.4:
                            last = now
                            progress(done, size, (done - mark) / max(now - started, 0.2))
            failures = 0
            if not size or done >= size:
                break
        except Cancelled:
            raise
        except urllib.error.HTTPError as error:
            if error.code == 416 and done:
                os.remove(part)
            elif error.code in (401, 403, 404):
                raise
            failures += 1
        except (OSError, urllib.error.URLError) as error:
            failures += 1
            if failures > 8:
                raise Offline(explain(error, url)) from error
        if failures:
            if failures > 8:
                raise Offline("The download keeps failing")
            for _ in range(min(20, 2 * failures) * 5):
                if cancel and cancel.is_set():
                    raise Cancelled()
                time.sleep(0.2)
    if sha256:
        if progress:
            progress(done, size, 0)
        digest = hashlib.sha256()
        with open(part, "rb") as handle:
            while block := handle.read(8 << 20):
                digest.update(block)
        if digest.hexdigest() != sha256:
            os.remove(part)
            raise ValueError("The downloaded file is damaged. Please try again")
    os.replace(part, target)
    return target


class Job:
    def __init__(self, key, label):
        self.key, self.label = key, label
        self.cancel = threading.Event()
        self.done = self.size = 0
        self.speed = 0
        self.state = "running"
        self.error = ""
        self.stage = ""
        self.work = self.drop = None

    def view(self):
        return {"key": self.key, "label": self.label, "done": self.done, "size": self.size, "speed": self.speed, "state": self.state, "error": self.error, "stage": self.stage, "again": bool(self.work), "drop": bool(self.drop)}
