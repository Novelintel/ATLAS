import { S, on, api, run, h, fill, icon, button, iconButton, toggle, segment, face, orbit, toast, dialog, ask, menu, field, clock, chooseFile, upload } from "./core.js";
import { brainView } from "./brain.js";
import { markdown, copyText } from "./markdown.js";

export function labView(root) {
  const box = h("div", { class: "lab" });
  root.append(box);
  let now = null, talk = null, open = null, later;

  function start() {
    talk = null;
    fill(box, h("div", { class: "page" }, h("div", { class: "inner" }, h("div", { class: "head" }, h("div", {}, h("h1", {}, "Lab"), h("p", {}, "A separate room for you, your friends and copies of your bots. The copies have their own Second Brains here and learn from each other. Your own bots stay exactly as they are."))),
      now?.role === "asking" ? h("div", { class: "note" }, orbit(), h("span", { class: "grow" }, "Connected and encrypted. Waiting until the host lets you in."), button("Cancel", { kind: "tiny", click: () => run("lab.leave") })) : h("div", { class: "advices" },
        h("button", { type: "button", class: "advice", onclick: create }, h("b", {}, "Open a lab"), h("p", { class: "soft" }, "You get a code for your friends and decide who comes in.")), h("button", { type: "button", class: "advice", onclick: join }, h("b", {}, "Join a lab"), h("p", { class: "soft" }, "Paste the code a friend gave you."))),
      now?.kept?.bots.length > 0 && h("section", { class: "stack" }, h("div", { class: "row" }, h("h2", { class: "grow" }, `Second Brains from ${now.kept.name}`), button("Delete", { kind: "tiny plain", click: async () => { if (await ask("Delete these Second Brains", "They are removed from this computer. Files you exported stay.", "Delete", "danger")) run("lab.forget"); } })), h("p", { class: "soft" }, "Your last lab has ended. You can export its Second Brains until you open or join another one."),
        h("div", { class: "list" }, now.kept.bots.map(item => h("div", { class: "row line-item", style: "padding:10px 14px" }, look(item, 30), h("div", { class: "grow" }, h("b", {}, item.name), h("div", { class: "small faint" }, `by ${item.by} · ${count(item.notes)}`)), button("Export", { icon: "download", kind: "tiny", click: () => save(item) }))))),
      h("p", { class: "note" }, icon("shield"), "The connection runs directly between your computers and is encrypted from end to end. ATLAS has no server that could help or listen. If a router blocks direct connections, it only works in the same network, over IPv6, through your own VPN or with a forwarded port. Friends see your name and network address."))));
  }

  const look = (item, size) => face({ name: item.name, colour: S.colours.includes(item.colour) ? item.colour : "teal" }, size);
  const count = total => `${total} note${total === 1 ? "" : "s"}`;
  const RIGHTS = [["own", "Add and edit own bots"], ["bots", "Edit the bots of others"], ["brains", "Edit the Second Brains of others"]];

  async function save(item) {
    const result = await run("brain.export", { key: `lab:${item.id}` });
    if (result) toast(`Saved as ${result.path}`, "", { name: "Show", run: () => run("open", { path: result.path, folder: true }) });
    return result;
  }
  const clear = async () => !now?.kept?.bots.length || await ask("Start another lab", `The Second Brains from ${now.kept.name} are removed from this computer when the new lab starts. Export them first if you want to keep them.`, "Continue");

  async function create() {
    if (!await clear()) return;
    const name = h("input", { type: "text", placeholder: "Frog research", maxlength: 40 }), address = h("input", { type: "text", placeholder: "Optional" });
    dialog("Open a lab", [field("Name", name), field("Public address", address, "Only needed for friends outside your network, together with a forwarded port in your router.")], [{ name: "Cancel", kind: "plain" }, { name: "Open", kind: "main", run: async () => await run("lab.create", { name: name.value, address: address.value }) ? undefined : false }]);
  }
  async function join() {
    if (!await clear()) return;
    const code = h("textarea", { rows: 3, class: "mono", placeholder: "atlas-lab-…" });
    dialog("Join a lab", field("Code", code), [{ name: "Cancel", kind: "plain" }, { name: "Join", kind: "main", run: async () => await run("lab.join", { code: code.value }) ? undefined : false }]);
  }
  function add() {
    let source = null, memories = "", file = null;
    const name = h("input", { type: "text", maxlength: 40 }), about = h("input", { type: "text", maxlength: 200 }), persona = h("textarea", { rows: 4, maxlength: 4000, placeholder: "Personality, goals and how it talks" });
    const made = h("div", { class: "stack" }, field("Name", name), field("What is it for?", about, "Optional"), field("Persona", persona, "Optional"));
    const picks = h("div", { class: "tiles" }), notes = h("div", {}), text = h("small", { class: "soft" });
    const explain = () => { text.textContent = memories === "copy" ? "Everyone in the lab can read and export these notes. What the bot knows about you, its tasks and its logs are left out. Look through the rest first." : memories === "file" ? `${file.name}. Everyone in the lab can read and export these notes.` : "It starts without notes and writes its own during the chat."; };
    const choose = async value => {
      if (value === "file") { const [chosen] = await chooseFile(".atlasbrain,.zip"); if (chosen) file = chosen; else return paint(); }
      memories = value;
      explain();
    };
    const paint = () => {
      made.hidden = !!source;
      fill(picks, [...S.bots, null].map(item => h("button", { type: "button", class: `tile ${item === source ? "on" : ""}`, "aria-pressed": String(item === source), onclick: () => { source = item; if (!item && memories === "copy") memories = ""; paint(); } }, item ? face(item, 30) : icon("plus"), h("b", {}, item ? item.name : "New bot"))));
      fill(notes, segment([{ id: "", name: "Empty" }, source && { id: "copy", name: "Copy its notes" }, { id: "file", name: "From a file" }].filter(Boolean), memories, choose));
      explain();
    };
    source = S.bots[0] || null;
    paint();
    dialog("Add a bot", [picks, made, h("div", { class: "field stack", style: "gap:6px" }, h("b", {}, "Second Brain"), notes, text), h("p", { class: "small faint" }, "A copy goes into the lab. Your own bot is never changed. Everyone in the lab sees its name, description, persona and Second Brain. It has no tools and answers on your computer.")], [{ name: "Cancel", kind: "plain" }, { name: "Add", kind: "main", run: async () => {
      let sent = "";
      if (memories === "file") { try { sent = (await upload(file)).name; } catch (error) { toast(error.message, "error"); return false; } }
      return await run("lab.bot", { bot_id: source?.id || "", name: name.value, bio: about.value, persona: persona.value, memories, upload: sent }) ? undefined : false;
    } }]);
  }

  function change(item) {
    let tone = item.colour;
    const name = h("input", { type: "text", maxlength: 40, value: item.name }), about = h("input", { type: "text", maxlength: 200, value: item.bio }), persona = h("textarea", { rows: 7, maxlength: 4000, value: item.persona });
    if (!item.may.edit) for (const node of [name, about, persona]) node.disabled = true;
    const tones = h("div", { class: "tones" }, S.colours.map(entry => h("button", { type: "button", class: entry === tone ? "on" : "", style: `--c:var(--${entry})`, title: entry, "aria-label": `Colour ${entry}`, onclick: event => { tone = entry; for (const other of tones.children) other.classList.toggle("on", other === event.currentTarget); } })));
    dialog(item.may.edit ? "Edit bot" : item.name, [field("Name", name), field("What is it for?", about), item.may.edit && field("Colour", tones), field("Persona", persona), h("p", { class: "small faint" }, item.may.edit ? "This only changes the bot in this lab." : "The host has not allowed you to edit this bot.")], item.may.edit ? [{ name: "Cancel", kind: "plain" }, { name: "Save", kind: "main", run: async () => await run("lab.edit", { id: item.id, name: name.value, bio: about.value, persona: persona.value, colour: tone }) ? undefined : false }] : [{ name: "Close", kind: "plain" }]);
  }

  function rights(values, person) {
    const state = { ...values };
    return RIGHTS.map(([key, name]) => h("div", { class: "row line-item" }, h("span", { class: "grow small" }, name), toggle(state[key], value => { state[key] = value; return run("lab.allow", { rights: state, person }); }, name)));
  }

  async function leave() {
    const host = now.role === "host", filled = now.bots.filter(item => item.notes);
    dialog("Leave the lab", h("p", { class: "soft" }, `${host ? "The lab closes for everyone and its messages are gone." : "The messages are gone for you."}${filled.length ? " Its Second Brains stay on this computer until you open or join another lab." : ""}`), [
      { name: "Cancel", kind: "plain" }, filled.length > 0 && { name: "Export all and leave", run: async () => { for (const item of filled) if (!await save(item)) return false; await run("lab.leave"); } }, { name: "Leave", kind: "danger", run: async () => { await run("lab.leave"); } }].filter(Boolean));
  }

  function room() {
    const thread = h("div", { class: "thread" }), scroll = h("div", { class: "scroll" }, thread), people = h("aside", { class: "lab-side" }), doors = h("div", { class: "approvals" });
    const input = h("textarea", { rows: 1, placeholder: "Message to the lab", "aria-label": "Message to the lab" });
    const send = async () => { const text = input.value.trim(); if (!text) return; input.value = ""; if (!await run("lab.say", { text })) input.value = text; };
    input.onkeydown = event => { if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); send(); } };
    const title = h("b", {}), busy = h("div", { class: "status" });
    const middle = h("section", { class: "room" }, h("header", { class: "room-head" }, icon("lab"), title, h("span", { class: "tag good" }, icon("shield"), "direct and encrypted"), h("span", { class: "grow" }), button("Leave", { kind: "tiny danger", click: leave })), scroll, h("div", { class: "foot" }, doors, h("div", { class: "composer" }, h("div", { class: "line" }, input, h("button", { type: "button", class: "send", onclick: send, title: "Send", "aria-label": "Send" }, icon("send"))))));
    const place = h("section", { class: "lab-brain", hidden: true });
    fill(box, middle, place, people);
    const shut = () => { open?.stop(); open = null; place.hidden = true; middle.hidden = false; fill(place); };
    const show = item => {
      open?.stop();
      const name = h("b", {}, item.name), inner = h("div", { class: "brain-place" });
      fill(place, h("header", { class: "row" }, iconButton("back", "Back to the chat", shut), look(item, 28), name, h("span", { class: "small faint grow cut" }, `Second Brain · by ${item.by}`)), inner);
      middle.hidden = true; place.hidden = false;
      open = { id: item.id, name, notes: item.may.notes, stop: brainView(inner, `lab:${item.id}`, true) };
    };
    const options = (event, item) => menu(event.currentTarget, [
      { name: "Second Brain", icon: "brain", about: item.may.notes ? "Read and edit" : "Read", run: () => show(item) }, { name: item.may.edit ? "Edit bot" : "Persona", icon: item.may.edit ? "edit" : "user", run: () => change(item) }, { name: "Export Second Brain", icon: "download", about: "Save all notes in one file", run: () => save(item) },
      (item.owner === now.me || now.role === "host") && "-", (item.owner === now.me || now.role === "host") && { name: "Remove", icon: "trash", kind: "danger", run: async () => { if (await ask(`Remove ${item.name}`, "The bot and its Second Brain are removed from the lab for everyone. Your own bots are not touched.", "Remove", "danger")) run("lab.drop", { id: item.id }); } }]);
    scroll.append(busy);
    const seen = new Set();
    return () => {
      title.textContent = now.name;
      if (open) {
        const item = now.bots.find(entry => entry.id === open.id);
        if (!item) shut(); else if (item.may.notes !== open.notes) show(item); else open.name.textContent = item.name;
      }
      const near = scroll.scrollHeight - scroll.scrollTop - scroll.clientHeight < 120;
      for (const item of now.messages) if (!seen.has(item.id)) {
        seen.add(item.id);
        const own = item.owner === now.me && !item.bot;
        thread.append(h("article", { class: `turn ${own ? "own" : ""}` }, !own && face({ name: item.name, colour: S.colours.includes(item.colour) ? item.colour : "slate" }, 30), h("div", { class: "body" }, !own && h("small", { class: "soft" }, item.name, item.bot && " · bot", ` · ${clock(item.time)}`), own ? h("div", { class: "bubble" }, item.text) : h("div", { class: "text" }, markdown(item.text)))));
      }
      const working = now.bots.filter(item => now.busy.includes(item.id));
      fill(busy, working.length > 0 && h("div", { class: "thinking" }, orbit(), h("span", { class: "soft" }, `${working.map(item => item.name).join(" and ")} ${working.length > 1 ? "are" : "is"} thinking`)));
      fill(doors, now.waiting.map(item => h("div", { class: "approval" }, h("div", { class: "row" }, icon("user"), h("div", { class: "grow" }, h("b", {}, `${item.name} wants to come in`), h("p", {}, `From ${item.place}. Only let in people you know.`)), button("No", { kind: "tiny danger", click: () => run("lab.accept", { id: item.id, answer: false }) }), button("Let in", { kind: "tiny main", click: () => run("lab.accept", { id: item.id, answer: true }) })))));
      fill(people, now.code && h("section", { class: "stack", style: "gap:8px" }, h("h3", { class: "group-name" }, "Code for friends"), h("code", { class: "code-box mono small" }, now.code), button("Copy code", { icon: "copy", kind: "tiny", click: () => { copyText(now.code); toast("Copied. Send it to your friend in a private message"); } }), h("small", { class: "faint" }, `Port ${now.port}, TCP`)), h("section", {}, h("h3", { class: "group-name" }, "People"), now.people.map(item => h("div", { class: "row line-item" }, face({ name: item.name, colour: "slate" }, 26), h("span", { class: "grow cut" }, item.name, item.id === now.me && " (you)"), item.host && h("span", { class: "tag" }, "host"), now.role === "host" && !item.host && iconButton("shield", `What ${item.name} may do`, () => dialog(`What ${item.name} may do`, [h("p", { class: "soft" }, "Everyone can always chat, read and export the Second Brains."), rights(item.rights, item.id)]), "tiny")))),
        h("section", {}, h("h3", { class: "group-name" }, "Bots"), now.bots.map(item => h("div", { class: "row line-item" }, h("button", { type: "button", class: "lab-bot grow", title: `Second Brain of ${item.name}`, onclick: () => show(item) }, look(item, 28), h("span", { class: "grow cut" }, item.name, h("small", { class: "faint cut" }, `${item.owner === now.me ? "yours" : `by ${item.by}`}${item.away ? ", away" : ""} · ${count(item.notes)}`))), iconButton("more", `Options for ${item.name}`, event => options(event, item), "tiny"))), now.rights.own && button("Add a bot", { icon: "plus", kind: "tiny", click: add }), h("p", { class: "small faint", style: "margin-top:8px" }, "Bots answer when someone says their name. They read all Second Brains here and write their own.")),
        h("section", {}, h("h3", { class: "group-name" }, now.role === "host" ? "Everyone else may" : "You may"), now.role === "host" ? rights(now.defaults, "") : RIGHTS.map(([key, name]) => h("div", { class: "row line-item small soft" }, icon(now.rights[key] ? "check" : "close"), h("span", {}, name)))));
      if (near) scroll.scrollTop = scroll.scrollHeight;
    };
  }

  function show(next) {
    now = next;
    if (now?.role === "host" || now?.role === "guest") { talk ||= room(); talk(); } else { open?.stop(); open = null; start(); }
  }
  api("lab").then(show).catch(error => toast(error.message, "error"));
  const stops = [on("lab", event => show(event.lab)), on("brain", event => { if (event.brain.startsWith("lab:")) { clearTimeout(later); later = setTimeout(() => api("lab").then(show).catch(() => {}), 500); } })];
  return () => { clearTimeout(later); open?.stop(); stops.forEach(stop => stop()); };
}
