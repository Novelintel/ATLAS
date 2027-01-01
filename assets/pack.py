import gzip
import io
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT))

from atlas import APP_ID, VERSION

SITE = "https://github.com/Novelintel/ATLAS"
SINGLE = ("atlas.py", "install.sh", "uninstall.sh", "INSTALL.md", "LICENSE", "README.md")
GROUPS = ("atlas/**/*.py", "ui/**/*", "assets/**/*", "docs/*")
PROGRAMS = ("install.sh", "uninstall.sh", "assets/atlas")
NEEDS = "python3 (>= 3.10), python3-gi, python3-pil, python3-cryptography, gir1.2-gtk-3.0, gir1.2-webkit2-4.1, gir1.2-atspi-2.0, gir1.2-gst-plugins-base-1.0, gstreamer1.0-tools, gstreamer1.0-plugins-good, libgtk-3-bin, pipewire-bin, pulseaudio-utils, poppler-utils, xdg-utils, libopus0, ca-certificates"
HELPS = "gstreamer1.0-pipewire"
STARTER = '#!/bin/sh\nATLAS_FOLDER=/opt/ATLAS exec /opt/ATLAS/assets/atlas "$@"\n'

HEAD = '''#!/bin/sh
set -eu
data="${XDG_DATA_HOME:-$HOME/.local/share}/ATLAS"
app="$data/app"
self="$(cd "$(dirname "$0")" && pwd -P)/$(basename "$0")"

case "${1:-}" in
  ""|--remove) ;;
  *) echo "sh ATLAS.run installs ATLAS @VERSION@. sh ATLAS.run --remove removes it. Nothing was changed."; exit 0 ;;
esac

if [ "$(id -u)" = 0 ]; then
  echo "Please run this as your normal user, not as root."
  exit 1
fi

if [ ! -t 0 ] && [ -z "${ATLAS_SETUP:-}" ] && [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then
  export ATLAS_SETUP=1
  for terminal in "ptyxis --" "gnome-terminal --" "kgx -e" "konsole -e" "xfce4-terminal -x" "mate-terminal -x" "x-terminal-emulator -e" "xterm -e"; do
    if command -v "${terminal%% *}" >/dev/null 2>&1; then exec $terminal sh "$self" "$@"; fi
  done
fi

pause() {
  if [ -n "${ATLAS_SETUP:-}" ] && [ -t 0 ]; then
    printf 'Press Enter to close this window. '
    read -r answer || true
  fi
}
trap pause EXIT

if [ "${1:-}" = "--remove" ]; then
  if [ ! -f "$app/uninstall.sh" ]; then echo "ATLAS was not installed with this file."; exit 1; fi
  sh "$app/uninstall.sh"
  rm -rf "$app"
  exit 0
fi

mkdir -p "$data"
chmod 700 "$data"
rm -rf "$app.new"
mkdir "$app.new"
echo "Unpacking ATLAS @VERSION@"
if ! tail -n +@LINE@ "$self" | tar -xzf - -C "$app.new" --strip-components=1 || [ ! -f "$app.new/ui/index.html" ]; then
  rm -rf "$app.new"
  echo "This file is damaged. Please download it again."
  exit 1
fi
rm -rf "$app.old"
if [ -d "$app" ]; then mv "$app" "$app.old"; fi
mv "$app.new" "$app"
rm -rf "$app.old"
sh "$app/install.sh"
exit 0
'''


def files():
    found = {ROOT / name for name in SINGLE}
    for group in GROUPS:
        found.update(item for item in ROOT.glob(group) if item.is_file() and "__pycache__" not in item.parts and item.name != "pack.py")
    return sorted(found)


def bundle(entries):
    raw = io.BytesIO()
    made = set()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.USTAR_FORMAT) as archive:
        for name, body, mode in entries:
            parts = name.split("/")
            for depth in range(1, len(parts)):
                place = "/".join(parts[:depth])
                if place not in made and place != ".":
                    made.add(place)
                    item = tarfile.TarInfo(place)
                    item.type, item.mode, item.uname, item.gname = tarfile.DIRTYPE, 0o755, "root", "root"
                    archive.addfile(item)
            item = tarfile.TarInfo(name)
            item.size, item.mode, item.uname, item.gname = len(body), mode, "root", "root"
            archive.addfile(item, io.BytesIO(body))
    return gzip.compress(raw.getvalue(), 9, mtime=0)


def program(prefix):
    return [(f"{prefix}/{item.relative_to(ROOT).as_posix()}", item.read_bytes(), 0o755 if item.relative_to(ROOT).as_posix() in PROGRAMS else 0o644) for item in files()]


def single():
    head = HEAD.replace("@VERSION@", VERSION)
    return head.replace("@LINE@", str(head.count("\n") + 1)).encode() + bundle(program("ATLAS"))


def package():
    entry = (ROOT / "assets/atlas.desktop").read_text("utf-8").replace('"@BIN@"', "/usr/bin/atlas").encode()
    inside = program("./opt/ATLAS") + [
        ("./usr/bin/atlas", STARTER.encode(), 0o755),
        (f"./usr/share/applications/{APP_ID}.desktop", entry, 0o644),
        (f"./usr/share/icons/hicolor/scalable/apps/{APP_ID}.svg", (ROOT / "assets/icon.svg").read_bytes(), 0o644),
        ("./usr/share/doc/atlas-bots/copyright", (ROOT / "LICENSE").read_bytes(), 0o644),
    ]
    size = sum(len(body) for _, body, _ in inside) // 1024 + 1
    control = f"Package: atlas-bots\nVersion: {VERSION}\nArchitecture: all\nMaintainer: Novelintel <Novelintel@users.noreply.github.com>\nInstalled-Size: {size}\nDepends: {NEEDS}\nRecommends: {HELPS}\nSection: utils\nPriority: optional\nHomepage: {SITE}\nDescription: Local AI bots that work on your computer\n ATLAS gives AI models on your computer hands, eyes and a memory.\n Everything runs locally, without an account.\n"
    result = b"!<arch>\n"
    for name, body in (("debian-binary", b"2.0\n"), ("control.tar.gz", bundle([("./control", control.encode(), 0o644)])), ("data.tar.gz", bundle(inside))):
        result += f"{name:<16}{0:<12}{0:<6}{0:<6}{'100644':<8}{len(body):<10}`\n".encode() + body + b"\n" * (len(body) % 2)
    return result


def main():
    target = Path(sys.argv[1]).expanduser() if len(sys.argv) > 1 else ROOT.parent / "ATLAS-release"
    target.mkdir(parents=True, exist_ok=True)
    for name, body in (("ATLAS.run", single()), ("ATLAS.deb", package())):
        (target / name).write_bytes(body)
        print(f"{target / name}  {len(body) / 1e6:.1f} MB")
    (target / "ATLAS.run").chmod(0o755)


if __name__ == "__main__":
    main()
