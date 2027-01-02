import { S, on, api, run, upload, chooseFile, h, fill, icon, button, iconButton, toggle, face, orbit, toast, dialog, ask, menu, clock, bot, someone, homeOf, chatOf, modelFor, go, bytes, energy, cost, set } from "./core.js";
import { markdown, copyText } from "./markdown.js";
import { createBot } from "./profile.js";
import { startCall, callMenu, needVoice } from "./call.js";
import { changesCard } from "./undo.js";
import { isPaper, paperCard } from "./papers.js";
import { pickFolder, sourceChips, tidy } from "./library.js";
import { diffText } from "./code.js";
import { teachDialog } from "./teach.js";
import { placeLine } from "./place.js";
import { addMenu, crewOf } from "./groups.js";

const drafts = new Map();
const playing = new Set();
const opened = new Set();
const unfolded = new Set();
const follower = chat => chat?.next && chat.next !== chat.id ? chatOf(chat.next) : null;

function newest(chat) {
  for (let count = 0; count < 200 && follower(chat); count++) chat = follower(chat);
  return chat;
}

function earlier(chat) {
  const found = [];
  while (found.length < 200) {
    const before = chatOf(chat.from);
    if (!before || before.next !== chat.id || found.includes(before)) break;
    found.push(before);
    chat = before;
  }
  return found;
}

export function chatView(root, kind, identity) {
  const stops = [];
  const list = h("aside", { class: "bots", "aria-label": "Bots and chats" });
  const room = h("section", { class: "room" });
  root.append(list, room);
  let who, chat;
  if (kind === "new") who = someone(identity);
  else if (identity) { chat = chatOf(identity); who = someone(chat?.bot_id); }
  if (!who && !chat) {
    const last = newest(chatOf(S.settings.last_chat));
    if (!identity && last && !last.archived) return go(`/chat/${last.id}`), () => {};
    who = someone(S.settings.last_bot) || S.bots[0];
  }
  stops.push(botList(list, who, chat));
  if (who) {
    set({ last_bot: who.id, last_chat: chat?.id || "" });
    stops.push(conversation(room, who, chat));
  } else {
    fill(room, h("div", { class: "empty grow", style: "justify-content:center" }, icon("chat"), h("h2", {}, "No bots yet"), h("p", {}, "Create your first bot, for example Research, School or Fred."), button("Create a bot", { kind: "main", icon: "plus", click: createBot })));
  }
  return () => stops.forEach(stop => stop?.());
}

function botList(root, current, chat) {
  let archived = false, found = null, timer;
  const search = h("input", { type: "search", placeholder: "Search chats", "aria-label": "Search chats" });
  const body = h("div", { class: "bot-scroll" });
  const old = h("button", { type: "button", class: "nav small", onclick: () => { archived = !archived; draw(); } });
  search.oninput = () => {
    clearTimeout(timer);
    timer = setTimeout(async () => { found = search.value.trim().length > 1 ? new Set(await api("chat.search", { text: search.value })) : null; draw(); }, 180);
  };
  if (current) opened.add(current.id);

  function parts(item) {
    const before = earlier(item);
    if (!before.length || found) return null;
    const open = unfolded.has(before[before.length - 1].id) || before.some(entry => entry.id === chat?.id);
    return h("div", { class: "chat-parts" },
      h("button", { type: "button", class: `small faint row ${open ? "open" : ""}`, "aria-expanded": String(open), onclick: () => { const key = before[before.length - 1].id; unfolded.has(key) ? unfolded.delete(key) : unfolded.add(key); draw(); } }, icon("next"), h("span", {}, `${before.length} earlier part${before.length === 1 ? "" : "s"}`)),
      open && before.map(line));
  }

  function line(item) {
    const working = S.runs.has(item.id);
    const mark = item.kind === "channel" ? "send" : item.kind === "task" ? "tasks" : null;
    const node = h("div", { class: `chat-line ${item.id === chat?.id ? "on" : ""}` },
      h("button", { type: "button", class: "grow row", onclick: () => go(`/chat/${item.id}`), title: item.title }, mark && icon(mark), h("span", { class: "cut grow" }, item.title || "New chat"), !item.memory && !item.guest && h("span", { class: "tag" }, "own memory"), working && (S.runs.get(item.id).place?.kind === "screen" ? h("span", { class: "at-screen", title: "Is using your screen" }, icon("eye")) : h("span", { class: "dot live" }))),
      iconButton("more", "Options", event => chatMenu(event.currentTarget, item, chat), "tiny"));
    return node;
  }

  function draw() {
    const place = body.scrollTop;
    fill(body);
    for (const item of [...S.bots, ...S.groups]) {
      const mine = S.chats.filter(entry => entry.bot_id === item.id && !!entry.archived === archived && (found ? found.has(entry.id) : !follower(entry)));
      if ((found || archived) && !mine.length) continue;
      const open = found || archived || opened.has(item.id);
      const busy = [...S.runs.values()].some(entry => item.members ? mine.some(line => line.id === entry.chat_id) : entry.bot_id === item.id);
      if (item.members && !body.querySelector(".group-head")) body.append(h("h3", { class: "group-head" }, "Groups"));
      body.append(h("div", { class: `bot-group ${open ? "open" : ""}` },
        h("div", { class: `bot-line ${item.id === current?.id ? "on" : ""}` },
          h("button", { type: "button", class: "row grow", "aria-expanded": String(!!open), onclick: () => {
            if (item.id === current?.id) { opened.has(item.id) ? opened.delete(item.id) : opened.add(item.id); draw(); return; }
            opened.add(item.id);
            const next = mine.find(entry => entry.kind !== "task");
            go(next ? `/chat/${next.id}` : `/new/${item.id}`);
          } }, face(item, 32), h("span", { class: "grow cut" }, h("b", {}, item.name), h("small", { class: "cut" }, busy ? "working" : item.members ? crewOf(item).map(entry => entry.name).join(", ") || "No bots yet" : item.bio || `${mine.length} chat${mine.length === 1 ? "" : "s"}`)), busy && h("span", { class: "dot live" })),
          iconButton("plus", `New chat with ${item.name}`, () => go(`/new/${item.id}`), "tiny")),
        open && h("div", { class: "chat-lines" }, mine.length ? mine.slice(0, 80).flatMap(entry => [line(entry), parts(entry)].filter(Boolean)) : h("span", { class: "small faint none" }, archived ? "Nothing archived" : "No chats yet"))));
    }
    if (!body.children.length) body.append(h("p", { class: "small faint none" }, found ? "Nothing found" : archived ? "No archived chats" : "No bots yet"));
    fill(old, icon(archived ? "back" : "archive"), h("span", {}, archived ? "Back to chats" : "Archived chats"));
    body.scrollTop = place;
  }
  root.append(h("div", { class: "bots-head" }, h("h2", { class: "grow" }, "Bots"), iconButton("plus", "Create a bot or a group", event => addMenu(event.currentTarget))), search, body, old);
  draw();
  const stops = [on("chats", draw), on("bots", draw), on("groups", draw), on("place", event => { if (event.moved) draw(); }), on("run", event => { if (event.state === "idle" || event.fresh) draw(); })];
  return () => stops.forEach(stop => stop());
}

function chatMenu(anchor, item, current) {
  menu(anchor, [
    { name: "Rename", icon: "edit", run: () => {
      const input = h("input", { type: "text", value: item.title, maxlength: 80 });
      dialog("Rename chat", input, [{ name: "Cancel", kind: "plain" }, { name: "Rename", kind: "main", run: () => run("chat.update", { chat_id: item.id, title: input.value }) }]);
    } },
    !item.memory && { name: "Notes of this chat", icon: "brain", run: () => go(`${homeOf(item.bot_id)}/brain/${item.id}`) },
    { name: item.archived ? "Move back" : "Archive", icon: "archive", run: async () => { await run("chat.update", { chat_id: item.id, archived: !item.archived }); if (item.id === current?.id && !item.archived) go(`/new/${item.bot_id}`); } },
    "-",
    { name: "Delete", icon: "trash", kind: "danger", run: async () => {
      if (await ask("Delete chat", `"${item.title}" and its messages are deleted for good. ${item.memory ? (item.group ? "What the group saved in its Second Brain stays." : "What the bot saved in its Second Brain stays.") : "The separate Second Brain of this chat is deleted too."}`, "Delete", "danger")) {
        await run("chat.delete", { chat_id: item.id });
        if (item.id === current?.id) go(`/new/${item.bot_id}`);
      }
    } },
  ]);
}

const SHIFTS = [[0, "Until it is done", "The team stops when the work is finished"], [60, "For an hour", "When the work is done, the team looks for the next useful step"], [480, "The whole night, 8 hours", "You get a report at the end"], [-1, "Until I stop them", "The team goes on as long as this computer runs, or until you press Stop"]];

function conversation(root, who, chat) {
  const stops = [], team = !!who.members;
  const wanted = { memory: true, watch: false, thinking: true, effort: who.effort || "medium", model: "", folder: "", shift: 0 };
  const option = key => chat ? (chat[key] ?? wanted[key]) : wanted[key];
  const scroll = h("div", { class: "scroll" });
  const thread = h("div", { class: "thread" });
  const status = h("div", { class: "status" });
  const approvals = h("div", { class: "approvals" });
  const jump = h("button", { type: "button", class: "jump icon", title: "To the newest message", onclick: () => stick(true) }, icon("down"));
  const seen = new Map();
  let header_tools, speed;
  let turn = null, live = null, sticky = true, frame = 0, queued = [], rows = [], asked = null, changing = null, spent = {};
  const notice = h("div", { class: "row small notice", hidden: true });

  async function change(values) {
    if (!chat) { Object.assign(wanted, values); tools(); return true; }
    const next = await run("chat.update", { chat_id: chat.id, ...values });
    if (next) { chat = next; tools(); }
    return next;
  }

  const title = h("span", { class: "cut small soft" });
  const header = h("header", { class: "room-head" },
    h("button", { type: "button", class: "icon to-list", title: "All chats", "aria-label": "All chats", onclick: () => document.querySelector(".bots").classList.toggle("open") }, icon("list")),
    h("button", { type: "button", class: "who row", title: `Open the profile of ${who.name}`, onclick: () => go(homeOf(who.id)) }, face(who, 38), h("span", { class: "grow cut" }, h("b", { class: "cut" }, who.name), title)),
    h("span", { class: "grow" }), h("span", { class: "row", ref: node => { header_tools = node; } }));

  const input = h("textarea", { rows: 1, placeholder: team ? who.team ? "Give the team a goal, or call one by name" : "Message all of them, or call one by name" : `Message ${who.name}`, "aria-label": `Message ${who.name}` });
  const files = h("div", { class: "files" });
  const send = h("button", { type: "button", class: "send", title: "Send", "aria-label": "Send" }, icon("send"));
  const micro = iconButton("mic", "Speak instead of typing", dictate);
  const plus = iconButton("plus", "Add files or images", async () => attach(await chooseFile("", true)));
  const levels = h("div", { class: "levels" }, Array.from({ length: 28 }, () => h("i")));
  const options = h("div", { class: "options" });
  const closed = h("div", { class: "continued row" });
  const composer = h("div", { class: "composer" }, notice, files, h("div", { class: "line" }, plus, input, levels, micro, send), options);
  const key = chat?.id || `new:${who.id}`;
  let attached = drafts.get(key)?.attached || [];
  input.value = drafts.get(key)?.text || "";

  function passed() {
    const latest = chat && newest(chat);
    const over = !!latest && latest.id !== chat.id, guest = !over && chat?.guest;
    composer.hidden = over || !!guest;
    closed.hidden = !over && !guest;
    if (guest) fill(closed, icon("info"), h("span", { class: "grow soft" }, `${who.name} talks with ${guest.name} here. If you want to tell ${guest.name} something, ask ${who.name} in your own chat.`));
    if (over) fill(closed, icon("info"), h("span", { class: "grow soft" }, S.runs.has(latest.id) ? `This part is full. ${who.name} is working in the newest part.` : "This part is full. The conversation goes on in the newest part."), S.runs.has(latest.id) && h("span", { class: "dot live" }), button("Open it", { kind: "tiny main", click: () => go(`/chat/${latest.id}`) }));
  }

  function tools() {
    title.textContent = chat?.title || "New chat";
    fill(header_tools,
      !chat?.guest && h("label", { class: "memory", title: option("memory") ? `Notes are shared with the other chats of ${who.name}` : `${who.name} still saves notes, but only for this chat` }, icon("brain"), h("span", {}, "Memory"), toggle(option("memory"), switchMemory, "Memory")),
      !team && !chat?.guest && iconButton("phone", `Call ${who.name}`, event => callMenu(event.currentTarget, call)),
      chat && iconButton("more", "Options", event => chatMenu(event.currentTarget, chat, chat)));
    const model = modelFor(chat || wanted, who);
    fill(options,
      team ? crewOf(who).map(item => h("button", { type: "button", class: "chip", title: `Only ${item.name} should answer`, onclick: () => callOne(item.name) }, face(item, 18), h("span", { class: "cut" }, item.name))) : [
      h("button", { type: "button", class: "chip", title: model?.online ? `An online model. What ${who.name} reads goes to ${model.by}` : null, onclick: event => pickModel(event.currentTarget) }, icon(model?.online ? "cloud" : "models"), h("span", { class: "cut" }, model?.name || "Choose a model"), model?.online && h("span", { class: "online" }, "Online"), icon("down")),
      h("button", { type: "button", class: "chip", onclick: event => menu(event.currentTarget, S.effort.map(item => ({ name: item.name, about: { low: "Fast answers", medium: "Good for most things", high: "Thinks longer and works through more steps", max: "For the hardest tasks", unlimited: "No limit for steps, thinking or time. Only the model and its context count" }[item.id], on: item.id === option("effort"), run: () => change({ effort: item.id }) }))) }, icon("sliders"), h("span", {}, option("effort") === "unlimited" ? "No limit" : `${S.effort.find(item => item.id === option("effort"))?.name || "Medium"} effort`), icon("down")),
      h("button", { type: "button", class: `chip ${option("thinking") ? "on" : ""}`, "aria-pressed": String(!!option("thinking")), onclick: () => change({ thinking: !option("thinking") }) }, icon("spark"), h("span", {}, option("thinking") ? "Thinking on" : "Thinking off"))],
      team && who.team && h("button", { type: "button", class: `chip ${option("shift") ? "on" : ""}`, title: "How long the team works", onclick: event => menu(event.currentTarget, SHIFTS.map(([value, name, about]) => ({ name, about, on: option("shift") === value, run: () => change({ shift: value }) }))) }, icon("clock"), h("span", {}, option("until") ? `Until ${clock(option("until"))}` : SHIFTS.find(([value]) => value === option("shift"))?.[1] || `For ${option("shift")} minutes`), icon("down")),
      h("button", { type: "button", class: `chip ${option("watch") ? "on" : ""}`, "aria-pressed": String(!!option("watch")), title: option("watch") ? `${who.name} works visibly: folders and files open on your screen and every step can be followed` : `${who.name} takes the quickest way in the background. Switch this on to watch every step on your screen`, onclick: () => change({ watch: !option("watch") }) }, icon("eye"), h("span", {}, option("watch") ? "Showing steps" : "Show steps")),
      h("button", { type: "button", class: `chip ${option("folder") ? "on" : ""}`, title: option("folder") ? `${who.name} works in ${tidy(option("folder"))}` : `Choose a folder for this chat, for example a project. ${who.name} then works in there`, onclick: event => folderMenu(event.currentTarget) }, icon("folder"), h("span", { class: "cut" }, option("folder") ? option("folder").split("/").pop() || "/" : "Folder")),
      !team && h("button", { type: "button", class: "chip", title: `Show ${who.name} a task once, and it remembers the steps`, onclick: () => teachDialog(who.id) }, icon("teach"), h("span", {}, "Teach")),
      chat && h("span", { class: "speed small faint num", ref: node => { speed = node; } }));
  }

  function callOne(name) {
    const rest = input.value.trim();
    input.value = rest ? `${rest}${/^[^\s,]+(?:,| and)?$/.test(rest) && crewOf(who).some(item => rest.startsWith(item.name)) ? ` and ${name}, ` : ` ${name} `}` : `${name}, `;
    grow();
    input.focus();
  }

  async function switchMemory(value) {
    const done = await change({ memory: value });
    if (done && value && chat) {
      const own = (await api("brain.separate", { bot_id: who.id }).catch(() => [])).find(item => item.key === `chat:${chat.brain_id || chat.id}`);
      if (own) dialog("Memory is on again", h("p", { class: "soft" }, `New notes are shared with the other chats of ${who.name} from now on. This chat also has ${own.notes} note${own.notes === 1 ? "" : "s"} of its own from before. Should the other chats see ${own.notes === 1 ? "it" : "them"} too?`), [{ name: "Keep separate", kind: "plain" }, { name: "Share them too", kind: "main", run: async () => { await run("brain.join", { chat_id: chat.id }, "The notes were added"); } }]);
    }
    return done || undefined;
  }

  async function chooseFolder() {
    const folder = await pickFolder(`Where should ${who.name} work?`, "Work in this folder", option("folder"));
    if (folder) change({ folder });
  }

  function folderMenu(anchor) {
    const folder = option("folder");
    if (!folder) return chooseFolder();
    menu(anchor, [{ name: "Choose another folder", icon: "folder", run: chooseFolder }, { name: "Open the folder", icon: "eye", run: () => run("open", { path: folder }) }, "-", { name: "No folder", icon: "close", run: () => change({ folder: "" }) }]);
  }

  function pickModel(anchor) {
    const current = modelFor(chat || wanted, who);
    const entry = item => ({ name: item.name, icon: item.online ? "cloud" : "models", about: [item.vision ? "sees images" : "text only", item.online ? `online, ${item.by}` : item.size ? bytes(item.size) : "external"].join(", "), on: item.id === current?.id, run: () => change({ model: item.id }) });
    const near = S.models.filter(item => !item.online), away = S.models.filter(item => item.online);
    menu(anchor, [...near.map(entry), near.length && away.length && "-", ...away.map(entry), S.models.length && "-", { name: "Get more models", icon: "download", run: () => go("/models") }]);
  }

  async function attach(chosen) {
    for (const file of chosen) {
      const entry = { name: file.name || "picture.png", part: 0 };
      attached.push(entry);
      showFiles();
      try { Object.assign(entry, await upload(file, part => { entry.part = part; showFiles(); }), { done: true, name: entry.name }); }
      catch (error) { attached = attached.filter(item => item !== entry); toast(error.message, "error"); }
      showFiles();
    }
    input.focus();
  }

  function showFiles() {
    fill(files, attached.map(item => h("span", { class: "file" }, item.image ? h("img", { src: `/media?path=${encodeURIComponent(item.path)}`, alt: "" }) : icon("file"), h("span", { class: "cut" }, item.name), !item.done && h("span", { class: "faint num" }, `${Math.round(item.part * 100)}%`), iconButton("close", "Remove", () => { attached = attached.filter(other => other !== item); showFiles(); }, "tiny"))));
    state();
  }

  function grow() {
    input.style.height = "auto";
    input.style.height = `${Math.min(input.scrollHeight, innerHeight * 0.4)}px`;
    state();
  }

  function state() {
    const busy = chat && S.runs.has(chat.id);
    const empty = !input.value.trim() && !attached.length;
    const stopping = busy && empty;
    send.classList.toggle("stopping", !!stopping);
    fill(send, icon(stopping ? "stop" : "send"));
    send.title = stopping ? "Stop" : "Send";
    send.setAttribute("aria-label", send.title);
    send.disabled = empty && !busy || attached.some(item => !item.done);
  }

  async function submit() {
    if (send.disabled) return;
    if (send.classList.contains("stopping")) return run("chat.stop", { chat_id: chat.id });
    const text = input.value, names = attached.map(item => item.path);
    if (!S.models.length) { go("/models"); return toast("Download a model first, then you can start"); }
    let target = chat;
    if (!target) {
      target = await run("chat.new", { bot_id: who.id, ...wanted });
      if (!target) return;
      S.chats.unshift(target);
    }
    if (changing) {
      if (!await rewind(changing)) return;
      settle();
    }
    input.value = "";
    const before = attached;
    attached = [];
    showFiles();
    grow();
    const sent = await run("chat.send", { chat_id: target.id, text, files: names });
    if (!sent) { input.value = text; attached = before; showFiles(); grow(); return; }
    drafts.delete(key);
    if (!chat) go(`/chat/${target.id}`);
    else stick(true);
  }

  async function call(elsewhere) {
    let target = chat;
    if (!target) {
      target = await run("chat.new", { bot_id: who.id, ...wanted });
      if (!target) return;
      S.chats.unshift(target);
      await startCall(target.id, elsewhere);
      return go(`/chat/${target.id}`);
    }
    startCall(target.id, elsewhere);
  }

  let recording = false;
  async function dictate() {
    if (!recording) {
      if (!await needVoice()) return;
      if (await run("dictation.start") === undefined) return;
      recording = true;
      composer.classList.add("recording");
      fill(micro, icon("check"));
      micro.title = "Finish";
      return;
    }
    recording = false;
    composer.classList.remove("recording");
    composer.classList.add("hearing");
    const text = await run("dictation.stop");
    composer.classList.remove("hearing");
    fill(micro, icon("mic"));
    micro.title = "Speak instead of typing";
    if (typeof text === "string" && text) { input.value = `${input.value}${input.value && !input.value.endsWith(" ") ? " " : ""}${text}`; grow(); }
    else toast("Nothing was heard");
    input.focus();
  }

  input.oninput = () => { drafts.set(key, { text: input.value, attached }); grow(); };
  input.onkeydown = event => { if (event.key === "Enter" && !event.shiftKey && !event.isComposing) { event.preventDefault(); submit(); } };
  input.onpaste = event => { const pasted = [...event.clipboardData.files]; if (pasted.length) { event.preventDefault(); attach(pasted); } };
  send.onclick = submit;
  root.ondragover = event => { event.preventDefault(); root.classList.add("drop"); };
  root.ondragleave = event => { if (!root.contains(event.relatedTarget)) root.classList.remove("drop"); };
  root.ondrop = event => { event.preventDefault(); root.classList.remove("drop"); attach([...event.dataTransfer.files]); };
  scroll.onscroll = () => { sticky = scroll.scrollHeight - scroll.scrollTop - scroll.clientHeight < 90; jump.classList.toggle("show", !sticky); };

  function stick(force) {
    if (force) sticky = true;
    if (sticky) scroll.scrollTop = scroll.scrollHeight;
  }

  function open(own, by) {
    const speaker = !own && team && (bot(by) || (by ? { id: by, name: "A former member" } : turn?.speaker)) || who;
    if (!turn || turn.own !== own || turn.speaker.id !== speaker.id) {
      const body = h("div", { class: "body" }, !own && team && h("b", { class: "speaker" }, speaker.name, who.roles?.[speaker.id] && h("small", { class: "faint", title: who.roles[speaker.id] }, who.roles[speaker.id].split(/[:.,;(]/)[0].slice(0, 32))));
      turn = { own, body, speaker, node: h("article", { class: `turn ${own ? "own" : ""}` }, !own && face(speaker, 32), body) };
      thread.append(turn.node);
    }
    return turn;
  }

  function steps(body) {
    const last = body.lastElementChild;
    if (last?.classList.contains("steps")) return last;
    const node = h("details", { class: "steps" }, h("summary", {}, icon("tool"), h("span", { class: "grow cut" }), icon("next")), h("ol"));
    body.append(node);
    return node;
  }

  function step(body, row) {
    const node = steps(body);
    const more = (row.content || "").trim();
    node.querySelector("ol").append(h("li", {}, h("details", {}, h("summary", {}, h("span", { class: row.ok ? "good" : "bad" }, icon(row.ok ? "check" : "close")), h("span", { class: "grow cut" }, row.label || row.name)), row.diff ? diffText(row.diff) : more && h("pre", {}, more.slice(0, 4000)))));
    const total = node.querySelectorAll("ol>li").length;
    const failed = node.querySelectorAll("ol>li>details>summary>.bad").length;
    node.querySelector("summary .grow").textContent = total === 1 ? row.label || row.name : `${total} steps${failed ? `, ${failed} tried again` : ""}, last: ${row.label || row.name}`;
  }

  function media(paths) {
    const shown = paths.filter(path => /\.(png|jpe?g|webp|gif|bmp)$/i.test(path)), films = paths.filter(path => /\.(mp4|webm|mov|m4v)$/i.test(path)), sounds = paths.filter(path => /\.(wav|mp3|ogg|opus|flac|m4a)$/i.test(path));
    const papers = paths.filter(isPaper), others = paths.filter(path => ![...shown, ...films, ...sounds, ...papers].includes(path));
    const source = path => `/media?path=${encodeURIComponent(path)}`;
    return [
      shown.length && h("div", { class: "pictures" }, shown.map(path => h("button", { type: "button", onclick: () => dialog(path.split("/").pop(), h("img", { src: source(path), class: "large", alt: "" }), [{ name: "Show in folder", icon: "folder", kind: "plain", run: () => run("open", { path, folder: true }) }, { name: "Open", run: () => run("open", { path }) }], true) }, h("img", { src: source(path), alt: path.split("/").pop(), onload: () => stick() })))),
      films.map(path => h("video", { src: source(path), controls: true, loop: true, onloadeddata: () => stick() })), sounds.map(path => h("audio", { src: source(path), controls: true })),
      papers.length && h("div", { class: "papers" }, papers.map(path => paperCard(path, () => stick()))),
      others.length && h("div", { class: "files" }, others.map(path => h("button", { type: "button", class: "file", title: path, onclick: event => menu(event.currentTarget, [{ name: "Open", icon: "file", run: () => run("open", { path }) }, { name: "Show in folder", icon: "folder", run: () => run("open", { path, folder: true }) }]) }, icon("file"), h("span", { class: "cut" }, path.split("/").pop())))),
    ];
  }

  function thought(text, seconds) {
    return h("details", { class: "thought" }, h("summary", {}, icon("spark"), h("span", {}, seconds ? `Thought for ${Math.max(1, Math.round(seconds))} s` : "Thoughts"), icon("next")), h("p", {}, text));
  }

  function show(row) {
    if (seen.has(row.id)) {
      const place = seen.get(row.id);
      if (row.role === "assistant" && place) fill(place, markdown(row.content));
      return;
    }
    if (row.role === "note" || row.role === "error") {
      turn = null;
      seen.set(row.id, null);
      thread.append(h("div", { class: `mark ${row.role}` }, icon(row.role === "error" ? "warn" : row.content.startsWith("Call") ? "phone" : "info"), h("span", {}, row.content), row.link && button("Open", { kind: "tiny plain", click: () => go(`/chat/${row.link}`) }), row.brain && button("Look", { kind: "tiny plain", click: () => go(row.brain === "shared" ? "/brain" : `${homeOf(who.id)}/brain`) })));
      return;
    }
    if (row.role === "changes") {
      seen.set(row.id, null);
      const card = changesCard(row);
      stops.push(card.stop);
      open(false, row.who).body.append(card.node);
      return;
    }
    if (row.role === "tool") {
      seen.set(row.id, null);
      const place = open(false, row.who);
      step(place.body, row);
      return;
    }
    if (row.role === "user") {
      queued = queued.filter(item => { if (item.text !== row.content) return true; item.node.remove(); return false; });
      const place = open(true);
      const attachedFiles = (row.files || []).map(item => item.path);
      place.body.append(...[media(attachedFiles), row.content && h("div", { class: "bubble", title: clock(row.created) }, row.content)].flat(3).filter(Boolean));
      asked = row;
      if (direct()) place.body.append(h("div", { class: "acts" }, iconButton("edit", "Change this message and ask again", () => rework(row), "tiny"), iconButton("branch", "Go on from here in a new chat", async () => { const fresh = await run("chat.fork", { chat_id: chat.id, message_id: last(row) }); if (fresh) { S.chats.unshift(fresh); go(`/chat/${fresh.id}`); } }, "tiny")));
      rows.push(row);
      seen.set(row.id, null);
      turn = null;
      spent = { seconds: 0, produced: 0, energy: 0 };
      return;
    }
    const place = open(false, row.who);
    for (const key in spent) spent[key] += row[key] || 0;
    if (row.about) place.body.append(h("div", { class: "about small soft" }, icon("tasks"), `Report: ${row.about}`));
    if (row.think) place.body.append(thought(row.think, row.seconds));
    let text = null;
    if (row.content) {
      text = h("div", { class: `text ${row.cut ? "cut-off" : ""}` }, markdown(row.content));
      place.body.append(text);
    }
    seen.set(row.id, text);
    if (row.files?.length) place.body.append(...media(row.files).flat(3).filter(Boolean));
    if (row.sources?.length) place.body.append(sourceChips(row.sources));
    if (row.content && !row.calls?.length) {
      const reader = iconButton(playing.has(row.id) ? "stop" : "speaker", "Read aloud", async () => { if (playing.has(row.id)) return run("message.quiet"); if (await needVoice()) run("message.read", { message_id: row.id }); }, "tiny");
      reader.dataset.read = row.id;
      const copy = iconButton("copy", "Copy", () => { copyText(row.content); fill(copy, icon("check")); setTimeout(() => fill(copy, icon("copy")), 1400); }, "tiny");
      const question = asked;
      place.body.append(h("div", { class: "acts" }, copy, reader, direct() && question && iconButton("refresh", "Answer again", () => repeat(question), "tiny"), h("span", { class: "small faint", title: facts(row) || null }, clock(row.created))));
    }
    rows.push(row);
  }

  const direct = () => !chat?.kind || chat.kind === "chat" || chat.kind === "group";

  function last(row) {
    const after = rows.slice(rows.indexOf(row) + 1), next = after.findIndex(item => item.role === "user");
    return ((next < 0 ? after : after.slice(0, next)).at(-1) || row).id;
  }

  function facts(row) {
    const price = cost(spent.energy);
    const source = S.models.find(item => item.online && item.name === row.model);
    return spent.produced ? [source ? `${row.model}, online from ${source.by}` : row.model, `${spent.seconds.toFixed(1)} seconds`, `${spent.produced} tokens written`, row.speed && `${row.speed} tokens per second`, spent.energy > 0 && `${energy(spent.energy)}${price && `, ${price}`}`].filter(Boolean).join("\n") : "";
  }

  async function rewind(row) {
    if (S.runs.has(chat.id)) { toast("Stop the bot first", "error"); return null; }
    return await run("chat.rewind", { chat_id: chat.id, message_id: row.id }) || null;
  }

  async function repeat(row) {
    if (rows.filter(item => item.role === "user").at(-1) !== row && !await ask("Answer again", "Everything after this question is removed from the chat. Files that were changed stay as they are.", "Answer again")) return;
    const before = await rewind(row);
    if (before) run("chat.send", { chat_id: chat.id, text: before.text, files: before.files.map(item => item.path) });
  }

  function rework(row) {
    changing = row;
    input.value = row.content;
    attached = (row.files || []).map(item => ({ ...item, done: true, part: 1 }));
    fill(notice, icon("edit"), h("span", { class: "grow" }, "You are changing an earlier message. When you send it, everything after it is removed from this chat."), button("Cancel", { kind: "tiny plain", click: () => { settle(); input.value = ""; attached = []; showFiles(); grow(); } }));
    notice.hidden = false;
    showFiles();
    grow();
    input.focus();
  }

  function settle() {
    changing = null;
    notice.hidden = true;
  }

  function flow() {
    frame = 0;
    if (!live) return;
    if (live.text) {
      if (!live.node) { live.node = h("div", { class: "text writing" }); open(false, S.runs.get(chat.id)?.bot_id).body.append(live.node); }
      fill(live.node, markdown(live.text));
    }
    if (live.think && live.thinkNode) live.thinkNode.textContent = live.think.slice(-260).replace(/\s+/g, " ");
    stick();
  }

  function endLive() {
    live?.node?.remove();
    live = null;
  }

  function indicate(view) {
    if (!view || view.state === "idle" || view.state === "writing" || view.state === "waiting") { fill(status); return; }
    const name = (team && bot(view.bot_id) || who).name, words = view.state === "tool" ? `${name} is ${view.label || "working"}` : view.label ? `${name} is ${view.label}` : `${name} is thinking`;
    let node = status.querySelector(".thinking");
    if (!node) {
      const think = h("span", { class: "faint small cut" });
      node = h("div", { class: "thinking" }, orbit(), h("span", { class: "grow" }, h("span", { class: "words" }), think));
      fill(status, node);
    }
    if (live) live.thinkNode = node.querySelector(".faint");
    if (view.state === "tool" || view.label) node.querySelector(".faint").textContent = "";
    const line = node.querySelector(".words");
    if (line.dataset.text !== words) {
      line.dataset.text = words;
      fill(line, h("span", { class: "swap" }, words), h("span", { class: "dots", "aria-hidden": "true" }, h("i"), h("i"), h("i")));
    }
    stick();
  }

  function asks() {
    fill(approvals, S.approvals.filter(item => item.chat_id === chat?.id).map(item => approvalCard(item)));
    stick();
  }

  function welcome() {
    fill(thread, h("div", { class: "hello" }, face(who, 76), h("h1", {}, who.name), h("p", { class: "soft" }, who.about || who.bio || (team ? `${crewOf(who).map(item => item.name).join(", ")} ${who.team ? "work as a team. Give them a goal, and the first bot hands out the work." : "answer one after another. Start with a name, and only that bot answers."}` : "Ask something or give a task. Files, apps and the browser are all within reach.")),
      h("div", { class: "ideas" }, (team ? [who.team ? "@all what can each of you do for me?" : "What can each of you do for me?", `${crewOf(who)[0]?.name || "Susan"}, what did you find?`, "Give me a summary of yesterday's work"] : S.starters.find(item => item.id === who.starter)?.ideas || ["What can you do for me?", "Tidy up my Downloads folder and tell me your plan first", "Research a topic on the web and write a summary file"]).map(text => h("button", { type: "button", onclick: () => { input.value = text; grow(); input.focus(); } }, text)))));
  }

  const sight = chat && placeLine(chat.id);
  if (sight) stops.push(...sight.stops);
  fill(root, header, scroll, h("div", { class: "foot" }, jump, sight?.node, approvals, closed, composer));
  scroll.append(thread, status);
  passed();
  tools();
  showFiles();
  requestAnimationFrame(grow);

  if (!chat) { welcome(); input.focus(); }
  else {
    const early = [];
    let ready = false;
    const mine = handler => event => { if (event.chat_id !== chat.id) return; ready ? handler(event) : early.push(() => handler(event)); };
    stops.push(
      on("message", mine(event => {
        if (event.message.hidden) return;
        const fresh = !seen.has(event.message.id);
        if (event.message.role === "assistant" && fresh) endLive();
        thread.querySelector(".hello")?.remove();
        show(event.message);
        stick(event.message.role === "user");
      })),
      on("delta", mine(event => {
        live ||= { text: "", think: "" };
        live.text += event.text || "";
        live.think += event.think || "";
        if (!live.thinkNode) live.thinkNode = status.querySelector(".thinking .faint");
        if (!frame) frame = requestAnimationFrame(flow);
      })),
      on("run", mine(event => {
        if (event.state === "thinking" || event.state === "idle") endLive();
        indicate(event);
        state();
        if (event.state === "idle") { queued.forEach(item => item.node.remove()); queued = []; if (speed) speed.textContent = S.engine.speed ? `${S.engine.speed} tokens per second` : ""; }
      })),
      on("queued", mine(event => { const node = h("article", { class: "turn own wait" }, h("div", { class: "body" }, h("div", { class: "bubble" }, event.text), h("small", { class: "faint" }, team ? "Is read after the current step" : `${who.name} reads this after the current step`))); queued.push({ text: event.text, node }); thread.append(node); stick(true); })),
      on("continued", mine(event => {
        drafts.set(event.chat.id, { text: input.value, attached: attached.filter(item => item.done) });
        input.value = "";
        attached = [];
        go(`/chat/${event.chat.id}`);
      })),
      on("approvals", asks),
    );
    const load = () => api("chat.messages", { chat_id: chat.id }).then(result => {
      chat = result.chat || chat;
      if (!result.messages.length && !result.run) welcome();
      result.messages.forEach(show);
      if (result.run) { S.runs.set(chat.id, result.run); state(); sight.show(); if (result.run.live) live = { text: result.run.live.text, think: result.run.live.think }; indicate(result.run); flow(); }
      ready = true;
      early.forEach(work => work());
      asks();
      stick(true);
      setTimeout(() => stick(), 120);
      input.focus();
    }).catch(error => { fill(thread, h("div", { class: "empty" }, icon("warn"), error.message)); });
    stops.push(on("rewound", event => {
      if (event.chat_id !== chat.id) return;
      ready = false;
      early.length = 0;
      seen.clear();
      rows = [];
      turn = asked = null;
      endLive();
      fill(thread);
      load();
    }));
    load();
  }
  stops.push(
    on("mic", event => { if (!recording) return; const bars = levels.children; for (let place = 0; place < bars.length - 1; place++) bars[place].style.height = bars[place + 1].style.height; bars[bars.length - 1].style.height = `${8 + Math.min(1, event.level * 1.6) * 92}%`; }),
    on("aloud", event => { event.playing ? playing.add(event.key) : playing.delete(event.key); const node = root.querySelector(`[data-read="${CSS.escape(event.key)}"]`); if (node) { fill(node, icon(event.playing ? "stop" : "speaker")); node.classList.toggle("on", event.playing); } }),
    on("bots", () => { who = someone(who.id) || who; }), on("groups", () => { who = someone(who.id) || who; if (team) input.placeholder = who.team ? "Give the team a goal, or call one by name" : "Message all of them, or call one by name"; tools(); }),
    on("chats", () => { const next = chat && chatOf(chat.id); if (next) { const before = chat; chat = next; title.textContent = chat.title; passed(); if (!!before.watch !== !!chat.watch || before.shift !== chat.shift || before.until !== chat.until) tools(); } }),
    on("run", passed),
    on("models", tools), on("settings", tools),
    () => { if (recording) run("dictation.stop", { use: false }); drafts.set(key, { text: input.value, attached: attached.filter(item => item.done) }); });
  return () => stops.forEach(stop => stop());
}

export function approvalCard(item, away = false) {
  const answer = value => run("approval.answer", { id: item.id, answer: value });
  const owner = bot(item.bot_id);
  return h("div", { class: `approval ${item.money ? "money" : ""}` }, h("div", { class: "row" }, icon(item.money ? "warn" : "shield"), h("div", { class: "grow" }, h("b", {}, `${item.bot} asks: ${item.group_name}`), h("p", {}, item.summary)), away && face(owner, 30)), item.detail && (item.diff ? diffText(item.detail) : h("pre", {}, item.detail)),
    h("div", { class: "row wrap" }, button("Allow once", { kind: "main tiny", click: () => answer("once") }), !item.money && !item.forced && button("Allow in this chat", { kind: "tiny", click: () => answer("chat") }), !item.money && !item.forced && button("Always allow", { kind: "tiny", click: () => answer("always") }), button("No", { kind: "tiny danger", click: () => answer("deny") }), away && button("Open chat", { kind: "tiny plain", click: () => go(`/chat/${item.chat_id}`) })));
}
