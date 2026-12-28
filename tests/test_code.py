import random

from base import PLACE, Base, begin, quiet, wait
from atlas import agent, api, bots, code, permissions, tools, undo
from atlas.bus import bus
from atlas.permissions import approvals
from atlas.store import store
from atlas.tasks import tasks

PROGRAM = "import sys\n\n\ndef add(a, b):\n    return a - b\n\n\ndef main():\n    print(add(1, 2))\n    for number in range(3):\n        print(number)\n\n\nmain()\n"


def setUpModule():
    begin()


class CompareTests(Base):
    def test_parts_describe_the_whole_change(self):
        chance = random.Random(7)
        for _ in range(120):
            old = [f"line {chance.randrange(9)}\n" for _ in range(chance.randrange(40))]
            new = list(old)
            for _ in range(chance.randrange(1, 6)):
                at = chance.randrange(len(new) + 1)
                new[at:at + chance.randrange(3)] = [f"fresh {chance.randrange(9)}\n" for _ in range(chance.randrange(3))]
            old, new = "".join(old), "".join(new)
            text = new
            for part in reversed(code.hunks(old, new)):
                before = [line for mark, line in part["rows"] if mark != "+"]
                after = [line for mark, line in part["rows"] if mark != "-"]
                self.assertEqual(old.splitlines()[part["old"] - 1:part["old"] - 1 + len(before)], before)
                self.assertEqual(new.splitlines()[part["new"] - 1:part["new"] - 1 + len(after)], after)
                text = code.without(old, text, part["number"])
            self.assertEqual(text, old)
        self.assertRaises(ValueError, code.without, "a\n", "b\n", 3)

    def test_passage_with_other_indentation_is_found(self):
        self.assertIn("    return a + b\n", code.fitting(PROGRAM, "return a - b", "return a + b"))
        fresh = code.fitting(PROGRAM, "for number in range(3):\n    print(number)", "for number in range(4):\n    if number:\n        print(number)")
        self.assertIn("    for number in range(4):\n        if number:\n            print(number)\n", fresh)
        self.assertIsNone(code.fitting(PROGRAM, "something else", "x"))
        self.assertIsNone(code.fitting("  one two\none two\n", "one two ", "x"))
        self.assertIn("def add(a, b):", code.nearest(PROGRAM, "def add(a,b):\n  return"))

    def test_mistakes_are_noticed(self):
        for name, good, bad in (("a.py", "x = 1\n", "def x(:\n"), ("a.json", "[1]", "[1,]"), ("a.svg", "<svg/>", "<svg>"), ("a.sh", "echo hi\n", "if true; then\n"), ("a.txt", "x", "def x(:")):
            file = PLACE / name
            file.write_text(good)
            self.assertEqual(code.check(file), "")
            file.write_text(bad)
            self.assertEqual(bool(code.check(file)), name != "a.txt", name)
        (PLACE / "a.json").write_text("// a note\n[1]")
        self.assertEqual(code.check(PLACE / "a.json"), "")

    def test_saving_keeps_rights_and_links(self):
        real, link = PLACE / "tool.sh", PLACE / "tool-link.sh"
        real.write_text("echo 1\n")
        real.chmod(0o750)
        link.symlink_to(real)
        code.store(link, "echo 2\n")
        self.assertTrue(link.is_symlink())
        self.assertEqual((real.read_text(), real.stat().st_mode & 0o777), ("echo 2\n", 0o750))


class CodeToolTests(Base):
    def setUp(self):
        super().setUp()
        self.place = PLACE / f"code-{self.bot['id']}"
        self.place.mkdir()
        self.file = self.place / "add.py"
        self.file.write_text(PROGRAM)

    def use(self, name, chat=None, **values):
        run = agent.Run(chat or tasks.new_chat(self.bot, folder=str(self.place)), self.bot)
        return tools.call(tools.REGISTRY[name], run, values)

    def test_edit(self):
        found = self.use("edit_file", path="add.py", old="return a - b", new="return a + b")
        self.assertIn("+     return a + b", found["diff"])
        self.assertEqual(self.file.read_text(), PROGRAM.replace("a - b", "a + b"))
        with self.assertRaises(ValueError) as problem:
            self.use("edit_file", path="add.py", old="print", new="show")
        self.assertIn("2 times", str(problem.exception))
        self.assertIn("in 2 places", self.use("edit_file", path="add.py", old="print", new="show", all=True)["text"])
        self.assertIn("Careful, the file has a mistake: line 8", self.use("edit_file", path="add.py", old="def main():", new="def main(:")["text"])
        for old in ("", "never there"):
            self.assertRaises(ValueError, self.use, "edit_file", path="add.py", old=old, new="x", all=True)

    def test_old_text_formats_stay(self):
        self.file.write_bytes("Größe: 3\nPreis: 4 €\n".encode("cp1252"))
        self.assertIn("Größe", self.use("read_file", path="add.py"))
        self.use("edit_file", path="add.py", old="Größe: 3", new="Größe: 5")
        self.assertEqual(self.file.read_bytes(), "Größe: 5\nPreis: 4 €\n".encode("cp1252"))
        self.use("write_file", path="add.py", content="Füße\n", append=True)
        self.assertEqual(self.file.read_bytes(), "Größe: 5\nPreis: 4 €\nFüße\n".encode("cp1252"))
        with self.assertRaises(ValueError) as problem:
            self.use("edit_file", path="add.py", old="Größe", new="大きさ")
        self.assertIn("no sign for 大", str(problem.exception))
        self.file.write_bytes("Größe".encode() + b"\xff" + "ß".encode())
        self.assertRaises(ValueError, self.use, "edit_file", path="add.py", old="Größe", new="x")

    def test_documents_are_not_written_as_text(self):
        for name in ("write_file", "edit_file"):
            (self.place / "a.xlsx").write_bytes(b"PK\3\4\0\xbc")
            with self.assertRaises(ValueError) as problem:
                self.use(name, path="a.xlsx", **({"content": "x"} if name == "write_file" else {"old": "a", "new": "b"}))
            self.assertIn("edit_document" if name == "write_file" else "damaged", str(problem.exception))

    def test_line_endings_stay(self):
        self.file.write_bytes(b"one\r\ntwo\r\nthree\r\n")
        self.use("edit_file", path="add.py", old="one\ntwo", new="one\n2")
        self.assertEqual(self.file.read_bytes(), b"one\r\n2\r\nthree\r\n")

    def test_long_files_are_read_in_parts(self):
        (self.place / "long.txt").write_text("".join(f"{at} {'x' * 200}\n" for at in range(1, 301)))
        seen, start = [], 1
        while start:
            found = self.use("read_file", path="long.txt", start=start, lines=2000)
            self.assertLess(len(found), 24000)
            seen += [int(line.split()[0]) for line in found.splitlines() if line[:1].isdigit()]
            start = int(found.rsplit("start=", 1)[1].rstrip("]")) if "continue with start=" in found else 0
        self.assertEqual(seen, list(range(1, 301)))
        (self.place / "long.txt").write_text("y" * 50000 + "\nend")
        found = self.use("read_file", path="long.txt")
        self.assertIn("this line has 30000 more characters", found)
        self.assertIn("continue with start=2", found)

    def test_search(self):
        (self.place / "many.txt").write_text("frog 1\n" * 9)
        (self.place / "data.bin").write_bytes(b"\0frog 1")
        self.assertEqual(self.use("find_files", folder=".", text="frog 1").count("frog 1"), 5)
        self.assertEqual(self.use("find_files", folder=".", text=r"def \w+\(\)", regex=True), f"{self.file}:8: def main():")
        self.assertRaises(ValueError, self.use, "find_files", folder=".", text="(", regex=True)

    def test_commands_run_in_the_project(self):
        (self.place / "deep").mkdir()
        self.assertIn(str(self.place), self.use("run_command", command="pwd"))
        self.assertIn(str(self.place / "deep"), self.use("run_command", command="pwd", folder="deep"))
        self.assertRaises(ValueError, self.use, "run_command", command="pwd", folder="nowhere")

    def test_project_notes_reach_the_bot(self):
        chat = api.ACTIONS["chat.new"](bot_id=self.bot["id"], folder=str(self.place))
        self.assertNotIn("the notes of this project", agent.system_prompt(agent.Run(chat, self.bot)))
        (self.place / "AGENTS.md").write_text("Use tabs in this project.")
        prompt = agent.system_prompt(agent.Run(chat, self.bot))
        self.assertIn("Use tabs in this project.", prompt)
        self.assertIn(str(self.place), prompt)
        for wrong in (str(self.place / "nowhere"), str(PLACE / "data")):
            self.assertRaises(ValueError, api.ACTIONS["chat.new"], bot_id=self.bot["id"], folder=wrong)
        self.assertEqual(agent.Run({**chat, "folder": str(self.place / "gone")}, self.bot).folder, "")

    def test_permission_shows_the_change(self):
        bots.update(self.bot["id"], {"permissions": {**permissions.preset("balanced"), "files_write": "ask"}})
        self.bot = bots.get(self.bot["id"])
        asked = []
        handler = lambda event: (asked.append(event["approval"]), approvals.answer(event["approval"]["id"], "deny"))
        bus.on("approval", handler)
        self.addCleanup(bus.handlers["approval"].remove, handler)
        with self.assertRaises(permissions.Denied):
            self.use("edit_file", path="add.py", old="return a - b", new="return a + b")
        self.assertTrue(asked[0]["diff"])
        self.assertIn("-     return a - b\n+     return a + b", asked[0]["detail"])
        self.assertEqual(self.file.read_text(), PROGRAM)

    def test_single_parts_go_back(self):
        chat = tasks.new_chat(self.bot, folder=str(self.place))
        self.script({"calls": [("edit_file", {"path": "add.py", "old": "import sys", "new": "import os"}), ("edit_file", {"path": "add.py", "old": "\n\nmain()", "new": "\n\nmain()\nprint(9)"}), ("write_file", {"path": "new.txt", "content": "x\n"})]}, {"text": "done"})
        tasks.send(chat["id"], "go")
        self.assertTrue(wait(lambda: any(row["role"] == "changes" for row in store.messages(chat["id"]))))
        quiet()
        turn = next(row["turn"] for row in store.messages(chat["id"]) if row["role"] == "changes")
        found = {item["name"]: item for item in undo.compare(turn)}
        self.assertEqual([(item["fresh"], item["added"], item["removed"], len(item["parts"])) for item in (found["add.py"], found["new.txt"])], [(False, 2, 1, 2), (True, 1, 0, 1)])
        self.assertRaises(ValueError, undo.part, turn, str(self.file), 0, "old mark")
        token = undo.part(turn, str(self.file), 0, found["add.py"]["mark"])
        self.assertEqual(self.file.read_text(), PROGRAM + "print(9)\n")
        undo.again(token)
        self.assertEqual(self.file.read_text(), PROGRAM.replace("import sys", "import os") + "print(9)\n")
        self.assertRaises(ValueError, undo.again, token)
        token = undo.part(turn, str(self.file), 1, undo.compare(turn)[0]["mark"])
        self.file.write_text("by the user")
        self.assertRaises(ValueError, undo.again, token)
        self.assertEqual(self.file.read_text(), "by the user")


class RewindTests(Base):
    def talk(self, chat, text, answer):
        self.script({"text": answer})
        tasks.send(chat["id"], text)
        self.assertTrue(wait(lambda: any(row["role"] == "assistant" and row["content"].strip() == answer for row in store.messages(chat["id"]))))
        quiet()

    def said(self, chat):
        return [row["content"].strip() for row in store.messages(chat["id"]) if row["role"] in ("user", "assistant") and not row.get("hidden")]

    def test_going_back_and_copying(self):
        chat = tasks.new_chat(self.bot, folder=str(PLACE))
        self.talk(chat, "one", "first")
        self.talk(chat, "two", "second")
        rows = [row for row in store.messages(chat["id"]) if row["role"] == "user"]
        fresh = api.ACTIONS["chat.fork"](chat_id=chat["id"], message_id=rows[0]["id"])
        self.assertEqual((self.said(fresh), fresh["folder"]), (["one"], str(PLACE)))
        self.assertEqual(api.ACTIONS["chat.rewind"](chat_id=chat["id"], message_id=rows[1]["id"]), {"text": "two", "files": []})
        self.assertEqual(self.said(chat), ["one", "first"])
        self.talk(chat, "three", "third")
        self.assertEqual(self.said(chat), ["one", "first", "three", "third"])
        for wrong in (rows[1]["id"], "nothing"):
            self.assertRaises(ValueError, api.ACTIONS["chat.rewind"], chat_id=chat["id"], message_id=wrong)

    def test_not_while_the_bot_works(self):
        chat = tasks.new_chat(self.bot)
        self.script({"text": "word " * 100, "slow": 0.02})
        tasks.send(chat["id"], "one")
        self.assertTrue(wait(lambda: tasks.running(chat["id"])))
        row = next(row for row in store.messages(chat["id"]) if row["role"] == "user")
        self.assertRaises(ValueError, api.ACTIONS["chat.rewind"], chat_id=chat["id"], message_id=row["id"])
        tasks.stop(chat["id"])
        quiet()
        self.assertTrue(store.get("messages", row["id"]))
