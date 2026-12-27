import os
import re

from . import NAME, system

MEDIA = "org.gnome.settings-daemon.plugins.media-keys"
PLACE = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/atlas-quick/"
OTHERS = (MEDIA, "org.gnome.desktop.wm.keybindings", "org.gnome.shell.keybindings", "org.gnome.mutter.keybindings", "org.gnome.mutter.wayland.keybindings")
KEYS = re.compile(r"(<(Control|Alt|Shift|Super)>)*[A-Za-z0-9_]+")


def tools():
    try:
        from gi.repository import Gio
    except ImportError:
        return None
    source = Gio.SettingsSchemaSource.get_default()
    if not source or not source.lookup(MEDIA, True) or not re.search("gnome|ubuntu|unity|budgie", os.environ.get("XDG_CURRENT_DESKTOP", ""), re.I):
        return None
    return Gio


def possible():
    return tools() is not None


def command():
    return f"{system.command()} --quick"


def simple(keys):
    parts = {part.lower().replace("primary", "control").replace("ctrl", "control") for part in re.findall(r"<(\w+)>", keys)}
    return frozenset(parts), re.sub(r"<\w+>", "", keys).lower()


def taken(Gio, keys):
    wanted = simple(keys)
    source = Gio.SettingsSchemaSource.get_default()
    for name in OTHERS:
        schema = source.lookup(name, True)
        if not schema:
            continue
        found = Gio.Settings.new(name)
        for key in schema.list_keys():
            value = found.get_value(key)
            if value.get_type_string() in ("s", "as") and key != "custom-keybindings":
                for item in [value.get_string()] if value.get_type_string() == "s" else value.unpack():
                    if item and simple(item) == wanted:
                        return key.replace("-", " ")
    for place in Gio.Settings.new(MEDIA).get_strv("custom-keybindings"):
        if place != PLACE:
            other = Gio.Settings.new_with_path(MEDIA + ".custom-keybinding", place)
            if other.get_string("binding") and simple(other.get_string("binding")) == wanted:
                return other.get_string("name") or "another shortcut"
    return ""


def put(keys):
    if not KEYS.fullmatch(keys or "") or not re.search("<(Control|Alt|Super)>", keys) and not re.fullmatch(r"(<Shift>)?F\d+", keys):
        raise ValueError("Use a combination with Ctrl, Alt or Super, for example Ctrl Alt Space")
    Gio = tools()
    if not Gio:
        return False
    other = taken(Gio, keys)
    if other:
        raise ValueError(f"This combination is already used for: {other}")
    entry = Gio.Settings.new_with_path(MEDIA + ".custom-keybinding", PLACE)
    entry.set_string("name", f"{NAME} quick bar")
    entry.set_string("command", command())
    entry.set_string("binding", keys)
    main = Gio.Settings.new(MEDIA)
    listed = main.get_strv("custom-keybindings")
    if PLACE not in listed:
        main.set_strv("custom-keybindings", listed + [PLACE])
    Gio.Settings.sync()
    return True


def drop():
    Gio = tools()
    if not Gio:
        return
    main = Gio.Settings.new(MEDIA)
    listed = main.get_strv("custom-keybindings")
    if PLACE in listed:
        main.set_strv("custom-keybindings", [place for place in listed if place != PLACE])
        entry = Gio.Settings.new_with_path(MEDIA + ".custom-keybinding", PLACE)
        for key in ("name", "command", "binding"):
            entry.reset(key)
        Gio.Settings.sync()
