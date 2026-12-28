import faulthandler
import json
import os
import re
import sys
import time
import traceback

QUIET = ("gnome-shell", "ibus-extension-gtk3", "xdg-desktop-portal-gtk", "xdg-desktop-portal-gnome", "xdg-desktop-portal-kde", "mutter-x11-frames", "kwin_x11", "kwin_wayland", "kwin_wayland_wrapper", "ksmserver", "xfwm4", "marco", "metacity", "muffin", "cinnamon")


def words(text):
    return " ".join(re.sub(r"[\W_]+", " ", re.sub(r"\((?:active|in front)\)", "", text.lower())).split())


def matching(items, wanted):
    wanted = words(wanted)
    exact = [item for item in items if wanted in (words(item["title"]), words(item["app"]), words(f"{item['app']} {item['title']}"))]
    return exact or [item for item in items if wanted and wanted in words(f"{item['app']} {item['title']}")]


class Reader:
    last = int(time.time() * 1000)
    WANTED = {"push button", "button", "toggle button", "check box", "radio button", "menu item", "menu", "entry", "text", "password text", "link", "list item", "page tab", "combo box", "spin button", "slider", "switch", "table cell", "tree item", "icon", "check menu item", "radio menu item", "terminal", "document web", "label", "heading", "paragraph"}

    def __init__(self):
        import gi
        gi.require_version("Atspi", "2.0")
        from gi.repository import Atspi, Gio, GLib
        self.A = Atspi
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            bus.call_sync("org.a11y.Bus", "/org/a11y/bus", "org.freedesktop.DBus.Properties", "Set", GLib.Variant("(ssv)", ("org.a11y.Status", "IsEnabled", GLib.Variant("b", True))), None, Gio.DBusCallFlags.NONE, 3000, None)
        except GLib.Error as error:
            print(f"accessibility: {error}", file=sys.stderr)
        Atspi.init()
        Atspi.set_timeout(800, 3000)
        self.kept = {}
        self.frames = {}

    def number(self, node):
        if node not in self.frames:
            self.last += 1
            self.frames[node] = self.last
        return self.frames[node]

    def windows(self):
        found = self.look()
        self.frames = {item["node"]: self.number(item["node"]) for item in found}
        return [{**item, "node": self.frames[item["node"]]} for item in found]

    def look(self):
        found = []
        root = self.A.get_desktop(0)
        root.clear_cache()
        for index in range(root.get_child_count()):
            try:
                app = root.get_child_at_index(index)
                if not app or app.get_name() in QUIET:
                    continue
                for place in range(app.get_child_count()):
                    window = app.get_child_at_index(place)
                    if window and not (window.get_name() or "").startswith("Desktop Icons") and window.get_role_name() in ("frame", "window", "dialog", "alert", "file chooser"):
                        states = window.get_state_set()
                        if states.contains(self.A.StateType.SHOWING) or states.contains(self.A.StateType.VISIBLE):
                            found.append({"app": app.get_name() or "", "title": window.get_name() or "", "active": states.contains(self.A.StateType.ACTIVE), "node": window})
            except Exception:
                continue
        return found

    def describe(self, wanted="", limit=110):
        windows = self.look()
        if not windows:
            return "No readable windows. Use a screenshot instead."
        chosen = None
        if wanted:
            chosen = next(iter(matching(windows, wanted)), None)
            if not chosen:
                return "No window matches. Open windows: " + "; ".join(f"{item['app']} - {item['title']}" for item in windows)
        chosen = chosen or next((item for item in windows if item["active"]), windows[0])
        self.kept = {}
        lines = ["Open windows: " + "; ".join(f"{item['app']} - {item['title']}{' (active)' if item['active'] else ''}" for item in windows), f"Elements of {chosen['app']} - {chosen['title']}:"]
        limit_time = time.time() + 7
        queue = [(chosen["node"], 0, "")]
        while queue and len(self.kept) < limit and time.time() < limit_time:
            node, depth, above = queue.pop(0)
            try:
                role = node.get_role_name()
                states = node.get_state_set()
                if depth and not states.contains(self.A.StateType.SHOWING):
                    continue
                name = (node.get_name() or node.get_description() or "").strip()
                text = ""
                if role in ("entry", "text", "password text", "terminal", "document web", "spin button") or not name:
                    interface = node.get_text_iface()
                    if interface and role != "password text":
                        length = self.A.Text.get_character_count(node)
                        text = self.A.Text.get_text(node, max(0, length - 300), length).strip() if length else ""
                if role in self.WANTED and (name or text or role in ("entry", "text")) and not (role == "label" and name == above):
                    number = len(self.kept) + 1
                    self.kept[number] = node
                    extra = f' = "{text[:300]}"' if text and text != name else ""
                    marks = [word for word, state in (("on", self.A.StateType.CHECKED), ("focused", self.A.StateType.FOCUSED), ("selected", self.A.StateType.SELECTED)) if states.contains(state)]
                    lines.append(f"[{number}] {role} {name[:100]}{extra}{' (' + ', '.join(marks) + ')' if marks else ''}")
                for index in range(min(node.get_child_count(), 80)):
                    child = node.get_child_at_index(index)
                    if child:
                        queue.append((child, depth + 1, name))
            except Exception:
                continue
        if len(lines) == 2:
            lines.append("This app does not describe its elements. Use a screenshot instead.")
        return "\n".join(lines)

    def element(self, number):
        node = self.kept.get(int(number))
        if not node:
            raise LookupError(f"There is no element [{number}]. Look at the elements again")
        return node

    def name(self, number):
        node = self.element(number)
        try:
            return node.get_name() or node.get_role_name()
        except Exception:
            return "element"

    def size(self, node):
        try:
            box = self.A.Component.get_extents(next(item for item, number in self.frames.items() if number == node), self.A.CoordType.WINDOW)
            return max(0, box.width), max(0, box.height)
        except Exception:
            return 0, 0

    def middle(self, number):
        node = self.element(number)
        try:
            box = self.A.Component.get_extents(node, self.A.CoordType.SCREEN)
        except Exception:
            return None
        return (box.x + box.width / 2, box.y + box.height / 2) if box.width > 0 and box.height > 0 else None

    def press(self, number):
        node = self.element(number)
        try:
            interface = node.get_action_iface()
            count = self.A.Action.get_n_actions(node) if interface else 0
            names = [(self.A.Action.get_action_name(node, index) or "").lower() for index in range(count)]
            order = [index for wanted in ("click", "press", "activate", "toggle", "jump", "open") for index, name in enumerate(names) if wanted in name] or list(range(count))
            if order and self.A.Action.do_action(node, order[0]):
                return "pressed"
        except Exception:
            traceback.print_exc()
        try:
            parent = node.get_parent()
            if parent and parent.get_selection_iface() and self.A.Selection.select_child(parent, node.get_index_in_parent()):
                return "selected"
        except Exception:
            pass
        return "focused" if self.focus(number) else ""

    def focus(self, number):
        node = self.element(number)
        try:
            return bool(node.get_component_iface() and self.A.Component.grab_focus(node))
        except Exception:
            return False

    def written(self, node):
        return self.A.Text.get_text(node, 0, self.A.Text.get_character_count(node)) if node.get_text_iface() else None

    def fill(self, number, text):
        node = self.element(number)
        try:
            if node.get_editable_text_iface():
                if not self.A.EditableText.set_text_contents(node, text):
                    return False
                time.sleep(0.1)
                return node.get_role_name() == "password text" or self.written(node) in (text, None)
            if node.get_value_iface() and re.fullmatch(r"-?\d+([.,]\d+)?", text.strip()):
                return bool(self.A.Value.set_current_value(node, float(text.strip().replace(",", "."))))
        except Exception:
            traceback.print_exc()
        return False


def main():
    faulthandler.enable(sys.stderr)
    reader = Reader()
    from gi.repository import GLib
    loop, rest = GLib.MainLoop(), bytearray()

    def answered(line):
        name, values = json.loads(line)
        try:
            answer = {"ok": True, "value": getattr(reader, name)(*values)}
        except LookupError as error:
            answer = {"ok": False, "error": str(error)}
        except Exception:
            traceback.print_exc()
            answer = {"ok": False, "error": "The accessibility service did not answer. Use a screenshot instead"}
        print(json.dumps(answer), flush=True)

    def wanted(source, state):
        block = os.read(source, 1 << 16)
        if not block:
            loop.quit()
            return False
        rest.extend(block)
        while b"\n" in rest:
            line, _, left = bytes(rest).partition(b"\n")
            rest[:] = left
            answered(line)
        return True

    GLib.unix_fd_add_full(GLib.PRIORITY_LOW, 0, GLib.IOCondition.IN | GLib.IOCondition.HUP, wanted)
    print(json.dumps({"ok": True}), flush=True)
    loop.run()


if __name__ == "__main__":
    main()
