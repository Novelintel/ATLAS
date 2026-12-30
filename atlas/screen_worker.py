import faulthandler
import json
import os
import re
import sys
import time
import traceback

QUIET = ("gnome-shell", "ibus-extension-gtk3", "xdg-desktop-portal-gtk", "xdg-desktop-portal-gnome", "xdg-desktop-portal-kde", "mutter-x11-frames", "kwin_x11", "kwin_wayland", "kwin_wayland_wrapper", "ksmserver", "xfwm4", "marco", "metacity", "muffin", "cinnamon")


SEARCH = r"search|such|filter|buscar|recherche|cerca|zoek|szukaj|sök|ara\b|поиск|搜索|検索|검색"


def words(text):
    return " ".join(re.sub(r"[\W_]+", " ", re.sub(r"\((?:active|in front)\)", "", text.lower())).split())


def matching(items, wanted):
    wanted = words(wanted)
    exact = [item for item in items if wanted in (words(item["title"]), words(item["app"]), words(f"{item['app']} {item['title']}"))]
    return exact or [item for item in items if wanted and wanted in words(f"{item['app']} {item['title']}")]


def above(tree, place):
    line = [place]
    while tree[line[-1]][1] >= 0:
        line.append(tree[line[-1]][1])
    return line


class Reader:
    last = int(time.time() * 1000)
    WANTED = {"push button", "button", "toggle button", "check box", "radio button", "menu item", "menu", "entry", "text", "password text", "link", "list item", "page tab", "combo box", "spin button", "slider", "switch", "table cell", "tree item", "icon", "check menu item", "radio menu item", "terminal", "document web", "label", "heading", "paragraph"}

    LINES = {"list item", "table row", "table cell", "tree item"}
    ROWS = LINES | {"list", "list box", "table", "tree", "tree table", "menu"}
    BUTTONS = {"push button", "button", "toggle button", "link", "menu item", "icon"}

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
        self.ringing = None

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
                process = app.get_process_id()
                for place in range(app.get_child_count()):
                    window = app.get_child_at_index(place)
                    if window and not (window.get_name() or "").startswith("Desktop Icons") and (window.get_role_name() in ("frame", "window", "dialog", "alert", "file chooser") or window.get_role_name() == "filler" and window.get_name()):
                        states = window.get_state_set()
                        if states.contains(self.A.StateType.SHOWING) or states.contains(self.A.StateType.VISIBLE):
                            found.append({"app": app.get_name() or "", "title": window.get_name() or "", "active": states.contains(self.A.StateType.ACTIVE), "node": window, "pid": process})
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
        return self.act(self.element(number)) or ("focused" if self.focus(number) else "")

    def act(self, node):
        try:
            interface = node.get_action_iface()
            count = self.A.Action.get_n_actions(node) if interface else 0
            names = [(self.A.Action.get_action_name(node, index) or "").lower() for index in range(count)]
            order = [index for wanted in ("click", "press", "activate", "toggle", "jump", "open") for index, name in enumerate(names) if wanted in name] or [index for index, name in enumerate(names) if "focus" not in name]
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
        return ""

    def tree(self, words, patience=4):
        limit, found, self.shown = time.time() + patience, [], {}
        windows = self.look()
        fits = [item for item in windows if any(word in item["app"].lower() for word in words)] or [item for item in windows if any(word in item["title"].lower() for word in words)]
        for item in fits:
            place = len(found)
            self.shown[place] = f"{item['app']} {item['title']}"
            found.append((item["node"], -1, item["title"], "frame"))
            while place < len(found) < 2500 and time.time() < limit:
                try:
                    for index in range(min(found[place][0].get_child_count(), 80)):
                        child = found[place][0].get_child_at_index(index)
                        if child and child.get_state_set().contains(self.A.StateType.SHOWING):
                            found.append((child, place, (child.get_name() or child.get_description() or "").strip(), child.get_role_name()))
                except Exception:
                    pass
                place += 1
        return found

    def box(self, node):
        try:
            found = self.A.Component.get_extents(node, self.A.CoordType.WINDOW)
            return (found.x, found.y, found.width, found.height) if found.width > 0 and found.height > 0 else None
        except Exception:
            return None

    def chat(self, words, person):
        self.ringing, tree, wanted = None, self.tree(words), " ".join(person.lower().split())
        if not tree:
            return None
        inside = lambda place, roles: any(tree[step][3] in roles for step in above(tree, place))
        fields = [(box[1] + box[3], place, box) for place, item in enumerate(tree) if item[3] in ("entry", "text", "paragraph", "section") and item[0].get_state_set().contains(self.A.StateType.EDITABLE) and not re.search(SEARCH, item[2], re.I) for box in [self.box(item[0])] if box]
        _, field, pane = max(fields, default=(0, None, None))
        called = [place for place, item in enumerate(tree) if " ".join(item[2].lower().split()) == wanted and item[1] >= 0]
        if field is not None:
            top = above(tree, field)[-1]
            title = [" ".join(part.lower().split()) for part in re.split(r"\s[-–—|·]\s|[()@]", tree[top][2])]
            head = any(box and box[0] + box[2] / 2 > pane[0] - 40 and box[1] < pane[1] and not inside(place, self.ROWS) for place in called if above(tree, place)[-1] == top for box in [self.box(tree[place][0])])
            if wanted in title or head or re.search(rf"(?<!\w){re.escape(wanted)}(?!\w)", tree[field][2].lower()):
                self.ringing = tree[field][0]
                return {"open": True, "row": False, "window": self.shown[top], "lines": tree[field][0].get_state_set().contains(self.A.StateType.MULTI_LINE)}
        for place, item in enumerate(tree):
            name = " ".join(item[2].lower().split())
            if item[1] >= 0 and (name == wanted or re.match(rf"{re.escape(wanted)}\s?[,.:;·|\n]", name)):
                row = next((step for step in above(tree, place) if tree[step][3] in self.BUTTONS | self.LINES), None)
                if row is not None:
                    self.ringing = tree[row][0]
                    return {"open": False, "row": True, "window": self.shown[above(tree, place)[-1]]}
        return {"open": False, "row": False, "window": next(iter(self.shown.values()))}

    def holds(self):
        try:
            return self.written(self.ringing) if self.ringing else None
        except Exception:
            return None

    def ring(self, words, accept, decline, avoid):
        self.ringing, tree = None, self.tree(words)

        def said(box):
            return "\n".join(tree[place][2] for place in range(len(tree)) if tree[place][2] and box in above(tree, place))

        def fields(box):
            return any(tree[place][3] in ("entry", "text", "password text") and box in above(tree, place) for place in range(len(tree)))
        buttons = [place for place, item in enumerate(tree) if item[3] in self.BUTTONS and 0 < len(item[2]) < 60]
        yes = [place for place in buttons if re.search(accept, tree[place][2], re.I) and not re.search(avoid, tree[place][2], re.I)]
        no = [place for place in buttons if re.search(decline, tree[place][2], re.I)]
        for good, bad in ((good, bad) for good in yes for bad in no if good != bad):
            box = next((place for place in above(tree, good) if place in above(tree, bad)), None)
            if box is None or fields(box):
                continue
            for _ in range(5):
                higher = tree[box][1]
                if higher < 0 or fields(higher) or len(said(higher)) > 240:
                    break
                box = higher
            self.ringing = tree[good][0]
            return {"who": said(box)[:600] or "?", "clear": True, "window": self.shown[above(tree, good)[-1]]}
        return {"who": "", "clear": len({tree[place][2] for place in buttons}) > 5}

    def take(self):
        return self.act(self.ringing) if self.ringing else ""

    def grip(self):
        try:
            return bool(self.ringing and self.ringing.get_component_iface() and self.A.Component.grab_focus(self.ringing))
        except Exception:
            return False

    def seek(self, words, pattern):
        self.ringing, window = None, ""
        for place, item in enumerate(self.tree(words)):
            window = self.shown.get(place, window)
            if item[3] in self.BUTTONS and re.fullmatch(pattern, item[2], re.I):
                self.ringing = item[0]
                return {"window": window}
        return None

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
