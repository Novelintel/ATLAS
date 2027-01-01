import base64
import http.server
import inspect
import io
import os
import tempfile
import threading
import time
import unittest
import unittest.mock
import urllib.error
import zipfile
from datetime import datetime
from email.message import Message
from pathlib import Path
from types import SimpleNamespace

from base import PLACE, Base, begin, quiet
from atlas import agent, net, paths, permissions, routines, saving, sight, tools
from atlas.store import settings, store
from atlas.tasks import tasks
from atlas.tools import browsing, computer, web, work

DUCK = '<div class="result results_links"><a rel="nofollow" class="result__a" href="//duckduckgo.com/l/?uddg={address}&amp;rut=1">{title}</a><a class="result__snippet" href="x">{about}</a></div>'
START = '<a class="result-title result-link" href="{address}" target="_blank"><style>.a{{b:c}}</style><h2>{title}</h2></a><p class="description x">{about}</p>'
BING = '<li class="b_algo"><h2 class=""><a href="https://www.bing.com/ck/a?!&amp;&amp;p=1&amp;u=a1{address}&amp;ntb=1">{title}</a></h2><p>{about}</p></li>'


def setUpModule():
    begin()


def head(kind, **more):
    message = Message()
    message["Content-Type"] = kind
    for key, value in more.items():
        message[key.replace("_", "-")] = value
    return message


class Internet:
    def __init__(self, **pages):
        self.pages, self.asked = pages, []

    def __call__(self, url, method=None, headers=None, data=None, form=None, timeout=30, raw=False, limit=0, allowed=None):
        name = next((name for name in self.pages if name in url), None)
        self.asked.append(name)
        page = self.pages.get(name)
        if page is None:
            raise urllib.error.HTTPError(url, 429, "Too many", Message(), io.BytesIO(b""))
        if isinstance(page, dict):
            return page
        return page if isinstance(page, tuple) else (page.encode(), head("text/html"))


class SearchTests(Base):
    def setUp(self):
        super().setUp()
        web.kept.clear()
        web.resting.clear()
        self.run_ = agent.Run(tasks.new_chat(self.bot), self.bot)

    def look(self, internet, query="linked list python"):
        with unittest.mock.patch.object(web.net, "request", internet):
            return tools.call(tools.REGISTRY["web_search"], self.run_, {"query": query})

    def test_first_page_answers_and_is_remembered(self):
        internet = Internet(duckduckgo="".join(DUCK.format(address=f"https%3A%2F%2Fexample.org%2F{number}", title=f"Page <b>{number}</b>", about="All &amp; more") for number in range(4)))
        self.assertIn("Page 2\nhttps://example.org/2\nAll & more", self.look(internet))
        self.look(internet)
        self.assertEqual(internet.asked, ["duckduckgo"])

    def test_a_busy_page_is_left_alone_and_the_next_one_answers(self):
        internet = Internet(duckduckgo='<div class="anomaly-modal__box"></div>', startpage="".join(START.format(address=address, title="Lists", about="Text") for address in ("/advert", "https://a.org/1", "https://a.org/2", "https://a.org/3")))
        found = self.look(internet)
        self.assertIn("Lists\nhttps://a.org/1\nText", found)
        self.assertNotIn("advert", found)
        self.look(internet, "something else")
        self.assertEqual(internet.asked, ["duckduckgo", "startpage", "startpage"])

    def test_poor_answers_are_dropped(self):
        pack = lambda address: base64.urlsafe_b64encode(address.encode()).decode().rstrip("=")
        internet = Internet(duckduckgo="", bing=BING.format(address=pack("https://b.org/python-linked-list"), title="Linked list in Python", about="How") + BING.format(address=pack("https://bikes.org/"), title="List of bikes", about="Shop"), wikipedia={"query": {"search": [{"title": "Linked list", "snippet": "A <span>list</span>"}]}})
        found = self.look(internet)
        self.assertIn("https://b.org/python-linked-list", found)
        self.assertIn("https://en.wikipedia.org/wiki/Linked_list\nA list", found)
        self.assertNotIn("bikes", found)

    def test_nothing_found_names_another_way(self):
        internet = Internet(duckduckgo="", startpage="", bing="", wikipedia={"query": {"search": []}})
        self.assertIn("browser_open", self.look(internet))
        self.assertRaises(ValueError, self.look, Internet(), "nobody answers")

    def test_own_search_page_is_the_only_one(self):
        settings.set("search_page", "http://localhost:8080")
        self.addCleanup(settings.set, "search_page", "")
        internet = Internet(localhost={"results": [{"title": "Mine", "url": "https://c.org", "content": "Private"}]})
        self.assertEqual(self.look(internet), "Mine\nhttps://c.org\nPrivate")
        self.assertRaises(ValueError, self.look, Internet(duckduckgo="x"))
        self.assertEqual(internet.asked, ["localhost"])

    def read(self, page, url="https://example.org/page", **more):
        with unittest.mock.patch.object(web.net, "request", Internet(**{"example.org": page})), unittest.mock.patch.object(web, "public", lambda address: True):
            return tools.call(tools.REGISTRY["read_webpage"], self.run_, {"url": url, **more})

    def test_pages_in_every_writing_are_read(self):
        old = '<html><head><meta charset="iso-8859-1"><title>Gru\xdf</title></head><body><p>M\xfcller</p></body></html>'
        self.assertIn("Müller", self.read((old.encode("latin-1"), head("text/html"))))
        self.assertIn("Müller", self.read((old.encode("utf-8"), head("text/html; charset=made-up"))))
        self.assertIn("browser_open", self.read("<html><body><div id=app></div><script>" + "x" * 3000 + "</script></body></html>"))

    def test_long_pages_come_in_parts(self):
        page = "<html><body><p>" + "word " * 4000 + "</p></body></html>"
        self.assertIn("continue with start=9000", self.read(page))
        self.assertNotIn("continue with", self.read(page, start="18000"))

    def test_documents_and_pictures_on_the_web(self):
        box = io.BytesIO()
        with zipfile.ZipFile(box, "w") as file:
            file.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Inside a letter</w:t></w:r></w:p></w:body></w:document>')
        self.assertIn("Inside a letter", self.read((box.getvalue(), head(web.OFFICE + "wordprocessingml.document"))))
        self.assertIn("Inside a letter", self.read((box.getvalue(), head("application/octet-stream")), "https://example.org/letter.docx?x=1"))
        found = self.read((b"\x89PNG\r\n\x1a\n\0\0", head("image/png")), "https://example.org/cat")
        self.assertTrue(found["images"][0].endswith(".png") and str(paths.MEDIA) in found["images"][0])
        self.assertRaises(ValueError, self.read, (b"MZ\0\0\0", head("application/octet-stream")), "https://example.org/setup.exe")

    def test_a_page_cannot_lead_into_the_own_network(self):
        class Page(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(302 if self.path == "/away" else 200)
                self.send_header("Location", "/inside")
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"ok")

            def log_message(self, *rest):
                pass
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        address = f"http://127.0.0.1:{server.server_port}/away"
        self.assertFalse(web.public(address))
        self.assertRaises(ValueError, net.request, address, raw=True, allowed=web.public)
        self.assertEqual(net.request(address, raw=True, allowed=lambda address: True)[0], b"ok")
        self.assertEqual(net.request(address, raw=True)[0], b"ok")


class ValueTests(Base):
    def test_values_get_the_right_kind(self):
        fit = tools.fitted
        self.assertEqual([fit(value, {"type": "integer"}) for value in ("7", " 7.0 ", 7.0, 2.5, "many")], [7, 7, 7, 2.5, "many"])
        self.assertEqual([fit(value, {"type": "number"}) for value in ("2.5", "-3", "500,300")], [2.5, -3, "500,300"])
        self.assertEqual([fit(value, {"type": "boolean"}) for value in ("false", "True", "no", True)], [False, True, False, True])
        self.assertEqual([fit(value, {"type": "array"}) for value in ('["a", "b"]', "a, b", ["c"])], [["a", "b"], ["a", "b"], ["c"]])
        self.assertEqual([fit(value, {"type": "object"}) for value in ('{"a": 1}', "text", {"b": 2})], [{"a": 1}, "text", {"b": 2}])
        self.assertEqual([fit(value, {}) for value in (5, True, {"ä": 1}, "x")], ["5", "true", '{"ä": 1}', "x"])
        self.assertEqual([fit(value, tools.choice("", "top_half", "About you")) for value in ("Top half", "about_you", "else", "top_half")], ["top_half", "About you", "else", "top_half"])

    def test_tools_and_servers_get_them(self):
        seen = {}

        def run(run, on, times=3, names=None):
            seen.update(on=on, times=times, names=names)
        item = tools.Tool("sample", "", {"on": {"type": "boolean"}, "times?": tools.number(""), "names?": {"type": "array"}}, None, None, run, None)
        tools.call(item, None, {"on": "false", "times": None, "names": "a", "other": 1})
        self.assertEqual(seen, {"on": False, "times": 3, "names": ["a"]})
        tools.call(item, None, {"on": True, "times": "", "names": ""})
        self.assertEqual(seen, {"on": True, "times": 3, "names": None})
        self.assertRaisesRegex(ValueError, "times has to be a number", tools.call, item, None, {"on": True, "times": "many"})
        schema = {"properties": {"count": {"type": "integer"}, "any": {"type": ["string", "null"]}, "gone": {"type": "string"}, "kept": {}}, "required": ["kept"]}
        self.assertEqual(tools.shaped({"count": "4", "any": 5, "gone": None, "kept": None, "new": "x"}, schema), {"count": 4, "any": 5, "kept": None, "new": "x"})

    def test_unknown_words_never_do_something_else(self):
        run = agent.Run(tasks.new_chat(self.bot), self.bot)
        use = lambda name, **values: tools.call(tools.REGISTRY[name], run, values)
        use("schedule_routine", title="News", instructions="read", kind="daily", time="8")
        mine = lambda: store.all("routines", "bot_id=?", (self.bot["id"],))
        for action in ("resume", "remove"):
            self.assertRaisesRegex(ValueError, "one of these: list, delete, pause, start", use, "manage_routines", action=action, title="News")
        self.assertEqual(mine()[0]["enabled"], 1)
        use("manage_routines", action="Pause", title="news")
        self.assertEqual(mine()[0]["enabled"], 0)
        self.assertRegex(use("manage_routines", action="list"), "has not run yet$")
        task = store.put("tasks", {"bot_id": self.bot["id"], "state": "done", "title": "News"})
        store.change("routines", mine()[0]["id"], last_run=datetime(2026, 12, 31, 23, 30).timestamp(), last_task=task["id"])
        self.assertRegex(use("manage_routines", action="list"), r"last run Thursday, 31 December 2026 at 23:30 \(done\)$")
        store.delete("tasks", "id=?", (task["id"],))
        self.assertRegex(use("manage_routines", action="list"), "at 23:30$")
        self.assertRaises(ValueError, use, "update_profile", field="colour", text="x")
        self.assertNotIn("colour", store.get("bots", self.bot["id"])["persona"])
        given = {}
        item = tools.Tool("sample", "", {"shape?": tools.choice("", "wide", "tall"), "kind": lambda run: tools.choice("", "a", "b")}, None, None, lambda run, kind, shape="wide": given.update(kind=kind, shape=shape), None)
        tools.call(item, None, {"kind": "own", "shape": "round"})
        self.assertEqual(given, {"kind": "own", "shape": "wide"})

    def test_a_word_is_no_number(self):
        run = agent.Run(tasks.new_chat(self.bot), self.bot)
        self.assertRaisesRegex(ValueError, "left has to be a number", tools.call, tools.REGISTRY["remember_picture"], run, {"title": "Icon", "content": "Blue", "path": "x.png", "left": "abc"})

    def test_weekdays_are_never_lost(self):
        run = agent.Run(tasks.new_chat(self.bot), self.bot)
        plan = lambda **values: tools.call(tools.REGISTRY["schedule_routine"], run, {"title": "Water", "instructions": "drink", **values}) and store.all("routines", "bot_id=?", (self.bot["id"],))[-1]["plan"]
        self.assertEqual(plan(kind="daily", time="19:00", days=["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]), {"kind": "weekly", "time": "19:00", "days": [0, 1, 2, 3, 4]})
        self.assertEqual(plan(kind="daily", time="19:00", days=["every day"]), {"kind": "daily", "time": "19:00"})
        self.assertEqual(plan(kind="daily", time="19:00", days=[""]), {"kind": "daily", "time": "19:00"})
        self.assertEqual(time.strptime(plan(kind="once", time="18:00", days=["friday"])["at"], "%Y-%m-%dT%H:%M").tm_wday, 4)
        for values in ({"kind": "interval", "minutes": 30, "days": ["monday"]}, {"kind": "monthly", "time": "9:00", "days": ["monday"]}, {"kind": "once", "time": "9:00", "days": ["monday", "friday"]}):
            self.assertRaisesRegex(ValueError, "Weekdays only work", plan, **values)

    def test_days_are_told_and_understood(self):
        now = time.mktime((2026, 12, 28, 12, 0, 0, 0, 0, -1))
        self.assertEqual(agent.coming(now), "Tue 29 Dec, Wed 30 Dec, Thu 31 Dec, Fri 01 Jan 2027, Sat 02 Jan 2027, Sun 03 Jan 2027, Mon 04 Jan 2027")
        self.assertIn("Next days: ", agent.user_row(None, "", lately="")["extra"])
        self.assertNotIn("Next days: ", agent.user_row(None, "")["extra"])
        today = datetime.now()
        for text, days, clock in (("tonight 23:50", 0, "23:50"), ("day after tomorrow 20:00", 2, "20:00"), ("in 3 days at 9:00", 3, "09:00"), ("in 2 weeks 10:00", 14, "10:00")):
            when = routines.instant(text)
            self.assertEqual((when.date() - today.date()).days, days, text)
            self.assertEqual(when.strftime("%H:%M"), clock, text)

    def test_only_a_real_announcement_is_followed_up(self):
        for line in ("Done! To change the time, just let me know.", "If you want, I'll add a chart.", "I'll remind you at 7.", "I’ll let you know when it is done.", "I'll need your password.", "It works.\nI'll check it again tomorrow.", "Ich werde dich morgen erinnern.", "I'll do it. Agreed?", ""):
            self.assertFalse(agent.announces(line), line)
        for line in ("I'll create the file now.", "Let me check if it exists:", "Found it. Now I’ll fix config.json and test it.", "I'll need to look at the folder first", "Ich werde die Datei erstellen."):
            self.assertTrue(agent.announces(line), line)
        chat = tasks.new_chat(self.bot)

        def hidden(*steps):
            self.script(*steps)
            tasks.send(chat["id"], "please")
            quiet()
            return [row["content"] for row in store.messages(chat["id"]) if row.get("hidden")]
        self.assertEqual(hidden({"text": "All set. If you need more, just let me know."}), [])
        self.assertEqual(hidden({"calls": [("schedule_routine", {"title": "Tea", "instructions": "tell them", "kind": "daily", "time": "8"})]}, {"text": "I'll write to you then."}), [])
        self.assertEqual(hidden({"text": "I'll look for it now."}, {"text": "Here it is."}), ["Go ahead and do it now with your tools."])

    def test_notes_and_tasks_are_found_by_name(self):
        run = agent.Run(tasks.new_chat(self.bot), self.bot)
        use = lambda name, **values: tools.call(tools.REGISTRY[name], run, values)
        self.assertIn("under Knowledge", use("remember", section="Somewhere", title="Tea", content="green"))
        self.assertIn("[Knowledge] Tea", use("recall", query="tea"))
        self.assertRaisesRegex(ValueError, "Tea", use, "forget", title="Coffee")
        self.assertEqual(use("forget", title="[Knowledge] tea"), "Deleted Tea")
        store.put("tasks", {"id": "abc123", "bot_id": self.bot["id"], "chat_id": run.chat_id, "title": "Clean up", "state": "stopped", "started": 1, "updated": 1})
        self.assertRaisesRegex(ValueError, "Give the message", use, "manage_task", action="steer", id="clean up")
        self.assertRaisesRegex(ValueError, "no such task", use, "manage_task", action="steer", id="other")

    def test_special_files_never_block_a_bot(self):
        run, place = agent.Run(tasks.new_chat(self.bot), self.bot), PLACE / f"special-{self.bot['id']}"
        place.mkdir()
        os.mkfifo(place / "pipe.txt")
        (place / "note.txt").write_text("a green frog")
        done = []

        def body():
            use = lambda name, **values: tools.call(tools.REGISTRY[name], run, values)
            done.append(use("find_files", folder=str(place), text="green"))
            use("move_file", path=str(place / "pipe.txt"), to=str(place / "other.txt"))
            done.append(use("undo_changes", what="last"))
        worker = threading.Thread(target=body, daemon=True)
        worker.start()
        worker.join(10)
        self.assertEqual(len(done), 2)
        self.assertEqual(done[0], f"{place}/note.txt:1: a green frog")
        self.assertTrue((place / "pipe.txt").exists() and not (place / "other.txt").exists())

    def test_text_can_be_taken_out(self):
        run, file = agent.Run(tasks.new_chat(self.bot), self.bot), PLACE / "poem.txt"
        file.write_text("one\ntwo\nthree\n")
        use = lambda name, **values: tools.call(tools.REGISTRY[name], run, {"path": str(file), **values})
        use("edit_file", old="two\n", new="")
        self.assertEqual(file.read_text(), "one\nthree\n")
        self.assertRaises(ValueError, use, "edit_file", old="", new="x")
        self.assertRaises(ValueError, use, "edit_file", old="one")
        self.assertRaises(ValueError, use, "write_file")
        use("write_file", content="")
        self.assertEqual(file.read_text(), "")

    def test_every_tool_offers_what_it_accepts(self):
        for name, item in tools.REGISTRY.items():
            accepted = set(inspect.signature(item.run).parameters) - {"run"}
            self.assertEqual({key.rstrip("?") for key in item.fields}, accepted, name)

    def test_positions_in_one_value(self):
        self.assertEqual([computer.place(*pair) for pair in ((1, 2), (None, None), ("500, 300", None), ([10, 20, 30, 40], None))], [(1, 2), (None, None), (500, 300), (20, 30)])
        self.assertRaises(ValueError, computer.place, "left", None)

    def test_files_are_only_sent_with_the_right(self):
        store.change("bots", self.bot["id"], permissions={**self.bot["permissions"], "files_read": "deny"})
        run = agent.Run(tasks.new_chat(self.bot), self.bot)
        note, sent = PLACE / "note.txt", []
        note.write_text("hello")

        class Link:
            item = {"id": "one", "name": "Telegram"}

            def deliver(self, text, files):
                sent.append(files)
        with unittest.mock.patch.object(work.channels, "find", lambda bot, name: Link()):
            self.assertRaises(permissions.Denied, work.message_user, run, "Telegram", "Here", str(note))
            self.assertRaises(ValueError, work.message_user, run, "Telegram", "Here", str(PLACE / "missing.txt"))
            store.change("bots", self.bot["id"], permissions={**self.bot["permissions"], "files_read": "allow"})
            work.message_user(run, "Telegram", "Here", str(note))
        self.assertEqual(sent, [[str(note)]])


class SightTests(Base):
    def setUp(self):
        super().setUp()
        settings.set("desktop", True)
        self.addCleanup(settings.set, "desktop", False)
        self.run_ = agent.Run(tasks.new_chat(self.bot), self.bot)
        self.addCleanup(computer.desktop.leave, self.run_)
        self.reader = SimpleNamespace(describe=lambda *_, **__: "Open windows: Files - Music (active); Mail - Inbox\nElements of Files - Music:\n[1] button Back")

    def look(self, **values):
        with unittest.mock.patch.object(computer.desktop, "reader", lambda: self.reader), unittest.mock.patch.object(computer.desktop, "shot", lambda near=None: "/tmp/screen-x.jpg"):
            return tools.call(tools.REGISTRY["screen_look"], self.run_, values)

    def test_a_window_and_the_whole_screen(self):
        self.assertIsNone(self.run_.view()["place"])
        self.look(mode="elements")
        self.assertEqual((self.run_.place["kind"], self.run_.place["name"], self.run_.place["whole"]), ("screen", "Files - Music", False))
        self.look(mode="screenshot")
        self.assertEqual((self.run_.place["name"], self.run_.place["picture"], self.run_.place["whole"]), ("", "/tmp/screen-x.jpg", True))
        self.assertEqual(self.run_.view()["place"], self.run_.place)

    def test_nothing_is_shown_before_it_is_allowed(self):
        with unittest.mock.patch.object(computer, "require", side_effect=permissions.Denied("no")):
            self.assertRaises(permissions.Denied, self.look, mode="screenshot")
        self.assertIsNone(self.run_.place)

    def test_the_own_browser_and_other_work(self):
        page = SimpleNamespace(loads=saving.Loads(PLACE), look=lambda *_, **__: {"from": 0, "items": [], "length": 3, "height": 1, "view": 1, "top": 0, "title": "Shop", "url": "https://example.org/a", "text": "abc"})
        self.look(mode="screenshot")
        browsing.page_text(self.run_, page)
        self.assertEqual((self.run_.place["kind"], self.run_.place["name"], self.run_.place["whole"], self.run_.place["picture"]), ("page", "Shop", False, ""))
        sight.away(self.run_, "browser")
        self.assertTrue(self.run_.place)
        sight.away(self.run_, "terminal")
        self.assertIsNone(self.run_.place)

    def test_live_view_ends(self):
        sight.mark(self.run_, "screen", live=True, whole=True)
        sight.unlive(self.run_)
        self.assertFalse(self.run_.place["live"])

    def test_the_name_of_a_window(self):
        self.assertEqual(sight.window("Clicked\nOpen windows: A - b\nElements of A - b: c:\n[1] x"), "A - b: c")
        self.assertEqual(sight.window("Files - Music is in front"), "Files - Music")
        self.assertEqual(sight.window("Clicked. Take a screenshot to see the result."), "")


class SavingTests(Base):
    def setUp(self):
        super().setUp()
        self.folder = Path(tempfile.mkdtemp(dir=PLACE))
        self.loads = saving.Loads(self.folder)

    def chrome(self, name, content, guid="g1", state="completed"):
        self.loads.heard({"method": "Browser.downloadWillBegin", "params": {"guid": guid, "url": "https://example.org/x", "suggestedFilename": name}})
        (self.folder / guid).write_bytes(content)
        self.loads.heard({"method": "Browser.downloadProgress", "params": {"guid": guid, "receivedBytes": 5, "totalBytes": 10, "state": state}})

    def test_a_file_of_the_user_is_never_replaced(self):
        (self.folder / "cat.png").write_bytes(b"mine")
        self.chrome("cat.png", b"new")
        self.assertEqual((self.folder / "cat.png").read_bytes(), b"mine")
        self.assertEqual((self.folder / "cat (1).png").read_bytes(), b"new")
        self.assertIn("cat (1).png", self.loads.news())
        self.assertEqual(self.loads.news(), "")
        self.chrome("../../evil.png", b"x", "g2")
        self.assertEqual(len(list(self.folder.iterdir())), 3)
        self.assertTrue(all(item.resolve().parent == self.folder.resolve() for item in self.folder.iterdir()))

    def test_running_and_stopped(self):
        self.chrome("big.zip", b"half", state="inProgress")
        self.assertIn("50%", self.loads.news())
        self.loads.heard({"method": "Browser.downloadProgress", "params": {"guid": "g1", "state": "canceled"}})
        self.assertIn("stopped", self.loads.news())

    def test_firefox_without_an_end(self):
        self.loads.heard({"method": "browsingContext.downloadWillBegin", "params": {"navigation": "n", "url": "u", "suggestedFilename": "a.jpg"}})
        (self.folder / "a.jpg").write_bytes(b"")
        (self.folder / "a.xy.jpg.part").write_bytes(b"1")
        self.assertIn("still running", self.loads.news())
        (self.folder / "a.xy.jpg.part").replace(self.folder / "a.jpg")
        self.assertIn(str(self.folder / "a.jpg"), self.loads.news())

    def test_a_picture_gets_a_name_and_the_right_ending(self):
        found = {"url": "https://example.org/images/red%20cat.jpg?w=5", "name": "Cat", "picture": True}
        self.assertEqual(saving.store(self.folder, found, "image/jpeg", b"\x89PNG123").name, "red cat.png")
        self.assertEqual(saving.store(self.folder, {**found, "url": "data:image/gif;base64,x"}, "image/gif", b"GIF89a").name, "Cat.gif")
        self.assertRaises(ValueError, saving.store, self.folder, found, "text/html", b"<!DOCTYPE html>no")
        self.assertEqual(saving.split("data:text/plain;base64,aGk="), ("text/plain", b"hi"))


if __name__ == "__main__":
    unittest.main()
