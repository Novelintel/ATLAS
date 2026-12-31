import os
import signal
import subprocess
import time
import urllib.parse

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
try:
    gi.require_version("WebKit2", "4.1")
except ValueError:
    gi.require_version("WebKit2", "4.0")

from .hardware import hardware

if hardware.nvidia.handles:
    os.environ.setdefault("WEBKIT_DISABLE_DMABUF_RENDERER", "1")

from gi.repository import Gdk, Gio, GLib, Gtk, WebKit2

from . import APP_ID, NAME, main, paths, shortcut, sound, system
from .bus import bus
from .log import background, log, trace
from .store import settings
from .tasks import tasks


class Application(Gtk.Application):
    def __init__(self, hidden=False, quick=False):
        super().__init__(application_id=os.environ.get("ATLAS_APP_ID") or APP_ID, flags=Gio.ApplicationFlags.FLAGS_NONE)
        self.hidden = hidden
        self.quick = quick
        self.small = None
        self.window = None
        self.view = None
        self.leaving = False
        self.next = None
        self.crashes = []
        self.held = None
        self.style = Gtk.CssProvider()

    def do_startup(self):
        Gtk.Application.do_startup(self)
        GLib.set_prgname(APP_ID)
        GLib.set_application_name(NAME)
        self.held = main.lock()
        if not self.held:
            try:
                main.show_address((paths.DATA / "address").read_text())
            except OSError:
                log("main", "already running")
            self.quit()
            return
        main.begin()
        system.window = self
        action = Gio.SimpleAction.new("open-chat", GLib.VariantType.new("s"))
        action.connect("activate", lambda _, value: (self.present(), bus.emit("goto", chat_id=value.get_string())))
        self.add_action(action)
        action = Gio.SimpleAction.new("quick", None)
        action.connect("activate", lambda *_: self.switch_bar())
        self.add_action(action)
        background(shortcut.begin, name="shortcut")
        self.hold()
        for name in (signal.SIGINT, signal.SIGTERM):
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, name, self.leave)

    def do_activate(self):
        if self.hidden:
            self.hidden = False
            system.active = False
            if self.quick and main.server:
                self.switch_bar()
            return
        if main.server:
            if self.replace():
                return
            try:
                self.present()
            except Exception:
                trace("crash")
                main.show_address(main.server.address)

    def quick_key(self, moment=0):
        GLib.idle_add(self.switch_bar, moment)

    def switch_bar(self, moment=0):
        try:
            if self.small and self.small.used():
                self.small.left = -9
                self.small.hide()
            else:
                self.open_bar(moment=moment)
        except Exception:
            trace("crash")

    def open_bar(self, bot_id="", talking=False, moment=0):
        if not self.small:
            from .bar import Bar
            sound.announce()
            self.small = Bar(self)
        self.small.show(bot_id, talking, moment)
        return False

    def bar(self, talking=False, bot_id=""):
        GLib.idle_add(self.open_bar, bot_id, talking)

    def bar_aside(self, away):
        if self.small:
            GLib.idle_add(self.small.step, away)

    def bar_hide(self):
        if self.small:
            GLib.idle_add(self.small.hide)

    def bar_size(self, height):
        if self.small:
            GLib.idle_add(self.small.size, height)

    def build(self):
        sound.announce()
        self.window = Gtk.ApplicationWindow(application=self, title=NAME)
        self.window.set_icon_name(APP_ID)
        self.window.get_style_context().add_class("atlas-window")
        icon = paths.ASSETS / "icon.svg"
        if icon.exists() and not Gtk.IconTheme.get_default().has_icon(APP_ID):
            try:
                self.window.set_icon_from_file(str(icon))
            except GLib.Error as error:
                log("window", f"icon: {error.message}")
        size = settings.get("window_size") or [1280, 820]
        self.window.set_default_size(*size)
        self.window.set_size_request(420, 480)
        if settings.get("window_large"):
            self.window.maximize()
        bar = Gtk.HeaderBar(show_close_button=True, title=NAME)
        bar.get_style_context().add_class("atlas-bar")
        self.window.set_titlebar(bar)
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), self.style, Gtk.STYLE_PROVIDER_PRIORITY_USER)
        colours = settings.get("window_colours") or ["#1f1e1c", "#ece8e1", "#33312e"]
        self.colour(*colours)
        context = WebKit2.WebContext.new_ephemeral()
        self.view = WebKit2.WebView.new_with_context(context)
        options = self.view.get_settings()
        options.set_enable_developer_extras(bool(os.environ.get("ATLAS_DEVELOPER")))
        options.set_enable_webgl(True)
        options.set_enable_smooth_scrolling(True)
        if settings.get("soft_graphics"):
            options.set_hardware_acceleration_policy(WebKit2.HardwareAccelerationPolicy.NEVER)
        options.set_javascript_can_access_clipboard(True)
        options.set_enable_back_forward_navigation_gestures(False)
        back = Gdk.RGBA()
        back.parse(colours[0])
        self.view.set_background_color(back)
        self.view.connect("decide-policy", self.decide)
        self.view.connect("context-menu", self.menu)
        self.view.connect("web-process-terminated", self.broken)
        self.window.add(self.view)
        self.window.connect("delete-event", self.closing)
        self.window.connect("window-state-event", self.changed)
        self.window.connect("focus-in-event", lambda *_: self.look(True))
        self.window.connect("focus-out-event", lambda *_: self.look(False))
        self.load()

    def load(self):
        self.view.load_uri(main.server.address)
        return False

    def broken(self, *_):
        GLib.timeout_add(700, self.recover)

    def recover(self):
        now = time.time()
        self.crashes = [moment for moment in self.crashes if now - moment < 60] + [now]
        log("problem", f"The window content stopped working, time {len(self.crashes)} in a minute")
        if len(self.crashes) == 2:
            settings.set("soft_graphics", True)
            self.view.get_settings().set_hardware_acceleration_policy(WebKit2.HardwareAccelerationPolicy.NEVER)
        if len(self.crashes) < 4:
            self.load()
        elif len(self.crashes) == 4:
            main.show_address(main.server.address)
        return False

    def look(self, on):
        system.active = on
        return False

    def present(self):
        if not self.window:
            self.build()
        self.window.show_all()
        self.window.present()
        system.active = True

    def show(self):
        GLib.idle_add(lambda: self.present() and False)

    def paint(self, back, text, line):
        settings.set("window_colours", [back, text, line])
        GLib.idle_add(self.colour, back, text, line)

    def colour(self, back, text, line):
        self.style.load_from_data(
            f".atlas-window, .atlas-window:backdrop {{ background: {back}; }} "
            f".atlas-bar, .atlas-bar:backdrop {{ background: {back}; color: {text}; border: none; border-bottom: 1px solid {line}; box-shadow: none; min-height: 38px; }}"
            f".atlas-bar .title {{ color: {text}; font-weight: 600; opacity: .75; }} .atlas-bar button {{ color: {text}; background: none; border: none; box-shadow: none; text-shadow: none; -gtk-icon-shadow: none; }}"
            f".atlas-bar button:hover {{ background: {line}; }}".encode())
        return False

    def decide(self, view, decision, kind):
        if kind == WebKit2.PolicyDecisionType.RESPONSE:
            return False
        address = decision.get_navigation_action().get_request().get_uri() or ""
        own = f"http://127.0.0.1:{main.server.port}/"
        if address.startswith(own) and kind == WebKit2.PolicyDecisionType.NAVIGATION_ACTION or address == "about:blank":
            return False
        decision.ignore()
        if urllib.parse.urlsplit(address).scheme in ("http", "https", "mailto") and not address.startswith(own):
            main.show_address(address)
        return True

    def menu(self, view, menu, event, hit):
        if hit.context_is_editable() or hit.context_is_selection():
            for item in list(menu.get_items()):
                if item.get_stock_action() not in (WebKit2.ContextMenuAction.COPY, WebKit2.ContextMenuAction.CUT, WebKit2.ContextMenuAction.PASTE, WebKit2.ContextMenuAction.SELECT_ALL, WebKit2.ContextMenuAction.SPELLING_GUESS):
                    menu.remove(item)
            return False
        return True

    def changed(self, window, event):
        large = bool(event.new_window_state & Gdk.WindowState.MAXIMIZED)
        if event.changed_mask & Gdk.WindowState.MAXIMIZED:
            settings.set("window_large", large)
        return False

    def closing(self, *_):
        if not settings.get("window_large"):
            settings.set("window_size", list(self.window.get_size()))
        if self.leaving:
            return False
        if settings.get("keep_running"):
            self.finish(True)
            return True
        if any(run.task_id for run in list(tasks.runs.values())):
            bus.emit("closing")
            return True
        self.leave()
        return True

    def finish(self, keep):
        GLib.idle_add(self.hide if keep else self.leave)

    def hide(self):
        self.window.hide()
        system.active = False
        return False

    def replace(self, *options):
        seen = any(window and window.get_visible() for window in (self.window, self.small and self.small.window))
        if self.leaving or seen or not main.newer() or not main.idle():
            return False
        if system.greeted:
            os.environ["ATLAS_GREETED"] = "1"
        self.next = options
        self.leave()
        return True

    def renew(self):
        GLib.idle_add(lambda: self.replace("--background") and False)

    def restart(self):
        self.next = ()
        GLib.idle_add(self.leave)

    def leave(self):
        if self.leaving:
            return False
        self.leaving = True
        for window in (self.window, self.small and self.small.window):
            if window:
                window.hide()
        GLib.timeout_add(50, self.end)
        return False

    def end(self):
        shortcut.close()
        main.finish()
        self.release()
        self.quit()
        return False

    def notify(self, title, text, chat_id):
        def send():
            note = Gio.Notification.new(title)
            note.set_body(text)
            note.set_icon(Gio.ThemedIcon.new(APP_ID))
            if chat_id:
                note.set_default_action_and_target("app.open-chat", GLib.Variant("s", chat_id))
            self.send_notification(chat_id or None, note)
            if settings.get("notify_sound"):
                try:
                    subprocess.Popen(["canberra-gtk-play", "-i", "message"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                except OSError:
                    pass
            return False
        GLib.idle_add(send)
