import os
import shutil
import sys
import unittest
import unittest.mock
import zipfile
from pathlib import Path
from xml.etree import ElementTree

sys.dont_write_bytecode = True
sys.path[:0] = [str(Path(__file__).resolve().parent)]

from base import PLACE, Base, begin, quiet, wait
from PIL import Image
from atlas import documents, permissions, undo
from atlas.office import edit_pdf, look, markup, preview, slides
from atlas.office.formulas import Book, Problem, Unknown, check, shown
from atlas.store import store
from atlas.tasks import tasks
from atlas.tools import papers



def setUpModule():
    begin()


REPORT = """# Shop report

The **shop** did well. See [the site](https://example.org).

## Sales

| Month | Sales | Costs |
|---|---:|---:|
| October | 1,200 | 800 |
| November | 1,450 | 870 |

```chart
type: bar
title: Sales
```

1. First
2. Second
   - inner

- [x] done

> A quote

```python
print("hi")
```

[new page]

## End

Bye.
"""
BUDGET = """# Budget

| Month | Sales | Costs | Profit | Margin |
|---|---|---|---|---|
| January | €1,200.00 | €800.00 | =B2-C2 | =D2/B2 |
| February | €1,450.50 | €870.00 | =B3-C3 | =D3/B3 |
| March | €2,000.00 | €1,000.00 | =B4-C4 | =D4/B4 |
| Total | =SUM(B2:B4) | =SUMME(C2:C4) | =SUM(D2:D4) | =D5/B5 |

```chart
type: line
values: Sales, Profit
```

# Staff

| Name | Start | Pay |
|---|---|---|
| Anna | 2024-03-01 | $25 |
"""


class OfficeBase(Base):
    def setUp(self):
        super().setUp()
        self.place = PLACE / f"office-{self.bot['id']}"
        self.place.mkdir()

    def use(self, name, args):
        self.script({"calls": [(name, args)]}, {"text": "done"})
        chat = tasks.new_chat(self.bot)
        tasks.send(chat["id"], "go")
        self.assertTrue(wait(lambda: any(row["role"] == "tool" for row in store.messages(chat["id"])), 40))
        quiet()
        self.chat = chat
        return next(row for row in store.messages(chat["id"]) if row["role"] == "tool")

    def make(self, name, content, **more):
        path = self.place / name
        row = self.use("create_document", {"path": str(path), "content": content, **more})
        self.assertTrue(row["ok"], row["content"])
        return path, row["content"]

    def change(self, path, action, good=True, **more):
        row = self.use("edit_document", {"path": str(path), "action": action, **more})
        self.assertEqual(row["ok"], good, row["content"])
        return row["content"]

    def sound(self, path):
        with zipfile.ZipFile(path) as box:
            names = set(box.namelist())
            for name in names:
                if name.endswith((".xml", ".rels")):
                    ElementTree.fromstring(box.read(name))
            types = ElementTree.fromstring(box.read("[Content_Types].xml"))
            for item in types:
                if item.get("PartName"):
                    self.assertIn(item.get("PartName")[1:], names)
            for name in names:
                if name.endswith(".rels"):
                    folder = name.replace("_rels/", "").rsplit("/", 1)[0] + "/" if name.count("/") > 1 else ""
                    for item in ElementTree.fromstring(box.read(name)):
                        if item.get("TargetMode") != "External":
                            target = item.get("Target")
                            self.assertIn(target[1:] if target.startswith("/") else os.path.normpath(folder + target), names, name)


class MarkupTests(unittest.TestCase):
    def test_blocks(self):
        kinds = [block["kind"] for block in markup.blocks(REPORT)]
        self.assertEqual(kinds, ["heading", "text", "heading", "table", "chart", "list", "list", "quote", "code", "break", "heading", "text"])
        table = markup.blocks(REPORT)[3]
        self.assertEqual((table["head"], table["sides"]), (["Month", "Sales", "Costs"], ["", "right", "right"]))
        chart = markup.blocks(REPORT)[4]
        self.assertEqual((chart["labels"], [row["values"] for row in chart["series"]]), (["October", "November"], [[1200, 1450], [800, 870]]))

    def test_marks_inside_text(self):
        self.assertEqual(markup.runs("a **b *c*** `d*e*` [f](https://g.h)"), [("a ", frozenset(), ""), ("b ", frozenset({"bold"}), ""), ("c", frozenset({"bold", "italic"}), ""), (" ", frozenset(), ""), ("d*e*", frozenset({"code"}), ""), (" ", frozenset(), ""), ("f", frozenset(), "https://g.h")])
        self.assertEqual(markup.plain(markup.runs("snake_case_name and 2*3*4")), "snake_case_name and 2*3*4")

    def test_numbers(self):
        for text, wanted in (("1,234.50", (1234.5, "#,##0.00")), ("1.234,50 €", (1234.5, '#,##0.00" €"')), ("12%", (0.12, "0%")), ("$5", (5, '"$"#,##0')), ("-3", (-3, "")), ("007", None), ("+49 170", None), ("12.03.2026", None), ("abc", None)):
            self.assertEqual(markup.number(text), wanted, text)

    def test_charts_the_way_models_write_them(self):
        plain = "type: bar\ntitle: Sales\n"
        table = "| Quarter | Sales |\n|---|---|\n| Q1 | 28,000 |\n| Q2 | 32,000 |\n\n"
        for text in (
            f"```chart\n{plain}labels: Q1, Q2\nSales: 28000, 32000\n```", f"chart\n{plain}labels: Q1, Q2\nseries:\n  - name: Sales\n    values: 28000, 32000\n",
            f"```chart\n{plain}labels: [\"Q1\", \"Q2\"]\nseries:\n- name: \"Sales\"\n  data: [28000, 32000]\n```", f"```yaml\nchart\n{plain}labels:\n  - Q1\n  - Q2\nseries:\n  - name: Sales\n    values:\n      - 28000\n      - 32000\n```",
            "```chart\n{\"type\": \"bar\", \"data\": {\"labels\": [\"Q1\", \"Q2\"], \"datasets\": [{\"label\": \"Sales\", \"data\": [28000, 32000]}]}}\n```", f":::chart\n{plain}data:\n  Q1: 28000\n  Q2: 32000\n:::",
            f"[chart]\n{plain}labels: Q1, Q2\nvalues: 28,000, 32,000\n[/chart]", f"{table}```chart\n{plain}```", f"{table}chart:\ntype: bar\nvalues: Sales\n",
            f"chart\n```\n{plain}labels: Q1, Q2\nSales: 28000, 32000\n```", f"chart\n```\n{plain}labels: Q1, Q2\nSales: 28000, 32000\n```\n```",
        ):
            found = markup.blocks(f"{text}\nAnd the text goes on.")
            chart = next(block for block in found if block["kind"] == "chart")
            self.assertEqual((chart["labels"], [(row["name"], row["values"]) for row in chart["series"]]), (["Q1", "Q2"], [("Sales", [28000, 32000])]), text)
            self.assertEqual(markup.plain(found[-1]["runs"]), "And the text goes on.", text)
        self.assertEqual([block["kind"] for block in markup.blocks("Chart\n\nThe chart shows: a lot.\n\n# Chart\n\ntype: some text")], ["text", "text", "heading", "text"])

    def test_chart_with_own_numbers(self):
        chart = markup.chart(["type: pie", "labels: A, B", "Time: 3, 4.5"])
        self.assertEqual((chart["type"], chart["labels"], chart["series"][0]["values"]), ("pie", ["A", "B"], [3, 4.5]))


class FormulaTests(unittest.TestCase):
    CELLS = {(1, 1): "Name", (2, 1): "Sales", (1, 2): "Anna", (2, 2): 100, (1, 3): "Ben", (2, 3): 250.5, (1, 4): "Anna", (2, 4): 50}

    def solve(self, formula):
        book = Book({"Sheet": {**self.CELLS, (9, 9): formula}, "Other one": {(1, 1): 7}})
        try:
            return book.value("Sheet", 9, 9)
        except Problem as problem:
            return str(problem)

    def test_results(self):
        for formula, wanted in {
            "=SUM(B2:B4)": 400.5, "=B2-B4*2": 0, "=-2^2": 4, "=10%*50": 5, "=SUMIF(A:A,\"Anna\",B:B)": 150, "=VLOOKUP(\"Ben\",A2:B4,2,FALSE)": 250.5, "=ROUND(1.005,2)": 1.01, "=B2/0": "#DIV/0!", "=IFERROR(B2/0,\"-\")": "-", "='Other one'!A1+1": 8,
            "=WENN(B2>99;\"ja\";\"nein\")": "ja", "=SUMME(B2;0,5)": 100.5, "=TEXT(DATE(2026,12,27),\"dd.mm.yyyy\")": "27.12.2026", "=COUNTIFS(A2:A4,\"Anna\",B2:B4,\">60\")": 1, "=INDEX(A2:B4,MATCH(250.5,B2:B4,0),1)": "Ben", "=SUMPRODUCT((A2:A4=\"Anna\")*B2:B4)": 150, "=I9+1": "#REF!", "=\"a\"&1+1": "a2",
            "=XLOOKUP(\"Zoe\",A2:A4,B2:B4,\"nobody\")": "nobody", "=DATEDIF(DATE(2020,5,17),DATE(2026,5,16),\"Y\")": 5, "=EOMONTH(DATE(2026,1,31),1)": 46081, "=MOD(-3,5)": 2,
            "=WEEKDAY(DATE(2026,12,28),11)": 1, "=WEEKDAY(DATE(2026,12,28))": 2, "=WEEKDAY(1,9)": "#NUM!", "=DATEDIF(DATE(2020,5,17),DATE(2026,5,16),\"YM\")": 11, "=2^3^2": 64, "=2^0.5": 2 ** 0.5, "=(-8)^(1/3)": "#NUM!", "=10^100000000": "#NUM!", "=FACT(5)": 120,
        }.items():
            self.assertEqual(self.solve(formula), wanted, formula)

    def test_wrong_formulas_are_named(self):
        for formula in ("=TOTAL(B2)", "=B2+", "=SUM(B2", "=== title"):
            with self.assertRaises(ValueError, msg=formula):
                check(formula)
        check("=FILTER(A2:A4,B2:B4>60)")
        with self.assertRaises(Unknown):
            Book({"Sheet": {(1, 1): "=RAND()"}}).value("Sheet", 1, 1)

    def test_shown(self):
        for value, pattern, wanted in ((1234.5, "#,##0.00", "1,234.50"), (0.256, "0.0%", "25.6%"), (-5, '"$"#,##0', "-$5"), (46383, "yyyy-mm-dd", "2026-12-27"), (0.5, "hh:mm", "12:00"), (3.0, "", "3"), (True, "", "TRUE"), (None, "", "")):
            self.assertEqual(shown(value, pattern), wanted)


class PaperTests(OfficeBase):
    def test_word(self):
        path, said = self.make("report.docx", REPORT, colour="green")
        self.sound(path)
        text = documents.extract(path)
        for part in ("# Shop report", "# Sales", "| November | 1,450 | 870 |", "- Second", "  - inner", "A quote", 'print("hi")'):
            self.assertIn(part, text)
        self.assertIn("Replaced 1 place", self.change(path, "replace", find="The shop did well", text="The shop did very well"))
        self.assertIn("Added", self.change(path, "add", text="## Rent\n\nIt went up.", where="Sales"))
        text = documents.extract(path)
        self.assertLess(text.index("November"), text.index("# Rent"))
        self.assertLess(text.index("# Rent"), text.index("# End"))
        self.change(path, "remove", where="November")
        self.change(path, "remove", where="End")
        text = documents.extract(path)
        self.assertIn("The shop did very well", text)
        self.assertNotIn("November", text)
        self.assertNotIn("Bye.", text)
        self.sound(path)
        self.assertIn("not found", self.change(path, "replace", False, find="missing words", text="x"))

    def test_word_keeps_the_marks_of_a_text(self):
        path, _ = self.make("marks.docx", "Dear **Mr. Smith**, hello\u00a0there.")
        self.change(path, "replace", find="Smith, hello there", text="Jones, good day")
        with zipfile.ZipFile(path) as box:
            data = box.read("word/document.xml").decode()
        self.assertEqual(documents.extract(path), "Dear Mr. Jones, good day.")
        self.assertRegex(data, r"<w:b ?/></w:rPr><w:t [^>]*>Mr\. Jones, good day</w:t>")

    def test_result_names_the_parts(self):
        _, said = self.make("a.docx", "# One\n\n| A | B |\n|---|---|\n| x | 1 |\n| y | 2 |\n\n```chart\ntype: bar\n```")
        self.assertIn("It contains 1 table, 1 chart", said)
        row = self.use("create_document", {"path": str(self.place / "b.docx"), "content": "```chart\ntype: bar\ntitle: Empty\nlabels: A, B\n```"})
        self.assertFalse(row["ok"])
        self.assertIn("The chart Empty has no numbers", row["content"])
        self.assertFalse((self.place / "b.docx").exists())

    def test_hidden_characters_do_not_break_files(self):
        for name, content in (("a.docx", "# One\n\nHello there"), ("a.xlsx", "| A | B |\n|---|---|\n| Hello there | 1 |"), ("a.pptx", "# One\n\n## Two\n\n- Hello there")):
            path, _ = self.make(name, content)
            self.change(path, "replace", find="Hello there", text="Good\x07 \x0cday")
            self.sound(path)
            self.assertIn("Good day", documents.extract(path))

    def test_text_goes_to_the_start_or_end(self):
        path, _ = self.make("a.docx", "First sentence.")
        self.change(path, "add", text="At the end.", where="end")
        self.change(path, "add", text="At the start.", where="Start")
        self.assertEqual(documents.extract(path).split("\n"), ["At the start.", "First sentence.", "At the end."])

    def test_chart_on_its_own_sheet(self):
        path, _ = self.make("a.xlsx", "# My data\n\n| Month | Sales |\n|---|---|\n| Jan | 1 |\n| Feb | =B2+4 |\n\n# View\n\n```chart\ntype: bar\ntitle: Sales\n```")
        self.sound(path)
        with zipfile.ZipFile(path) as box:
            data = box.read("xl/charts/chart1_1.xml").decode()
        self.assertIn("'My data'!$B$2:$B$3", data)
        self.assertIn("<c:v>5</c:v>", data)

    def test_chart_joins_a_finished_sheet(self):
        table = "| Item | Cost |\n|---|---|\n| Rent | 850 |\n| Media | 320 |\n| Total | =SUM(B2:B3) |"
        path, _ = self.make("costs.xlsx", "## Costs\n\n" + table + "\n\n## Other\n\n| A | B |\n|---|---|\n| x | 1 |")
        self.assertIn("Chart added to Costs at D2 from A1:B3", self.change(path, "add", text="```chart\ntype: pie\ntitle: Costs\n```"))
        self.assertIn("Chart added to Costs at D20 from A1:B3", self.change(path, "add", where="## Costs", text="```chart\ntype: bar\nlabels: Rent, Media\nName: 850, 320\n```"))
        self.assertIn("Chart added to Other at D2 from A1:B2", self.change(path, "add", where="Other", text="```chart\ntype: bar\n```"))
        self.assertIn("Chart added to Other at D20\n", self.change(path, "add", sheet="Other", text="```chart\ntype: bar\nlabels: p, q\nOwn: 5, 6\n```"))
        said = self.change(path, "add", text="| Travel | 60 |\n|---|---|")
        self.assertIn("1 row added to Costs at row 4", said)
        self.assertIn("New sheet Months with 1 chart", self.change(path, "add", text="## Months\n\n| Month | Saved |\n|---|---|\n| Jan | 5 |\n| Feb | 7 |\n\n```chart\ntype: line\n```"))
        self.sound(path)
        with zipfile.ZipFile(path) as box:
            data = [box.read(f"xl/charts/chart{at}.xml").decode() for at in (1, 2, 3, 4, 5)]
            fresh = box.read("xl/worksheets/sheet3.xml").decode()
        self.assertIn("Costs!$B$2:$B$4", data[0])
        self.assertIn("Costs!$A$2:$A$4", data[1])
        self.assertIn("Other!$B$2", data[2])
        self.assertIn("<c:numLit>", data[3])
        self.assertIn("Months!$B$2:$B$3", data[4])
        self.assertIn('<c r="A1" s="', fresh)
        self.assertLess(fresh.index("<pageSetup"), fresh.index("<drawing"))
        self.assertIn("is not a row", self.change(path, "add", False, where="somewhere", text=table))
        self.assertIn("no numbers", self.change(path, "add", False, sheet="Other", text="```chart\ntype: bar\nlabels: a, b\nOwn: x, y\n```"))

    def test_chart_placeholders_are_explained(self):
        for number, invented in enumerate(("![Costs](costs)\n\n```chart", "![Budget chart](/chart)\n```chart")):
            _, said = self.make(f"c{number}.pdf", f"| A | B |\n|---|---|\n| x | 1 |\n\n{invented}\ntype: pie\nlabels: x, y\nB: 1, 2\n```")
            self.assertIn("It contains 1 table, 1 chart", said)
        row = self.use("create_document", {"path": str(self.place / "b.xlsx"), "content": "| A | B |\n|---|---|\n| x | 1 |\n\n![Pie Chart](/chart)"})
        self.assertFalse(row["ok"])
        self.assertIn("A chart is not a picture", row["content"])

    def test_excel(self):
        path, said = self.make("budget.xlsx", BUDGET)
        self.sound(path)
        self.assertIn("D2 = €400.00", said)
        self.assertIn("E5 = 42.6%", said)
        text = documents.extract(path)
        self.assertIn("| 5 | Total | €4,650.50 (=SUM(B2:B4)) |", text)
        self.assertIn("## Staff", text)
        self.change(path, "add", text="| April | €10 | €4 | =B5-C5 | |\n|---|---|---|---|---|")
        text = documents.extract(path)
        self.assertIn("| 5 | April | €10.00 | €4.00 | €6.00 (=B5-C5) | 60.0% (=D5/B5) |", text)
        self.assertIn("| 6 | Total | €4,660.50 (=SUM(B2:B5)) |", text)
        with zipfile.ZipFile(path) as box:
            self.assertIn("$B$2:$B$5", box.read("xl/charts/chart1_1.xml").decode())
        self.assertIn("C2", self.change(path, "cells", cells={"C2": 100, "F1": "Note", "Staff!C2": "$30"}))
        self.change(path, "remove", where="3-4")
        text = documents.extract(path)
        self.assertIn("| 2 | January | €1,200.00 | €100.00 | €1,100.00 (=B2-C2) |", text)
        self.assertIn("| 4 | Total | €1,210.00 (=SUM(B2:B3)) |", text)
        self.assertIn("| 2 | Anna | 2024-03-01 | $30 |", text)
        self.change(path, "add", sheet="Extra", text="| A | B |\n|---|---|\n| 1 | =Budget!B4*2 |")
        self.assertIn("2420 (=Budget!B4*2)", documents.extract(path))
        self.sound(path)

    def test_plain_files_are_simply_saved(self):
        for name, text in (("style.css", "a { color: red }"), ("page.html", "<h1>Bees</h1>"), ("notes.md", "# Bees")):
            row = self.use("create_document", {"path": str(self.place / name), "content": text})
            self.assertTrue(row["ok"], row["content"])
            self.assertEqual((self.place / name).read_text(), text)
        row = self.use("create_document", {"path": str(self.place / "x.csv"), "content": "| A |"})
        self.assertIn("must end with", row["content"])

    def test_excel_errors_are_told(self):
        _, said = self.make("wrong.xlsx", "| A | B |\n|---|---|\n| 0 | =5/A2 |")
        self.assertIn("B2 =5/A2 gives #DIV/0!", said)
        row = self.use("create_document", {"path": str(self.place / "bad.xlsx"), "content": "| A |\n|---|\n| =TOTAL(B1) |"})
        self.assertIn("TOTAL", row["content"])
        self.assertFalse((self.place / "bad.xlsx").exists())

    def test_powerpoint(self):
        path, said = self.make("deck.pptx", "# My shop\n\nA talk\n\n## Plans\n\n- one\n- two\n\nNotes: speak slowly\n\n## Numbers\n\n| A | B |\n|---|---|\n| x | 3 |\n\n```chart\ntype: pie\n```")
        self.assertIn("3 slides", said)
        self.sound(path)
        text = documents.extract(path)
        self.assertIn("## Slide 2: Plans\n- one\n- two\nNotes: speak slowly", text)
        self.change(path, "add", text="## New one\n\nHello", where="1")
        self.change(path, "remove", where="4")
        self.change(path, "replace", find="two", text="three")
        text = documents.extract(path)
        self.assertIn("## Slide 2: New one", text)
        self.assertIn("- three", text)
        self.assertNotIn("Numbers", text)
        self.sound(path)

    def test_whole_lines_can_be_changed(self):
        path, _ = self.make("offer.docx", "# Offer\n\n## Costs\n\n| Item | Amount |\n|---|---|\n| Painting | 435 |\n| Travel | 35 |\n| Total | 470 |\n\n## Notes\n\n- Start in January\n- Bring **own** ladder\n\nPay within 35 days, by 20.12.2026.")
        self.change(path, "replace", find="| Painting | 435 |\n| Travel | 35 |", text="| Painting | 400 |\n| Travel | 50 |\n| Material | 80 |")
        self.change(path, "replace", find="Travel\n 50", text="Trips\n 55")
        self.change(path, "replace", find="Trips | 55", text="| Item | Amount |\n|---|---|\n| Travel | 50 |")
        self.change(path, "replace", find="- Start in January", text="- Start in February\n- Material is included")
        self.change(path, "add", text="| Help | 20 |")
        self.change(path, "add", where="- Bring own ladder", text="- Call first")
        self.change(path, "replace", find="35", text="30")
        self.change(path, "replace", find="2026", text="2027")
        self.change(path, "replace", find="## Notes", text="## Good to know\n\nPlease read this.")
        text = documents.extract(path)
        self.assertIn("| Painting | 400 |\n| Travel | 50 |\n| Material | 80 |\n| Help | 20 |\n| Total | 470 |", text)
        self.assertIn("# Good to know\nPlease read this.\n- Start in February\n- Material is included\n- Bring own ladder\n- Call first", text)
        self.assertIn("Pay within 30 days, by 20.12.2027.", text)
        self.assertIn("2 columns", self.change(path, "replace", good=False, find="| Travel | 50 |", text="| Travel | 50 | x |"))
        self.assertIn("needs text", self.change(path, "replace", good=False, find="470"))
        self.assertIn("not found", self.change(path, "replace", good=False, find="| Travel | 51 |", text="| Travel | 52 |"))
        with zipfile.ZipFile(path) as box:
            main = box.read("word/document.xml").decode()
        self.assertEqual(main.count("<w:tblHeader"), 1)
        self.assertEqual(main.count("w:numPr>"), 8)
        self.assertRegex(main, r"<w:b ?/>.{0,200}own")
        self.sound(path)

    def test_lines_on_slides_can_be_changed(self):
        path, _ = self.make("plan.pptx", "# Garden\n\n2027\n\n# Goals\n\n- More flowers\n- Less grass\n\n# Budget\n\n| Item | Amount |\n|---|---|\n| Plants | 435 |\n| Total | 435 |")
        row = self.use("edit_file", {"path": str(path), "old": "- More flowers", "new": "- Many flowers\n- A small pond"})
        self.assertTrue(row["ok"], row["content"])
        self.change(path, "replace", find="## Slide 2: Goals", text="## Slide 2: Our goals")
        self.change(path, "add", where="3", text="| Soil | 35 |")
        self.change(path, "add", where="2", text="- A bench")
        self.change(path, "add", where="at the end", text="# Thanks\n\n- Any questions?")
        text = documents.extract(path)
        self.assertIn("## Slide 2: Our goals\n- Many flowers\n- A small pond\n- Less grass\n- A bench", text)
        self.assertIn("| Plants | 435 |\n| Soil | 35 |\n| Total | 435 |", text)
        self.assertIn("## Slide 4: Thanks\n- Any questions?", text)
        self.sound(path)

    def test_excel_rows_can_be_changed_as_shown(self):
        path, _ = self.make("home.xlsx", "| Item | Plan | Real |\n|---|---|---|\n| Rent | 850 | 850 |\n| Food | 300 | 346 |\n| Total | =SUM(B2:B3) | =SUM(C2:C3) |")
        shown = "\n".join(line for line in documents.extract(path).split("\n") if "Food" in line or "Total" in line)
        self.assertIn("1 row added", self.change(path, "replace", find=shown, text=shown.replace("| 4 | Total", "| 4 | Phone | 25 | 24 |\n| 5 | Total")))
        self.change(path, "add", where="after Rent", text="| Power | 60 | 61 |")
        self.change(path, "replace", find="| Food | 300 | 346 |", text="| Food | 320 | 346 |")
        text = documents.extract(path)
        self.assertIn("| 3 | Power | 60 | 61 |\n| 4 | Food | 320 | 346 |\n| 5 | Phone | 25 | 24 |\n| 6 | Total | 1255 (=SUM(B2:B5)) | 1281 (=SUM(C2:C5)) |", text)
        self.assertIn("C6 (its formula =SUM(C2:C5) is gone", self.change(path, "cells", cells={"C6": 1281}))
        self.change(path, "cells", cells={"C6": "=SUM(C2:C5)"})
        self.assertIn("(=SUM(C2:C5))", self.use("read_file", {"path": str(path), "look": True})["content"])
        self.change(path, "replace", find="| Phone | 25 | 24 |", text="| Item | Plan | Real |\n|---|---|---|\n| Phone | 26 | 24 |")
        self.assertIn("| 4 | Food | 320 | 346 |\n| 5 | Phone | 26 | 24 |\n| 6 | Total |", documents.extract(path))
        self.change(path, "replace", find="Phone | 26 | 24", text="Phone | 25 | 24")
        self.assertIn("no new row", self.change(path, "add", good=False, text="|  | A | B | C |"))
        self.change(path, "remove", where="the Power row")
        self.assertIn("| 5 | Total | 1195 (=SUM(B2:B4)) |", documents.extract(path))
        self.sound(path)

    def test_long_slides_are_split(self):
        ready = slides.plan(markup.blocks("## Long\n\n" + "\n".join(f"- point number {at} with some more words to fill the line" for at in range(60))), look.choose())
        self.assertGreater(len(ready), 2)
        self.assertEqual(sum(len(part["lines"]) for item in ready for part in item["parts"] if part.get("role") == "body"), 60)

    @unittest.skipUnless(shutil.which("pdftotext"), "needs poppler")
    def test_pdf(self):
        path, said = self.make("report.pdf", REPORT)
        self.assertIn("2 pages", said)
        text = documents.extract(path)
        self.assertIn("November", text)
        self.assertIn("Bye.", text)
        other, _ = self.make("other.pdf", "# Other\n\nText")
        both = self.place / "both.pdf"
        self.assertIn("3 pages", self.change(both, "join", files=[str(path), str(other)]))
        self.change(both, "pages", where="3,1")
        self.assertRegex(documents.extract(both), r"(?s)Other.*Shop report")
        self.change(both, "remove", where="1")
        self.assertEqual(edit_pdf.count(both), 1)
        self.assertIn("cannot be changed", self.change(both, "replace", False, find="a", text="b"))
        self.assertIn("There is no page 9", self.change(path, "pages", False, where="9"))

    def test_pictures_and_undo(self):
        Image.new("RGB", (300, 200), "#557755").save(self.place / "photo.jpg")
        path, _ = self.make("photo.docx", "# Trip\n\n![the lake](photo.jpg)")
        with zipfile.ZipFile(path) as box:
            self.assertTrue(any(name.startswith("word/media/") for name in box.namelist()))
        row = self.use("create_document", {"path": str(self.place / "x.pdf"), "content": "![a](https://example.org/a.png)"})
        self.assertIn("Save the picture", row["content"])
        before = path.read_bytes()
        self.change(path, "replace", find="Trip", text="Holiday")
        turn = next(row["turn"] for row in store.messages(self.chat["id"]) if row["role"] == "changes")
        self.assertEqual(undo.back_all(undo.of_turn(turn))["problems"], [])
        self.assertEqual(path.read_bytes(), before)

    def test_permission_is_asked(self):
        with unittest.mock.patch.object(papers, "require", side_effect=permissions.Denied("no")):
            row = self.use("create_document", {"path": str(self.place / "secret.docx"), "content": "x"})
        self.assertFalse(row["ok"])
        self.assertFalse((self.place / "secret.docx").exists())

    def test_foreign_words_and_signs(self):
        path, _ = self.make("signs.docx", "# Größe & <Maß>\n\nПривет 你好 \U0001F600 a\x07b")
        self.assertIn("Größe & <Maß>", documents.extract(path))
        self.sound(path)


class PreviewTests(OfficeBase):
    @unittest.skipUnless(shutil.which("pdftoppm"), "needs poppler")
    def test_without_an_office_program(self):
        with unittest.mock.patch.object(preview, "program", lambda: ""):
            for name, content in (("a.docx", REPORT), ("a.xlsx", BUDGET), ("a.pptx", "# T\n\n## B\n\n- c")):
                path, _ = self.make(name, content)
                found = preview.show(path, 1, 2, 500)
                self.assertFalse(found["exact"])
                self.assertEqual(Image.open(found["pictures"][0]).width, 500)
            preview.convert(path, self.place / "slides.pdf")
            self.assertEqual(edit_pdf.count(self.place / "slides.pdf"), 2)
            with self.assertRaises(ValueError):
                preview.convert(path, self.place / "slides.odp")

    @unittest.skipUnless(preview.program(), "needs LibreOffice")
    def test_with_libreoffice(self):
        first, _ = self.make("b.docx", REPORT)
        second, _ = self.make("b.xlsx", BUDGET)
        third, _ = self.make("b.pptx", "# T\n\n## B\n\n- c")
        for path, count in ((first, 2), (second, 2), (third, 2)):
            found = preview.show(path, 1, 1)
            self.assertEqual((found["pages"], found["exact"]), (count, True), path.name)
        other = self.place / "again.docx"
        preview.convert(first, self.place / "b.odt")
        self.assertIn("November", documents.extract(self.place / "b.odt"))
        preview.convert(self.place / "b.odt", other)
        self.change(other, "replace", find="The shop did well", text="It was good")
        self.change(other, "add", text="## More\n\n- a\n- b\n\n| A | B |\n|---|---|\n| 1 | 2 |", where="Sales")
        text = documents.extract(other)
        self.assertIn("It was good", text)
        self.assertIn("| 1 | 2 |", text)
        self.assertEqual(preview.show(other)["exact"], True)
        books = self.place / "again.xlsx"
        preview.convert(second, self.place / "b.ods")
        preview.convert(self.place / "b.ods", books)
        self.change(books, "add", text="| April | 10 | 4 | | |\n|---|---|---|---|---|")
        text = documents.extract(books)
        self.assertIn("April", text)
        self.assertIn("(=SUM(B2:B5))", text)
        self.sound(books)


if __name__ == "__main__":
    unittest.main()
