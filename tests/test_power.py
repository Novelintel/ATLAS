import shutil
import time
from unittest import mock

from base import PLACE, Base, begin, quiet, wait
from atlas import hardware as machine, power
from atlas.store import store
from atlas.tasks import tasks


def setUpModule():
    begin()


def fake(**files):
    place = PLACE / "sys"
    shutil.rmtree(place, ignore_errors=True)
    for name, value in files.items():
        path = place / name.replace("__", "/").replace("CARD", "class/drm/card1/device").replace("RAPL", "class/powercap/intel-rapl:0")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(value))
    return mock.patch.object(machine, "SYS", str(place))


class PowerTests(Base):
    def setUp(self):
        super().setUp()
        change = mock.patch.object(machine.hardware.nvidia, "handles", [])
        change.start()
        self.addCleanup(change.stop)

    def test_most_the_processor_can_use(self):
        for files, watts in (({"RAPL__constraint_0_max_power_uw": 125000000}, 125), ({"RAPL__constraint_0_max_power_uw": 0}, 65), ({"class__power_supply__BAT0__status": "Full"}, 28)):
            with fake(**files):
                self.assertEqual(power.most(), watts)

    def test_radeon_card(self):
        with fake(CARD__vendor="0x1002", CARD__mem_info_vram_total=16 * 1024 ** 3, CARD__mem_info_vram_used=1024 ** 3, CARD__gpu_busy_percent=40, CARD__hwmon__hwmon3__temp1_input=61000, CARD__hwmon__hwmon3__power1_average=182000000, CARD__hwmon__hwmon3__power1_cap=230000000):
            card = machine.hardware.gpus()[0]
            self.assertEqual((card["heat"], card["watts"], card["busy"], card["shared"], card["total"]), (61, 182.0, 40, False, 16 * 1024 ** 3))
            found = power.Draw().read()
            self.assertEqual((found["graphics"], found["exact"], found["both"], found["limit"]), (182.0, False, False, 295))

    def test_shared_graphics_already_count_the_processor(self):
        with fake(CARD__vendor="0x1002", CARD__mem_info_vram_total=512 * 1024 ** 2, CARD__mem_info_gtt_total=8 * 1024 ** 3, CARD__hwmon__hwmon3__power1_input=31000000):
            self.assertEqual({key: value for key, value in power.Draw().read().items() if key != "limit"}, {"graphics": 31.0, "processor": 0, "exact": True, "both": True})

    def test_counters_become_watts(self):
        with fake(CARD__vendor="0x8086", CARD__mem_info_vram_total=16 * 1024 ** 3, CARD__hwmon__hwmon3__energy1_input=5_000_000, RAPL__energy_uj=1_000_000):
            draw = power.Draw()
            clock = mock.patch.object(power.time, "monotonic", side_effect=[100, 100, 102, 102])
            with clock:
                draw.read()
                for name, value in (("class/drm/card1/device/hwmon/hwmon3/energy1_input", 105_000_000), ("class/powercap/intel-rapl:0/energy_uj", 61_000_000)):
                    (PLACE / "sys" / name).write_text(str(value))
                found = draw.read()
            self.assertEqual((found["graphics"], found["processor"], found["exact"]), (50.0, 30.0, True))

    def test_work_at_the_same_time_is_shared(self):
        meter = power.Meter()
        with mock.patch.object(meter.draw, "read", return_value={"graphics": 80, "processor": 20}), mock.patch.object(power, "PAUSE", 0.02):
            begun = time.monotonic()
            one = meter.start()
            time.sleep(0.15)
            two = meter.start()
            time.sleep(0.15)
            first, second = meter.stop(one), meter.stop(two)
            total = (time.monotonic() - begun) * 100
            self.assertAlmostEqual(first + second, total, delta=total * 0.1)
            self.assertGreater(first, second * 2)
            self.assertTrue(wait(lambda: not meter.following, 2))

    def test_answers_count_their_energy(self):
        chat = tasks.new_chat(self.bot)
        self.script({"text": "word " * 20, "slow": 0.02})
        with mock.patch.object(power.meter.draw, "read", return_value={"graphics": 80, "processor": 20}):
            tasks.send(chat["id"], "go")
            self.assertTrue(wait(lambda: any(row["role"] == "assistant" for row in store.messages(chat["id"]))))
            quiet()
        row = next(row for row in store.messages(chat["id"]) if row["role"] == "assistant")
        self.assertGreater(row["energy"], 20)
        self.assertGreaterEqual(sum(item["amount"] for item in store.usage(1) if item["kind"] == "energy"), row["energy"])
