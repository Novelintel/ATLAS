# Guide

## Bots

Press **+** next to Bots to create one. Click its picture or name in the chat to open the profile with persona, Second Brain, apps, accounts, messaging, routines and permissions.

A new bot can be empty, or one of eight ready-made ones: everyday helper, study helper, file organizer, news scout, writing partner, coding partner, computer doctor and planner. They come with a persona, fitting permissions and a few ideas. You can change everything later.

## Quick bar

The quick bar is a small field over whatever you are doing. Switch on its shortcut under Settings, **Quick access**. Ctrl Alt Space is suggested, and a click on it records another one.

- Type a question and press Enter. The answer appears below. Questions within a quarter of an hour stay in the same chat, which you can open in ATLAS
- The microphone lets you speak instead of typing
- **Insert** writes the answer into the program you came from. Dictate a text and press Insert without asking the bot, and the quick bar becomes dictation for every program. It needs **See and control the desktop** under Safety. Otherwise ATLAS copies the text, and you paste it yourself
- The eye lets the bot look at your screen once, for example at an error message. The bar itself is not in the picture. This needs **See and control the desktop** under Safety and a model that sees images
- The picture on the left chooses the bot
- Esc closes the bar. A bot that is still working goes on

ATLAS sets the shortcut up on GNOME, KDE Plasma, Cinnamon, Budgie, Sway, Hyprland and in every X11 session. Elsewhere Settings shows a command that you add in the keyboard settings of your system.

## Wake word

Switch it on under Settings, **Quick access**, and say "Hey" and the name of a bot, then your question in the same breath: "Hey Fred, what is on my list today?" A short sound tells you that it listens. You can go on talking, and after ten quiet seconds the bot hangs up.

A small model on your computer listens for the names and nothing else. Nothing is recorded, saved or sent. Because the microphone stays on, your system shows its microphone symbol all the time. If the bot does not react, set the sensitivity to High. If it reacts by mistake, set it to Low.

Both only work while ATLAS runs. **Always reachable** on the same page keeps it running without the window.

## Permissions

| Level | Meaning |
|---|---|
| Careful | Reads and searches alone, asks for everything else |
| Balanced | Also writes files and uses websites alone. Asks before commands, deleting and changes in connected apps |
| Full | Works alone. Still asks before dangerous commands and payments |

You can set every permission on its own. When a bot asks, you choose *Allow once*, *Allow in this chat*, *Always allow* or *No*.

Payments need a switch under Settings, Safety. Each one asks you, even when the switch is on.

## Memory

Every bot has a Second Brain of its own. A bot cannot read or change the notes of another bot. Only the shared Second Brain in the sidebar is read by all of them. It holds general tips and refuses names, addresses, passwords and similar details.

Switch **Memory** off in a chat, and the bot still saves what is important, but only for this chat. Its other chats do not see these notes, and this chat does not see theirs. General tips still go to the shared Second Brain. You find the separate notes in the profile, Second Brain, **Notes of**.

Switch it on again, and new notes are shared with the other chats of this bot. ATLAS asks whether the notes from before should be shared too. If you keep them separate, only this chat can still read them.

A note can have a picture. Add one yourself with **New note**, or let the bot do it: if you send a picture of something that will come up again, such as an app, a logo or a device, it keeps it under Pictures. Bots can also cut out a part of a screenshot. Recognising needs a model that sees images. Saved pictures are made smaller, and hidden details such as the place where a photo was taken are removed.

A note has a section. Choose **Other** to make a section of your own. The bot can use it from then on.

The menu **⋯** of a Second Brain has backup, restore, export and import. The look can be a list, a graph or a nebula. The nebula follows the idea of the Obsidian plugin [Nebula](https://github.com/7evyr/obsidian-nebula), written from scratch for ATLAS.

## Documents

Ask for what you need, for example "make a budget for our trip as an Excel file with a chart" or "write this up as a Word document". Bots create and change Word, Excel, PowerPoint and PDF files.

- Formulas in Excel files are calculated by ATLAS before the file is saved, so every program shows the right numbers. If a formula has a mistake, the bot is told and corrects it
- Charts are real charts. In Excel they are linked to the cells and follow when you change a number
- A bot changes only the part you ask for. The rest of the file stays as it was, and **Undo** brings back the version from before
- A bot can join PDF files, remove pages and change their order. The text of a finished PDF cannot be changed, so the bot makes a new file for that
- The finished file appears in the chat with its first page. Click it to look through all pages

With LibreOffice on your computer the pages look exactly as they will be printed, and bots can also read old formats such as `.doc`, `.xls` and `.ppt`. Without it you see a simple preview, and everything else works the same.

## Your files

Under Settings, **Your files**, choose the folders your bots may search. Then ask, for example "What does my rental contract say about pets?" The bot answers from your documents, and small buttons below the answer open the file it used, at the right page if there is one.

ATLAS reads text, Markdown, code, PDF, Office files, e-books and saved emails. The first time takes a while for large folders. It runs in the background and gives way to everything else. After that ATLAS looks for changes every ten minutes. The search also finds other forms of a word, and the bot adds words in the language of your files, so you can ask in a different one.

Everything stays on this computer. The text of your files is kept in the data folder of ATLAS and is deleted when you remove the folder from the list. Your files themselves are never changed by this. Scanned pages without text cannot be searched, and Settings lists them. A model that sees images can still read them one by one.

## Skills

A skill is a written instruction for one kind of job, for example how you want your meeting notes. It is a note in the section Skills of a Second Brain. Bots read it when a task fits.

- Say "remember how to do this" after a task, or write one yourself with **New note**
- Add a finished one under Settings, **Skills and plugins**, or in a Second Brain. Give the link to a GitHub project, to a folder in it or to a `SKILL.md` file, or choose a ZIP file from your computer. ATLAS uses the common SKILL.md format, so skills made for other AI programs work too
- You see the whole text before you add it. Read it, because the bot will follow it. ATLAS warns you about suspicious lines, but it does not find everything. Programs that come with a skill never run by themselves. They need the Terminal permission like every other command

**Skills improve themselves** is optional and off at the start. If a bot follows one of its skills and something goes wrong, it corrects the instruction afterwards. Every earlier version is kept in the note under **Earlier versions**. If the new version works less well, ATLAS goes back to the old one. The model itself is never trained or changed.

## Working on code

Press **Folder** below the message field and choose a project. The bot then works in there and follows the notes in `AGENTS.md` or `CLAUDE.md` if the project has them.

Below the answer you see how many lines were changed. Click it for the list of files and every added and removed line. **Undo this part** takes back a single place, and everything else stays. This works for the file tools of the bots, not for what a command in the terminal changed.

Two buttons help in every chat: **Answer again** below an answer, and the pencil next to a message you sent, to change it and ask again. Both continue from that point. Files that were changed stay as they are. The branch symbol goes on from there in a new chat and leaves the old one untouched.

## Websites and the desktop

A bot reads a website in its own browser window: ATLAS asks the browser for the text of the page and a numbered list of its buttons and fields. That is faster and more exact than a picture. A screenshot is only used when a page consists of pictures.

While a bot reads, a coloured mark moves over the text in its browser window, and buttons and fields light up when the bot uses them. The bot gets the text at once, and the mark goes over the same text at a speed you can follow. It ends when the bot starts to answer, does the next step or is stopped. It does not slow the bot down, and you can switch it off under Settings, Safety.

Files that a bot downloads in its browser go straight into your Downloads folder, without a window that asks where to save them. The bot hears when a download is complete and where the file is. It can also save a picture directly from a page. Ask it to send the file into the chat if you want to have it there.

A bot can send a picture or another file to a website, for example for a reverse image search. Tell it which file and which website. Only use pictures of people if you are allowed to.

**See and control the desktop** under Settings, Safety is for apps without another way in. There the bot reads the names of buttons and fields first, and uses screenshots where an app does not offer them, which needs a model that sees images. Websites still go through the browser.

**See where a bot is looking:** while a bot works, a line above the message field says **On your screen** with the name of the window, **In its own browser** with the website, or **Not looking at your screen**. Click it to see the last picture the bot got, or to stop the bot. In the chat list an eye marks every bot that is using your screen. With a screenshot or live view a bot sees everything that is visible, not only one window. With the names of buttons and fields it reads one window and the titles of the others.

With it a bot can do what you do with mouse and keyboard:

- Click, double click, right click, hold keys while clicking, drag, draw along several points, scroll in every direction, press shortcuts one after the other, type, select and copy text
- Bring a window to the front, maximize, minimize, restore and close it, put it on the left, right, top or bottom half, move it, stretch it to an exact place, and switch workspaces
- Enlarge a part of the screen, so that it hits small buttons, and wait until something appears

The pointer takes one straight way to its goal and presses only there. After every step ATLAS compares the screen before and after. If nothing happened, the bot is told so and looks for another way instead of clicking again. Only one bot uses mouse and keyboard at a time.

Exact window positions work on GNOME, KDE Plasma, Sway, Hyprland and in every X11 session. On Budgie bots use halves and maximize, or drag windows with the mouse. How well a bot finds its way still depends on its model.

**Live view** under Settings, Safety lets a bot follow your screen instead of looking at single screenshots. It is off at the start. While a bot works on the desktop, and during calls, it gets the current screen at every step together with up to three small pictures of what changed since its last look. It can also watch for up to a minute, for example a video, a game or a progress bar, and gets the most telling moments in order. This is a quick series of pictures and not a real video, since local models read pictures. It needs a big model that understands pictures and a strong graphics card. With a small model every step on the desktop takes some seconds longer. The live view starts only when a bot already has permission to look at the screen. Its pictures go only to the model you chose, so with a server on another computer they leave this one. They are not kept in the chat. Only recordings the bot makes with its watch tool are stored with the pictures of ATLAS.

If you stop the screen sharing with the button of your system, the bot stops too and asks before it goes on.

Bots cannot open the notes of other bots with their file tools. Commands in the terminal can do anything that you can do on this computer. ATLAS stops commands that name its private folder, but a command that reaches it in a roundabout way would get through. If a bot should never see the notes of another one, set its Terminal permission to Ask or Off.

## Undo

When a bot created, changed, moved, renamed or deleted files, a line below its answer says so. **Undo all** brings everything back, and a click on the line shows the single files. You can also say "undo that". Settings, Safety, **Files changed by bots** has the list of the last 14 days.

If you changed a file after the bot, ATLAS asks first, and your version goes to the trash. Undo covers the file tools of the bots. What a bot did in the terminal, in other programs or on websites cannot be taken back, and neither can changes to files over 200 MB.

## Teach by showing

Press **Teach** below the message field, choose this computer or a website, and do the task once. A small card shows what ATLAS noted. Press **Finish**, look through the steps, delete what does not belong there, add a note such as "for every file", and save. From then on you can ask for the task by its name, or put it into a routine.

ATLAS notes windows, pressed buttons, typed texts, and files that you create, move, rename or delete in your personal folders. On a website it notes links, buttons and texts. Passwords are never recorded. Some programs do not tell which button was pressed, so look through the steps before you save. The bot does not replay your clicks. It reads the steps and takes the best way to the same result, so it also works when a window looks different the next time.

## Watching a bot work

Normally a bot takes the quickest way in the background. To rename a file, for example, it does not open a window. If you want to see it, press **Show steps** below the message field, or say "show me what you do". The bot then opens the file manager at the right place, marks the file, changes it in front of you and opens the result. For things inside other programs, desktop control has to be on as well.

## Long chats

A model can only keep a certain amount of text in mind. When a chat is full, the bot writes down everything important and goes on in a new chat by itself, and ATLAS takes you there. The older parts stay in the list below the new chat. You can open and read them at any time, also while the bot is working.

## Voices

You choose how robotic or how real a bot sounds. Its profile and Settings, Voice show four packs, from machine to human:

| Pack | Sounds | Voices | Languages | Download |
|---|---|---|---|---|
| Robot | like a machine | 4 | 31 | nothing extra |
| Classic | clear and even, like a navigation device | 5 | English | 111 MB |
| Natural | natural, the standard | 10 | 31 | comes with speech |
| Lifelike | most like a person | 8, American and British | English | 366 MB |

Press play next to a voice to hear it, also before you download its pack. Every bot can have its own voice and speed, and it uses them in calls, voice messages and when it reads aloud. If a bot with an English voice speaks another language, a similar natural voice takes over. The same happens if you remove a pack. Lifelike needs about 1 GB of memory while a bot speaks.

## Sound

Settings, Voice has the sound output and the microphone. The choice counts for calls, reading aloud and sounds.

## Calls

Press the phone in a chat. Speak normally, and interrupt whenever you like. You can give the bot work during the call, ask how far it is, or say "go back". Headphones give the best result.

### Calls in other apps

A bot can also talk in calls of Telegram Desktop, Discord, Zoom, a game or any other app.

1. Switch on **Call microphone for other apps** under Settings, Optional features. Your system then has two more devices, as long as ATLAS runs
2. In the other app choose **ATLAS call microphone** as microphone and **ATLAS call speaker** as speaker
3. Start or accept the call there
4. Press the phone in an ATLAS chat and choose **Use in another app**

A bot that may use your desktop can do these steps itself when you ask it to join a call.


The bot hears everything the app plays, and you do not hear that call on this computer. Your normal microphone and speakers are not touched. When you are done, switch the app back to your own devices. Some services forbid accounts that are run by a program, and people should know that they talk to a bot.

### Automatic calls

A bot can pick up by itself while you are away, and call you when you ask for it, for example "call me on Discord once your search is done". ATLAS has to run for this, so switch on **Always reachable**. Open the profile, **Messaging**, and press **Calls** next to the app. Calls are off until you do that.

**Discord, with the bot account.** Enter a voice channel on a server that you share with the bot, from your phone or computer. The bot notices it, joins and talks with you. It leaves when you leave, or when you ask it to hang up. Discord bots cannot make a phone ring, so when the bot calls you, it sends an invitation as a message and comes in as soon as you join.

- The bot comes only when you are alone in the channel, or in the one channel whose name you entered. With others there, write "call me here"
- It listens only to you. Others in the channel hear it, but cannot give it orders
- It needs the permissions **Connect** and **Speak** in the channel. They are normally there already
- ATLAS loads a small encryption part (about 1 MB) the first time, because Discord encrypts all calls from end to end

**Messengers in the browser of the bot,** such as WhatsApp, Telegram with an own account, Messenger, Instagram, Teams, or any other chat website that offers calls. The bot has its own account there. When you call that account, ATLAS sees the call on the page and picks up. When the bot calls you, your phone rings normally. If you do not pick up, you get the reason as a message.

- Enter your name exactly as the app shows it when you call. Calls from everybody else keep ringing and are not answered. A name can be copied by others, so keep the account of the bot private
- Chrome, Chromium, Brave or Edge work best. Some websites offer no calls in Firefox. The browser of the bots is chosen under Settings
- While the bot works on another website for a task, it does not see calls. It can open other pages during a call
- Websites change their buttons from time to time. If a call is not picked up, please open an issue on GitHub with the name of the app

**At your own risk:** many messengers do not allow accounts that are run by a program, and may block or delete them. Discord forbids it for normal accounts, so use the bot account there. Never use your main account for a bot, and tell other people that they talk to a program.

Say goodbye to end a call, or simply hang up. One call is possible at a time. Every call is written down in the chat and in the Second Brain of the bot. Telegram's bot accounts, Slack, Matrix and Email offer no calls for bots. In Telegram you can send a voice message instead, and the bot answers with its voice.

## Messaging

Open the profile, **Messaging**, and add one:

- **Telegram:** write to [BotFather](https://t.me/BotFather), send `/newbot`, paste the token
- **Discord:** create an [application](https://discord.com/developers/applications), open Bot and copy the token
- **Slack:** create an [app](https://api.slack.com/apps), switch on Socket Mode and the event `message.im`, add the scopes `chat:write`, `im:history` and `files:write`
- **Matrix:** create an account for the bot and copy its access token. Rooms with encryption do not work
- **Email:** a separate address for the bot and an app password
- **WhatsApp, Telegram with own account, Messenger, Instagram, Microsoft Teams, Google Messages:** ATLAS opens the website in the browser of the bot. Sign in there once with the account of the bot and leave your conversation with it open
- **Any other chat:** the address of the conversation, for every messenger that has a website

On these websites the bot reads only the open conversation, not the list of other chats. Everybody who writes in that conversation can give the bot orders, so use a private one and no group. Bots can also send files there.

For the other apps ATLAS shows a pairing code. Send it to the bot. Only the person who sent the code can use the bot, everybody else gets no access.

A message starts the bot by itself, also when it is not working at the moment. It can do tasks, plan routines and send you the result in the same app. What you ask and what gets done goes into the log of its Second Brain, no matter which app it came from, so the bot knows about it everywhere.

ATLAS must be running to receive messages. Switch on **Always reachable** under Messaging, and ATLAS keeps listening when you close the window and starts with your computer. The model is only loaded when there is something to do. Messages that arrive while the computer is off are answered at the next start.

A bot can also use a messenger the way you do, for example to answer somebody else, react to a message, search a chat or create a group: on the website in its browser, or in the installed program with desktop control. Messengers without a website, such as Signal, work only this way. They do not wake the bot by themselves, but a routine can look there regularly.

Check whether the service allows automated accounts. Some do not and may block them.

## Apps

Open the profile, **Apps**. Most services need a key that you create in their settings. The window shows where.

Google needs your own free sign-in, because ATLAS has no server:

1. Open the [Google Cloud console](https://console.cloud.google.com/apis/credentials) and create a project
2. Enable the API you need, for example the Gmail API
3. Set up the consent screen and add your own address as a test user
4. Create an OAuth client of the type **Desktop app**
5. Paste the client ID and the secret into ATLAS and sign in

Google ends the access of projects in test mode after some days. Then connect again or publish your project.

If a service is missing, choose **Any other app** and enter the address of its API.

### MCP servers

MCP is a common standard for connecting AI with programs, and there are many ready-made servers. Choose **MCP server** and paste what the page of the server shows:

- a command, for example `npx -y @modelcontextprotocol/server-memory`. The program it starts, here Node.js, has to be installed
- an address that starts with `https://`, with an access key if it needs one
- or the whole block with `mcpServers`

ATLAS starts the server when a bot needs it and ends it afterwards. Tools that only read work at once, and everything else follows the permission for apps. A server that is started by a command is a program of somebody else and runs with your rights, so only add servers you trust. Servers that ask you to sign in on a web page do not work yet.

## Routines

Tell the bot, for example "every Monday at 8, clean up my downloads folder", or open Routines in the profile. If the computer was off at that time, the routine runs at the next start.

A routine can also start when something happens:

- a new file arrives in a folder, if you like only certain kinds such as `*.pdf`
- the battery runs low
- a USB stick or drive is connected
- the internet is back
- ATLAS starts

Just say it: "When a PDF arrives in Downloads, sort it into my documents." ATLAS waits until a download is complete, and files that the bot puts there itself do not count. If a routine starts more than 30 times within an hour, ATLAS pauses it and tells you.

## Studio

Models, Studio installs a model for pictures or videos, about 7 GB each. On a card with 8 GB a picture takes about a minute, and a short clip several minutes.

## Models

ATLAS looks for models that other apps have already downloaded, such as LM Studio, Ollama, Jan, GPT4All and Hugging Face, and for `.gguf` files in your folders. They appear under **Already on this computer**. Press **Use**, and ATLAS works with the file where it is, without a copy. If you delete it in the other app, it is gone in ATLAS too. Some models of Ollama have a format that only works there.

Models shows what is installed. **Check for updates** asks Hugging Face and GitHub for newer versions, ATLAS never does that on its own. An update is downloaded next to the old version, checked and then swapped, so a failed download changes nothing. The settings of your bots stay. Models that you added as a file on your computer have no source, so they cannot be updated.

Settings, **Updates** shows the programs that ATLAS relies on, which version is installed and which one ATLAS needs. If something is too old or missing, you can update it there.

A download can be paused, continued and discarded. It also continues after a restart.

### Large models

Some large models consist of many small parts called experts and use only a few of them for each word. Their names often contain MoE or something like 35B-A3B. ATLAS keeps the parts that are used most on the graphics card and the others in memory. Such a model runs well even if it is several times larger than the graphics memory.

If it does not fit into the memory either, ATLAS reads the missing parts from the drive while the model works. This needs a fast drive (NVMe SSD) and a graphics card, and it is slower. Models shows the expected speed before you download anything. Hardware shows how the work of the loaded model is shared.

### Electricity

Hold the pointer over the time below an answer to see how much electricity it needed. Settings, **Usage** shows the last 30 days for every model. Enter the price of one kilowatt hour there, and ATLAS also shows the cost. Hardware shows what is used right now.

The graphics card is measured. The processor is measured if your system allows it, otherwise estimated. Screen, fans and the rest of the computer are not included.

### Models for other programs

Optional: under Settings, Models, **For other programs**, ATLAS gives your models a local address. A code editor, a note app or your own script can then use them. Enter the address and the key where that program asks for an OpenAI address, often called Base URL. Programs made for the Anthropic format work as well.

They get only the model, never your bots, chats, notes or files. Only programs on this computer that know the key can use it. ATLAS loads the model when a program asks for it. If a bot is using another model at that moment, the program waits.

## Without internet

| Works offline | After one download | Needs internet |
|---|---|---|
| Chat, tasks, routines | Chat models | Finding and updating models |
| Files, terminal, desktop apps | Dictation, calls, reading aloud, wake word | Web search and websites |
| Second Brains, backups, export | Pictures and videos | Most connected apps and messengers |

Settings, Internet shows the same list with the state of your computer. The sidebar shows **Offline** when there is no connection, and bots know it too.

Web searches need no account: ATLAS asks DuckDuckGo, and Startpage when DuckDuckGo is busy. Do you run your own SearXNG? Write its address under Settings, Internet, and your bots search only there.

## Interrupted tasks

Before a bot does something that cannot be undone, ATLAS writes the step down. If the power fails or ATLAS crashes, the task continues later with that list: finished steps are not done again. If it is unclear whether a step was finished, the bot has to check first. Before it repeats a message, a payment or a final click, it asks you.

This works for steps that ATLAS can see. A program that was started in the terminal can have effects of its own, which ATLAS cannot take back.

## Lab

The lab is off. Switch it on under Settings, Optional features, then it appears in the sidebar.

**Open a lab** gives you a code. Send it to a friend over a messenger you trust. You see who wants to come in and decide. Everyone in a lab needs the same version of ATLAS.

**Add a bot** puts a copy of one of your bots into the lab, or makes a new one. Your own bot is never changed. The copy has no tools and no access to your computer, and it answers with the model of its owner. When its owner leaves, it stays readable but no longer answers.

**Second Brains in the lab** start empty, with a copy of the notes of your bot, or with an exported file. In a copy, the sections About me, About you, Tasks, Progress and Logs are left out. Bots write their own notes when the chat pauses. Everyone in the lab, and every bot, can read all of them, and everyone can export them. So only bring notes that the others may keep.

**The host decides** for everyone or for one person who may add and edit own bots, edit the bots of others and edit the Second Brains of others. The host can always edit and remove everything.

When a lab ends, its messages are gone. Its Second Brains stay on your computer until you open or join another lab, so that you can still export them. To let your own bot learn from them, import the file into its Second Brain. Look through notes from others first, because your own bot trusts its notes and has tools.

The computers connect directly, encrypted with X25519 and ChaCha20-Poly1305. There is no server in between, so ATLAS cannot help if a router blocks the way. It works in the same network, over IPv6, over a VPN of your own, or with a forwarded port. The others see your network address.

## Plugins

A plugin is a folder with two files. It runs with all your rights, so only use plugins whose code you have read.

`plugin.json`

```json
{"name": "Dice", "about": "Rolls dice", "author": "You", "version": "1.0"}
```

`main.py`

```python
import random

from atlas.tools import number, tool


@tool("roll_dice", "Roll one die and get the result.", {"sides?": number("Number of sides", 2, 100)})
def roll_dice(run, sides=6):
    return str(random.randint(1, int(sides)))
```

Pack the folder as a zip file and add it under Settings, Plugins. Plugins are off until you switch them on, both in general and one by one.
