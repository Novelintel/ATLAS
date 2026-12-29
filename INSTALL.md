# Installation guide

## The short way

- **Ubuntu 22.04 or newer, Debian 12 or newer, Mint:** download [ATLAS.deb](https://github.com/Novelintel/ATLAS/releases/latest/download/ATLAS.deb), open it and press Install. The missing packages come with it. In a terminal it is `sudo apt install ~/Downloads/ATLAS.deb`
- **Every distribution:** download [ATLAS.run](https://github.com/Novelintel/ATLAS/releases/latest/download/ATLAS.run) and run `sh ~/Downloads/ATLAS.run`. It unpacks ATLAS into `~/.local/share/ATLAS/app` and then does the same as step 2 below

Then open **ATLAS** from your app menu and go on with [the first start](#3-first-start). To update, install the newer file the same way. Your data stays.

The steps 1 and 2 are for everybody who wants to see or change the program itself.

## 1. Get the folder

Download ATLAS and put the folder `ATLAS` into your home folder, or clone it:

```bash
git clone https://github.com/Novelintel/ATLAS.git ~/ATLAS
```

## 2. Run the installer

```bash
cd ~/ATLAS
sh install.sh
```

The installer looks for missing system packages, shows you the exact command and asks before it installs anything. Then it creates the menu entry, the icon and the command `atlas`. It does not need root rights for that.

If you prefer to install the packages yourself:

**Ubuntu, Debian, Mint**

```bash
sudo apt install python3 python3-gi python3-pil python3-cryptography gir1.2-gtk-3.0 gir1.2-webkit2-4.1 gir1.2-atspi-2.0 gir1.2-gst-plugins-base-1.0 gstreamer1.0-pipewire gstreamer1.0-tools gstreamer1.0-plugins-good libgtk-3-bin pipewire-bin pulseaudio-utils poppler-utils xdg-utils libopus0 ca-certificates
```

**Fedora**

```bash
sudo dnf install python3 python3-gobject python3-pillow python3-cryptography gobject-introspection gtk3 webkit2gtk4.1 at-spi2-core pipewire-gstreamer gstreamer1-plugins-good gstreamer1 pipewire-utils pulseaudio-utils poppler-utils xdg-utils opus ca-certificates 'libssl.so.3()(64bit)'
```

**Arch, Manjaro**

```bash
sudo pacman -S --needed python python-gobject python-pillow python-cryptography gtk3 webkit2gtk-4.1 at-spi2-core gst-plugin-pipewire gst-plugins-good gstreamer pipewire libpulse poppler xdg-utils opus ca-certificates
```

**openSUSE**

```bash
sudo zypper install python3 python3-gobject python3-Pillow python3-cryptography typelib-1_0-Gtk-3_0 typelib-1_0-WebKit2-4_1 typelib-1_0-Atspi-2_0 typelib-1_0-Gst-1_0 gtk3-tools gstreamer-plugin-pipewire gstreamer-plugins-good gstreamer-utils pipewire-tools pulseaudio-utils poppler-tools xdg-utils libopus0 ca-certificates
```

**Alpine**

```bash
doas apk add python3 py3-gobject3 py3-pillow py3-cryptography gtk+3.0 webkit2gtk-4.1 at-spi2-core gst-plugin-pipewire gst-plugins-good gstreamer-tools pipewire-tools pulseaudio-utils poppler-utils xdg-utils opus ca-certificates cmake make g++ linux-headers
```

**Void**

```bash
sudo xbps-install -S python3 python3-gobject python3-Pillow python3-cryptography gtk+3 libwebkit2gtk41 at-spi2-core gstreamer1-pipewire gst-plugins-good1 gstreamer1 pipewire pulseaudio-utils poppler-utils xdg-utils libopus ca-certificates
```

**Gentoo**, with the USE flags `introspection` and `gstreamer`

```bash
sudo emerge --ask --noreplace dev-python/pygobject dev-python/pillow dev-python/cryptography x11-libs/gtk+:3 net-libs/webkit-gtk:4.1 app-accessibility/at-spi2-core media-libs/gst-plugins-good media-libs/gstreamer media-video/pipewire media-libs/libpulse app-text/poppler x11-misc/xdg-utils media-libs/opus app-misc/ca-certificates
```

The names for Void and Gentoo were compared with their package lists, but not installed. On another distribution look for these parts:

| Part | Used for |
|---|---|
| Python 3.10, PyGObject, Pillow, cryptography | everything |
| GTK 3 and WebKitGTK 4.1 (or 4.0) | the window. Without them ATLAS opens in your web browser |
| AT-SPI 2 | reading the buttons of other apps |
| GStreamer with the PipeWire and good plugins | seeing the screen, audio and video files |
| PipeWire tools or `parec` and `pacat` from PulseAudio | dictation and calls |
| Opus | calls in Discord voice channels |
| Poppler tools | reading PDF files |
| LibreOffice, optional | exact previews of documents and reading old Office files such as `.doc` |
| xdg-utils | opening links and files |
| `libssl.so.3` from OpenSSL 3 | the engine |

Bots need Firefox, Chrome, Chromium or a related browser to use websites. Packages of the distribution, Snap and Flatpak all work. They get a profile of their own, so they do not see your tabs or passwords.

## 3. First start

Open **ATLAS** from your app menu, or run `~/.local/bin/atlas`. The first start looks at your hardware, helps you to choose a model and creates your first bot. You can choose a model in these ways:

- **Recommended for this computer** compares current models with your hardware
- **Search** finds every GGUF model on Hugging Face
- **Add another way** uses a model file you already have, or a server such as Ollama

The first model also downloads the engine, up to about 1 GB. Speech is a separate download under Settings, Voice. The voice packs Classic (111 MB) and Lifelike (366 MB) are optional. The wake word needs another 18 MB, which Settings, Quick access loads when you switch it on.

## Differences between systems

- **Desktop control** works in every X11 session, for example Cinnamon, XFCE and MATE, and on Wayland with GNOME, KDE Plasma, Budgie, Sway and Hyprland. On other Wayland desktops bots still use files, terminal, their browser and connected apps
- **Permission for desktop control:** GNOME and KDE Plasma ask you once in a window of their own. The other desktops have no such question, so there only the switch in ATLAS and the permissions of each bot decide
- **NVIDIA with CUDA** and **pictures and videos** need glibc 2.38 or newer, for example Ubuntu 24.04 or Debian 13. On older systems ATLAS uses Vulkan or the processor for chat
- **Systems without glibc**, such as Alpine, have no ready-made engine. ATLAS builds it once, which takes some minutes. Speech is not available there
- **Sound** works with PipeWire, PulseAudio and, without the choice of devices, plain ALSA
- **The shortcut of the quick bar** is set up by ATLAS on GNOME, KDE Plasma, Cinnamon, Budgie, Sway, Hyprland and in every X11 session. Elsewhere Settings, Quick access shows a command, which you add in the keyboard settings
- **Fedora Silverblue** and similar systems need a restart after the installer

## Tested systems

ATLAS was developed on Ubuntu 26.04 with GNOME on Wayland and an NVIDIA card. These were tested as well, with the tests of this project and the packages of each distribution:

| Distribution | Python | Tests, engine, speech | Window |
|---|---|---|---|
| Ubuntu 22.04 | 3.10 | yes | yes |
| Ubuntu 24.04 | 3.12 | yes | yes |
| Debian 12 | 3.11 | yes | yes |
| Debian 13 | 3.13 | yes | yes |
| Fedora 45 | 3.15 | yes | yes |
| Arch | 3.14 | yes | yes |
| openSUSE Tumbleweed | 3.13 | yes | yes |
| Alpine (musl) | 3.14 | yes, builds the engine once, no speech | yes |

Mouse, keyboard, screen, windows and the shortcut of the quick bar were tested on these desktops:

| Desktop | Session | Mouse, keyboard, screen | Arranging windows | Shortcut of the quick bar |
|---|---|---|---|---|
| GNOME 50 | Wayland | yes | yes | yes |
| KDE Plasma 6.6 | Wayland | yes | yes | yes |
| Cinnamon | X11 | yes | yes | yes |
| XFCE | X11 | yes | yes | yes |
| MATE | X11 | yes | yes | yes |
| Budgie 10.10 | Wayland | yes | halves, maximize, minimize, no exact positions | yes |
| Sway 1.11 | Wayland | yes | yes | yes |
| Hyprland 0.53 | Wayland | yes | yes | yes |

All of this ran in containers and test sessions on one computer, so graphics cards of AMD and Intel, real microphones and other versions of these desktops still need your reports. COSMIC and Plasma 5 are untested.

## Where things are

| What | Where |
|---|---|
| Program | the folder `ATLAS`, `/opt/ATLAS` with the `.deb` file, `~/.local/share/ATLAS/app` with the `.run` file |
| Bots, chats, memories, models, passwords | `~/.local/share/ATLAS` |
| Menu entry | `~/.local/share/applications/io.github.atlas.Atlas.desktop` |
| Launcher | `~/.local/bin/atlas` |

The program folder never contains personal data. To back up everything, close ATLAS and copy `~/.local/share/ATLAS`. That copy contains your passwords and tokens, so keep it safe.

## Move or update

- **Moved the folder?** Run `sh install.sh` again. The launcher also looks in your home, Documents, Downloads and Desktop folders
- **Update ATLAS:** replace the folder or run `git pull`. Your data stays. If ATLAS is still open, press **Restart to update** at the bottom left. In the background it restarts by itself as soon as no bot is working
- **Update models and the engine:** open Models and press Check for updates

## Remove

```bash
sh uninstall.sh
```

It removes the menu entry and asks whether you want to delete your data as well. Afterwards you can delete the folder.

Installed with `ATLAS.run`, use `sh ATLAS.run --remove`. Installed with `ATLAS.deb`, use your app center or `sudo apt remove atlas-bots`. Your data in `~/.local/share/ATLAS` stays in that case, so delete that folder too if you want everything gone.

## Make the files yourself

```bash
python3 assets/pack.py
```

This writes `ATLAS.deb` and `ATLAS.run` into the folder `ATLAS-release` next to this one. The same source always gives the same files.

## Problems

**"Unable to locate package ATLAS.deb".** `apt` needs the path of the file. In the folder with the file it is `sudo apt install ./ATLAS.deb`

**"dependency problems" after `dpkg -i`.** `dpkg` does not download missing packages. Run `sudo apt update` and then `sudo apt --fix-broken install`. If `apt` wants to remove `atlas-bots`, answer no and look at the next point.

**`gstreamer1.0-pipewire` cannot be installed.** Your PipeWire comes from the backports of your distribution, and this package has to come from there too. On Debian 13 run `sudo apt -t trixie-backports install gstreamer1.0-pipewire`, on Parrot 7 use `echo-backports` instead of `trixie-backports`. If ATLAS is only half installed, run `sudo apt -t trixie-backports --fix-broken install`, again with the name for your system. Bots need this package to see the screen on Wayland. Everything else works without it.

**The window does not open.** Run `~/.local/bin/atlas` in a terminal and read the message. `~/.local/bin/atlas --browser` shows ATLAS in your web browser instead.

**ATLAS crashed.** It starts again by itself, up to three times in a row. If the database or the settings were damaged, they are restored from the last copy, and the damaged file is kept in `~/.local/share/ATLAS/backups`.

**The model is slow.** Choose a smaller one. The page Hardware shows how much of it fits on the graphics card.

**An NVIDIA card is not used.** Check that `nvidia-smi` works in a terminal. If not, install the driver of your distribution and restart.

**The bot cannot control the desktop.** GNOME and KDE Plasma ask once whether ATLAS may see and control the screen. Confirm it and choose the whole screen. If the bot does not find the buttons of an app that was already open, restart that app.

**A new engine version causes trouble.** Models, Engine has the button Back to the tested version.

**No sound or no microphone.** Look at Settings, Voice. The installer tells you if a sound package is missing.

**Something else.** Settings, Problems shows what happened. Read it before you share it, since it can contain file names.
