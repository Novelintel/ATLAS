import time

import base
from atlas import api, bots, brain, lab
from atlas.agent import Run
from atlas.bus import bus
from atlas.store import settings, store
from atlas.tasks import tasks
from atlas.tools import memory

base.begin()


class SecondBrainTests(base.Base):
    def setUp(self):
        super().setUp()
        self.bot = bots.create("Sora")
        self.home = brain.of_bot(self.bot["id"])
        self.run_ = Run(tasks.new_chat(self.bot), self.bot)
        self.heard = []
        self.kept, bus.emit = bus.emit, lambda kind, **data: (self.heard.append((kind, data)), self.kept(kind, **data))[1]

    def tearDown(self):
        bus.emit = self.kept
        bots.remove(self.bot["id"])
        super().tearDown()

    def seen(self, title, home=None):
        return next(note for note in (home or self.home).view() if note["title"] == title)

    def test_reading_is_remembered_and_told(self):
        self.home.save("Work", "Printer", "The printer in the office needs blue ink", new=True)
        self.home.save("Work", "Kitchen", "The kitchen has a yellow door", new=True)
        before = time.time() - 1
        memory.recall(self.run_, "printer ink")
        self.assertGreater(self.seen("Printer")["read"], before)
        self.assertEqual(self.seen("Printer")["reader"], self.bot["id"])
        self.assertEqual(self.seen("Kitchen")["read"], 0)
        told = [data for kind, data in self.heard if kind == "brain_read" and data["brain"] == self.home.key]
        self.assertEqual(told[-1]["notes"], ["Work/Printer.md"])
        self.assertEqual(told[-1]["reader"], self.bot["id"])

    def test_notes_that_come_along_count_as_read(self):
        self.home.save("Knowledge", "Bicycle", "The bicycle has a flat tyre and stands in the cellar")
        self.home.save("Skills", "Repair bicycle", "Take the bicycle, find the hole in the tyre, glue it")
        for word in ("Lamp", "Coffee", "Garden", "Train"):
            self.home.save("Knowledge", word, f"Something else about the {word.lower()} in the hall")
        text = brain.recall_relevant(self.home, "bicycle tyre", who=self.bot["id"])
        self.assertIn("flat tyre", text)
        self.assertTrue(self.seen("Bicycle")["read"])
        self.assertFalse(self.seen("Repair bicycle")["read"])
        memory.use_skill(self.run_, "Repair bicycle")
        self.assertTrue(self.seen("Repair bicycle")["read"])

    def test_nothing_found_writes_nothing(self):
        brain.recall_relevant(self.home, "zeppelin")
        self.assertFalse((self.home.folder / "usage.json").exists())
        self.assertFalse([kind for kind, _ in self.heard if kind == "brain_read"])

    def test_rename_and_delete_follow(self):
        note = self.home.save("Work", "Old name", "Something about invoices", new=True)
        memory.recall(self.run_, "invoices")
        read = self.seen("Old name")["read"]
        fresh = self.home.save("Work", "New name", "Something about invoices", note, by="user")
        self.assertEqual(self.seen("New name")["read"], read)
        self.assertEqual(list(self.home.usage()), [fresh])
        self.home.delete(fresh)
        self.assertEqual(self.home.usage(), {})

    def test_damaged_file_does_no_harm(self):
        self.home.save("Work", "Printer", "blue ink", new=True)
        path = self.home.folder / "usage.json"
        for text in ("{", "[1, 2]", "null", '{"Work/Printer.md": 5}', '{"Work/Printer.md": {"read": "soon", "reader": 7}}'):
            path.write_text(text)
            time.sleep(0.01)
            self.assertEqual(self.seen("Printer")["read"], 0)
        self.home.was_read(self.home.notes()[:1])
        self.assertEqual(len([item for item in self.home.usage().values() if item]), 1)

    def test_shared_notes_know_their_bot(self):
        other = bots.create("Remo")
        common = brain.shared()
        memory.share_skill(self.run_, "Tips", "Watering plants", "Water plants in the evening and not at noon")
        self.assertEqual(self.seen("Watering plants", common)["writer"], self.bot["id"])
        memory.recall(Run(tasks.new_chat(other), other), "watering plants")
        note = self.seen("Watering plants", common)
        self.assertEqual((note["writer"], note["reader"]), (self.bot["id"], other["id"]))
        common.save("Tips", "Watering plants", "Only in the evening", note["id"], by="user")
        self.assertEqual(self.seen("Watering plants", common)["writer"], "")
        common.delete(note["id"])
        bots.remove(other["id"])

    def test_restore_keeps_the_dates(self):
        self.home.save("Work", "Old", "written long ago", new=True, times=(1000.0, 2000.0))
        name = brain.backup(self.home)
        self.home.save("Work", "Old", "changed today", new=True)
        found = brain.backups(self.home)
        brain.restore(self.home, found[0]["name"])
        note = self.seen("Old")
        self.assertEqual((note["created"], note["updated"], note["body"]), (1000.0, 2000.0, "written long ago"), name)

    def test_imported_notes_are_new(self):
        self.home.save("Work", "Old", "written long ago", new=True, times=(1000.0, 2000.0))
        other = bots.create("Remo")
        target = brain.of_bot(other["id"])
        target.unpack(self.home.pack())
        self.assertGreater(self.seen("Old", target)["updated"], time.time() - 60)
        bots.remove(other["id"])

    def test_view_and_settings(self):
        self.home.save("Recipes", "Soup", "Carrots", new=True, by="user")
        answer = api.ACTIONS["brain.notes"](key=self.home.key)
        note = next(note for note in answer["notes"] if note["title"] == "Soup")
        self.assertLessEqual({"read", "reader", "writer", "created", "updated", "by", "picture", "section"}, set(note))
        self.assertIn("Recipes", answer["sections"])
        api.ACTIONS["settings.set"](brain_side=False, brain_colours={"recipes": "lime"}, brain_view="city")
        self.assertEqual((settings.get("brain_side"), settings.get("brain_colours"), settings.get("brain_view")), (False, {"recipes": "lime"}, "city"))
        api.ACTIONS["settings.set"](brain_side=True, brain_colours={}, brain_view="nebula")

    def test_progress_shows_up_live(self):
        task = tasks.create(self.bot, self.run_.chat_id, "Sort photos", "Sort photos", background=False)
        self.run_.task_id = task["id"]
        self.heard.clear()
        self.run_.progress(True)
        self.assertIn(("brain", {"brain": self.home.key}), self.heard)
        self.assertTrue(self.home.find("Sort photos"))
        store.change("tasks", task["id"], state="completed")

    def test_lab_notes_are_marked(self):
        room = lab.Lab()
        room.role, room.bots = "host", {"k": {"id": "k", "name": "Sora", "owner": "me", "by": "me", "colour": "sand"}}
        room.store("k").save("Knowledge", "Volcano", "The volcano is on the island")
        self.assertIn("island", room.recall("k", "volcano island"))
        self.assertTrue(self.seen("Volcano", room.store("k"))["read"])
