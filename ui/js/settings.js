import { greet } from "./welcome.js";
import { S, on, api, run, upload, chooseFile, h, fill, icon, button, iconButton, toggle, segment, face, toast, dialog, ask, field, compact, energy, cost, set, bytes, bot } from "./core.js";
import { copyText } from "./markdown.js";
import { voicePicker, reachable } from "./profile.js";
import { supportRights } from "./support.js";
import { jobBar } from "./models.js";
import { changesList } from "./undo.js";
import { needVoice } from "./call.js";
import { peopleDialog, peopleText } from "./people.js";
import { libraryPart } from "./library.js";
import { addSkill } from "./skills.js";
import { LOOKS } from "./brain.js";

async function appDialog(calls) {
  if (calls && !await needVoice()) return;
  const known = h("datalist", { id: "installed-apps" });
  api("appcalls.apps").then(found => fill(known, found.map(name => h("option", { value: name }))), () => {});
  const app = h("input", { type: "text", list: "installed-apps", autocomplete: "off", placeholder: calls ? "Telegram" : "Signal" }), caller = h("input", { type: "text", autocomplete: "off", placeholder: "Alex Miller" });
  const who = h("select", {}, S.bots.map(item => h("option", { value: item.id }, item.name)));
  const send = () => calls ? run("appcalls.add", { app: app.value, bot_id: who.value, caller: caller.value }, "The bot picks up now") : run("channel.add", { bot_id: who.value, kind: "app", values: { app: app.value, caller: caller.value } }, caller.value.trim() ? "The bot answers there now" : "The bot reads there now");
  dialog(calls ? "Pick up calls in an app" : "Answer messages in an app", [known, field("App", app, `A program on this computer, such as ${calls ? "Telegram Desktop" : "Signal"}.`), field("Bot", who), field("Your name in this app", caller, calls ? "Exactly as the app shows it when you call. Calls from everybody else are not answered." : "Exactly as the app shows it above your messages. Leave it empty if the bot should only read the messages that you get there with your own account."),
    h("div", { class: "note" }, icon("warn"), h("div", { class: "grow" }, h("b", {}, "The bot needs its own account"), h("p", { class: "small" }, calls ? "Sign in to the app on this computer with a second account, not with yours, because nobody can call themselves. Some services do not allow accounts that are run by a program." : "To write with the bot, sign in to the app on this computer with a second account, not with yours. Some services do not allow accounts that are run by a program. Everybody who writes under your name can give the bot orders."))),
    h("p", { class: "small soft" }, calls ? "ATLAS has to run and the screen has to stay unlocked. If an app does not show its buttons, such as Discord that was opened without ATLAS, the bot looks at the screen. For that it needs a model that sees pictures, and the permission to use the desktop without asking." : "ATLAS reads the notifications of this app, so they have to be on and show names and text. The answer is typed in the app, so the screen has to stay unlocked. For Telegram, Discord, Slack, Matrix and Email use the direct connection under Messaging in the profile of the bot. It is more reliable.")],
    [{ name: "Cancel", kind: "plain" }, { name: "Switch on", kind: "main", run: async () => await send() === undefined ? false : undefined }]);
}

const PARTS = [["you", "You", "user"], ["look", "Appearance", "sliders"], ["models", "Models", "models"], ["files", "Your files", "folder"], ["voice", "Voice", "speaker"], ["quick", "Quick access", "bolt"], ["safety", "Safety", "shield"], ["notify", "Notifications and start", "bell"], ["updates", "Updates", "refresh"], ["internet", "Internet", "online"], ["more", "Optional features", "flask"], ["plugins", "Skills and plugins", "puzzle"], ["usage", "Usage", "chart"], ["problems", "Problems", "warn"], ["about", "About", "info"]];
const line = (name, about, control) => h("div", { class: "item" }, h("div", { class: "grow" }, h("b", {}, name), about && h("p", { class: "small" }, about)), control);
const flag = (key, name, about) => line(name, about, toggle(S.settings[key], value => set({ [key]: value }), name));

export function settingsView(root, part = "you") {
  const body = h("div", { class: "inner" });
  root.append(h("nav", { class: "side-tabs", "aria-label": "Settings" }, h("h1", {}, "Settings"), PARTS.map(([key, name, mark]) => h("a", { class: `nav ${key === part ? "on" : ""}`, href: `#/settings/${key}` }, icon(mark), h("span", {}, name), key === "updates" && S.updates > 0 && h("span", { class: "badge quiet" }, S.updates)))), h("div", { class: "page" }, body));
  const stops = [];
  const title = (name, about) => h("div", { class: "head" }, h("div", {}, h("h1", {}, name), about && h("p", {}, about)));
  const list = (...rows) => h("div", { class: "list" }, rows);
  const select = (key, options, number) => h("select", { style: "width:auto", "aria-label": key, onchange: event => set({ [key]: number ? event.target.value === "" ? null : Number(event.target.value) : event.target.value }) }, options.map(([value, name]) => h("option", { value, selected: String(value) === String(S.settings[key] ?? "") }, name)));

  const views = {
    you() {
      const name = h("input", { type: "text", value: S.settings.user_name, maxlength: 60, onchange: () => set({ user_name: name.value.trim() }) }), bio = h("textarea", { rows: 4, placeholder: "What your bots should know about you", onchange: () => set({ user_bio: bio.value.trim() }) });
      bio.value = S.settings.user_bio || "";
      const picture = h("div", { class: "row" });
      const show = () => fill(picture, face({ name: S.settings.user_name || "You", avatar: S.settings.user_avatar, colour: "slate" }, 84), button("Choose picture", { icon: "image", kind: "tiny", click: async () => { const [file] = await chooseFile("image/*"); if (file) { try { await api("user.avatar", { upload: (await upload(file)).name }); } catch (error) { toast(error.message, "error"); } } } }), S.settings.user_avatar && button("Remove", { kind: "tiny plain", click: () => run("user.avatar") }));
      show();
      stops.push(on("settings", show));
      fill(body, title("You", "Only stored on this computer. New bots start with your name and bio."), picture, field("Name", name), field("Bio", bio));
    },
    look() {
      const themes = [["graphite", "Graphite"], ["midnight", "Midnight"], ["forest", "Forest"], ["paper", "Paper"], ["dune", "Dune"], ["system", "Like the system"]];
      const cards = h("div", { class: "themes" }, themes.map(([id, name]) => h("button", { type: "button", class: `theme ${S.settings.theme === id ? "on" : ""}`, onclick: event => { for (const other of cards.children) other.classList.toggle("on", other === event.currentTarget); set({ theme: id }); } }, h("span", { class: "sample", "data-theme": id === "system" ? "paper" : id, "data-accent": S.settings.accent }, h("i"), h("i"), h("i"), h("i")), h("b", {}, name))));
      const tones = h("div", { class: "tones" }, S.colours.map(item => h("button", { type: "button", class: item === S.settings.accent ? "on" : "", style: `--c:var(--${item})`, title: item, "aria-label": `Colour ${item}`, onclick: event => { for (const other of tones.children) other.classList.toggle("on", other === event.currentTarget); set({ accent: item }); } })));
      const size = h("input", { type: "range", min: 13, max: 20, step: 1, value: S.settings.text_size, style: "width:180px", "aria-label": "Text size", onchange: () => set({ text_size: Number(size.value) }) });
      fill(body, title("Appearance", "The Second Brain uses these colours too."), cards, h("section", {}, h("h3", { class: "group-name" }, "Accent"), tones), list(line("Text size", "", size), line("Spacing", "", segment([{ id: "compact", name: "Compact" }, { id: "comfortable", name: "Normal" }, { id: "roomy", name: "Roomy" }], S.settings.density, value => set({ density: value }))), flag("motion", "Animations", "Switch them off for a calmer interface."), line("Welcome screen", "Greets you when you open ATLAS, not when it comes back from the background.", h("div", { class: "row" }, button("Show", { kind: "tiny plain", click: () => greet() }), toggle(S.settings.welcome, value => set({ welcome: value }), "Welcome screen"))), line("Second Brain view", "How notes are shown. Bots always read the same plain text.", select("brain_view", LOOKS.map(([id, name]) => [id, name])))));
    },
    models() {
      const token = h("input", { type: "password", style: "width:220px", placeholder: S.settings.hf_token ? "Saved" : "Optional", onchange: () => set({ hf_token: token.value.trim() }).then(() => toast("Saved")) });
      const others = h("section", {});
      fill(body, title("Models"), list(line("Unload the model after", "A loaded model takes up most of your graphics memory. If no bot worked for this long, ATLAS frees that memory for games and other apps. The next message loads the model again, which takes some seconds. Nothing your bots know is lost.", select("idle_unload", [[5, "5 minutes"], [15, "15 minutes"], [60, "1 hour"], [0, "Never"]], true)), line("Largest context", "How much of a chat a bot can keep in mind at once. More needs more graphics memory. When it is full, the bot writes down everything important and goes on in a new chat by itself.", select("context_limit", [[0, "Automatic"], [8192, "8k"], [16384, "16k"], [32768, "32k"], [65536, "64k"], [131072, "128k"]], true)), line("Temperature", "How freely the model chooses its words. Low is exact and good for code, high is more creative. Automatic leaves it to the model file and the engine.", select("temperature", [["", "Automatic"], [0.2, "0.2, exact"], [0.4, "0.4"], [0.6, "0.6"], [0.8, "0.8"], [1, "1.0, creative"]], true)), line("Hugging Face access token", "Only for models that need permission from their authors.", token)), others);
      const draw = found => fill(others, h("h3", { class: "group-name" }, "For other programs"), list(line("Let other programs use your models", "For code editors, note apps and others that can use an OpenAI address. They get only the model, never your bots, chats, notes or files. Only programs on this computer that know the key can use it.", toggle(S.settings.share, async value => { const done = await set({ share: value }); draw(await run("share")); return done; }, "Let other programs use your models")),
        found?.on && line("Address", found.address, button("Copy", { icon: "copy", kind: "tiny", click: () => { copyText(found.address); toast("Copied"); } })),
        found?.on && line("Key", "Treat it like a password.", h("div", { class: "row" }, button("New key", { kind: "tiny plain", click: async () => { if (await ask("Make a new key", "Programs with the old key can no longer use your models.", "New key")) draw(await run("share.key")); } }), button("Copy", { icon: "copy", kind: "tiny", click: () => { copyText(found.key); toast("Copied"); } })))),
        found?.problem && h("p", { class: "note" }, icon("warn"), `${found.problem}, so the address does not work at the moment. Close that program and open this page again.`));
      run("share").then(draw);
    },
    files() {
      stops.push(libraryPart(body, title, list, line));
    },
    voice() {
      const speakers = h("select", { style: "width:auto;max-width:280px", "aria-label": "Sound output", onchange: () => set({ speaker: speakers.value }) }, h("option", { value: "" }, "System default"));
      api("voice.speakers").then(found => found.forEach(item => speakers.append(h("option", { value: item.id, selected: item.id === S.settings.speaker }, item.name)))).catch(() => {});
      const status = h("div", {}), microphones = h("select", { style: "width:auto;max-width:280px", "aria-label": "Microphone", onchange: () => set({ microphone: microphones.value }) }, h("option", { value: "" }, "System default"));
      api("voice.microphones").then(found => found.forEach(item => microphones.append(h("option", { value: item.id, selected: item.id === S.settings.microphone }, item.name)))).catch(() => {});
      const draw = () => { const job = S.jobs.get("voice"); fill(status, job && job.state !== "done" ? jobBar(job) : S.voice.ready ? h("p", { class: "note" }, icon("check"), "The voice pack is installed. Speaking and listening work without internet.") : h("div", { class: "note" }, icon("download"), h("span", { class: "grow" }, `Dictation, calls and reading aloud need a one-time download of ${bytes(S.voice.size)}.`), button("Download", { kind: "tiny main", click: () => run("voice.install") }))); };
      draw();
      stops.push(on("job", draw), on("voice", draw));
      fill(body, title("Voice"), status, voicePicker(S.settings.voice, S.settings.voice_speed, set), h("p", { class: "small faint" }, "This voice is used for new bots. Each bot can have its own in its profile."), list(line("Sound output", "Where calls, reading aloud and sounds are played. If the device is not connected, ATLAS uses the system default. Videos in a chat follow after a restart of ATLAS.", speakers), line("Microphone", "", microphones), line("Speech recognition", "", select("speech_model", [["", "Automatic"], ...S.voice.ears.map(item => [item.id, item.name])])), line("Pause before a bot answers", "How long you can pause in a call.", select("call_wait", [[0.35, "Short"], [0.55, "Normal"], [0.9, "Long"], [1.4, "Very long"]], true)), flag("echo_cancel", "Remove echo", "So that a bot does not hear itself over loudspeakers.")));
    },
    quick() {
      const box = h("div", { class: "stack", style: "gap:22px" });
      let now = null;
      const words = keys => [...keys.matchAll(/<(\w+)>/g)].map(found => found[1]).concat(keys.replace(/<\w+>/g, "")).map(part => ({ Control: "Ctrl", space: "Space" }[part] || (part.length === 1 ? part.toUpperCase() : part))).join(" + ");
      const recorder = () => {
        const node = button(words(S.settings.quick_keys), { kind: "tiny keys", title: "Click, then press the new combination" });
        const stop = () => { node.classList.remove("on"); node.textContent = words(S.settings.quick_keys); document.removeEventListener("keydown", take, true); node.removeEventListener("blur", stop); };
        const take = async event => {
          event.preventDefault(); event.stopPropagation();
          if (["Control", "Alt", "Shift", "Meta", "OS", "Super"].includes(event.key)) return;
          if (event.key === "Escape") return stop();
          const name = /^Key[A-Z]$/.test(event.code) ? event.code[3].toLowerCase() : /^Digit\d$/.test(event.code) ? event.code[5] : event.code === "Space" ? "space" : /^F\d+$/.test(event.key) ? event.key : "";
          if (!name) return toast("Use a letter, a number, Space or an F key", "error");
          const keys = [["ctrlKey", "Control"], ["altKey", "Alt"], ["shiftKey", "Shift"], ["metaKey", "Super"]].filter(([key]) => event[key]).map(([, word]) => `<${word}>`).join("") + name;
          await run("quick.keys", { on: true, keys });
          stop();
        };
        node.onclick = () => { node.classList.add("on"); node.textContent = "Press the keys"; document.addEventListener("keydown", take, true); node.addEventListener("blur", stop); };
        return node;
      };
      const draw = () => {
        if (!now) return;
        const job = S.jobs.get("wake"), on = S.settings.wake;
        const state = !on ? "" : job?.state === "running" ? "" : now.wake.state === "listening" ? `Listening for ${now.wake.heard.map(name => `“Hey ${name}”`).join(", ")}.` : now.wake.state === "paused" ? "Paused during calls and dictation." : now.wake.problem || "Starting.";
        fill(box,
          h("section", {}, h("h3", { class: "group-name" }, "Quick bar"), list(
            now.possible ? line("Open with a shortcut", "A small field over whatever you are doing. Type or speak, get an answer, and it is gone again. Works from every program while ATLAS runs.", h("div", { class: "row" }, S.settings.quick && recorder(), toggle(S.settings.quick, value => run("quick.keys", { on: value }), "Quick bar shortcut")))
              : line("Open with a shortcut", h("span", {}, "Add a shortcut for this command in the keyboard settings of your desktop: ", h("span", { class: "mono" }, now.command)), iconButton("copy", "Copy", () => { copyText(now.command); toast("Copied"); }, "tiny")),
            line("Try it", S.settings.desktop ? "The eye in the bar lets your bot look at your screen, for example to explain an error message." : "To let it look at your screen, for example to explain an error message, switch on “See and control the desktop” under Safety.", button("Open", { kind: "tiny", icon: "bolt", click: () => run("quick.open") })))),
          h("section", {}, h("h3", { class: "group-name" }, "Wake word"), list(
            line("Say “Hey” and the name of a bot", "The bot answers with its voice, also when the ATLAS window is closed. After ten quiet seconds it stops listening.", toggle(on, async value => { if (value && !await needVoice()) return undefined; const done = await set({ wake: value }); setTimeout(load, 700); return done; }, "Wake word")),
            on && line("Sensitivity", "High hears you from further away, but may react by mistake.", select("wake_level", [["low", "Low"], ["normal", "Normal"], ["high", "High"]]))),
            job && job.state !== "done" && jobBar(job),
            on && state && h("p", { class: "note" }, icon(now.wake.state === "listening" ? "ear" : "info"), state),
            on && now.wake.deaf.length > 0 && h("p", { class: "note" }, icon("warn"), `Cannot be called because of the name: ${now.wake.deaf.join(", ")}. Use letters from A to Z. English sounding names work best.`),
            h("p", { class: "note" }, icon("shield"), h("span", {}, `The microphone stays on for this, so your system shows its microphone symbol all the time. A small model on this computer only listens for the names. Nothing is recorded, saved or sent.${now.wake.ready ? "" : ` It is a one-time download of ${bytes(now.wake.size)}.`}`))),
          h("section", {}, h("h3", { class: "group-name" }, "In the background"), h("p", { class: "small soft", style: "margin-bottom:9px" }, "Both only work while ATLAS is running. With this switch it always is."), reachable()));
      };
      const load = async () => { now = await run("quick") || now; draw(); };
      fill(body, title("Quick access", "Reach your bots without opening ATLAS."), box);
      load();
      stops.push(on("settings", load), on("wake", load), on("job", event => { if (event.job.key === "wake") event.job.state === "running" ? draw() : load(); }), on("bots", load));
    },
    safety() {
      const desktop = h("div", {});
      const live = h("div", { class: "item" });
      const show = () => {
        fill(desktop, toggle(S.settings.desktop, value => run(value ? "desktop.allow" : "desktop.forbid"), "See and control the desktop"));
        const model = S.models.find(item => item.id === S.settings.default_model) || S.models[0];
        const fit = !model ? "" : !model.vision ? `Your default model ${model.name} cannot see pictures, so live view does nothing with it.` : model.size && model.size < 14e9 ? `Your default model ${model.name} is rather small for this. It works, but expect every step on the desktop to take a few seconds longer.` : "";
        live.replaceChildren(...line(["Live view ", h("span", { class: "tag warn" }, "Needs a big model")], h("span", {}, "While a bot works on your desktop or is on a call with you, it sees your screen the whole time instead of single screenshots, and it can watch videos, games or progress for up to a minute. This needs a big model that understands pictures and a strong graphics card. Otherwise it slows down the work.", S.settings.live_view && fit && h("span", { style: "display:block;margin-top:5px" }, fit)),
          toggle(S.settings.live_view, async value => {
            if (value && !S.settings.desktop) { toast("Switch on “See and control the desktop” first", "error"); return undefined; }
            if (value && !await ask("Switch on live view", `Your bots then get new pictures of the screen at every step. With a small model or a weak computer this slows down their work. ${fit}`, "Switch on")) return undefined;
            return set({ live_view: value });
          }, "Live view")).childNodes);
      };
      show();
      stops.push(on("settings", show), on("models", show));
      fill(body, title("Safety", "What each bot may do is set in its profile under Permissions."), list(line("Payments", "Let bots buy, order or send money. Every single payment still needs your OK. Recognising payments is not perfect, so keep an eye on bots that use shops or banks.", toggle(S.settings.payments, async value => { if (value && !await ask("Switch on payments", "Bots can then use shops, banks and payment pages. ATLAS asks before each step it recognises as a payment. Only switch this on if you need it.", "Switch on")) return undefined; return set({ payments: value }); }, "Payments")), line("See and control the desktop", "For apps that have no other way in. When you switch it on, GNOME and KDE Plasma ask once. When it is off, no bot can look at the screen or use mouse and keyboard. Bots can still read websites in their own browser and start apps.", desktop), live, flag("smooth_mouse", "Visible mouse movement", "The pointer glides instead of jumping when a bot controls the desktop."), flag("human_typing", "Natural typing", "Bots type letter by letter with small pauses, on websites in their browser and on the desktop. Long texts are filled in quickly."), flag("show_browsing", "Show what a bot reads", "Marks the part of a page a bot is reading or clicking in its browser window, and follows it. Only for you to watch, it does not slow the bot down."), line("Files changed by bots", "See what your bots created, changed, moved or deleted in the last days, and undo it.", button("Show", { icon: "undo", kind: "tiny", click: () => changesList() })), flag("auto_resume", "Resume failed tasks", "If something other than you interrupts a task, ATLAS starts it again."), line("What Support may read", "Your chats, notes, bots, tasks and files. Everything is off at first.", button("Choose", { icon: "shield", kind: "tiny", click: supportRights })), line("Your open browser", "Bots have a browser of their own. Tell them to use yours, and they work in the tabs you have open. Chrome, Brave, Edge, Vivaldi and Chromium need one tick for this.", button("Set up", { icon: "globe", kind: "tiny", click: openBrowser })), line("Browser for bots", "Bots use their own profile, separate from yours.", select("browser", [["", "Automatic"], ["firefox", "Firefox"], ["chromium", "Chromium or Chrome"]]))));
    },
    notify() {
      const always = h("div", {});
      const show = () => fill(always, reachable());
      show();
      stops.push(on("settings", show));
      fill(body, title("Notifications and start"), always, list(flag("notify", "Notifications", "A message when a bot is done or needs you while ATLAS is minimised."), flag("notify_sound", "Sound"), flag("autostart", "Start after login", "ATLAS starts in the background so that routines and messages work."), flag("start_today", "Begin with Today", "When ATLAS opens, it shows the Today page instead of your last chat."), flag("stay_awake", "Stay awake while bots work", "The computer does not go to sleep by itself as long as a bot is working. On battery it still does."), flag("keep_running", "Keep running when the window is closed", "Open ATLAS again from the app menu.")));
    },
    updates() {
      const box = h("div", { class: "stack", style: "gap:22px" });
      let now = null, looking = false;
      const states = { ok: ["Up to date", "good"], old: ["Update needed", "warn"], missing: ["Missing", "bad"], unused: ["Not used yet", ""] };
      const row = item => {
        const [word, tone] = item.busy ? ["Working", "accent"] : item.system && item.state === "ok" ? ["Installed", "good"] : states[item.state];
        const version = item.have && item.need && item.have !== item.need ? `Installed: ${item.have}. ATLAS needs ${item.need}` : item.have ? `Version ${item.have}` : item.need && item.state !== "unused" ? `ATLAS needs ${item.need}` : "";
        return h("div", { class: "item" }, h("div", { class: "grow" }, h("b", {}, item.name), h("p", { class: "small" }, [item.about, version].filter(Boolean).join(". ")), item.command && h("p", { class: "small row" }, h("span", { class: "mono" }, item.command), iconButton("copy", "Copy", () => { copyText(item.command); toast("Copied. Paste it into a terminal"); }, "tiny"))), h("span", { class: `tag ${tone}` }, word), !item.system && !item.busy && ["old", "missing"].includes(item.state) && button(item.state === "old" ? "Update" : "Install", { kind: "tiny main", icon: "download", click: () => install(item.id) }));
      };
      const draw = () => {
        if (!now) return;
        const open = now.parts.filter(item => !item.system && !item.busy && ["old", "missing"].includes(item.state)), fresh = now.models.filter(item => item.update > 0);
        const newer = now.parts.find(item => item.newer);
        S.updates = open.length;
        fill(box, [...S.jobs.values()].filter(job => ["engine", "image-engine", "voice"].includes(job.key) && job.state !== "done").map(jobBar),
          h("div", { class: "row wrap" }, h("p", { class: "grow soft", style: "margin:0" }, open.length ? `${open.length} part${open.length === 1 ? "" : "s"} should be updated.` : "Every part has the version that ATLAS needs."), open.length > 1 && button("Update everything", { kind: "tiny main", icon: "download", click: () => open.forEach(item => install(item.id)) }), button(looking ? "Checking" : "Check online", { kind: "tiny", icon: "refresh", disabled: looking || !now.online, title: "Asks Hugging Face and GitHub for newer versions", click: check })),
          h("section", {}, h("h3", { class: "group-name" }, "What ATLAS relies on"), list(now.parts.map(row))),
          newer && h("p", { class: "note" }, icon("info"), h("span", { class: "grow" }, `A newer chat engine than the tested one is out: ${newer.newer}. You only need it if a new model does not start.`), button("Try it", { kind: "tiny", click: () => run("engine.update", { latest: true }) })),
          now.models.length > 0 && h("section", {}, h("h3", { class: "group-name" }, "Models"), list(now.models.map(item => line(item.name, item.update ? `A newer version is out, ${bytes(item.update)}` : item.known ? "No newer version is known. Check online to look for one" : "Added from a file on this computer, so ATLAS cannot look for updates", item.update > 0 && S.jobs.get(`model:${item.id}`)?.state !== "running" && button("Update", { kind: "tiny main", icon: "download", click: () => run("model.update", { id: item.id }) }))))));
      };
      const load = async () => { now = await api("updates").catch(() => now); draw(); };
      const install = async id => { await run("updates.install", { id }); load(); };
      async function check() {
        looking = true; draw();
        const found = await run("updates.check");
        looking = false;
        if (found) { now = found; toast(found.models.some(item => item.update > 0) || found.parts.some(item => item.newer) ? "Newer versions were found" : "Everything is up to date"); }
        draw();
      }
      fill(box, h("p", { class: "soft" }, "Looking at the installed parts"));
      fill(body, title("Updates", "ATLAS uses other free programs and keeps the versions it was tested with. It only goes online when you press a button here."), box);
      load();
      stops.push(on("job", event => { event.job.state === "running" ? draw() : load(); }), on("models", load));
    },
    internet() {
      const box = h("div", { class: "stack", style: "gap:22px" });
      const page = h("input", { type: "text", value: S.settings.search_page || "", placeholder: "http://localhost:8080", style: "width:230px", "aria-label": "Address of your own search page", onchange: async () => {
        const kept = await run("search.page", { address: page.value });
        if (!kept) return;
        page.value = kept.address;
        toast(kept.address ? "Your bots search with your own page now" : "Your bots search with DuckDuckGo and Startpage");
      } });
      const search = h("section", {}, h("h3", { class: "group-name" }, "Web search"), h("div", { class: "list" }, line("Your own search page", "Optional, for people who run SearXNG. Write its address and your bots search only there. Leave it empty for DuckDuckGo and Startpage, which need no account.", page)));
      const groups = [["never", "Works without internet", "good"], ["once", "Needs internet once", "accent"], ["network", "Depends on what you use", ""], ["always", "Needs internet", "warn"]];
      const draw = async () => {
        const now = await run("network");
        if (!now) return;
        fill(box, h("p", { class: "note" }, icon(now.online ? "online" : "offline"), now.online ? "This computer is connected." : "This computer is offline. Everything marked Offline or Ready for offline still works."),
          groups.map(([need, name, tone]) => h("section", {}, h("h3", { class: "group-name" }, name), h("div", { class: "list" }, now.features.filter(item => item.need === need).map(item => line(item.name, item.about, need === "once" ? h("span", { class: `tag ${item.ready ? "good" : ""}` }, item.ready ? "Ready for offline" : "Not downloaded yet") : need === "always" ? h("span", { class: `tag ${now.online ? "" : "warn"}` }, now.online ? "Internet" : "Not available now") : h("span", { class: `tag ${tone}` }, need === "never" ? "Offline" : "Network")))))), search);
      };
      fill(body, title("Internet", "ATLAS itself never sends anything on its own. Only the features below go online, and only when you or your bots use them."), box);
      draw();
      stops.push(on("online", draw));
    },
    more() {
      const bridge = h("div", {});
      const result = h("div", { class: "stack", style: "gap:6px" });
      const mark = (good, name, yes, no) => h("p", { class: "small row" }, h("span", { class: good ? "good" : "bad" }, icon(good ? "check" : "warn")), h("span", {}, h("b", {}, `${name}: `), good ? yes : no));
      const test = button("Test sound", { icon: "speaker", kind: "tiny", click: async () => {
        test.disabled = true;
        fill(result, h("p", { class: "small soft" }, "Testing. You will not hear anything."));
        const found = await run("bridge.test");
        test.disabled = false;
        fill(result, found && [mark(found.microphone, "ATLAS call microphone", "works, the voice of the bot arrives", "no sound arrived. Switch it off and on again"), mark(found.speaker, "ATLAS call speaker", "works, the bot hears the app", "no sound arrived. Switch it off and on again")]);
      } });
      const show = () => fill(bridge, S.settings.call_bridge && h("div", { class: "note" }, icon(S.bridge ? "check" : "warn"), h("div", { class: "grow stack", style: "gap:8px" }, S.bridge ? [h("b", {}, "Ready"), h("p", { class: "small" }, "Start or accept a call in the other app. Then press the phone in a chat, choose “Use in another app” and press Connect next to the app. You can also choose “ATLAS call microphone” and “ATLAS call speaker” in the app yourself."), h("p", { class: "small" }, "The bot hears everything the app plays. You do not hear that call on this computer, because its sound goes to the bot. When the call in the app has ended, it gets your own devices back. Apps like Discord may forbid accounts that are run by a program, so use it with your own judgement and tell people that a bot is talking."), h("div", {}, test), result] : "The virtual microphone is not running yet.")));
      show();
      const pick = h("div", {});
      const waiting = () => {
        const list = S.settings.app_calls || [];
        fill(pick, S.settings.call_bridge && h("section", { class: "stack", style: "gap:10px" }, h("h3", { class: "group-name" }, "Pick up calls in an app"), h("p", { class: "small soft" }, "A bot accepts your call in Telegram Desktop or another app by itself, so you can call it from outside. You can also just tell a bot: “I will call you on Telegram in 30 minutes”."),
          list.length > 0 && h("div", { class: "list" }, list.map(item => line(item.app, `${bot(item.bot_id)?.name || "A bot"} picks up when ${item.caller} calls${item.until ? `, until ${new Date(item.until * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}` : ""}`, iconButton("trash", "Remove", () => run("appcalls.remove", { id: item.id }))))),
          h("div", {}, button("Add an app", { icon: "plus", kind: "tiny", click: () => appDialog(true) }))));
      };
      const written = h("div", {});
      const writing = () => {
        const list = S.bots.flatMap(item => (item.channels || []).filter(part => part.kind === "app").map(part => [item, part]));
        fill(written, h("section", { class: "stack", style: "gap:10px" }, h("h3", { class: "group-name" }, "Answer messages in an app"), h("p", { class: "small soft" }, "For apps without a connection under Messaging, such as Signal. You write to the bot in that app from your phone, and it answers there."),
          list.length > 0 && h("div", { class: "list" }, list.map(([item, part]) => { const state = S.channels[part.id] || {}; return line(part.name, [[part.caller ? `${item.name} answers when ${part.caller} writes` : item.name, peopleText(part)].filter(Boolean).join(". "), state.problem && h("span", { class: "bad" }, `. ${state.problem}`)], [button("People", { icon: "users", kind: "tiny plain", click: () => peopleDialog(item.id, part) }), iconButton("trash", "Remove", () => run("channel.remove", { bot_id: item.id, id: part.id }))]); })),
          h("div", {}, button("Add an app", { icon: "plus", kind: "tiny", click: () => appDialog(false) }))));
      };
      waiting();
      writing();
      stops.push(on("bridge", show), on("settings", () => { show(); waiting(); }), on("app_calls", waiting), on("bots", writing), on("channel", writing));
      fill(body, title("Optional features", "Switched off until you need them."), list(
        line("Lab", "A separate room for friends and copies of your bots, which learn from each other. Directly from computer to computer. Appears in the sidebar when it is on.", toggle(S.settings.lab, value => set({ lab: value }), "Lab")),
        line("Call microphone for other apps", "Adds a virtual microphone and speaker to your system, so that a bot can talk in calls in Telegram, Discord, Zoom, games or any other app.", toggle(S.settings.call_bridge, value => set({ call_bridge: value }), "Call microphone for other apps"))), bridge, pick, written);
    },
    async problems() {
      const node = h("pre", { class: "log mono small" }), empty = h("div", { class: "empty" }, icon("check"), "No problems were recorded");
      let everything = false;
      const draw = async () => {
        const text = await run("log", { problems: !everything });
        const plain = typeof text === "string" ? text : "";
        node.textContent = plain;
        node.hidden = !plain; empty.hidden = !!plain;
        node.scrollTop = node.scrollHeight;
      };
      fill(body, title("Problems", "When something goes wrong, ATLAS shows a short message and writes the details here. The log stays on this computer. Keys and passwords are left out."),
        h("div", { class: "row wrap" }, segment([{ id: "problems", name: "Only problems" }, { id: "all", name: "Whole log" }], "problems", value => { everything = value === "all"; draw(); }), h("span", { class: "grow" }), button("Copy", { icon: "copy", kind: "tiny", click: () => { copyText(node.textContent); toast("Copied"); } }), button("Open folder", { icon: "folder", kind: "tiny", click: () => run("open", { path: `${S.data}/logs` }) })), node, empty,
        h("section", {}, h("h3", { class: "group-name" }, "If ATLAS crashes"), h("p", { class: "soft" }, "It starts again by itself. Chats, Second Brains and settings are saved all the time, the database is backed up every day, and damaged files are repaired from the last copy. Interrupted tasks continue where they stopped and do not repeat steps that were already done.")));
      draw();
    },
    async usage() {
      fill(body, title("Usage", "The last 30 days. Counted on this computer only."));
      const rows = await run("usage", { days: 30 });
      if (!rows) return;
      const sum = (kind, name) => rows.filter(row => row.kind === kind && (!name || row.name === name)).reduce((total, row) => total + row.amount, 0);
      const minutes = sum("app"), made = sum("out"), read = sum("in"), calls = sum("calls"), power = sum("energy"), price = cost(power);
      const figure = ([name, value]) => h("div", {}, h("span", { class: "small soft" }, name), h("b", { class: "num" }, value));
      const time = value => value >= 60 ? `${Math.floor(value / 60)} h ${Math.round(value % 60)} min` : `${Math.round(value)} min`;
      const days = Array.from({ length: 30 }, (_, place) => { const day = new Date(Date.now() - (29 - place) * 864e5); return `${day.getFullYear()}-${String(day.getMonth() + 1).padStart(2, "0")}-${String(day.getDate()).padStart(2, "0")}`; });
      const perDay = days.map(day => ({ day, value: rows.filter(row => row.kind === "app" && row.day === day).reduce((total, row) => total + row.amount, 0) }));
      const models = [...new Set(rows.filter(row => row.kind === "out" || row.kind === "energy").map(row => row.name))].map(name => ({ name, made: sum("out", name), read: sum("in", name), seconds: sum("seconds", name), power: sum("energy", name) })).filter(item => item.made || item.read || item.power).sort((one, two) => two.made - one.made || two.power - one.power);
      const input = h("input", { type: "text", value: S.settings.power_price || "", placeholder: "0.35 €", style: "width:110px", "aria-label": "Price of one kilowatt hour", onchange: async () => { if (input.value.trim() && !/\d/.test(input.value)) return toast("Write a price, for example 0.35 €", "error"); await set({ power_price: input.value.trim() }); views.usage(); } });
      body.append(h("div", { class: "figures" }, [["Time with ATLAS", time(minutes)], ["Written by bots", `${compact(made)} tokens`], ["Read by bots", `${compact(read)} tokens`], ["Calls", time(calls / 60)]].map(figure)),
        h("section", {}, h("h3", { class: "group-name" }, "Minutes per day"), columns(perDay, time)),
        models.length > 0 && h("section", {}, h("h3", { class: "group-name" }, "Models"), h("div", { class: "table" }, h("table", { class: "usage" }, h("thead", {}, h("tr", {}, ["Model", "Written", "Read", "Working time", "Electricity"].map(name => h("th", {}, name)))), h("tbody", {}, models.map(item => h("tr", {}, h("td", {}, item.name, h("div", { class: "bar" }, h("i", { style: `width:${item.made / Math.max(1, models[0].made) * 100}%` }))), h("td", { class: "num" }, item.made ? compact(item.made) : "–"), h("td", { class: "num" }, item.read ? compact(item.read) : "–"), h("td", { class: "num" }, time(item.seconds / 60)), h("td", { class: "num", title: item.made && item.power ? `${energy(item.power / item.made * 1000)} for 1,000 written tokens` : null }, item.power ? energy(item.power) : "–"))))))),
        h("section", {}, h("h3", { class: "group-name" }, "Electricity"), h("div", { class: "figures" }, [["Used by the work of your bots", energy(power)], price && ["Cost", price], made > 0 && ["For 1,000 written tokens", energy(models.reduce((total, item) => total + (item.made ? item.power : 0), 0) / made * 1000)]].filter(Boolean).map(figure)), list(line("Price of one kilowatt hour", "Write it as on your bill, for example 0.35 €. ATLAS then also shows what the work of your bots costs.", input)), h("p", { class: "small soft" }, "Counted while a model works. The graphics card is measured. The processor is measured if your system allows it, otherwise estimated. Screen, fans and the rest of the computer are not included.")));
    },
    plugins() {
      const draw = async () => {
        const found = await run("plugins") || [];
        fill(body, title("Skills and plugins", "Both teach your bots something new."),
          h("section", {}, h("h3", { class: "group-name" }, "Skills"), list(line("Add a skill", "A skill is a written instruction for one kind of job. Many are free on GitHub. You see the whole text before you add it. It is kept in the Second Brain, where you can read, change or delete it.", button("Add", { icon: "plus", kind: "tiny", click: () => addSkill("", () => {}) })),
            flag("improve", "Skills improve themselves", "If a bot follows one of its skills and something goes wrong, it corrects the instruction afterwards. That takes a short moment of computing time. Every earlier version is kept, and if the new one works less well, ATLAS goes back by itself. The model itself is never changed."))),
          h("section", {}, h("h3", { class: "group-name" }, "Plugins"), h("p", { class: "small soft" }, "Small Python programs that give your bots new tools.")), h("p", { class: "note" }, icon("warn"), "A plugin runs with all your rights on this computer. Only add plugins from people you trust and look at their code first."), list(line("Use plugins", "", toggle(S.settings.plugins, async value => { const done = await set({ plugins: value }); draw(); return done; }, "Plugins"))),
          found.length > 0 && h("div", { class: "list" }, found.map(item => line([item.name, item.version && h("span", { class: "faint small" }, ` ${item.version}`)], item.problem ? `Problem: ${item.problem}` : [item.about, item.author && `by ${item.author}`].filter(Boolean).join(", "), h("div", { class: "row" }, iconButton("folder", "Look at the code", () => run("open", { path: item.folder })), iconButton("trash", "Remove", async () => { if (await ask(`Remove ${item.name}`, "The plugin is deleted.", "Remove", "danger")) { await run("plugin.remove", { id: item.id }); draw(); } }), toggle(item.enabled, async value => { const done = await run("plugin.enable", { id: item.id, on: value }); draw(); return done; }, item.name))))),
          h("div", { class: "row wrap" }, button("Add from a file", { icon: "upload", click: async () => { const [file] = await chooseFile(".zip"); if (!file) return; try { await api("plugin.import", { upload: (await upload(file)).name }); toast("Added. Look at the code, then switch it on"); draw(); } catch (error) { toast(error.message, "error"); } } }), button("Add from GitHub", { icon: "link", click: () => { const url = h("input", { type: "text", placeholder: "https://github.com/name/project" }); dialog("Add a community plugin", field("Address", url), [{ name: "Cancel", kind: "plain" }, { name: "Add", kind: "main", run: async () => { if (!await run("plugin.fetch", { url: url.value }, "Added. Look at the code, then switch it on")) return false; draw(); } }]); } })));
      };
      draw();
    },
    about() {
      fill(body, title(`ATLAS ${S.version}`, "Made by NOVELINTEL. Free software under the MIT licence. Your data stays on this computer."), list(line("Import a bot", "Add a bot that someone else created.", button("Import", { icon: "upload", kind: "tiny", click: async () => { const [file] = await chooseFile(".atlasbot,.zip"); if (!file) return; try { const made = await api("bot.import", { upload: (await upload(file)).name }); toast(`${made.name} was added with careful permissions`); } catch (error) { toast(error.message, "error"); } } })), line("Your data", S.data, button("Open", { icon: "folder", kind: "tiny", click: () => run("open", { path: S.data }) }))), h("section", {}, h("h3", { class: "group-name" }, "Built with"), h("p", { class: "soft" }, "llama.cpp and stable-diffusion.cpp run the models. sherpa-onnx with Supertonic, Parakeet, Moonshine and Silero does speech. They are downloaded when you first need them and keep their own licences.")));
    },
  };
  (views[part] || views.you)();
  return () => stops.forEach(stop => stop());
}

function columns(data, text) {
  const top = Math.max(10, ...data.map(item => item.value)), tip = h("div", { class: "tip" });
  const name = day => new Date(`${day}T12:00`).toLocaleDateString([], { day: "numeric", month: "short" });
  const chart = h("div", { class: "columns", role: "img", "aria-label": "Minutes with ATLAS per day" }, data.map((item, place) => h("div", { class: "column", onpointerenter: () => { tip.textContent = `${name(item.day)}: ${text(item.value)}`; tip.style.left = `${Math.min(84, place / data.length * 100)}%`; tip.classList.add("show"); }, onpointerleave: () => tip.classList.remove("show") }, h("i", { style: `height:${item.value / top * 100}%` }))));
  return h("div", { class: "chart" }, h("span", { class: "axis small faint num" }, text(top)), chart, tip, h("div", { class: "row small faint" }, h("span", {}, name(data[0].day)), h("span", { class: "right" }, "Today")));
}

async function openBrowser() {
  const address = "chrome://inspect/#remote-debugging", found = await run("browser.open");
  const copy = button("Copy", { icon: "copy", kind: "tiny", click: () => { copyText(address); fill(copy, icon("check"), "Copied"); } });
  dialog("Let bots use your open browser", [found?.length ? h("p", { class: "note" }, icon("check"), `Ready in ${found.join(" and ")}. Say for example "look at the tab I have open".`) : null,
    h("ol", { class: "ways" }, h("li", {}, "Open this address in your browser. It also works in Brave, Edge and Vivaldi.", h("div", { class: "row" }, h("code", {}, address), copy)), h("li", {}, "Tick “Allow remote debugging for this browser instance”."), h("li", {}, "Tell a bot to use your open browser. The browser then asks you once, and you press Allow.")),
    h("p", { class: "small soft" }, "Without this, and in Firefox, bots use your open browser with mouse and keyboard instead. That needs “See and control the desktop” and is slower. Websites see you as signed in there, so give this only to bots you trust.")], [{ name: "Done", kind: "main" }]);
}
