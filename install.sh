#!/bin/sh
set -eu

here="$(cd "$(dirname "$0")" && pwd -P)"
id="io.github.atlas.Atlas"
data="${XDG_DATA_HOME:-$HOME/.local/share}"
bin="$HOME/.local/bin"

if [ "$(id -u)" = 0 ]; then
  echo "Please run this as your normal user, not as root."
  exit 1
fi

have() { command -v "$1" >/dev/null 2>&1; }

python=""
for name in python3 python3.14 python3.13 python3.12 python3.11 python3.10; do
  if have "$name" && "$name" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
    python="$name"
    break
  fi
done

look() {
  missing=""
  if [ -z "$python" ]; then
    missing="python3.10-or-newer"
  else
    missing="$("$python" -B "$here/assets/check.py" 2>/dev/null || true)"
  fi
  for tool in pdftotext gst-launch-1.0 xdg-open; do
    have "$tool" || missing="$missing $tool"
  done
  if ! have parec && ! { have pw-record && pw-record --help 2>&1 | grep -q -- --raw; }; then
    missing="$missing sound-tools"
  fi
  missing="$(echo "$missing" | xargs)"
}

look
if [ -n "$missing" ]; then
  packages=""
  extra=""
  if have rpm-ostree; then
    command="rpm-ostree install --idempotent"
    extra="Restart the computer afterwards."
    packages="python3-gobject gobject-introspection python3-pillow python3-cryptography gtk3 webkit2gtk4.1 at-spi2-core pipewire-gstreamer gstreamer1-plugins-good gstreamer1 pipewire-utils pulseaudio-utils poppler-utils xdg-utils opus ca-certificates"
  elif have apt-get; then
    command="apt-get install -y"
    packages="python3 python3-gi python3-pil python3-cryptography gir1.2-gtk-3.0 gir1.2-webkit2-4.1 gir1.2-atspi-2.0 gir1.2-gst-plugins-base-1.0 gstreamer1.0-pipewire gstreamer1.0-tools gstreamer1.0-plugins-good libgtk-3-bin pipewire-bin pulseaudio-utils poppler-utils xdg-utils libopus0 ca-certificates"
  elif have dnf; then
    command="dnf install -y"
    packages="python3 python3-gobject python3-pillow python3-cryptography gobject-introspection gtk3 webkit2gtk4.1 at-spi2-core pipewire-gstreamer gstreamer1-plugins-good gstreamer1 pipewire-utils pulseaudio-utils poppler-utils xdg-utils opus ca-certificates libssl.so.3()(64bit)"
  elif have pacman; then
    command="pacman -S --needed"
    packages="python python-gobject python-pillow python-cryptography gtk3 webkit2gtk-4.1 at-spi2-core gst-plugin-pipewire gst-plugins-good gstreamer pipewire libpulse poppler xdg-utils opus ca-certificates"
  elif have zypper; then
    command="zypper install"
    packages="python3 python3-gobject python3-Pillow python3-cryptography typelib-1_0-Gtk-3_0 typelib-1_0-WebKit2-4_1 typelib-1_0-Atspi-2_0 typelib-1_0-Gst-1_0 gtk3-tools gstreamer-plugin-pipewire gstreamer-plugins-good gstreamer-utils pipewire-tools pulseaudio-utils poppler-tools xdg-utils libopus0 ca-certificates"
  elif have apk; then
    command="apk add"
    packages="python3 py3-gobject3 py3-pillow py3-cryptography gtk+3.0 webkit2gtk-4.1 at-spi2-core gst-plugin-pipewire gst-plugins-good gstreamer-tools pipewire-tools pulseaudio-utils poppler-utils xdg-utils opus ca-certificates cmake make g++ linux-headers"
  elif have xbps-install; then
    command="xbps-install -S"
    packages="python3 python3-gobject python3-Pillow python3-cryptography gtk+3 libwebkit2gtk41 at-spi2-core gstreamer1-pipewire gst-plugins-good1 gstreamer1 pipewire pulseaudio-utils poppler-utils xdg-utils libopus ca-certificates"
  elif have emerge; then
    command="emerge --ask --noreplace"
    packages="dev-python/pygobject dev-python/pillow dev-python/cryptography x11-libs/gtk+:3 net-libs/webkit-gtk:4.1 app-accessibility/at-spi2-core media-libs/gst-plugins-good media-libs/gstreamer media-video/pipewire media-libs/libpulse app-text/poppler x11-misc/xdg-utils media-libs/opus app-misc/ca-certificates"
    extra="The USE flags introspection and gstreamer have to be on."
  fi
  echo "Some system packages are missing: $missing"
  if [ -n "$packages" ]; then
    lift=""
    for name in sudo doas; do
      if [ -z "$lift" ] && have "$name"; then lift="$name"; fi
    done
    echo "ATLAS would install them with:"
    echo "  ${lift:-(as root)} $command $packages" | sed "s/[^ ]*()[^ ]*/'&'/g"
    if [ -n "$extra" ]; then echo "$extra"; fi
    answer="n"
    if [ -t 0 ] && [ -n "$lift" ]; then
      printf 'Install them now? [y/N] '
      read -r answer || answer="n"
    fi
    case "$answer" in
      y|Y|yes)
        $lift $command $packages || echo "Not everything could be installed. The guide shows what each package is for."
        look
        if [ -n "$missing" ]; then echo "Still missing: $missing"; fi
        ;;
      *) echo "Continuing without them. Some features may not work until you install them." ;;
    esac
  else
    echo "Please install them with your package manager. INSTALL.md lists what is needed."
  fi
fi

mkdir -p "$bin" "$data/applications" "$data/icons/hicolor/scalable/apps" "$data/ATLAS"
chmod 700 "$data/ATLAS"
printf '%s\n' "$here" > "$data/ATLAS/folder"
cp "$here/assets/atlas" "$bin/atlas"
chmod 755 "$bin/atlas"
cp "$here/assets/icon.svg" "$data/icons/hicolor/scalable/apps/$id.svg"
sed "s|@BIN@|$bin/atlas|g" "$here/assets/atlas.desktop" > "$data/applications/$id.desktop"
if have update-desktop-database; then update-desktop-database "$data/applications" || true; fi
if have gtk-update-icon-cache; then gtk-update-icon-cache -q -t "$data/icons/hicolor" 2>/dev/null || true; fi

echo "ATLAS is installed. Open it from your app menu or run: $bin/atlas"
