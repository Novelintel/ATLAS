import ctypes
import queue
import signal
import subprocess
import threading

_waiting = queue.Queue()
_lock = threading.Lock()
_starter = None


def die_with_parent():
    try:
        ctypes.CDLL(None).prctl(1, signal.SIGTERM)
    except (OSError, AttributeError):
        pass


def _serve():
    while True:
        command, options, answer = _waiting.get()
        try:
            answer.put((subprocess.Popen(command, preexec_fn=die_with_parent, **options), None))
        except Exception as error:
            answer.put((None, error))


def spawn(command, **options):
    global _starter
    with _lock:
        if not _starter or not _starter.is_alive():
            _starter = threading.Thread(target=_serve, daemon=True, name="starter")
            _starter.start()
    answer = queue.Queue()
    _waiting.put((command, options, answer))
    process, error = answer.get()
    if error:
        raise error
    return process
