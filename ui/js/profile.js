import { appIcon, S, on, api, run, upload, chooseFile, h, fill, icon, button, iconButton, toggle, segment, face, toast, dialog, ask, menu, field, bytes, when, bot, canCall, go, clock, set } from "./core.js";
import { brainView } from "./brain.js";
import { needVoice } from "./call.js";
import { teachDialog } from "./teach.js";
import { jobBar } from "./models.js";
import { briefingCard } from "./groups.js";
import { peopleDialog, peopleText } from "./people.js";

const TABS = [["about", "Profile", "user"], ["persona", "Persona", "spark"], ["brain", "Second Brain", "brain"], ["apps", "Apps", "puzzle"], ["accounts", "Accounts", "key"], ["channels", "Messaging", "send"], ["routines", "Routines", "clock"], ["permissions", "Permissions", "shield"]];
const PERSONA = [["personality", "Personality", "Curious, warm and precise"], ["goals", "Goals", "Help me finish my thesis by June"], ["skills", "Skills", "Finding sources, writing summaries, checking facts"], ["knowledge", "Knowledge", "Biology at university level"], ["context", "Context", "I study in the evening and work during the day"], ["style", "How it talks", "Short sentences, no jargon, a little humour"]];

export function presetField(preset, change) {
  const text = h("small", { class: "soft" });
  const explain = id => { text.textContent = { careful: "Asks before it changes anything on your computer.", balanced: "Works with files, web and browser on its own. Asks before using the terminal, the desktop or connected apps.", full: "Works without asking. Dangerous commands and payments still need your OK." }[id]; };
  explain(preset);
  return h("div", { class: "field stack", style: "gap:6px" }, h("span", { style: "font-weight:500;font-size:.92em" }, "Permissions"), segment([{ id: "careful", name: "Careful" }, { id: "balanced", name: "Balanced" }, { id: "full", name: "Independent" }], preset, value => { explain(value); change(value); }), text);
}

export function starterField(change) {
  const about = h("small", { class: "soft" }), own = { id: "", name: "", title: "Empty bot", about: "You decide everything yourself.", colour: "", preset: "balanced" };
  const pick = (item, node) => {
    for (const other of box.children) { other.classList.toggle("on", other === node); other.setAttribute("aria-pressed", String(other === node)); }
    about.textContent = item.about;
    change(item);
  };
  const box = h("div", { class: "starters" }, [own, ...S.starters].map((item, place) => h("button", { type: "button", class: place ? "" : "on", "aria-pressed": String(!place), onclick: event => pick(item, event.currentTarget) }, item.id ? face(item, 24) : icon("plus"), h("span", { class: "cut" }, item.title))));
  about.textContent = own.about;
  return h("div", { class: "field stack", style: "gap:6px" }, h("span", { style: "font-weight:500;font-size:.92em" }, "Start with"), box, about);
}

export function createBot(done) {
  let starter = "";
  const name = h("input", { type: "text", maxlength: 40, placeholder: "Research, School, Fred" });
  const about = h("textarea", { rows: 2, placeholder: "Finds sources and explains them simply" });
  let colour = S.colours[S.bots.length % S.colours.length], preset = "balanced";
  const tones = h("div", { class: "tones" }, S.colours.map(item => h("button", { type: "button", class: item === colour ? "on" : "", style: `--c:var(--${item})`, title: item, "aria-label": `Colour ${item}`, onclick: event => { colour = item; for (const other of tones.children) other.classList.toggle("on", other === event.currentTarget); } })));
  const rules = h("div", {});
  const showRules = () => fill(rules, presetField(preset, value => { preset = value; }));
  showRules();
  const ready = starterField(item => {
    const before = S.starters.find(other => other.id === starter);
    if (!name.value.trim() || name.value === before?.name) name.value = item.name;
    if (!about.value.trim() || about.value === before?.about) about.value = item.id ? item.about : "";
    starter = item.id;
    preset = item.preset;
    showRules();
    if (item.colour) { colour = item.colour; [...tones.children].forEach((node, place) => node.classList.toggle("on", S.colours[place] === colour)); }
  });
  dialog("Create a bot", [ready, field("Name", name), field("What is it for?", about, "Optional. You can change everything later."), field("Colour", tones), rules],
    [{ name: "Cancel", kind: "plain" }, { name: "Create", kind: "main", run: async () => {
      const made = await run("bot.create", { name: name.value, bio: about.value, colour, preset, starter });
      if (!made) return false;
      if (typeof done === "function") return done(made), undefined;
      if (!bot(made.id)) S.bots.push(made);
      go(`/new/${made.id}`);
    } }]);
}

export function profileView(root, id, tab = "about", extra) {
  const who = bot(id);
  if (!who) { go("/chat"); return; }
  const stops = [];
  const body = h("div", { class: "profile-body" });
  const top = h("div", { class: "profile-top" });
  const page = h("div", { class: `page profile ${tab === "brain" ? "full" : ""}` }, top, h("nav", { class: "tabs", "aria-label": "Profile" }, TABS.map(([key, name, mark]) => h("button", { type: "button", class: key === tab ? "on" : "", onclick: () => go(`/bot/${id}/${key}`) }, icon(mark), name))), body);
  root.append(page);
  const head = () => {
    const current = bot(id);
    if (!current) return;
    fill(top, iconButton("back", "Back to chat", () => { const last = S.chats.find(chat => chat.bot_id === id && !chat.archived); go(last ? `/chat/${last.id}` : `/new/${id}`); }), face(current, 54), h("div", { class: "grow" }, h("h1", { class: "cut" }, current.name), h("p", { class: "soft cut" }, current.bio || "No bio yet")), button("Chat", { icon: "chat", kind: "main", click: () => go(`/new/${id}`) }), iconButton("more", "Options", event => menu(event.currentTarget, [
      { name: "Export bot", icon: "download", about: "Profile, persona and skills. Nothing about you.", run: () => save(false) },
      { name: "Export with whole Second Brain", icon: "brain", about: "Includes what it knows about you", run: async () => { if (await ask("Export everything", "This file contains everything the bot knows, also about you. Only share it with people you trust.", "Export")) save(true); } }, "-",
      { name: "Delete bot", icon: "trash", kind: "danger", run: async () => { if (await ask(`Delete ${current.name}`, "The bot, its chats, routines, accounts and its Second Brain are deleted for good.", "Delete", "danger")) { await run("bot.delete", { bot_id: id }); go("/chat"); } } },
    ])));
  };
  async function save(all) {
    const result = await run("bot.export", { bot_id: id, with_brain: all });
    if (result) toast(`Saved as ${result.path}`, "", { name: "Show", run: () => run("open", { path: result.path, folder: true }) });
  }
  const change = values => run("bot.update", { bot_id: id, ...values });
  head();
  stops.push(on("bots", head));
  const views = { about, persona, brain: memories, apps, accounts, channels, routines, permissions };
  const stop = (views[tab] || about)();
  if (stop) stops.push(stop);
  return () => stops.forEach(item => item());

  function memories() {
    return notesOf(body, stops, `/bot/${id}/brain`, `bot:${id}`, id, bot(id)?.name || "the bot", extra);
  }

  function about() {
    const name = h("input", { type: "text", value: who.name, maxlength: 40, onchange: () => change({ name: name.value }) });
    const bio = h("textarea", { rows: 3, onchange: () => change({ bio: bio.value }) });
    bio.value = who.bio || "";
    const picture = h("div", { class: "row" });
    const show = () => {
      const current = bot(id) || who;
      fill(picture, face(current, 84), h("div", { class: "stack", style: "gap:8px" }, h("div", { class: "row wrap" }, button("Choose picture", { icon: "image", kind: "tiny", click: async () => { const [file] = await chooseFile("image/*"); if (file) { try { const sent = await upload(file); await run("bot.avatar", { bot_id: id, upload: sent.name }); } catch (error) { toast(error.message, "error"); } } } }), current.avatar && button("Remove", { kind: "tiny plain", click: () => run("bot.avatar", { bot_id: id }) })),
        h("div", { class: "tones" }, S.colours.map(item => h("button", { type: "button", class: item === current.colour ? "on" : "", style: `--c:var(--${item})`, "aria-label": `Colour ${item}`, title: item, onclick: () => change({ colour: item }) })))));
    };
    show();
    stops.push(on("bots", show));
    const day = briefingCard("bot", id);
    const model = h("select", { onchange: () => change({ model: model.value }) }, h("option", { value: "" }, "Default model"), [["On this computer", false], ["Online", true]].map(([name, away]) => { const part = S.models.filter(item => !!item.online === away); return part.length > 0 && h("optgroup", { label: name }, part.map(item => h("option", { value: item.id, selected: item.id === who.model }, item.online ? `${item.name}, ${item.by}` : item.name))); }));
    const effort = h("select", { onchange: () => change({ effort: effort.value }) }, S.effort.map(item => h("option", { value: item.id, selected: item.id === (who.effort || "medium") }, item.name)));
    fill(body, h("div", { class: "stack", style: "gap:22px" }, picture, field("Name", name), field("Bio", bio), field("Model", model, "You can still switch the model in each chat."), field("Effort", effort, "How long it may think and work in new chats. No limit leaves out every limit for steps, thinking and time. You can still change it in each chat."), voicePicker(who.voice || S.settings.voice, who.voice_speed || 1, values => change(values)), h("section", {}, h("h3", { class: "group-name" }, "Daily briefing"), day.node)));
    stops.push(day.stop);
  }

  function persona() {
    const areas = Object.fromEntries(PERSONA.map(([key, , hint]) => { const area = h("textarea", { rows: 2, placeholder: hint, onchange: save }); area.value = who.persona?.[key] || ""; return [key, area]; }));
    let extras = (who.extras || []).map(item => ({ ...item }));
    const more = h("div", { class: "stack" });
    function save() { change({ persona: Object.fromEntries(Object.entries(areas).map(([key, area]) => [key, area.value])), extras: extras.filter(item => item.name || item.text) }); }
    const draw = () => fill(more, extras.map((item, place) => { const text = h("textarea", { rows: 2, placeholder: "What the bot should know", onchange: () => { item.text = text.value; save(); } }); text.value = item.text || ""; return h("div", { class: "extra stack" }, h("div", { class: "row" }, h("input", { type: "text", placeholder: "Title, for example Rules", value: item.name || "", onchange: event => { item.name = event.target.value; save(); } }), iconButton("trash", "Remove", () => { extras.splice(place, 1); save(); draw(); })), text); }), button("Add your own field", { icon: "plus", kind: "plain", click: () => { extras.push({ name: "", text: "" }); draw(); } }));
    draw();
    fill(body, h("div", { class: "stack", style: "gap:20px" }, h("p", { class: "soft" }, "Your bot follows this in every answer. Changes work from the next message on. It costs almost no time: the model reads the persona once, usually in less than a second, and then remembers it."), PERSONA.map(([key, name]) => field(name, areas[key])), more));
  }

  function apps() {
    const search = h("input", { type: "search", placeholder: "Search apps", "aria-label": "Search apps" });
    const draw = () => {
      const current = bot(id), typing = document.activeElement === search;
      if (!current) return;
      const linked = current.apps || [];
      const listing = h("div", { class: "stack", style: "gap:22px" });
      const show = () => {
        const text = search.value.trim().toLowerCase();
        fill(listing, S.app_groups.map(group => {
          const found = S.apps.filter(app => app.group === group && (!text || `${app.name} ${app.about}`.toLowerCase().includes(text)));
          return found.length > 0 && h("section", {}, h("h3", { class: "group-name" }, group), h("div", { class: "tiles" }, found.map(app => h("button", { type: "button", class: "tile", onclick: () => connect(app) }, appIcon(app.id, app.name), h("span", { class: "grow" }, h("b", {}, app.name), h("small", {}, app.about)), linked.some(item => item.app === app.id) && h("span", { class: "good" }, icon("check"))))));
        }));
      };
      search.oninput = show;
      show();
      fill(body, h("div", { class: "stack", style: "gap:22px" }, linked.length > 0 && h("section", {}, h("h3", { class: "group-name" }, "Connected"), h("div", { class: "list" }, linked.map(item => h("div", { class: "item" }, appIcon(item.app, item.name), h("div", { class: "grow" }, h("b", {}, item.name), h("p", { class: "small" }, item.who ? `as ${item.who}` : item.about || item.group)), button("Disconnect", { kind: "tiny plain danger", click: async () => { if (await ask(`Disconnect ${item.name}`, "The saved access is deleted from this computer.", "Disconnect", "danger")) run("app.remove", { bot_id: id, id: item.id }); } }))))), search, listing));
      if (typing) search.focus();
    };
    draw();
    stops.push(on("bots", draw));
  }

  function connect(app) {
    const fields = app.fields.map(item => ({ item, input: h("input", { type: item.secret ? "password" : "text", autocomplete: "off", placeholder: item.optional ? "Optional" : "" }) }));
    dialog(`Connect ${app.name}`, [h("p", { class: "soft" }, app.help || app.about), app.link && button(app.id === "mcp" ? "Look at a list of servers" : "Open the page for the access data", { icon: "link", kind: "tiny", click: () => run("link", { url: app.link }) }), fields.map(({ item, input }) => field(item.name, input)), h("p", { class: "note" }, icon("shield"), "The access data stays in a protected file on this computer and goes only to this service.")],
      [{ name: "Cancel", kind: "plain" }, { name: app.google ? "Continue with Google" : "Connect", kind: "main", run: async () => {
        if (app.id === "mcp") toast("Starting the server and asking for its tools");
        const done = await run("app.connect", { bot_id: id, app: app.id, values: Object.fromEntries(fields.map(({ item, input }) => [item.id, input.value])) });
        if (!done) return false;
        toast(`${app.name} is connected`);
      } }]);
  }

  function accounts() {
    const draw = () => {
      const list = bot(id)?.accounts || [];
      fill(body, h("div", { class: "stack", style: "gap:18px" }, h("p", { class: "soft" }, `Accounts that belong to ${who.name}, for example its own Gmail address. The bot signs in with its own browser. It never sees the passwords.`), list.length ? h("div", { class: "list" }, list.map(item => h("div", { class: "item" }, appIcon("", item.name, item.url || ""), h("div", { class: "grow" }, h("b", {}, item.name), h("p", { class: "small cut" }, `${item.user}${item.url ? `, ${item.url.replace(/^https?:\/\//, "")}` : ", app"}`)), item.url && button("Open browser", { kind: "tiny plain", click: () => run("account.open", { bot_id: id, url: item.url }) }), iconButton("edit", "Edit", () => account(item)), iconButton("trash", "Remove", async () => { if (await ask(`Remove ${item.name}`, "The saved sign-in is deleted.", "Remove", "danger")) run("account.remove", { bot_id: id, id: item.id }); })))) : h("div", { class: "empty" }, icon("key"), "No accounts yet"), h("div", {}, button("Add account", { icon: "plus", kind: "main", click: () => account() }))));
    };
    draw();
    stops.push(on("bots", draw));
  }

  function account(item) {
    const name = h("input", { type: "text", value: item?.name || "", placeholder: "Gmail" }), user = h("input", { type: "text", value: item?.user || "", placeholder: "fred@example.com", autocomplete: "off" }), secret = h("input", { type: "password", autocomplete: "new-password", placeholder: item ? "Unchanged" : "Optional" }), url = h("input", { type: "text", value: item?.url || "", placeholder: "https://mail.google.com" });
    dialog(item ? "Edit account" : "Add account", [field("Service", name), field("User name or email", user), field("Password", secret, "Leave it empty if you prefer to sign in once yourself in the browser of the bot."), field("Address", url, "Needed if the account is used in the browser. Leave it empty for installed apps.")],
      [{ name: "Cancel", kind: "plain" }, { name: "Save", kind: "main", run: async () => await run("account.save", { bot_id: id, id: item?.id || "", name: name.value, user: user.value, password: secret.value, url: url.value }) ? undefined : false }]);
  }

  function channels() {
    const draw = () => {
      const list = bot(id)?.channels || [];
      fill(body, h("div", { class: "stack", style: "gap:18px" }, h("p", { class: "soft" }, `Talk to ${who.name} from your phone or another app. Every message starts it by itself, also when it is not working at the moment. Tasks it does there are in its Second Brain too.`), reachable(),
        list.length > 0 && h("div", { class: "list" }, list.map(item => { const state = S.channels[item.id] || {}; return h("div", { class: "item", style: "align-items:flex-start" }, h("span", { class: `dot ${state.state === "online" ? "good" : state.state === "error" ? "bad" : "warn"}`, style: "margin-top:8px" }), appIcon(item.kind, item.name, item.url || ""), h("div", { class: "grow" }, h("b", {}, item.name), h("p", { class: "small" }, state.problem || [item.owner ? item.kind === "app" && !item.caller ? "" : `Connected with ${item.owner_name || "you"}` : state.state === "online" ? "Online" : "Connecting", peopleText(item)].filter(Boolean).join(". ")), item.owner && state.knocks?.length > 0 && h("p", { class: "small" }, `${state.knocks[0].name}${state.knocks.length > 1 ? ` and ${state.knocks.length - 1} more` : ""} wrote and got no answer`), !item.owner && item.kind !== "website" && h("p", { class: "small pairing" }, "Send this code to the bot once: ", h("b", { class: "mono" }, item.code)), item.calls && h("p", { class: "small" }, "Calls are on")), item.owner && button("People", { icon: "users", kind: "tiny plain", click: () => peopleDialog(id, bot(id).channels.find(one => one.id === item.id)) }), canCall(item) && item.owner && button("Calls", { icon: "phone", kind: "tiny plain", click: () => callsDialog(item) }), item.kind === "website" && button("Open browser", { kind: "tiny plain", click: () => run("account.open", { bot_id: id, url: item.url }) }), iconButton("trash", "Remove", async () => { if (await ask(`Remove ${item.name}`, "The bot no longer answers there.", "Remove", "danger")) run("channel.remove", { bot_id: id, id: item.id }); })); })),
        h("section", {}, h("h3", { class: "group-name" }, "Add a messaging app"), h("div", { class: "tiles" }, S.kinds.map(kind => h("button", { type: "button", class: "tile", onclick: () => channel(kind) }, appIcon(kind.id, kind.name, kind.url || ""), h("span", { class: "grow" }, h("b", {}, kind.name), h("small", {}, kind.about))))))));
    };
    draw();
    stops.push(on("bots", draw), on("channel", draw), on("settings", draw));
  }

  async function callsDialog(item) {
    if (!await needVoice()) return;
    const page = item.kind === "website";
    const caller = h("input", { type: "text", value: item.caller || "", autocomplete: "off", placeholder: "Alex Miller" }), room = h("input", { type: "text", value: item.room || "", autocomplete: "off", placeholder: "Any channel" });
    const save = on => run("channel.calls", { bot_id: id, id: item.id, on, values: { caller: caller.value, room: room.value } }, on ? "Calls are on" : "Calls are off").then(done => done === undefined ? false : undefined);
    dialog(`Calls on ${item.name}`, page
      ? [h("p", { class: "soft" }, `When you call the account of ${who.name} there, ${who.name} picks up by itself. Say "call me on ${item.name} when you are done", and it calls you.`), field("Your name in this app", caller, "Exactly as the app shows it when you call. Calls from everybody else are not answered."), h("div", { class: "note" }, icon("warn"), h("div", { class: "grow" }, h("b", {}, "At your own risk"), h("p", { class: "small" }, "Many messengers do not allow accounts that are run by a program and may block or delete them. Discord forbids it for normal accounts. Never use your main account for the bot.")))]
      : [h("p", { class: "soft" }, `Enter a voice channel on a server that you share with ${who.name}, and it joins you and talks. Say "call me on Discord when you are done", and you get an invitation into the channel.`), field("Voice channel", room, "Empty means every voice channel in which you are alone. Otherwise only the channel with this name."), h("div", { class: "note" }, icon("shield"), h("p", { class: "small grow" }, "Discord allows this for bots. The bot listens only to you, not to others in the channel, and needs the permissions Connect and Speak."))],
      [{ name: "Cancel", kind: "plain" }, item.calls && { name: "Switch off", kind: "plain", run: () => save(false) }, { name: item.calls ? "Save" : page ? "I understand, switch on" : "Switch on", kind: "main", run: () => save(true) }].filter(Boolean));
  }

  function channel(kind) {
    const fields = kind.fields.map(item => ({ item, input: h("input", { type: item.secret ? "password" : "text", autocomplete: "off", placeholder: item.optional ? "Optional" : "" }) }));
    dialog(`Add ${kind.name}`, [h("p", { class: "soft" }, kind.help), kind.link && button("Open the setup page", { icon: "link", kind: "tiny", click: () => run("link", { url: kind.link }) }), fields.map(({ item, input }) => field(item.name, input))],
      [{ name: "Cancel", kind: "plain" }, { name: "Add", kind: "main", run: async () => { const made = await run("channel.add", { bot_id: id, kind: kind.id, values: Object.fromEntries(fields.map(({ item, input }) => [item.id, input.value])) }); if (!made) return false; if (made.kind === "app" && !made.caller) setTimeout(() => peopleDialog(id, made), 200); } }]);
  }

  function routines() {
    const draw = () => {
      const list = S.routines.filter(item => item.bot_id === id);
      fill(body, h("div", { class: "stack", style: "gap:18px" }, h("p", { class: "soft" }, `Things ${who.name} does on its own at certain times or when something happens. You can also just tell it in a chat, for example "summarise the news every morning at 7", "when a PDF arrives in Downloads, sort it" or "when Anna writes me a mail, tell me on Telegram".`),
        list.length ? h("div", { class: "list" }, list.map(item => h("div", { class: "item" }, icon(item.plan.kind === "event" ? "bolt" : "clock"), h("div", { class: "grow" }, h("b", {}, item.title), h("p", { class: "small" }, item.text, item.enabled && item.next_run ? `, next ${when(item.next_run)}` : ""), item.enabled && item.problem && h("p", { class: "small bad" }, item.problem)), iconButton("play", "Run now", () => run("routine.run", { id: item.id }, `${item.title} was started`)), iconButton("edit", "Edit", () => routineDialog(id, item)), iconButton("trash", "Delete", async () => { if (await ask("Delete routine", `"${item.title}" will not run anymore.`, "Delete", "danger")) run("routine.remove", { id: item.id }); }), toggle(item.enabled, value => run("routine.toggle", { id: item.id, enabled: value }), item.title)))) : h("div", { class: "empty" }, icon("clock"), "No routines yet"), h("div", {}, button("Add routine", { icon: "plus", kind: "main", click: () => routineDialog(id) }), " ", button("Teach by showing", { icon: "teach", click: () => teachDialog(id) }))));
    };
    draw();
    stops.push(on("routines", draw));
  }

  function permissions() {
    const draw = () => {
      const current = bot(id);
      if (!current) return;
      const rules = current.permissions || {};
      const match = Object.entries(S.presets).find(([, preset]) => S.permissions.every(group => (rules[group.id] || preset[group.id]) === preset[group.id]))?.[0];
      fill(body, h("div", { class: "stack", style: "gap:18px" }, h("div", { class: "row wrap" }, h("span", { class: "soft grow" }, "Choose what this bot may do and when it has to ask you."), segment([{ id: "careful", name: "Careful" }, { id: "balanced", name: "Balanced" }, { id: "full", name: "Independent" }], match, value => change({ permissions: S.presets[value] }))),
        h("div", { class: "list" }, S.permissions.map(group => h("div", { class: "item" }, h("div", { class: "grow" }, h("b", {}, group.name), h("p", { class: "small" }, group.about)), segment([{ id: "allow", name: "Allow" }, { id: "ask", name: "Ask" }, { id: "deny", name: "Off" }], rules[group.id] || S.presets.balanced[group.id], value => change({ permissions: { ...(bot(id).permissions || {}), [group.id]: value } }))))),
        h("p", { class: "note" }, icon("shield"), `Payments are ${S.settings.payments ? "switched on in the settings and always need your OK" : "switched off in the settings"}. Commands that can damage your system always need your OK.`)));
    };
    draw();
    stops.push(on("bots", draw));
  }
}

export function notesOf(body, stops, base, home, id, name, extra) {
  const key = extra ? `chat:${extra}` : home, bar = h("div", { class: "row wrap separate" }), place = h("div", { class: "brain-place" });
  fill(body, bar, place);
  const draw = async () => {
    const found = await api("brain.separate", { bot_id: id }).catch(() => []);
    const here = found.find(item => item.key === key);
    bar.hidden = !found.length && !extra;
    fill(bar, h("label", { class: "row" }, h("span", { class: "small soft" }, "Notes of"), h("select", { style: "width:auto;max-width:340px", onchange: event => go(`${base}${event.target.value ? `/${event.target.value}` : ""}`) }, h("option", { value: "" }, "All chats with memory"), found.map(item => h("option", { value: item.chat_id, selected: item.key === key }, `Only "${item.title}" (${item.notes})`)), extra && !here && h("option", { value: extra, selected: true }, `Only "${S.chats.find(chat => chat.id === extra)?.title || "this chat"}" (0)`))),
      extra && h("span", { class: "small faint grow" }, "Other chats do not see these notes."), here && button("Add to all chats", { icon: "brain", kind: "tiny", click: async () => { if (await joinNotes(here, name)) go(base); } }));
  };
  draw();
  stops.push(on("brain", draw));
  return brainView(place, key, true);
}

async function joinNotes(own, name) {
  if (!await ask("Add the notes of this chat", `${own.notes} note${own.notes === 1 ? "" : "s"} from "${own.title}" move into the Second Brain that all chats of ${name} with memory use. A backup is made first.`, "Add")) return false;
  return await run("brain.join", { chat_id: own.chat_id }, "The notes were added") !== undefined;
}

function routineDialog(id, item) {
  const plan = item?.plan || { kind: "daily", time: "08:00" };
  const title = h("input", { type: "text", value: item?.title || "", placeholder: "Morning news" }), text = h("textarea", { rows: 4, placeholder: "Look up the three most important science stories and send me a short summary on Telegram." });
  text.value = item?.instructions || "";
  const kind = h("select", { onchange: () => draw() }, [["daily", "Every day"], ["weekly", "On certain weekdays"], ["monthly", "Every month"], ["interval", "Again and again after some time"], ["once", "Once"]].map(([value, name]) => h("option", { value, selected: value === plan.kind }, name)),
    h("optgroup", { label: "When something happens" }, [["file", "A new file arrives in a folder"], ["mail", "A new mail arrives"], ["battery", "The battery runs low"], ["drive", "A USB stick or drive is connected"], ["online", "The internet is back"], ["start", "ATLAS starts"]].map(([value, name]) => h("option", { value: `event:${value}`, selected: plan.kind === "event" && plan.event === value }, name))));
  const folder = h("input", { type: "text", value: plan.folder || "~/Downloads" }), kinds = h("input", { type: "text", value: plan.name || "", placeholder: "Every file. Or for example *.pdf, *.jpg" }), level = h("input", { type: "number", min: 5, max: 95, value: plan.level || 20 });
  const time = h("input", { type: "time", value: plan.time || "08:00" }), day = h("input", { type: "number", min: 1, max: 31, value: plan.day || 1 }), minutes = h("input", { type: "number", min: 1, value: plan.minutes || 60 }), at = h("input", { type: "datetime-local", value: plan.at || "" });
  const days = new Set(plan.days || [0]);
  const week = h("div", { class: "week" }, ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"].map((name, place) => h("button", { type: "button", class: days.has(place) ? "on" : "", "aria-pressed": String(days.has(place)), onclick: event => { days.has(place) ? days.delete(place) : days.add(place); event.currentTarget.classList.toggle("on"); event.currentTarget.setAttribute("aria-pressed", String(days.has(place))); } }, name)));
  const posts = (bot(id)?.apps || []).filter(link => ["mail", "gmail"].includes(link.app)), post = h("select", {}, posts.map(link => h("option", { value: link.id, selected: link.id === plan.app }, link.who ? `${link.name}, ${link.who}` : link.name)));
  const sender = h("input", { type: "text", value: plan.sender || "", placeholder: "Everybody. Or for example anna@example.com, @firm.com" }), subject = h("input", { type: "text", value: plan.subject || "", placeholder: "Every mail. Or for example invoice, order" });
  const often = h("select", {}, [["", "Every time"], ["1", "Only the first time"]].map(([value, name]) => h("option", { value, selected: value === (plan.first ? "1" : "") }, name))), until = h("input", { type: "datetime-local", value: plan.until || "" });
  const detail = h("div", { class: "stack" });
  const draw = () => fill(detail, { daily: [field("Time", time)], weekly: [week, field("Time", time)], monthly: [field("Day of the month", day), field("Time", time)], interval: [field("Minutes between two runs", minutes)], once: [field("Date and time", at)], "event:file": [field("Folder", folder), field("Which files?", kinds, "Your bot gets the names of the new files. Files it puts there itself do not count.")], "event:mail": posts.length ? [field("Mail app", post), field("From", sender), field("Words in the subject", subject, "Your bot gets the sender and the subject and can then read the mail. Mails it sent itself do not count.")] : [h("p", { class: "note" }, icon("inbox"), h("span", { class: "grow" }, "Connect Email or Gmail under Apps in this profile first. Then your bot can wait for new mails."))], "event:battery": [field("Percent", level)] }[kind.value] || [], kind.value.startsWith("event:") && (kind.value !== "event:mail" || posts.length > 0) && [field("How often?", often), field("Stop waiting at", until, "Leave it empty to wait always.")]);
  draw();
  dialog(item ? "Edit routine" : "Add routine", [field("Title", title), field("What should happen?", text), field("When", kind), detail], [{ name: "Cancel", kind: "plain" }, { name: "Save", kind: "main", run: async () => await run("routine.save", { bot_id: id, id: item?.id || null, title: title.value, instructions: text.value, plan: { kind: kind.value.split(":")[0], event: kind.value.split(":")[1] || "", folder: folder.value, name: kinds.value, app: post.value, sender: sender.value, subject: subject.value, level: Number(level.value), time: time.value, days: [...days], day: Number(day.value), minutes: Number(minutes.value), at: at.value, first: !!often.value, until: until.value } }) ? undefined : false }]);
}

export function voicePicker(current, speed, change) {
  const pace = h("input", { type: "range", min: 0.7, max: 1.4, step: 0.05, value: speed, "aria-label": "Speed" }), shown = h("span", { class: "small faint num" }, `${Number(speed).toFixed(2)}×`);
  pace.oninput = () => { shown.textContent = `${Number(pace.value).toFixed(2)}×`; };
  pace.onchange = () => change({ voice_speed: Number(pace.value) });
  let open = S.voices.find(item => item.id === current)?.pack || "natural";
  const box = h("div", { class: "stack", style: "gap:12px" });
  const draw = () => {
    const pack = S.voice.packs.find(item => item.id === open), job = S.jobs.get(`voice:${open}`), extra = pack.size > 0, busy = job && ["running", "stopped", "failed"].includes(job.state);
    const note = h("div", { class: "row wrap" }, h("div", { class: "grow" }, h("b", {}, pack.level), h("p", { class: "small soft", style: "margin:0" }, `${pack.about}. ${pack.languages}.${extra ? ` ${bytes(pack.size)}.` : ""}`)),
      extra && !pack.ready && !busy && button("Download", { kind: "tiny main", icon: "download", click: async () => { if (await needVoice()) run("voice.pack", { id: pack.id }); } }),
      extra && pack.ready && button("Remove", { kind: "tiny plain", click: async () => { if (await ask(`Remove the ${pack.name} voices`, "Bots with one of these voices speak with a similar natural voice until you download the pack again.", "Remove", "danger")) run("voice.pack", { id: pack.id, on: false }); } }));
    fill(box, note, busy && !pack.ready && jobBar(job), h("div", { class: "voices" }, S.voices.filter(item => item.pack === open).map(item => {
      const listen = iconButton("play", `Listen to ${item.name}`, async event => { event.stopPropagation(); if (extra && !pack.ready || await needVoice()) run("voice.try", { id: item.id, speed: Number(pace.value) }); }, "tiny");
      const take = () => { if (extra && !pack.ready) return toast(`Download the ${pack.name} voices first`); current = item.id; change({ voice: item.id }); draw(); };
      return h("div", { class: `voice ${item.id === current ? "on" : ""}` }, h("button", { type: "button", class: "grow", "aria-pressed": String(item.id === current), onclick: take }, h("b", {}, item.name), h("small", {}, `${item.kind}, ${item.tone}`)), listen);
    })), extra && pack.languages === "English" && h("p", { class: "small faint" }, "In other languages, these bots speak with a similar natural voice."));
  };
  draw();
  const stops = ["voice", "job"].map(kind => on(kind, event => { if (!box.isConnected) return stops.forEach(stop => stop()); if (kind === "voice" || event.job?.key?.startsWith("voice:")) draw(); }));
  return h("div", { class: "stack" }, h("b", {}, "Voice"), h("div", { class: "scale" }, segment(S.voice.packs.map(item => ({ id: item.id, name: item.name })), open, value => { open = value; draw(); }), h("div", { class: "ends small faint" }, h("span", {}, "Robotic"), h("i", {}), h("span", {}, "Realistic"))), box, h("div", { class: "row" }, h("span", { class: "small soft" }, "Speed"), pace, shown));
}

export function reachable() {
  const on = !!(S.settings.keep_running && S.settings.autostart);
  return h("div", { class: "list" }, h("div", { class: "item" }, icon("bell"), h("div", { class: "grow" }, h("b", {}, "Always reachable"), h("p", { class: "small" }, on ? "ATLAS listens in the background, also when its window is closed, and starts with your computer. The model is only loaded when a message comes in." : "Right now your bots only hear messages while the ATLAS window is open. Switch this on, and ATLAS keeps listening in the background and starts with your computer.")), toggle(on, value => set({ keep_running: value, autostart: value }), "Always reachable")));
}
