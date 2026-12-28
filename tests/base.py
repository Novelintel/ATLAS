import atexit
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]
PLACE = Path(tempfile.mkdtemp(prefix="atlas-test-"))
os.environ["ATLAS_DATA"] = str(PLACE / "data")

import stand_in
from atlas import bots, hub, main
from atlas.store import store
from atlas.tasks import tasks

begun = []


def begin():
    if not begun:
        begun.append(True)
        main.begin()
        hub.add_external("stand-in", stand_in.start(), model="stand-in")
        atexit.register(finish)


def finish():
    main.finish()
    shutil.rmtree(PLACE, ignore_errors=True)


def wait(check, seconds=12):
    limit = time.time() + seconds
    while time.time() < limit:
        if check():
            return True
        time.sleep(0.02)
    return False


def quiet():
    return wait(lambda: not tasks.runs and not tasks.keepers)


class Base(unittest.TestCase):
    def setUp(self):
        quiet()
        stand_in.script.clear()
        self.bot = bots.create("Susan", preset="full")

    def script(self, *steps):
        stand_in.script[:] = steps

    def state(self, task):
        return store.get("tasks", task["id"])["state"]

    def reach(self, task, state, seconds=25):
        self.assertTrue(wait(lambda: self.state(task) == state, seconds), f"{self.state(task)} instead of {state}")
        quiet()
