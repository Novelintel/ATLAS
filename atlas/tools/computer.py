import functools
import re
import time

from .. import desktop as control
from .. import sight, windows
from ..desktop import desktop
from ..live_view import live, possible
from ..log import log
from ..permissions import allowed, is_payment, require
from ..store import settings
from . import choice, number, tool


def switched_on(run=None):
    return bool(settings.get("desktop"))


def touch(run, *values, **named):
    require(run, *values, **named)
    sight.mark(run, "screen")


def guarded(group):
    def wrap(function):
        @functools.wraps(function)
        def work(run, *values, **named):
            try:
                desktop.turn(run)
                result = function(run, *values, **named)
                live.follow(run)
                sight.screen(run, result, live.on(run))
                return result
            except control.Ended:
                desktop.release()
                allowed(run, group, "Go on using the desktop? The access was stopped, for example with the button in the top bar", "", False, True)
                return "The access to the desktop was stopped in between. Your user allows it again. Your last step may not have happened, so look at the screen before you go on"
        return work
    return wrap


@tool("screen_look", "See the desktop. 'elements' lists windows with numbered buttons and fields and is best for normal apps. 'screenshot' gives you a picture, use it for everything else or to check results. For small things take a second screenshot with x and y: it enlarges that spot, and the numbers at its edges are the positions to click.", {
    "mode": choice("How", "elements", "screenshot"), "window?": "Part of a window title or app name", "x?": {"type": "number", "description": "Enlarge the picture around this position, 0 to 1000"}, "y?": {"type": "number", "description": "Enlarge the picture around this position, 0 to 1000"},
}, "screen", lambda a: "looking at the screen", switched_on)
@guarded("screen")
def screen_look(run, mode="elements", window="", x=None, y=None):
    x, y = place(x, y)
    touch(run, "screen", "Look at the screen")
    if mode == "screenshot":
        near = (float(x), float(y)) if x is not None and y is not None else None
        path = desktop.shot(near)
        return {"text": "Enlarged part of the screen. The numbers at the top are x and the numbers on the left are y, use them to click." if near else "Screenshot of the whole screen. Positions go from 0 to 1000 in both directions, 0,0 is the top left corner.", "images": [str(path)]}
    return desktop.reader().describe(window)


@tool("screen_watch", "Watch the screen for some seconds, for example a video, a game, an animation or a progress bar. You get up to six pictures in order that show how it changed.", {"seconds": number("How long to watch", 1, 60)}, "screen", lambda a: "watching the screen", possible)
@guarded("screen")
def screen_watch(run, seconds):
    touch(run, "screen", "Look at the screen")
    found = live.record(run, max(1, min(60, float(seconds))))
    if not found:
        return "The screen could not be seen"
    return {"text": f"Watched for {seconds} seconds. " + ("Nothing changed." if len(found) < 2 else "The pictures are from second " + ", ".join(f"{moment:.1f}" for moment, _ in found) + "."), "images": [path for _, path in found], "series": True}


def place(x, y):
    if x is None or isinstance(x, (int, float)):
        return x, y
    numbers = [float(value) for value in re.findall(r"-?\d+(?:\.\d+)?", str(x))]
    if len(numbers) == 4:
        return (numbers[0] + numbers[2]) / 2, (numbers[1] + numbers[3]) / 2
    if len(numbers) == 2:
        return numbers[0], numbers[1]
    raise ValueError("Give x and y as two numbers from 0 to 1000")


def stops(path, x, y, to_x, to_y):
    if path:
        numbers = [float(value) for value in re.findall(r"-?\d+(?:\.\d+)?", path)]
        points = ([] if x is None or y is None else [(x, y)]) + list(zip(numbers[::2], numbers[1::2]))
    else:
        points = [(x, y), (to_x, to_y)]
    if len(points) < 2 or any(None in point for point in points):
        raise ValueError("Give x, y, to_x and to_y, or a path with at least two points such as 100,200 300,250")
    return points[:200]


@tool("desktop_act", "Use mouse and keyboard in any application. Click with an element number from screen_look, or with x and y from 0 to 1000 as seen in a screenshot. The pointer goes there by itself in one movement, so never use hover before a click. hover is only for menus and hints that open when the pointer rests on them. Every action waits until the screen has settled and tells you if nothing changed. To arrange windows use window_act.", {
    "action": choice("What to do", "click", "double_click", "triple_click", "right_click", "middle_click", "type", "key", "scroll", "drag", "hover", "copy", "wait"), "element?": number("Element number", 1), "x?": {"type": "number", "description": "0 left to 1000 right"}, "y?": {"type": "number", "description": "0 top to 1000 bottom"},
    "text?": "For type the text. For key the keys, such as ctrl+s, or several after each other such as down, down, enter. For scroll up, down, left or right. For wait the text that should appear", "clear?": {"type": "boolean", "description": "For type: replace what is in the field"},
    "to_x?": {"type": "number", "description": "End of a drag"}, "to_y?": {"type": "number", "description": "End of a drag"}, "path?": "For drag through several points, for example to draw: 100,200 150,260 200,200", "hold?": "Keys held down during a click or drag, such as ctrl or shift",
    "amount?": {"type": "number", "description": "Steps for scroll, how often for key, seconds to hold for click or to wait at most for wait"},
}, "desktop", lambda a: {"type": "typing", "key": f"pressing {a.get('text', '')}", "scroll": "scrolling", "copy": "copying", "wait": "waiting"}.get(a.get("action"), "using the mouse"), switched_on)
@guarded("desktop")
def desktop_act(run, action, element=None, x=None, y=None, text="", clear=False, to_x=None, to_y=None, path="", hold="", amount=None):
    (x, y), (to_x, to_y) = place(x, y), place(to_x, to_y)
    if action == "wait":
        return waited(run, text, amount)
    name = desktop.reader().name(element) if element else ""
    target = f"'{name}'" if name else f"at {x}, {y}" if x is not None else ""
    touch(run, "desktop", f"{action.replace('_', ' ').capitalize()} {target}".strip(), text, money=is_payment(name, text if action == "type" and any(char.isdigit() for char in text) and len(text) > 12 else ""))
    desktop.seen = None
    if action == "type":
        return typed(run, element, x, y, text, clear)
    if action == "key":
        desktop.keys(text, times=max(1, min(50, int(amount or 1))))
        return after(run, f"Pressed {text}")
    if action == "copy":
        copied = desktop.copy()
        return f"Copied text:\n{copied[:12000]}" if copied else "Nothing was copied. Select the text first, for example with a triple click, a drag or ctrl+a"
    if action == "scroll":
        if x is not None and y is not None:
            desktop.move(x, y)
        desktop.scroll(next((word for word in ("up", "left", "right") if word in text.lower()), "down"), max(1, min(60, int(amount or 5))))
        return after(run, "Scrolled")
    if action == "drag":
        desktop.drag(stops(path, x, y, to_x, to_y), hold)
        return after(run, "Dragged")
    if element:
        x, y, answer = reached(element, action, target, hold)
        if answer:
            return after(run, answer)
    if x is None or y is None:
        raise ValueError("Give x and y from 0 to 1000, or an element number")
    if action == "hover":
        desktop.move(x, y)
        return after(run, "The pointer rests there")
    button = {"right_click": "right", "middle_click": "middle"}.get(action, "left")
    desktop.click(x, y, button, {"double_click": 2, "triple_click": 3}.get(action, 1), hold, float(amount or 0))
    return after(run, "Clicked", f"{action} {round(x)} {round(y)}")


def reached(element, action, target, hold):
    reader = desktop.reader()
    screen = desktop.connect()
    middle = reader.middle(element) if type(screen).__name__ == "XServer" else None
    if middle:
        return middle[0] / screen.width * 1000, middle[1] / screen.height * 1000, ""
    desktop.seen = desktop.picture()
    if action in ("click", "double_click") and not hold:
        done = reader.press(element)
        if done == "focused":
            desktop.press("space")
        if done:
            return None, None, f"Pressed {target}" if done != "selected" else f"Selected {target}. Press enter to open it"
    if action == "right_click" and reader.focus(element):
        desktop.press("shift+f10")
        return None, None, f"Opened the menu of {target}"
    raise ValueError("This element cannot be reached by its number. Take a screenshot and use x and y")


def typed(run, element, x, y, text, clear):
    if element:
        reader = desktop.reader()
        if reader.fill(element, text):
            return after(run, "The text is in the field")
        if not reader.focus(element):
            if reader.press(element) != "pressed":
                raise ValueError("This field cannot be reached by its number. Take a screenshot and use type with x and y")
        time.sleep(0.2)
        clear = True
    elif x is not None and y is not None:
        desktop.click(x, y)
        time.sleep(0.15)
    if clear:
        desktop.press("ctrl+a")
        if not text:
            desktop.press("delete")
    desktop.type(text, run.cancel)
    return after(run, "Typed")


def waited(run, text, amount):
    touch(run, "screen", "Look at the screen")
    limit = max(1, min(120, float(amount or 20)))
    until = time.time() + limit
    before = None if text else desktop.picture()
    while time.time() < until:
        run.cancel.wait(0.6)
        desktop.turn(run)
        if text:
            found = desktop.reader().describe()
            if text.lower() in found.lower():
                return f"'{text}' is there\n{found[:3500]}"
        else:
            now = desktop.picture()
            if before is None or now is None:
                break
            if control.differs(before, now):
                desktop.seen = before
                return after(run, "The screen changed")
    return after(run, f"'{text}' did not appear within {round(limit)} seconds. It may only be visible in a screenshot" if text else f"Waited up to {round(limit)} seconds, nothing changed")


def after(run, done, spot=""):
    changed = desktop.settle()
    same = changed is False and spot and run.still == spot
    run.still = spot if changed is False else ""
    note = ""
    if changed is False:
        note = ". Nothing on the screen changed" + (", for the second time. Do not try this again. Take a screenshot, enlarge the spot with x and y, or use another way such as a key or the menu" if same else ". If you expected something, check the position with an enlarged screenshot first" if spot else "")
    try:
        return f"{done}{note}\n" + desktop.reader().describe(limit=60)[:3500]
    except control.DesktopError:
        return f"{done}{note}. Take a screenshot to see the result."


@tool("window_act", "Arrange windows like a person: bring one to the front, maximize, restore, minimize, close, put it on the left, right, top or bottom half, move it, stretch it, or switch workspaces. place stretches a window so that its edges are at left, top, right and bottom from 0 to 1000 of the screen. Leave out edges that should stay where they are. Do this instead of dragging window borders.", {
    "action": choice("What to do", "list", "focus", "maximize", "restore", "minimize", "close", "left_half", "right_half", "top_half", "bottom_half", "place", "move", "workspace_left", "workspace_right", "to_workspace_left", "to_workspace_right", "to_monitor_left", "to_monitor_right", "show_desktop"),
    "window?": "Which window: part of its title or app name, or active for the one in front", "left?": number("New left edge", 0, 1000), "top?": number("New top edge", 0, 1000), "right?": number("New right edge", 0, 1000), "bottom?": number("New bottom edge", 0, 1000),
    "x?": number("For move: middle of the window", 0, 1000), "y?": number("For move: middle of the window", 0, 1000),
}, "desktop", lambda a: {"list": "looking at the windows", "place": "resizing a window", "focus": "switching to a window"}.get(a.get("action"), "arranging windows"), switched_on)
@guarded("desktop")
def window_act(run, action, window="", left=None, top=None, right=None, bottom=None, x=None, y=None):
    if action == "list":
        touch(run, "screen", "Look at the screen")
    else:
        if not window.strip() and action not in windows.WHOLE:
            raise ValueError("Say which window: its name, or active for the one in front")
        touch(run, "desktop", f"{action.replace('_', ' ').capitalize()} {window}".strip())
    return windows.arrange(action, window, left, top, right, bottom, x, y)


@guarded("desktop")
def present(run, name):
    app, found = windows.opened(name)
    if not found:
        return ""
    item = next((entry for entry in found if entry["active"]), found[0])
    try:
        shown = f"{windows.show(item)} is in front now"
    except control.DesktopError as error:
        shown = f"Its window is {item['app']} - {item['title']}, but it did not come to the front: {error}"
    more = f" It has {len(found)} windows: " + "; ".join(entry["title"] for entry in found[:12]) + ". Use window_act with focus for another one." if len(found) > 1 else ""
    return f"{app} was already open, so you use it as it is. {shown}.{more} Only if your user wants one more window, use open_app with new.\n" + desktop.reader().describe(f"{item['app']} {item['title']}", 60)[:3500]


@tool("open_app", "Use an installed application, or list all applications. If the app is already open, its open window comes to the front and you work in there, with everything your user has open in it. Otherwise the app is started.", {
    "name": "Name of the app, or 'list'", "target?": "File or address to open with it", "new?": {"type": "boolean", "description": "true opens one more window, although the app is already open. Only if your user wants that"},
}, "desktop", lambda a: f"opening {a.get('name', 'an app')}")
def open_app(run, name, target="", new=False):
    if name.strip().lower() == "list":
        return ", ".join(item["name"] for item in control.applications())
    require(run, "desktop", f"Open {name}", target)
    if switched_on() and not new and not target:
        try:
            shown = present(run, name)
        except (control.DesktopError, OSError) as error:
            log("desktop", f"open windows: {error}")
            shown = ""
        if shown:
            return shown
    opened = control.launch(name, target, switched_on(), new)
    time.sleep(2.5)
    return f"{opened} {'opens it' if target else 'is starting'}." + (" Use screen_look to continue" if switched_on() else "")
