import ctypes
import sys

MASKS = {"shift": 1, "control": 4, "alt": 8, "super": 64}
IGNORED = (0, 2, 16, 18)


def say(word):
    print(word, flush=True)


def main(name, *held):
    x = ctypes.CDLL("libX11.so.6")
    pointer, long = ctypes.c_void_p, ctypes.c_ulong
    x.XOpenDisplay.restype = pointer
    x.XDefaultRootWindow.argtypes, x.XDefaultRootWindow.restype = [pointer], long
    x.XStringToKeysym.argtypes, x.XStringToKeysym.restype = [ctypes.c_char_p], long
    x.XKeysymToKeycode.argtypes, x.XKeysymToKeycode.restype = [pointer, long], ctypes.c_ubyte
    x.XGrabKey.argtypes = [pointer, ctypes.c_int, ctypes.c_uint, long, ctypes.c_int, ctypes.c_int, ctypes.c_int]
    x.XUngrabKey.argtypes = [pointer, ctypes.c_int, ctypes.c_uint, long]
    x.XSync.argtypes = [pointer, ctypes.c_int]
    x.XNextEvent.argtypes = [pointer, pointer]
    x.XRefreshKeyboardMapping.argtypes = [pointer]
    refused = []
    handler = ctypes.CFUNCTYPE(ctypes.c_int, pointer, pointer)(lambda *_: refused.append(1) or 0)
    x.XSetErrorHandler(handler)
    display = x.XOpenDisplay(None)
    if not display:
        return say("failed")
    root, mask = x.XDefaultRootWindow(display), sum(MASKS[part] for part in held)

    def grab():
        code = x.XKeysymToKeycode(display, x.XStringToKeysym(name.encode()))
        for extra in IGNORED if code else ():
            x.XGrabKey(display, code, mask | extra, root, 0, 1, 1)
        x.XSync(display, 0)
        return code
    code = grab()
    if refused or not code:
        return say("taken" if refused else "failed")
    say("ready")
    event = (ctypes.c_long * 24)()
    while True:
        x.XNextEvent(display, event)
        kind = event[0] & 0xFFFFFFFF
        if kind == 2:
            say(f"pressed {event[7]}")
        elif kind == 34:
            x.XRefreshKeyboardMapping(event)
            if x.XKeysymToKeycode(display, x.XStringToKeysym(name.encode())) != code:
                for extra in IGNORED:
                    x.XUngrabKey(display, code, mask | extra, root)
                code = grab()


if __name__ == "__main__":
    main(*sys.argv[1:])
