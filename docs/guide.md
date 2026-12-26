# Guide

## Bots

Press **+** next to Bots to create one. Click its picture or name in the chat to open the profile with persona, Second Brain, apps, accounts, messaging, routines and permissions.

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

## Websites and the desktop

A bot reads a website in its own browser window: ATLAS asks the browser for the text of the page and a numbered list of its buttons and fields. That is faster and more exact than a picture. A screenshot is only used when a page consists of pictures.

**See and control the desktop** under Settings, Safety is for apps without another way in. There the bot reads the names of buttons and fields first, and uses screenshots where an app does not offer them, which needs a model that sees images. Websites still go through the browser.

If you stop the screen sharing with the button of your system, the bot stops too and asks before it goes on.

Bots cannot open the notes of other bots with their file tools. Commands in the terminal can do anything that you can do on this computer. ATLAS stops commands that name its private folder, but a command that reaches it in a roundabout way would get through. If a bot should never see the notes of another one, set its Terminal permission to Ask or Off.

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

## Messaging

Open the profile, **Messaging**, and add one:

- **Telegram:** write to [BotFather](https://t.me/BotFather), send `/newbot`, paste the token
- **Discord:** create an [application](https://discord.com/developers/applications), open Bot and copy the token
- **Slack:** create an [app](https://api.slack.com/apps), switch on Socket Mode and the event `message.im`, add the scopes `chat:write`, `im:history` and `files:write`
- **Matrix:** create an account for the bot and copy its access token. Rooms with encryption do not work
- **Email:** a separate address for the bot and an app password
- **Chat website:** the address of the conversation. ATLAS opens it in the browser of the bot, where you sign in once with the account of the bot

ATLAS then shows a pairing code. Send it to the bot. Only the person who sent the code can use the bot, everybody else gets no access.

ATLAS must be running to receive messages. Settings, Notifications and start has the switches for starting after login and for staying active when you close the window.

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

## Routines

Tell the bot, for example "every Monday at 8, clean up my downloads folder", or open Routines in the profile. If the computer was off at that time, the routine runs at the next start.

## Studio

Models, Studio installs a model for pictures or videos, about 7 GB each. On a card with 8 GB a picture takes about a minute, and a short clip several minutes.

## Models

Models shows what is installed. **Check for updates** asks Hugging Face and GitHub for newer versions, ATLAS never does that on its own. An update is downloaded next to the old version, checked and then swapped, so a failed download changes nothing. The settings of your bots stay. Models that you added as a file on your computer have no source, so they cannot be updated.

A download can be paused, continued and discarded. It also continues after a restart.

## Without internet

| Works offline | After one download | Needs internet |
|---|---|---|
| Chat, tasks, routines | Chat models | Finding and updating models |
| Files, terminal, desktop apps | Dictation, calls, reading aloud | Web search and websites |
| Second Brains, backups, export | Pictures and videos | Most connected apps and messengers |

Settings, Internet shows the same list with the state of your computer. The sidebar shows **Offline** when there is no connection, and bots know it too.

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
