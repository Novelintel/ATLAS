import { S, on, api, run, upload, chooseFile, h, fill, icon, button, iconButton, toggle, segment, face, toast, dialog, ask, field, compact, set, bytes, bot, fire } from "./core.js";
import { copyText } from "./markdown.js";
import { voicePicker } from "./profile.js";
import { jobBar } from "./models.js";

const PARTS = [["you", "You", "user"], ["look", "Appearance", "sliders"], ["models", "Models", "models"], ["voice", "Voice", "speaker"], ["safety", "Safety", "shield"], ["notify", "Notifications and start", "bell"], ["internet", "Internet", "online"], ["more", "Optional features", "flask"], ["plugins", "Plugins", "puzzle"], ["usage", "Usage", "chart"], ["problems", "Problems", "warn"], ["about", "About", "info"]];
const line = (name, about, control) => h("div", { class: "item" }, h("div", { class: "grow" }, h("b", {}, name), about && h("p", { class: "small" }, about)), control);
const flag = (key, name, about) => line(name, about, toggle(S.settings[key], value => set({ [key]: value }), name));

export function settingsView(root, part = "you") {
  const body = h("div", { class: "inner" });
  root.append(h("nav", { class: "side-tabs", "aria-label": "Settings" }, h("h1", {}, "Settings"), PARTS.map(([key, name, mark]) => h("a", { class: `nav ${key === part ? "on" : ""}`, href: `#/settings/${key}` }, icon(mark), h("span", {}, name)))), h("div", { class: "page" }, body));
  const stops = [];
  const title = (name, about) => h("div", { class: "head" }, h("div", {}, h("h1", {}, name), about && h("p", {}, about)));
  const list = (...rows) => h("div", { class: "list" }, rows);
  const select = (key, options, number) => h("select", { style: "width:auto", "aria-label": key, onchange: event => set({ [key]: number ? Number(event.target.value) : event.target.value }) }, options.map(([value, name]) => h("option", { value, selected: String(value) === String(S.settings[key] ?? "") }, name)));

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
      fill(body, title("Appearance", "The Second Brain uses these colours too."), cards, h("section", {}, h("h3", { class: "group-name" }, "Accent"), tones), list(line("Text size", "", size), line("Spacing", "", segment([{ id: "compact", name: "Compact" }, { id: "comfortable", name: "Normal" }, { id: "roomy", name: "Roomy" }], S.settings.density, value => set({ density: value }))), flag("motion", "Animations", "Switch them off for a calmer interface."), line("Second Brain view", "How notes are shown. Bots always read the same plain text.", segment([{ id: "list", name: "List" }, { id: "graph", name: "Graph" }, { id: "nebula", name: "Nebula" }], S.settings.brain_view, value => set({ brain_view: value })))));
    },
    models() {
      const token = h("input", { type: "password", style: "width:220px", placeholder: S.settings.hf_token ? "Saved" : "Optional", onchange: () => set({ hf_token: token.value.trim() }).then(() => toast("Saved")) });
      fill(body, title("Models"), list(line("Unload the model after", "A loaded model takes up most of your graphics memory. If no bot worked for this long, ATLAS frees that memory for games and other apps. The next message loads the model again, which takes some seconds. Nothing your bots know is lost.", select("idle_unload", [[5, "5 minutes"], [15, "15 minutes"], [60, "1 hour"], [0, "Never"]], true)), line("Largest context", "How much of a chat a bot can keep in mind at once. More needs more graphics memory. When it is full, the bot writes down everything important and goes on in a new chat by itself.", select("context_limit", [[0, "Automatic"], [8192, "8k"], [16384, "16k"], [32768, "32k"], [65536, "64k"], [131072, "128k"]], true)), line("Hugging Face access token", "Only for models that need permission from their authors.", token)));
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
    safety() {
      const desktop = h("div", {});
      const show = () => fill(desktop, toggle(S.settings.desktop, value => run(value ? "desktop.allow" : "desktop.forbid"), "See and control the desktop"));
      show();
      stops.push(on("settings", show));
      fill(body, title("Safety", "What each bot may do is set in its profile under Permissions."), list(line("Payments", "Let bots buy, order or send money. Every single payment still needs your OK. Recognising payments is not perfect, so keep an eye on bots that use shops or banks.", toggle(S.settings.payments, async value => { if (value && !await ask("Switch on payments", "Bots can then use shops, banks and payment pages. ATLAS asks before each step it recognises as a payment. Only switch this on if you need it.", "Switch on")) return undefined; return set({ payments: value }); }, "Payments")), line("See and control the desktop", "For apps that have no other way in. When you switch it on, your system asks once. When it is off, no bot can look at the screen or use mouse and keyboard. Bots can still read websites in their own browser and start apps.", desktop), flag("smooth_mouse", "Visible mouse movement", "The pointer glides instead of jumping when a bot controls the desktop."), flag("human_typing", "Natural typing", "Bots type letter by letter with small pauses, on websites in their browser and on the desktop. Long texts are filled in quickly."), flag("auto_resume", "Resume failed tasks", "If something other than you interrupts a task, ATLAS starts it again."), line("Browser for bots", "Bots use their own profile, separate from yours.", select("browser", [["", "Automatic"], ["firefox", "Firefox"], ["chromium", "Chromium or Chrome"]]))));
    },
    notify() {
      fill(body, title("Notifications and start"), list(flag("notify", "Notifications", "A message when a bot is done or needs you while ATLAS is minimised."), flag("notify_sound", "Sound"), flag("autostart", "Start after login", "ATLAS starts in the background so that routines and messages work."), flag("keep_running", "Keep running when the window is closed", "Open ATLAS again from the app menu.")));
    },
    internet() {
      const box = h("div", { class: "stack", style: "gap:22px" });
      const groups = [["never", "Works without internet", "good"], ["once", "Needs internet once", "accent"], ["network", "Depends on what you use", ""], ["always", "Needs internet", "warn"]];
      const draw = async () => {
        const now = await run("network");
        if (!now) return;
        fill(box, h("p", { class: "note" }, icon(now.online ? "online" : "offline"), now.online ? "This computer is connected." : "This computer is offline. Everything marked Offline or Ready for offline still works."),
          groups.map(([need, name, tone]) => h("section", {}, h("h3", { class: "group-name" }, name), h("div", { class: "list" }, now.features.filter(item => item.need === need).map(item => line(item.name, item.about, need === "once" ? h("span", { class: `tag ${item.ready ? "good" : ""}` }, item.ready ? "Ready for offline" : "Not downloaded yet") : need === "always" ? h("span", { class: `tag ${now.online ? "" : "warn"}` }, now.online ? "Internet" : "Not available now") : h("span", { class: `tag ${tone}` }, need === "never" ? "Offline" : "Network")))))));
      };
      fill(body, title("Internet", "ATLAS itself never sends anything on its own. Only the features below go online, and only when you or your bots use them."), box);
      draw();
      stops.push(on("online", draw));
    },
    more() {
      const bridge = h("div", {});
      const show = () => fill(bridge, S.settings.call_bridge && h("div", { class: "note" }, icon(S.bridge ? "check" : "warn"), h("div", { class: "grow" }, S.bridge ? [h("b", {}, "Ready"), h("p", { class: "small" }, "In the other app choose “ATLAS call microphone” as microphone and “ATLAS call speaker” as speaker. Start or accept the call there, then press the phone button in a chat and choose “Use in another app”."), h("p", { class: "small" }, "The bot hears everything the app plays. You do not hear that call on this computer, because its sound goes to the bot. Apps like Discord may forbid accounts that are run by a program, so use it with your own judgement and tell people that a bot is talking.")] : "The virtual microphone is not running yet.")));
      show();
      stops.push(on("bridge", show), on("settings", show));
      fill(body, title("Optional features", "Switched off until you need them."), list(
        line("Lab", "A separate room for friends and copies of your bots, which learn from each other. Directly from computer to computer. Appears in the sidebar when it is on.", toggle(S.settings.lab, value => set({ lab: value }), "Lab")),
        line("Call microphone for other apps", "Adds a virtual microphone and speaker to your system, so that a bot can talk in calls in Telegram, Discord, Zoom, games or any other app.", toggle(S.settings.call_bridge, value => set({ call_bridge: value }), "Call microphone for other apps"))), bridge);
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
      const minutes = sum("app"), made = sum("out"), read = sum("in"), calls = sum("calls");
      const time = value => value >= 60 ? `${Math.floor(value / 60)} h ${Math.round(value % 60)} min` : `${Math.round(value)} min`;
      const days = Array.from({ length: 30 }, (_, place) => { const day = new Date(Date.now() - (29 - place) * 864e5); return `${day.getFullYear()}-${String(day.getMonth() + 1).padStart(2, "0")}-${String(day.getDate()).padStart(2, "0")}`; });
      const perDay = days.map(day => ({ day, value: rows.filter(row => row.kind === "app" && row.day === day).reduce((total, row) => total + row.amount, 0) }));
      const models = [...new Set(rows.filter(row => row.kind === "out").map(row => row.name))].map(name => ({ name, made: sum("out", name), read: sum("in", name), seconds: sum("seconds", name) })).sort((one, two) => two.made - one.made);
      body.append(h("div", { class: "figures" }, [["Time with ATLAS", time(minutes)], ["Written by bots", `${compact(made)} tokens`], ["Read by bots", `${compact(read)} tokens`], ["Calls", time(calls / 60)]].map(([name, value]) => h("div", {}, h("span", { class: "small soft" }, name), h("b", { class: "num" }, value)))),
        h("section", {}, h("h3", { class: "group-name" }, "Minutes per day"), columns(perDay, time)),
        models.length > 0 && h("section", {}, h("h3", { class: "group-name" }, "Models"), h("div", { class: "table" }, h("table", { class: "usage" }, h("thead", {}, h("tr", {}, ["Model", "Written", "Read", "Working time"].map(name => h("th", {}, name)))), h("tbody", {}, models.map(item => h("tr", {}, h("td", {}, item.name, h("div", { class: "bar" }, h("i", { style: `width:${item.made / models[0].made * 100}%` }))), h("td", { class: "num" }, compact(item.made)), h("td", { class: "num" }, compact(item.read)), h("td", { class: "num" }, time(item.seconds / 60)))))))));
    },
    plugins() {
      const draw = async () => {
        const found = await run("plugins") || [];
        fill(body, title("Plugins", "Small Python programs that give your bots new tools."), h("p", { class: "note" }, icon("warn"), "A plugin runs with all your rights on this computer. Only add plugins from people you trust and look at their code first."), list(line("Use plugins", "", toggle(S.settings.plugins, async value => { const done = await set({ plugins: value }); draw(); return done; }, "Plugins"))),
          found.length > 0 && h("div", { class: "list" }, found.map(item => line([item.name, item.version && h("span", { class: "faint small" }, ` ${item.version}`)], item.problem ? `Problem: ${item.problem}` : [item.about, item.author && `by ${item.author}`].filter(Boolean).join(", "), h("div", { class: "row" }, iconButton("folder", "Look at the code", () => run("open", { path: item.folder })), iconButton("trash", "Remove", async () => { if (await ask(`Remove ${item.name}`, "The plugin is deleted.", "Remove", "danger")) { await run("plugin.remove", { id: item.id }); draw(); } }), toggle(item.enabled, async value => { const done = await run("plugin.enable", { id: item.id, on: value }); draw(); return done; }, item.name))))),
          h("div", { class: "row wrap" }, button("Add from a file", { icon: "upload", click: async () => { const [file] = await chooseFile(".zip"); if (!file) return; try { await api("plugin.import", { upload: (await upload(file)).name }); toast("Added. Look at the code, then switch it on"); draw(); } catch (error) { toast(error.message, "error"); } } }), button("Add from GitHub", { icon: "link", click: () => { const url = h("input", { type: "text", placeholder: "https://github.com/name/project" }); dialog("Add a community plugin", field("Address", url), [{ name: "Cancel", kind: "plain" }, { name: "Add", kind: "main", run: async () => { if (!await run("plugin.fetch", { url: url.value }, "Added. Look at the code, then switch it on")) return false; draw(); } }]); } })));
      };
      draw();
    },
    about() {
      fill(body, title(`ATLAS ${S.version}`, "Free software under the MIT licence. Your data stays on this computer."), list(line("Import a bot", "Add a bot that someone else created.", button("Import", { icon: "upload", kind: "tiny", click: async () => { const [file] = await chooseFile(".atlasbot,.zip"); if (!file) return; try { const made = await api("bot.import", { upload: (await upload(file)).name }); toast(`${made.name} was added with careful permissions`); } catch (error) { toast(error.message, "error"); } } })), line("Your data", S.data, button("Open", { icon: "folder", kind: "tiny", click: () => run("open", { path: S.data }) }))), h("section", {}, h("h3", { class: "group-name" }, "Built with"), h("p", { class: "soft" }, "llama.cpp and stable-diffusion.cpp run the models. sherpa-onnx with Supertonic, Parakeet, Moonshine and Silero does speech. They are downloaded when you first need them and keep their own licences.")));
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
