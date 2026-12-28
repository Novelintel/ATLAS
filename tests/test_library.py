import os
import shutil
import time
import zipfile
from pathlib import Path
from unittest import mock

from base import PLACE, Base, begin
from atlas import agent, bots, documents, library as search, tools
from atlas.library import library, pieces
from atlas.permissions import Denied
from atlas.store import settings
from atlas.tasks import tasks


def setUpModule():
    begin()


class LibraryTests(Base):
    def setUp(self):
        self.folder = Path(PLACE) / "my files"
        shutil.rmtree(self.folder, ignore_errors=True)
        self.folder.mkdir()
        settings.set("library", [])

    def tearDown(self):
        library.close()
        settings.set("library", [])
        library.start()

    def fill(self, **files):
        for name, text in files.items():
            name, _, ending = name.rpartition("_")
            (self.folder / f"{name}.{ending}").write_text(text, "utf-8")

    def ready(self):
        limit = time.time() + 20
        while (library.reading() or not library.now.get("finished")) and time.time() < limit:
            time.sleep(0.02)
        self.assertTrue(library.now.get("finished"), library.view())

    def names(self, text):
        return [item["name"] for item in library.search(text)]

    def test_words_are_found_in_many_forms(self):
        self.fill(rent_txt="Mietvertrag\n\nDie Haftpflichtversicherung zahlt der Mieter.\nDie Kündigungsfrist beträgt drei Monate.", garden_md="# Plan\n\n## Roses\n\nWater the roses twice a week.\n\n## Trees\n\nThe apple tree needs pruning.")
        library.add(str(self.folder))
        self.ready()
        for text in ("Haftpflichtversicherung", "Versicherung", "versicherungen", "KUNDIGUNGSFRIST", "Kündigungsfristen", "rent"):
            self.assertEqual(self.names(text)[:1], ["rent.txt"], text)
        for text in ("rose", "aple", "pruned trees"):
            self.assertEqual(self.names(text)[:1], ["garden.md"], text)
        self.assertEqual(library.search("apple")[0]["place"], "Trees")
        self.assertEqual(self.names("zzzz"), [])
        self.assertEqual(self.names('"" OR ('), [])

    def test_changes_are_noticed(self):
        self.fill(one_txt="The blue boat sails on Monday.", two_txt="A red car stands in the garage.")
        library.add(str(self.folder))
        self.ready()
        self.assertEqual(self.names("boat"), ["one.txt"])
        (self.folder / "one.txt").write_text("Only a green bicycle is left here.")
        (self.folder / "two.txt").unlink()
        library.start()
        self.ready()
        self.assertEqual((self.names("boat"), self.names("garage"), self.names("bicycle")), ([], [], ["one.txt"]))
        library.remove(str(self.folder))
        self.assertFalse(search.place().exists())
        with self.assertRaises(ValueError):
            library.search("bicycle")

    def test_private_and_broken_files_stay_out(self):
        self.fill(good_txt="A lighthouse keeper writes letters.")
        for name in (".hidden", ".ssh", "node_modules"):
            (self.folder / name).mkdir()
            (self.folder / name / "a.txt").write_text("lighthouse")
        (self.folder / "credentials.txt").write_text("lighthouse")
        (self.folder / "bad.docx").write_bytes(b"lighthouse")
        (self.folder / "strange.txt").write_bytes(b"lighthouse\0\0")
        os.symlink("/", self.folder / "round")
        library.add(str(self.folder))
        self.ready()
        self.assertEqual(self.names("lighthouse"), ["good.txt"])
        self.assertEqual(sorted(Path(item["path"]).name for item in library.problems()), ["bad.docx", "strange.txt"])
        self.assertEqual(library.view()["files"], 3)
        for wrong in ("/", str(self.folder / "missing"), str(self.folder / "node_modules")):
            with self.assertRaises(ValueError):
                library.add(wrong)

    def test_an_index_that_is_damaged_is_built_again(self):
        self.fill(a_txt="The old mill stands by the river.")
        library.add(str(self.folder))
        self.ready()
        for path in search.paths.DATA.glob("library.db*"):
            path.unlink()
        search.place().write_bytes(b"this is no database" * 200)
        library.start()
        while library.reading():
            time.sleep(0.02)
        time.sleep(0.2)
        library.start()
        self.ready()
        self.assertEqual(self.names("mill"), ["a.txt"])

    def test_places(self):
        paged = pieces("First page words here\n\fSecond page words here\n\fThird page words", "page")
        self.assertEqual([item["place"] for item in paged], ["page 1", "page 2", "page 3"])
        table = "## Costs\n| | A | B |\n|---|---|---|\n| 1 | Item | Price |\n" + "\n".join(f"| {row} | Thing number {row} with a long name | {row * 3} |" for row in range(2, 90))
        rows = pieces(table, "sheet")
        self.assertGreater(len(rows), 1)
        self.assertTrue(all("Item" in item["text"] and item["place"].startswith("sheet Costs") for item in rows))
        long = pieces("word " * 2000)
        self.assertTrue(all(len(item["text"]) <= 1700 for item in long) and len(long) > 5)
        self.assertEqual(pieces(" \n\n--\n"), [])

    def test_the_bot_names_its_source(self):
        self.fill(contract_txt="Pets are allowed after agreement with the landlord.", other_txt="Nothing about animals or pets here, only landlord gossip.")
        library.add(str(self.folder))
        self.ready()
        bot = bots.create("Librarian", preset="balanced")
        chat = tasks.new_chat(bot)
        run = agent.Run(chat, bot)
        self.assertIn("search_library", [item.name for item in tools.offered(run)])
        self.assertIn(str(self.folder), agent.system_prompt(run))
        found = tools.call(tools.REGISTRY["search_library"], run, {"query": "pets landlord"})
        self.assertIn("contract.txt (line 1)", found["text"])
        named = agent.named(found["sources"], "Pets are allowed (contract.txt).")
        self.assertEqual([item["name"] for item in named], ["contract.txt"])
        with self.assertRaises(Denied):
            tools.call(tools.REGISTRY["search_library"], run, {"query": "pets", "folder": str(search.paths.DATA)})
        with mock.patch("atlas.permissions.rule", return_value="deny"):
            self.assertNotIn("search_library", [item.name for item in tools.offered(run)])
            self.assertNotIn(str(self.folder), agent.system_prompt(run))
        settings.set("library", [])
        self.assertNotIn("search_library", [item.name for item in tools.offered(run)])

    def test_books_and_mails(self):
        book = self.folder / "b.epub"
        with zipfile.ZipFile(book, "w") as box:
            box.writestr("META-INF/container.xml", '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="O/c.opf"/></rootfiles></container>')
            box.writestr("O/c.opf", '<package xmlns="http://www.idpf.org/2007/opf" xmlns:dc="http://purl.org/dc/elements/1.1/"><metadata><dc:title>Garden</dc:title></metadata><manifest><item id="a" href="one%20a.xhtml"/><item id="b" href="two.xhtml"/></manifest><spine><itemref idref="b"/><itemref idref="a"/></spine></package>')
            box.writestr("O/one a.xhtml", "<html><body><h1>One</h1><p>Roses &amp; tulips.</p></body></html>")
            box.writestr("O/two.xhtml", "<html><body><h1>Two</h1><p>Trees.</p><script>no()</script></body></html>")
        self.assertEqual(documents.extract(book), "# Garden\n\n# Two\n\nTrees.\n\n# One\n\nRoses & tulips.")
        mail = self.folder / "m.eml"
        mail.write_text("From: Anna <anna@example.com>\nSubject: =?utf-8?q?Gr=C3=BC=C3=9Fe?=\nMIME-Version: 1.0\nContent-Type: text/html; charset=utf-8\n\n<p>The date is <b>Friday</b>.</p>\n")
        self.assertEqual(documents.extract(mail), "From: Anna <anna@example.com>\nSubject: Grüße\n\nThe date is Friday.")
