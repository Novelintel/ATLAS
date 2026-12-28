import time

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk, WebKit2

from . import APP_ID, NAME, main
from .bus import bus

WIDTH = 660


class Bar:
    def __init__(self, application):
        self.window = Gtk.ApplicationWindow(application=application, title=f"{NAME} quick bar")
        self.window.set_icon_name(APP_ID)
        self.window.set_titlebar(Gtk.Fixed())
        self.window.set_decorated(False)
        self.window.set_resizable(False)
        self.window.set_type_hint(Gdk.WindowTypeHint.DIALOG)
        self.window.set_skip_taskbar_hint(True)
        self.window.set_keep_above(True)
        self.window.set_position(Gtk.WindowPosition.CENTER)
        visual = self.window.get_screen().get_rgba_visual()
        if visual:
            self.window.set_visual(visual)
        self.window.set_app_paintable(True)
        self.window.connect("notify::is-active", self.turned)
        self.window.connect("delete-event", lambda *_: self.hide() or True)
        self.view = WebKit2.WebView.new_with_context(WebKit2.WebContext.new_ephemeral())
        self.view.set_background_color(Gdk.RGBA(0, 0, 0, 0))
        self.view.set_size_request(WIDTH, 96)
        self.view.connect("decide-policy", self.decide)
        self.view.connect("context-menu", lambda *_: True)
        self.view.connect("web-process-terminated", lambda *_: GLib.timeout_add(500, self.load))
        self.window.add(self.view)
        self.aside = False
        self.left = -9
        self.load()

    def load(self):
        self.view.load_uri(f"{main.server.address}&go=quick")
        return False

    def decide(self, view, decision, kind):
        address = decision.get_navigation_action().get_request().get_uri() or "" if kind != WebKit2.PolicyDecisionType.RESPONSE else ""
        if kind == WebKit2.PolicyDecisionType.RESPONSE or address.startswith(f"http://127.0.0.1:{main.server.port}/") and kind == WebKit2.PolicyDecisionType.NAVIGATION_ACTION:
            return False
        decision.ignore()
        if address.startswith(("http://", "https://")):
            main.show_address(address)
        return True

    def turned(self, *_):
        if self.shown() and not self.window.is_active():
            self.left = time.monotonic()

    def shown(self):
        return self.window.get_visible()

    def show(self, bot_id="", talking=False, moment=0):
        bus.emit("quick", bot_id=bot_id, talking=talking)
        self.window.show_all()
        self.window.present_with_time(moment or Gtk.get_current_event_time())
        self.view.grab_focus()
        return False

    def used(self):
        return self.shown() and self.window.is_active() or time.monotonic() - self.left < 1

    def hide(self):
        if not self.aside:
            self.window.hide()
        return False

    def step(self, away):
        self.aside = away
        if away:
            self.window.hide()
        else:
            self.window.show_all()
            self.window.present()
        return False

    def size(self, height):
        self.view.set_size_request(WIDTH, max(60, min(620, height)))
        return False
