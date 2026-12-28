import errno
import ipaddress
import json
import re
import secrets
import socket
import sqlite3
import ssl
import subprocess
import traceback
import urllib.error
import urllib.parse
import zipfile

from .log import log

CODES = {
    400: "{site} did not understand the request",
    401: "{site} did not accept the sign-in. Check the key or connect again",
    402: "{site} wants a paid plan for this",
    403: "{site} does not allow this. A permission or an accepted licence may be missing",
    404: "{site} could not find this. It may have been moved or deleted",
    408: "{site} took too long to answer. Try again in a moment",
    409: "{site} reports a conflict with something that already exists",
    413: "This is too large for {site}",
    422: "{site} did not accept the values",
    429: "{site} received too many requests. Wait a few minutes and try again",
}
PLACES = {"huggingface.co": "Hugging Face", "api.github.com": "GitHub", "github.com": "GitHub", "pypi.org": "The Python package site", "api.telegram.org": "Telegram", "discord.com": "Discord", "slack.com": "Slack", "googleapis.com": "Google"}
DISK = {
    errno.ENOSPC: "The disk is full. Free some space and try again",
    errno.EDQUOT: "Your storage limit is used up. Free some space and try again",
    errno.EACCES: "ATLAS is not allowed to open {name}",
    errno.EPERM: "Your system does not allow this for {name}",
    errno.EROFS: "{name} is on a disk that can only be read",
    errno.ENOENT: "{name} was not found",
    errno.EISDIR: "{name} is a folder, not a file",
    errno.ENOTDIR: "{name} is not a folder",
    errno.EMFILE: "Too many files are open. Restart ATLAS",
    errno.ENOMEM: "The computer has too little free memory. Close other apps and try again",
    errno.EIO: "The disk reported an error while reading or writing. Check the disk",
}
OWN = (ValueError, RuntimeError)


def place(address):
    host = urllib.parse.urlsplit(address or "").hostname or ""
    for ending, name in PLACES.items():
        if host == ending or host.endswith("." + ending):
            return name
    return host or "The server"


def nearby(address):
    host = urllib.parse.urlsplit(address or "").hostname or ""
    try:
        return host == "localhost" or ipaddress.ip_address(host).is_private
    except ValueError:
        return host.endswith((".local", ".lan", ".home"))


def detail(error):
    try:
        data = json.loads(error.read(4000))
    except (OSError, ValueError, AttributeError):
        return ""
    if not isinstance(data, dict):
        return ""
    found = data.get("error") or data.get("message") or data.get("description") or data.get("detail") or ""
    if isinstance(found, dict):
        found = found.get("message") or ""
    return str(found)[:200] if isinstance(found, str) else ""


def explain(error, address=""):
    from . import network
    if isinstance(error, urllib.error.HTTPError):
        site = place(error.url or address)
        text = CODES.get(error.code) or ("{site} has a problem at the moment. Try again later" if error.code >= 500 else "{site} answered with error " + str(error.code))
        more = detail(error)
        return text.format(site=site) + (f". It says: {more}" if more else "")
    reason = error.reason if isinstance(error, urllib.error.URLError) and isinstance(error.reason, Exception) else error
    if isinstance(reason, ssl.SSLCertVerificationError):
        return "The connection is not safe, because the certificate of the website is not valid. Check that date and time of this computer are right and that the package ca-certificates is installed"
    if isinstance(reason, (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, socket.gaierror, ssl.SSLError)):
        if nearby(address):
            return f"Nothing answers at {address}. Check that the program is running there"
        if not network.online():
            return "This needs the internet, and this computer is offline. Connect and try again"
        if isinstance(reason, (socket.timeout, TimeoutError)):
            return "The server took too long to answer. Try again in a moment"
        return "The server could not be reached. Check your internet connection and try again"
    if isinstance(error, OSError) and error.errno in DISK:
        name = str(error.filename or "This")
        return DISK[error.errno].format(name=name.rsplit("/", 1)[-1] or name)
    if isinstance(error, MemoryError):
        return DISK[errno.ENOMEM]
    if isinstance(error, sqlite3.Error):
        text = str(error).lower()
        if "full" in text:
            return DISK[errno.ENOSPC]
        if "malformed" in text or "not a database" in text:
            return "The database of ATLAS is damaged. Restart ATLAS, it repairs itself from the last backup"
        return "ATLAS could not save this. Try again, and restart ATLAS if it stays"
    if isinstance(error, subprocess.TimeoutExpired):
        return "A program took too long and was stopped"
    if isinstance(error, zipfile.BadZipFile):
        return "This file is damaged or not the right type"
    if isinstance(error, UnicodeError):
        return "This file is not readable text"
    text = str(error).strip()
    if known(error) and text and not isinstance(error, json.JSONDecodeError):
        return text
    if isinstance(error, json.JSONDecodeError):
        return "The answer could not be read. Try again"
    number = secrets.token_hex(2).upper()
    log("problem", f"{number} {''.join(traceback.format_exception(error))}")
    return f"Something went wrong inside ATLAS. Try again. If it stays, look for number {number} under Settings, Problems"


def known(error):
    name = type(error).__module__
    if name.startswith("atlas.") or type(error) in OWN:
        return not re.match(r"(invalid literal|not enough values|too many values|could not convert)", str(error))
    return False
