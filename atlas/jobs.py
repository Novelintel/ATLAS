import threading

from .bus import bus
from .errors import explain
from .log import background, trace
from .net import Cancelled, Job
from .store import loads


class Jobs:
    def __init__(self):
        self.lock = threading.Lock()
        self.items = {}

    def start(self, key, label, work, drop=None, note=None):
        with self.lock:
            current = self.items.get(key)
            if current and current.state == "running":
                return current
            job = self.items[key] = Job(key, label)
            job.work, job.drop = work, drop
        if note:
            loads.set(key, {**note, "label": label})

        def body():
            try:
                work(job)
                job.state = "done"
                loads.set(key, None)
            except Cancelled:
                job.state = "stopped"
            except Exception as error:
                trace("job")
                job.state, job.error = "failed", explain(error)
            self.show(job)
        self.show(job)
        background(body, name=key)
        return job

    def pause(self, key, label, work, drop=None):
        job = self.items[key] = Job(key, label)
        job.work, job.drop, job.state = work, drop, "stopped"
        return job

    def again(self, key):
        job = self.items.get(key)
        if not job or not job.work:
            raise ValueError("This download is not known anymore. Start it again from the list")
        return self.start(key, job.label, job.work, job.drop)

    def remove(self, key):
        job = self.items.get(key)
        if not job:
            return
        if job.state == "running":
            raise ValueError("Stop it first")
        if job.drop and job.state != "done":
            job.drop()
        self.items.pop(key, None)
        loads.set(key, None)
        bus.emit("job_gone", key=key)

    def show(self, job):
        bus.emit("job", job=job.view())

    def tracker(self, job, offset=0, total=0):
        def progress(done, size, speed):
            job.done, job.size, job.speed = offset + done, total or size, speed
            self.show(job)
        return progress

    def stop(self, key):
        job = self.items.get(key)
        if job:
            job.cancel.set()

    def view(self):
        return [job.view() for job in self.items.values()]


jobs = Jobs()
