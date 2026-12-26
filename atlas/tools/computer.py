import functools
import time

from .. import desktop as control
from ..desktop import desktop
from ..permissions import allowed, is_payment, require
from ..store import settings
from . import choice, number, tool


def switched_on(run=None):
    return bool(settings.get("desktop"))


def guarded(group):
    def wrap(function):
        @functools.wraps(function)
        def work(run, *values, **named):
            try:
                return function(run, *values, **named)
            except control.Ended:
                desktop.release()
                allowed(run, group, "Go on using the desktop? The access was stopped, for example with the button in the top bar", "", False, True)
                return "The access to the desktop was stopped in between. Your user allows it again. Your last step may not have happened, so look at the screen before you go on"
        return work
    return wrap


@tool("screen_look", "See the desktop. 'elements' lists windows with numbered buttons and fields and is best for normal apps. 'screenshot' gives you a picture, use it for everything else or to check results.", {"mode": choice("How", "elements", "screenshot"), "window?": "Part of a window title or app name"}, "screen", lambda a: "looking at the screen", switched_on)
@guarded("screen")
def screen_look(run, mode="elements", window=""):
    require(run, "screen", "Look at the screen")
    if mode == "screenshot":
        path = desktop.shot()
        return {"text": "Screenshot of the whole screen. Positions go from 0 to 1000 in both directions, 0,0 is the top left corner.", "images": [str(path)]}
    return desktop.reader().describe(window)


@tool("desktop_act", "Use mouse and keyboard in any application. Click with an element number from screen_look, or with x and y from 0 to 1000 as seen in a screenshot.", {
    "action": choice("What to do", "click", "double_click", "right_click", "move", "drag", "type", "key", "scroll"), "element?": number("Element number", 1), "x?": {"type": "number", "description": "0 left to 1000 right"}, "y?": {"type": "number", "description": "0 top to 1000 bottom"},
    "to_x?": {"type": "number", "description": "End of a drag"}, "to_y?": {"type": "number", "description": "End of a drag"}, "text?": "Text to type, keys such as ctrl+s, or up or down for scroll",
}, "desktop", lambda a: {"type": "typing", "key": f"pressing {a.get('text', '')}", "scroll": "scrolling"}.get(a.get("action"), "using the mouse"), switched_on)
@guarded("desktop")
def desktop_act(run, action, element=None, x=None, y=None, to_x=None, to_y=None, text=""):
    name = desktop.reader().name(element) if element else ""
    target = f"'{name}'" if name else f"at {x}, {y}" if x is not None else ""
    require(run, "desktop", f"{action.replace('_', ' ').capitalize()} {target}".strip(), text, money=is_payment(name, text if action == "type" and any(char.isdigit() for char in text) and len(text) > 12 else ""))
    if action == "type":
        if element:
            if desktop.reader().fill(element, text):
                return "The text is in the field\n" + after(run)
            desktop.reader().focus(element)
            time.sleep(0.2)
        elif x is not None:
            desktop.click(x, y)
        desktop.type(text, run.cancel)
        return "Typed\n" + after(run)
    if action == "key":
        desktop.press(text)
        return f"Pressed {text}\n" + after(run)
    if action == "scroll":
        if x is not None:
            desktop.move(x, y)
        desktop.scroll("up" if "up" in text else "down")
        return "Scrolled\n" + after(run)
    if element and action in ("click", "double_click"):
        if desktop.reader().press(element):
            return f"Pressed {target}\n" + after(run)
        raise ValueError("This element cannot be pressed directly. Take a screenshot and click with x and y")
    if x is None or y is None:
        raise ValueError("Give x and y from 0 to 1000, or an element number")
    if action == "move":
        desktop.move(x, y)
    elif action == "drag":
        if to_x is None or to_y is None:
            raise ValueError("Give to_x and to_y")
        desktop.drag(x, y, to_x, to_y)
    else:
        desktop.click(x, y, "right" if action == "right_click" else "left", 2 if action == "double_click" else 1)
    return "Done\n" + after(run)


def after(run):
    time.sleep(0.5)
    try:
        return desktop.reader().describe(limit=60)[:3500]
    except control.DesktopError:
        return "Take a screenshot to see the result."


@tool("open_app", "Start an installed application or list all applications.", {"name": "Name of the app, or 'list'", "target?": "File or address to open with it"}, "desktop", lambda a: f"opening {a.get('name', 'an app')}")
def open_app(run, name, target=""):
    if name.strip().lower() == "list":
        return ", ".join(item["name"] for item in control.applications())
    require(run, "desktop", f"Open {name}", target)
    opened = control.launch(name, target)
    time.sleep(2.5)
    return f"{opened} is starting." + (" Use screen_look to continue" if switched_on() else "")
