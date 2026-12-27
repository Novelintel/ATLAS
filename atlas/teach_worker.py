import json
import sys

import gi

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi, Gio, GLib

SECRET = ("password text",)
FIELDS = ("entry", "text", "password text", "spin button", "combo box", "search box", "terminal", "document web", "document text", "paragraph")
PRESSED = ("push button", "button", "toggle button", "check box", "radio button", "menu item", "check menu item", "radio menu item", "link", "page tab", "switch", "list item", "table cell", "tree item", "icon", "combo box")
QUIET = ("gnome-shell", "ibus-extension-gtk3", "xdg-desktop-portal-gtk", "xdg-desktop-portal-gnome", "mutter-x11-frames")


def tell(**values):
    try:
        print(json.dumps(values, ensure_ascii=False), flush=True)
    except OSError:
        sys.exit(0)


def app_of(node):
    app = node.get_application()
    return (app.get_name() or "") if app else ""


def name_of(node):
    name = (node.get_name() or node.get_description() or "").strip()
    if not name:
        for relation in node.get_relation_set() or []:
            if relation.get_relation_type() == Atspi.RelationType.LABELLED_BY and relation.get_n_targets():
                name = (relation.get_target(0).get_name() or "").strip()
    if not name and node.get_role_name() not in FIELDS:
        for index in range(min(node.get_child_count(), 6)):
            child = node.get_child_at_index(index)
            if child and (child.get_name() or "").strip():
                return child.get_name().strip()[:120]
    return " ".join(name.split())[:120]


def hidden(node):
    return node.get_role_name() in SECRET


class Listener:
    def __init__(self, own):
        self.own = own
        self.field = None
        self.last = None
        self.known = {}

    def foreign(self, node):
        app = app_of(node)
        return app and app not in QUIET and app.lower() not in self.own

    def flush(self):
        field, self.field = self.field, None
        if field and field["changed"]:
            tell(kind="type", app=field["app"], name=field["name"], role=field["role"], text=field["text"], secret=field["secret"])

    def activate(self, event):
        node = event.source
        if self.foreign(node) and (node.get_name() or ""):
            self.flush()
            tell(kind="window", app=app_of(node), name=" ".join(node.get_name().split())[:160])

    def press(self, event):
        node = event.source
        role = node.get_role_name()
        if not self.foreign(node):
            return
        if event.type.startswith("object:state-changed:focused"):
            if not event.detail1:
                return
            self.flush()
            if role in ("check box", "switch", "radio button", "toggle button", "check menu item", "radio menu item"):
                self.known.setdefault((app_of(node), role, name_of(node)), self.on(node))
                return
        elif "pressed" in event.type and role != "toggle button":
            return
        elif not event.detail1 and "checked" not in event.type and "pressed" not in event.type:
            return
        if role in PRESSED:
            name = name_of(node)
            mark = (app_of(node), role, name, event.type.rsplit(":", 1)[-1], event.detail1)
            now = self.on(node)
            if mark[3] in ("checked", "pressed"):
                if self.known.get(mark[:3]) is now:
                    return
                self.known[mark[:3]] = now
            if name and mark != self.last:
                self.last = mark
                tell(kind="press", app=mark[0], name=name, role=role, how=mark[3], on=now)

    def on(self, node):
        states = node.get_state_set()
        return states.contains(Atspi.StateType.CHECKED) or states.contains(Atspi.StateType.PRESSED)

    def write(self, event):
        node = event.source
        role = node.get_role_name()
        if not self.foreign(node) or role not in FIELDS or role in ("terminal", "document web"):
            return
        states = node.get_state_set()
        if not states.contains(Atspi.StateType.FOCUSED) or not states.contains(Atspi.StateType.EDITABLE):
            return
        key = (app_of(node), name_of(node), role)
        if not self.field or self.field["key"] != key:
            self.flush()
            self.field = {"key": key, "app": key[0], "name": key[1], "role": role, "text": "", "secret": hidden(node), "changed": False}
        self.field["changed"] = True
        self.last = None
        if not self.field["secret"]:
            size = Atspi.Text.get_character_count(node)
            self.field["text"] = Atspi.Text.get_text(node, 0, min(size, 600)) if size else ""


def safe(work):
    def run(event):
        try:
            work(event)
        except GLib.Error:
            pass
        except Exception as error:
            print(repr(error), file=sys.stderr)
    return run


def main():
    listener = Listener({name.lower() for name in sys.argv[1:]})
    try:
        Gio.bus_get_sync(Gio.BusType.SESSION, None).call_sync("org.a11y.Bus", "/org/a11y/bus", "org.freedesktop.DBus.Properties", "Set", GLib.Variant("(ssv)", ("org.a11y.Status", "IsEnabled", GLib.Variant("b", True))), None, Gio.DBusCallFlags.NONE, 3000, None)
    except GLib.Error:
        pass
    Atspi.init()
    Atspi.set_timeout(400, 1500)
    kept = []
    for work, names in ((listener.activate, ["window:activate"]), (listener.press, [f"object:state-changed:{state}" for state in ("focused", "checked", "pressed", "selected", "armed")]), (listener.write, ["object:text-changed:insert", "object:text-changed:delete"])):
        entry = Atspi.EventListener.new(safe(work))
        kept.append(entry)
        for name in names:
            entry.register(name)
    tell(kind="ready")
    loop = GLib.MainLoop()

    def ended(channel, condition):
        listener.flush()
        loop.quit()
        return False
    GLib.io_add_watch(GLib.IOChannel.unix_new(0), GLib.PRIORITY_DEFAULT, GLib.IOCondition.HUP | GLib.IOCondition.IN, ended)
    loop.run()


if __name__ == "__main__":
    main()
