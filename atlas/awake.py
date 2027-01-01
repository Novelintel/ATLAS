from .events import battery
from .log import log
from .store import settings

NAME, PATH = "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop"
SLEEP = 4


class Awake:
    def __init__(self):
        self.held, self.tried = "", False

    def call(self, path, face, method, values=None):
        from gi.repository import Gio
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        return bus.call_sync(NAME, path, f"org.freedesktop.portal.{face}", method, values, None, Gio.DBusCallFlags.NONE, 5000, None)

    def wanted(self):
        from .tasks import tasks
        return bool(tasks.runs) and bool(settings.get("stay_awake")) and not (battery() or (0, False))[1]

    def tick(self):
        wanted = self.wanted()
        if wanted and not self.held and not self.tried:
            self.tried = True
            try:
                from gi.repository import GLib
                self.held = self.call(PATH, "Inhibit", "Inhibit", GLib.Variant("(sua{sv})", ("", SLEEP, {"reason": GLib.Variant("s", "Bots are working")}))).unpack()[0]
            except Exception as error:
                log("awake", str(error))
        if not wanted:
            self.tried = False
            self.release()

    def release(self):
        held, self.held = self.held, ""
        if held:
            try:
                self.call(held, "Request", "Close")
            except Exception as error:
                log("awake", str(error))


awake = Awake()
