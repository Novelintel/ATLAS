import os
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from base import Base, begin
from atlas import browser, desktop as control, windows
from atlas.agent import Run
from atlas.browser import BrowserError, Browsers, Closed, Guest
from atlas.engine import Cancel
from atlas.store import settings
from atlas.tasks import tasks
from atlas.tools import browsing, computer


def setUpModule():
    begin()


class Root:
    def __init__(self, *tabs):
        self.open, self.said = True, []
        self.tabs = [{"targetId": f"t{place}", "type": "page", "title": title, "url": url} for place, (title, url) in enumerate(tabs)]
        self.shown = "t0"

    def call(self, method, params=None, timeout=40, **extra):
        self.said.append((method, params or {}))
        if method == "Target.getTargets":
            return {"targetInfos": [*self.tabs, {"targetId": "w", "type": "service_worker", "title": "", "url": "https://a.org/w.js"}, {"targetId": "s", "type": "page", "title": "Settings", "url": "chrome://settings"}]}
        if method == "Target.attachToTarget":
            return {"sessionId": params["targetId"]}
        if method == "Target.createTarget":
            self.tabs.append({"targetId": f"t{len(self.tabs)}", "type": "page", "title": "", "url": params["url"]})
            return {"targetId": self.tabs[-1]["targetId"]}
        if method == "Runtime.evaluate":
            return {"result": {"value": 2 if extra.get("sessionId") == self.shown else 0}}
        return {}

    def expect(self, method, work, seconds=3, session=None):
        work()

    def close(self):
        self.open = False


class OpenTabTests(unittest.TestCase):
    def setUp(self):
        self.root = Root(("Mail", "https://mail.example.org/inbox"), ("Bees - Notes", "https://notes.example.org/bees?x=1"), ("Shop", "https://www.shop.example.com/"))
        self.guest = Guest("b", "brave", self.root)
        patch = mock.patch.object(browser.time, "sleep")
        patch.start()
        self.addCleanup(patch.stop)

    def tab(self):
        return self.guest.driver.tab

    def test_open_tabs_are_found(self):
        for wanted, tab in (("https://mail.example.org/inbox", "t0"), ("shop.example.com", "t2"), ("bees", "t1"), ("notes.example.org", "t1"), ("mail.example.org/inbox/", "t0")):
            self.guest.open(wanted)
            self.assertEqual(self.tab(), tab, wanted)
        self.assertEqual(len(self.root.tabs), 3)
        self.assertNotIn("Target.closeTarget", [method for method, _ in self.root.said])

    def test_the_tab_in_front(self):
        self.root.shown = "t1"
        self.guest.open("")
        self.assertEqual(self.tab(), "t1")

    def test_a_new_tab(self):
        with mock.patch.object(browser.Browser, "open") as opened:
            self.guest.open("https://new.example.org")
            self.guest.open("https://mail.example.org/inbox", new=True)
        self.assertEqual([call.args[0] for call in opened.call_args_list], ["https://new.example.org", "https://mail.example.org/inbox"])
        self.assertEqual(len(self.root.tabs), 5)

    def test_words_that_match_nothing(self):
        with self.assertRaisesRegex(BrowserError, "No open tab matches 'frogs in rain'.*Mail"):
            self.guest.open("frogs in rain")

    def test_own_pages_of_the_browser_stay_out(self):
        self.assertEqual([title for title, _ in self.guest.tabs()], ["Mail", "Bees - Notes", "Shop"])


class DoorTests(unittest.TestCase):
    def test_only_a_running_browser_counts(self):
        with tempfile.TemporaryDirectory() as home, socket.create_server(("127.0.0.1", 0)) as server, mock.patch.object(browser.Path, "home", return_value=Path(home)):
            self.assertEqual(browser.doors(), [])
            place = Path(home, "snap/brave/current/.config/BraveSoftware/Brave-Browser")
            place.mkdir(parents=True)
            port = server.getsockname()[1]
            (place / "DevToolsActivePort").write_text(f"{port}\n/devtools/browser/abc")
            old = Path(home, ".config/google-chrome")
            old.mkdir(parents=True)
            (old / "DevToolsActivePort").write_text("1\n/devtools/browser/old")
            self.assertEqual(browser.doors(), [("brave", f"ws://127.0.0.1:{port}/devtools/browser/abc")])


class KnockTests(unittest.TestCase):
    def borrow(self, link, patience=0.6, asks=None):
        with mock.patch.object(browser, "doors", return_value=[("brave", "ws://127.0.0.1:1/x")]), mock.patch.object(browser, "Link", link):
            self.browsers = getattr(self, "browsers", None) or Browsers()
            return self.browsers.borrow("b", Cancel(), asks, patience)

    def test_the_browser_asks_once(self):
        links = []
        one = self.borrow(lambda address, patience: links.append(address) or Root())
        self.assertEqual(one.title, "Brave")
        self.browsers.leave("b")
        self.borrow(lambda address, patience: links.append(address) or Root())
        self.assertEqual(len(links), 1)

    def test_no_and_nobody_there(self):
        def no(address, patience):
            raise Closed("no")
        with self.assertRaisesRegex(BrowserError, "did not allow"):
            self.borrow(no)
        told, late, gate = [], [], threading.Event()

        def slow(address, patience):
            gate.wait(5)
            late.append(Root())
            return late[0]
        with self.assertRaisesRegex(BrowserError, "nobody pressed Allow"):
            self.borrow(slow, 2, told.append)
        self.assertEqual(told, ["Brave"])
        gate.set()
        for _ in range(100):
            if late and not late[0].open:
                break
            time.sleep(0.02)
        self.assertFalse(late[0].open)

    def test_nothing_open(self):
        with mock.patch.object(browser, "doors", return_value=[]):
            self.assertIsNone(Browsers().borrow("b", Cancel()))


APPS = [{"id": "brave_brave.desktop", "name": "Brave", "about": "Browse the web"}, {"id": "org.gnome.Nautilus.desktop", "name": "Files", "about": "File manager"}, {"id": "firefox_firefox.desktop", "name": "Firefox", "about": "Web browser"}]


class WindowTests(Base):
    def setUp(self):
        super().setUp()
        self.run_ = Run(tasks.new_chat(self.bot), self.bot)
        self.shown, self.started = [], []
        hands = SimpleNamespace(windows=lambda: self.open, focus=lambda item: self.shown.append(item["node"]))
        self.open = []
        for place, name, value in (
            (control, "applications", lambda: APPS), (control, "installed", lambda: []), (control, "standard", lambda: "brave_brave.desktop"), (windows, "manager", lambda: hands),
            (control, "launch", lambda name, target="", readable=False, new=False: self.started.append((name, target, new)) or name),
        ):
            patch = mock.patch.object(place, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        for place, name, value in ((control.desktop, "turn", None), (control.desktop, "reader", SimpleNamespace(describe=lambda window, limit=0: f"[1] button in {window}")), (computer.live, "follow", None), (computer.sight, "screen", None), (computer.time, "sleep", None), (computer, "require", None), (browsing, "require", None)):
            patch = mock.patch.object(place, name, return_value=value)
            patch.start()
            self.addCleanup(patch.stop)
        settings.set("desktop", True)
        self.addCleanup(settings.set, "desktop", False)

    def window(self, app, title, node, active=False, pid=0):
        return {"app": app, "title": title, "node": node, "active": active, "pid": pid}

    def test_an_open_app_is_used(self):
        self.open = [self.window("org.gnome.Nautilus", "Films", 1), self.window("org.gnome.Nautilus", "Music", 2, True), self.window("brave-browser", "Mail - Brave", 3)]
        text = computer.open_app(self.run_, "files")
        self.assertIn("Files was already open", text)
        self.assertIn("2 windows: Films; Music", text)
        self.assertEqual((self.shown, self.started), ([2], []))

    def test_names_in_other_scripts(self):
        with mock.patch.object(control, "installed", lambda: []):
            files, music = {"id": "a.desktop", "name": "文件"}, {"id": "b.desktop", "name": "Музыка"}
            for app, name, title, wanted in ((files, "音乐", "歌曲", False), (files, "文件", "主页", True), (files, "", "", False), (music, "x", "Песня — Музыка", True), (music, "Файлы", "Дом", False)):
                self.assertEqual(control.belongs(app, self.window(name, title, 1)), wanted, (app, name, title))

    def test_a_closed_app_is_started(self):
        self.open = [self.window("brave-browser", "Mail - Brave", 3)]
        self.assertIn("files is starting", computer.open_app(self.run_, "files"))
        self.assertEqual(self.started, [("files", "", False)])

    def test_one_more_window_or_a_file(self):
        self.open = [self.window("org.gnome.Nautilus", "Films", 1)]
        computer.open_app(self.run_, "files", new=True)
        computer.open_app(self.run_, "files", "/tmp")
        self.assertEqual((self.started, self.shown), ([("files", "", True), ("files", "/tmp", False)], []))

    def test_the_browser_of_the_bot_is_not_the_one_of_the_user(self):
        with tempfile.TemporaryDirectory() as place:
            script = Path(place, "ATLAS-0123456789abcdef", "browser.py")
            script.parent.mkdir()
            script.write_text("import time; time.sleep(20)")
            process = subprocess.Popen(["python3", str(script)])
            self.addCleanup(process.wait)
            self.addCleanup(process.kill)
            time.sleep(0.2)
            self.open = [self.window("brave-browser", "A page - Brave", 5, pid=process.pid)]
            self.assertEqual(windows.opened("my browser"), ("Brave", []))
            other = Path(place, "ATLAS-upload.py")
            other.write_text("import time; time.sleep(20)")
            reader = subprocess.Popen(["python3", str(other)])
            self.addCleanup(reader.wait)
            self.addCleanup(reader.kill)
            time.sleep(0.2)
            self.assertFalse(windows.own({"pid": reader.pid}))
            self.open.append(self.window("brave-browser", "Mail - Brave", 6, pid=os.getpid()))
            self.assertEqual([item["node"] for item in windows.opened("browser")[1]], [6])

    def test_firefox_gets_no_advice_about_other_browsers(self):
        self.open = [self.window("Firefox", "Mail - Mozilla Firefox", 4, True)]
        with mock.patch.object(browser, "doors", return_value=[]), mock.patch.object(control, "standard", lambda: "firefox_firefox.desktop"):
            text = browsing.browser_open(self.run_, browser="user")
        self.assertIn("Firefox was already open", text)
        self.assertNotIn("chrome://", text)

    def test_a_browser_without_the_switch(self):
        self.open = [self.window("brave-browser", "Mail - Brave", 3, True)]
        with mock.patch.object(browser, "doors", return_value=[]):
            text = browsing.browser_open(self.run_, browser="user")
            self.assertIn("Brave was already open", text)
            self.assertIn("chrome://inspect/#remote-debugging", text)
            self.assertEqual(self.started, [])
            browsing.browser_open(self.run_, "example.org", "user")
            self.assertEqual(self.started, [("Brave", "https://example.org", False)])
            settings.set("desktop", False)
            with self.assertRaisesRegex(BrowserError, "chrome://inspect.*See and control the desktop"):
                browsing.browser_open(self.run_, browser="user")


if __name__ == "__main__":
    unittest.main()
