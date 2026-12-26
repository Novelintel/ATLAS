import ctypes

found = []
try:
    import gi
except ImportError:
    gi = None
    found.append("python-gobject")


def usable(name, *versions):
    for version in versions:
        try:
            gi.require_version(name, version)
            getattr(__import__("gi.repository", fromlist=[name]), name)
            return True
        except (ValueError, ImportError, AttributeError):
            pass
    return False


if gi:
    for label, name, versions in (("gtk3", "Gtk", ("3.0",)), ("webkit2gtk", "WebKit2", ("4.1", "4.0")), ("at-spi2", "Atspi", ("2.0",)), ("gstreamer", "Gst", ("1.0",))):
        if not usable(name, *versions):
            found.append(label)
    if "gstreamer" not in found:
        from gi.repository import Gst
        Gst.init(None)
        if not Gst.ElementFactory.find("pipewiresrc"):
            found.append("gstreamer-pipewire")
        if not Gst.ElementFactory.find("autoaudiosink"):
            found.append("gstreamer-plugins-good")
for label, name in (("python-pillow", "PIL"), ("python-cryptography", "cryptography")):
    try:
        __import__(name)
    except ImportError:
        found.append(label)
try:
    ctypes.CDLL("libssl.so.3")
except OSError:
    found.append("openssl-3-library")
print(" ".join(found))
