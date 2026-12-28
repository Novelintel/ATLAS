import glob
import threading
import time

from . import hardware as machine
from .hardware import number

PAUSE = 0.5
RAPL = "class/powercap/intel-rapl:0"


def most():
    watts = (number(f"{machine.SYS}/{RAPL}/constraint_0_max_power_uw") or 0) / 1e6
    if 5 <= watts <= 400:
        return watts
    return 28 if glob.glob(f"{machine.SYS}/class/power_supply/BAT*") else 65


class Draw:
    def __init__(self):
        self.before = {}
        self.most = most()

    def rate(self, key, value):
        now, old = time.monotonic(), self.before.get(key)
        self.before[key] = (now, value)
        return (value - old[1]) / (now - old[0]) if old and now > old[0] and value >= old[1] else 0

    def processor(self):
        energy = number(f"{machine.SYS}/{RAPL}/energy_uj")
        if energy is not None:
            return self.rate("energy", energy) / 1e6, True
        busy, total = machine.times()
        whole, part = self.rate("total", total), self.rate("busy", busy)
        return self.most * min(1, part / whole) if whole else 0, False

    def read(self):
        hardware, both = machine.hardware, False
        graphics, limit = sum(hardware.nvidia.watts()), sum(hardware.nvidia.limits())
        for card, shared in hardware.cards():
            found = hardware.sensors(card)
            watts = found["watts"] or (self.rate(card, found["energy"]) / 1e6 if found["energy"] is not None else 0)
            graphics += watts
            limit += found["most"] if watts else 0
            both = both or bool(shared and watts)
        processor, exact = (0, True) if both else self.processor()
        limit += 0 if both else self.most
        return {"graphics": round(graphics, 1), "processor": round(processor, 1), "exact": exact, "both": both, "limit": round(max(limit, graphics + processor))}


class Meter:
    def __init__(self):
        self.lock = threading.Lock()
        self.jobs = []
        self.following = False
        self.draw = Draw()
        self.at = self.watts = 0

    def look(self):
        found = self.draw.read()
        now, watts = time.monotonic(), found["graphics"] + found["processor"]
        for job in self.jobs:
            job["joules"] += (now - self.at) * (watts + self.watts) / 2 / len(self.jobs)
        self.at, self.watts = now, watts

    def start(self):
        job = {"joules": 0.0}
        with self.lock:
            self.look()
            self.jobs.append(job)
            if not self.following:
                self.following = True
                threading.Thread(target=self.follow, daemon=True, name="power").start()
        return job

    def stop(self, job):
        with self.lock:
            self.look()
            self.jobs = [item for item in self.jobs if item is not job]
        return round(job["joules"], 1)

    def follow(self):
        while True:
            time.sleep(PAUSE)
            with self.lock:
                if not self.jobs:
                    self.following = False
                    return
                self.look()


meter = Meter()
shown = Draw()
