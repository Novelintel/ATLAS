import queue
import threading


class Bus:
    def __init__(self):
        self.lock = threading.Lock()
        self.queues = set()
        self.handlers = {}

    def on(self, kind, handler):
        self.handlers.setdefault(kind, []).append(handler)

    def open(self):
        channel = queue.Queue(maxsize=5000)
        with self.lock:
            self.queues.add(channel)
        return channel

    def close(self, channel):
        with self.lock:
            self.queues.discard(channel)

    def emit(self, kind, /, **data):
        event = {"type": kind, **data}
        with self.lock:
            targets = list(self.queues)
        for channel in targets:
            try:
                channel.put_nowait(event)
            except queue.Full:
                self.close(channel)
        for handler in self.handlers.get(kind, []):
            try:
                handler(event)
            except Exception as error:
                from .log import log
                log("bus", f"{kind}: {error!r}")


bus = Bus()
