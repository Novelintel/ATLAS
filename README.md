<p align="center"><img src="assets/icon.svg" width="96" alt="ATLAS icon"></p>

<h1 align="center">ATLAS</h1>

<p align="center"><b>A body for AI models, on your own Linux computer.</b></p>

<p align="center">
<a href="#install">Install</a> &nbsp;·&nbsp;
<a href="docs/guide.md">Guide</a> &nbsp;·&nbsp;
<a href="https://github.com/Novelintel/ATLAS/releases/latest">Latest version</a>
</p>

ATLAS turns an AI model into a bot that can use your files, apps and browser, talk with you, remember things and work on its own. It can do almost any task you give it, as far as you allow it.

No account. No subscription. No ATLAS server. Once a model is downloaded, it works without internet.

![A bot creates a picture in a chat](docs/atlas-chat.png)

## What it can do

- **Work:** write documents, sort files, browse the web, code and use the programs on your desktop, also in the background or on a schedule
- **Talk:** chat, call it by voice, or write to it from your phone through messengers such as Telegram and Discord
- **Remember:** every bot has a Second Brain, made of notes that you can read and change
- **Keep the overview:** the page Today shows what is planned, who is working and what needs your OK
- **Team up:** put several bots into a group, give each one a role, and let them plan, share the work and check each other, also all night
- **Learn:** show it a task once, or give it a skill
- **Create:** pictures and short videos, with models made for that
- **Grow:** connect your apps, add MCP servers, or write a plugin

You choose the model: one on your computer or, if you want, an online one such as Claude or GPT with your own key. And you decide what each bot may do. The rest is yours to discover. If you get stuck, ask **Support** inside the app or look into [the guide](docs/guide.md).

![The page Today with a question from a bot, running work and the plan of the day](docs/atlas-today.png)

<p align="center">
<img src="docs/atlas-document.png" width="49%" alt="A PDF with a table and a chart, made by a bot">
<img src="docs/atlas-brain-1.10.0.png" width="49%" alt="The Second Brain, shown as a human brain">
</p>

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

Then open **ATLAS** from your app menu. The first start helps you with the rest.

## Requirements

- Linux with a desktop, 64-bit Intel or AMD processor, Python 3.10 or newer
- 8 GB of memory for small models, 16 GB or more is better
- A graphics card is optional, but makes everything faster

[INSTALL.md](INSTALL.md) lists the [tested systems](INSTALL.md#tested-systems) and helps with updates, removal and problems.

## Your data and your safety

- Your bots, chats and notes stay on your computer, in `~/.local/share/ATLAS`. ATLAS sends nothing to its authors
- It goes online only for things you use, such as websites, connected apps, downloads and online models
- You set for every bot what it may do alone, what it has to ask for and what is off
- Payments are off at first. Payments and dangerous commands that ATLAS recognises always ask you, even with full access

AI models make mistakes, and texts on websites can try to trick them. Allow a bot only what its task needs, and keep backups.

## Development

Python and plain JavaScript, no build step, nothing to install from npm or pip.

```bash
python3 atlas.py --browser
python3 -B -m unittest discover -s tests
```

Set `ATLAS_DATA` to another folder to try things without touching your own bots.

## Built with

[llama.cpp](https://github.com/ggml-org/llama.cpp) for language models, [stable-diffusion.cpp](https://github.com/leejet/stable-diffusion.cpp) for pictures and videos, [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) with Supertonic, Parakeet, Moonshine and Silero for speech, [Kokoro](https://huggingface.co/hexgrad/Kokoro-82M) and [Piper](https://huggingface.co/rhasspy/piper-voices) for more voices, and [davey](https://github.com/Snazzah/davey) for calls on Discord. ATLAS downloads them when you first need them, and they keep their own licences. So does every model.

The app icons come from [Simple Icons](https://simpleicons.org) and [SVG Logos](https://github.com/gilbarbara/logos), both CC0. The names and logos belong to their owners. ATLAS is not connected with these companies.

## Licence

[MIT](LICENSE)
