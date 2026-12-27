# ATLAS

ATLAS gives AI models hands, eyes and a memory on your Linux computer. You create your own bots, and they do what a person at your desk could do: write, code, browse, sort files, use your programs, teach, plan and chat. You decide how far that goes, from "ask me before everything" to full access, and you talk to them where you like: in the app, by voice, or from your messenger.

No account. No subscription. No ATLAS server. Once a model is downloaded, ATLAS works without internet.

![A chat with a bot](docs/chat.png)

## What it can do

**Chat**
- Several bots, each with several chats, its own name, picture, bio, voice, persona and permissions
- Switch the model, the effort and thinking at any time
- Dictation, files and images, copy, read aloud, archive, delete, search
- 27 voices in four packs, from a machine to a voice much like a person. Choose one for every bot
- Live calls that you can interrupt, also while a task is running
- Optional: call your bot from your phone while you are away. It picks up by itself in Discord voice channels and in messengers on the web, talks with you, hangs up, and calls you when you ask for it
- **Quick bar:** press a shortcut in any program, ask, and it is gone again. It can look at your screen, for example to explain an error message
- **Wake word:** say "Hey Fred" and talk. Off by default, and only your own computer listens
- Eight ready-made bots to start with, for example for studying, files, writing or code

**Work**
- Uses files, terminal, its own web browser and, if you allow it, mouse, keyboard and every app on your desktop, including moving, stretching and arranging windows
- Tasks continue in the background, for a whole night if needed. When the context of the model is full, the bot writes a handover and continues in a new chat. The older parts stay readable
- Works quickly in the background, or visibly when you want to watch: the file manager opens at the right place, and a mark shows what the bot reads on a website
- Every task shows whether it is running, completed, stopped or failed, and why. Failed tasks are tried again automatically. Tasks that you stopped stay stopped until you press Resume
- After an interruption a bot continues where it stopped. Every step that changes something is written down first, so a message, payment or command is not repeated by accident
- Routines such as "every weekday at 7, send me the news", made in the profile, in the chat or from your messenger. A routine can also react: when a PDF arrives in Downloads, when the battery runs low, when a drive is connected
- **Teach by showing:** do a task once, and the bot remembers the steps and repeats them later
- **Undo:** takes back the files a bot created, changed, moved, renamed or deleted
- Pictures and short videos, if your graphics card can handle it

**Memory**
- Every bot has a Second Brain made of plain Markdown notes that you can read, edit, search, back up, export and import
- Bots can keep pictures, for example of apps and logos, and recognise them later. You can add your own
- Memory can be switched off per chat. The bot then keeps the notes of this chat apart from its other chats
- Bots cannot open each other's notes. A shared Second Brain collects skills and lessons without personal information
- Shown as a list, a graph or a nebula

![Second Brain as a nebula](docs/nebula.png)

**Reach**
- Telegram, Discord, Slack, Matrix, email, and through the bot's browser WhatsApp, Messenger, Instagram, Teams, Google Messages or any other messenger with a website. A message starts the bot by itself, and everything goes into the log of its Second Brain
- Around 50 app connections, for example Gmail, Google Calendar, GitHub, Notion, Todoist, Home Assistant, and any other service with a web API
- Tools from every server that speaks MCP, the common standard for connecting AI with programs
- Optional: a virtual microphone, so that a bot can talk in calls in any other app
- Optional: the Lab, a separate room for you, your friends and copies of your bots that learn from each other, connected directly and encrypted

**When something goes wrong**
- Messages say what happened and what you can do. Details are in a log that stays on your computer and leaves out keys and passwords
- After a crash ATLAS starts again, repairs damaged files from the last copy and continues interrupted tasks
- Settings, Internet shows what works offline and what needs a connection

**Models**
- Checks your hardware, recommends models from Hugging Face and lets you search all of them
- Finds models that LM Studio, Ollama, Jan, GPT4All or Hugging Face already downloaded and uses them without a copy
- Shows which programs ATLAS relies on, and updates them to the version it needs
- Downloads, updates and deletes models. Downloads can be paused and continue after a restart
- Shares the work between graphics card, processor and memory
- Also works with every server that speaks the OpenAI format, for example Ollama, LM Studio, vLLM or Strata

## Install

**Ubuntu, Debian, Mint:** download [ATLAS.deb](https://github.com/Novelintel/ATLAS/releases/latest/download/ATLAS.deb) and open it with a double click.

**Every other distribution:** download [ATLAS.run](https://github.com/Novelintel/ATLAS/releases/latest/download/ATLAS.run) and start it:

```bash
sh ~/Downloads/ATLAS.run
```

**Or with git:**

```bash
git clone https://github.com/Novelintel/ATLAS.git ~/ATLAS
cd ~/ATLAS
sh install.sh
```

Then open **ATLAS** from your app menu. [INSTALL.md](INSTALL.md) explains requirements, the first start, updates, removal and common problems. [The guide](docs/guide.md) explains messengers, app connections, routines, calls in other apps, the lab and plugins.

## Requirements

- Linux with a desktop, 64-bit Intel or AMD processor
- Python 3.10 or newer
- 8 GB of memory for small models, 16 GB or more is better
- A graphics card is optional. NVIDIA cards use CUDA, others use Vulkan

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

They ran in containers on one computer, so graphics cards of AMD and Intel, real microphones and other desktops than GNOME still need your reports. What differs between systems is in [INSTALL.md](INSTALL.md#differences-between-systems).

## Your data and your safety

- Everything you create is stored in `~/.local/share/ATLAS`, never in this folder. This folder contains only the program
- ATLAS sends nothing to its authors. It goes online only for things you use: downloading models, web search, websites, connected apps and messengers
- The window talks to a local server that accepts connections only from your own computer and only with a secret key
- You choose for each bot what it may do alone, what it has to ask for, and what is off
- Payments are off. A switch under Settings, Safety turns them on, and every payment still asks you first
- Dangerous commands always ask, even with full access

**Please read this:** AI models make mistakes, and text on websites or in mails can try to trick them. ATLAS recognises payments and dangerous commands by typical words and patterns, which cannot catch everything. Do not give a bot full access and important accounts at the same time, and keep backups.

## Limits

- Automatic calls work in Discord voice channels and on chat websites that offer calls. Bot accounts of Telegram and Slack cannot call, so bots send voice messages in Telegram. Many messengers do not allow accounts that are run by a program, so you use calls there at your own risk
- The Matrix connection works only in rooms without encryption
- Undo covers the file tools of the bots. What they do in the terminal or inside other programs cannot be taken back
- The shortcut of the quick bar is set up automatically on GNOME. Other desktops need one entry in their keyboard settings
- The wake word understands names that are written with the letters A to Z, and works best with names that sound English
- The lab needs a direct connection between two computers. Some routers block that
- Small models are less reliable with long tasks. Use the largest model that runs well on your computer

## Development

ATLAS is written in Python and plain JavaScript. There is no build step and nothing to install from npm or pip.

```bash
python3 atlas.py --browser
python3 -B -m unittest discover -s tests
```

| Folder | Content |
|---|---|
| `atlas/` | The program: bots, tasks, tools, memory, voice, engines |
| `ui/` | The interface |
| `assets/` | Icon, launcher, menu entry and `pack.py`, which builds the files for a release |
| `tests/` | Tests, they need no model |

Set `ATLAS_DATA` to another folder to try things without touching your own bots.

## Built with

ATLAS downloads these projects when you first need them. They keep their own licences.

- [llama.cpp](https://github.com/ggml-org/llama.cpp) runs the language models
- [stable-diffusion.cpp](https://github.com/leejet/stable-diffusion.cpp) creates pictures and videos
- [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) with Supertonic, Parakeet, Moonshine, Silero and a small keyword model does speech
- [Kokoro](https://huggingface.co/hexgrad/Kokoro-82M) and five [Piper voices](https://huggingface.co/rhasspy/piper-voices) are the Lifelike and Classic voice packs. Only loaded when you choose them. `assets/voices` has short samples of them
- [davey](https://github.com/Snazzah/davey) encrypts calls on Discord. Only loaded when you switch calls on there

The app icons in `ui/icons` come from [Simple Icons](https://simpleicons.org) and [SVG Logos](https://github.com/gilbarbara/logos), both CC0. The names and logos belong to their owners. ATLAS is not connected with these companies.

Every model has a licence of its own. Look at its page on Hugging Face before you use it for your business.

## Licence

[MIT](LICENSE)
