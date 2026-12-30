import { S, on, api, run, set, bot, chooseFile, upload, h, fill, face, icon, button, iconButton, toast, dialog, ask, menu, field, ago, when, colour, bytes, compact } from "./core.js";
import { markdown } from "./markdown.js";
import { nebula } from "./nebula.js";
import { mind, build } from "./mind.js";
import { orbs } from "./orbs.js";
import { tree } from "./tree.js";
import { city } from "./city.js";
import { HUES, hues, mix, board, night, related, voyage, settle } from "./sky.js";
import { addSkill, skillTools } from "./skills.js";

export const LOOKS = [["list", "List", "list"], ["graph", "Graph", "graph"], ["nebula", "Nebula", "orbits"], ["mind", "Brain", "mind"], ["orbs", "Orbs", "orbs"], ["tree", "Tree", "tree"], ["city", "City", "city"]];
const TIMES = [[0, "Any time"], [1, "Today"], [7, "7 days"], [30, "30 days"]];

export function brainView(root, key, compactHead = false) {
  let data = { notes: [], sections: [], hues: {}, sizes: {}, words: {}, stamp: "" }, ranked = null, matches = null, chosen = null, drawing = null, timer, open = null, stood = null, side = S.settings.brain_side !== false, over = false, slim = false, ready = false, shown = "";
  let view = LOOKS.some(([id]) => id === S.settings.brain_view) ? S.settings.brain_view : "nebula";
  const none = () => ({ sections: new Set(), days: 0, by: "", picture: false }), makers = { graph, nebula, mind, orbs, tree, city };
  let filter = none();
  const search = h("input", { type: "search", placeholder: "Search every note", "aria-label": "Search the Second Brain" });
  const count = h("span", { class: "small faint num" });
  const stage = h("div", { class: "stage" });
  const reader = h("aside", { class: "reader" });
  const panel = h("aside", { class: "brain-side", "aria-label": "Recently worked on and categories" });
  const chips = h("div", { class: "brain-chips row wrap", hidden: true });
  const fresh = h("button", { type: "button", class: "btn fresh", title: "New note", "aria-label": "New note", onclick: () => edit(null) }, icon("plus"), h("span", {}, "New note"));
  const looks = h("div", { class: "seg looks", role: "group", "aria-label": "Design" }, LOOKS.map(([id, name, mark]) => h("button", { type: "button", title: name, "aria-label": name, "data-look": id, onclick: () => { view = id; set({ brain_view: id }); press(); draw(); } }, icon(mark), h("span", {}, name))));
  const badge = h("b", { class: "badge", hidden: true });
  const sift = h("button", { type: "button", class: "btn sift", onclick: event => filters(event.currentTarget) }, icon("filter"), h("span", {}, "Filter"), badge);
  const hide = iconButton("side", "Show or hide the sidebar", () => { if (slim) over = !over; else { side = !side; set({ brain_side: side }); } shape(); });
  const middle = h("div", { class: "brain-body" }, panel, stage, reader);
  const box = h("div", { class: `brain ${compactHead ? "inside" : ""}` },
    h("div", { class: "brain-bar row" }, hide, h("div", { class: "find" }, icon("search"), search), sift, count, h("span", { class: "grow" }), looks, fresh, iconButton("more", "Backup, import and export", more)), chips, middle);
  root.append(box);
  const watch = new ResizeObserver(() => { const next = box.clientWidth > 0 && box.clientWidth < 760; if (next !== slim) { slim = next; over = false; } shape(); });
  watch.observe(box);
  const total = (one = data.notes.length) => `${one} note${one === 1 ? "" : "s"}`;

  function press() { for (const part of looks.children) { const on = part.dataset.look === view; part.classList.toggle("on", on); part.setAttribute("aria-pressed", String(on)); } }
  function shape() {
    const shown = slim ? over : side;
    box.classList.toggle("slim", slim);
    box.classList.toggle("wide", box.clientWidth > 1120);
    box.classList.toggle("sided", shown);
    panel.inert = !shown;
    hide.setAttribute("aria-pressed", String(shown));
    hide.classList.toggle("on", shown);
  }

  function paint() {
    data.hues = hues(data);
    data.stamp = `${data.notes.map(note => note.id + note.updated).join()}|${data.sections.map(section => data.hues[section].hex).join()}`;
  }
  function measure() {
    data.sizes = {}; data.words = {};
    for (const note of data.notes) {
      note.last = Math.max(note.read || 0, note.updated);
      data.sizes[note.section] = (data.sizes[note.section] || 0) + note.body.length;
      data.words[note.section] = (data.words[note.section] || 0) + (note.body.match(/\S+/g) || []).length;
    }
  }

  async function load(keep = true) {
    const before = new Map(data.notes.map(note => [note.id, note.updated]));
    let next;
    try { next = await api("brain.notes", { key }); } catch (error) { drawing?.stop(); drawing = null; fill(stage, h("div", { class: "empty" }, error.message)); return; }
    data = next;
    measure(); paint();
    fresh.hidden = data.editable === false;
    chosen = keep && chosen ? data.notes.find(note => note.id === chosen.id) || null : null;
    for (const section of filter.sections) if (!data.notes.some(note => note.section === section)) filter.sections.delete(section);
    await look();
    if (!reader.querySelector("form")) read();
    if (ready) drawing?.board.pulse(data.notes.filter(note => before.get(note.id) !== note.updated).map(note => note.id).slice(0, 12));
    ready = true;
  }

  let asked = 0;
  async function look() {
    const text = search.value.trim(), turn = ++asked;
    let found = null;
    if (text) { try { found = await api("brain.search", { key, text }); } catch (error) { toast(error.message, "error"); found = []; } }
    if (turn !== asked) return;
    ranked = found;
    choose();
  }
  search.oninput = () => { clearTimeout(timer); timer = setTimeout(look, 160); };

  const active = () => filter.sections.size + (filter.days ? 1 : 0) + (filter.by ? 1 : 0) + (filter.picture ? 1 : 0);
  const fits = (note, one = filter) => (!one.sections.size || one.sections.has(note.section)) && (!one.days || note.last >= since(one.days)) && (!one.by || (one.by === "user" ? note.by === "user" : one.by === "bots" ? note.by !== "user" : note.writer === one.by && note.by !== "user")) && (!one.picture || !!note.picture);
  function since(days) { const start = new Date(); start.setHours(0, 0, 0, 0); return start / 1000 - (days - 1) * 86400; }

  function choose() {
    const on = active();
    matches = ranked || on ? (ranked ? ranked.map(id => data.notes.find(note => note.id === id)).filter(Boolean) : data.notes).filter(note => fits(note)).map(note => note.id) : null;
    count.textContent = matches ? `${matches.length} of ${total()}` : total();
    badge.hidden = !on; badge.textContent = on;
    sift.classList.toggle("on", on > 0);
    const chip = (text, drop, hex) => h("button", { type: "button", class: "brain-chip", title: "Remove this filter", onclick: () => { drop(); choose(); open?.show(); } }, hex && h("i", { style: `background:${hex}` }), text, icon("close"));
    fill(chips, [...filter.sections].map(section => chip(section, () => filter.sections.delete(section), data.hues[section]?.hex)), filter.days > 0 && chip(TIMES.find(([days]) => days === filter.days)[1], () => { filter.days = 0; }), filter.by && chip(filter.by === "user" ? "Written by you" : filter.by === "bots" ? "Written by a bot" : `Written by ${bot(filter.by)?.name || "a bot"}`, () => { filter.by = ""; }), filter.picture && chip("With a picture", () => { filter.picture = false; }), button("Clear", { kind: "tiny plain", click: () => { filter = none(); choose(); open?.show(); } }));
    chips.hidden = !on;
    draw();
    sidebar();
  }

  function popover(anchor, name, make) {
    if (open) { const same = open.anchor === anchor; open.close(); if (same) return; }
    document.querySelector(".menu")?.remove();
    const node = h("div", { class: "menu brain-pop", role: "dialog", "aria-label": name });
    const close = () => { node.remove(); document.removeEventListener("mousedown", outside, true); document.removeEventListener("keydown", keys, true); open = null; };
    const outside = event => { if (!node.contains(event.target) && !anchor.contains(event.target)) close(); };
    const keys = event => { if (event.key === "Escape") { event.stopPropagation(); close(); anchor.focus?.(); } };
    const show = () => fill(node, make(close));
    show();
    document.body.append(node);
    const place = anchor.getBoundingClientRect(), own = node.getBoundingClientRect();
    node.style.left = `${Math.max(8, Math.min(place.left, innerWidth - own.width - 8))}px`;
    const below = innerHeight - place.bottom - 14;
    if (own.height <= below || below > place.top) { node.style.top = `${place.bottom + 5}px`; node.style.maxHeight = `${below}px`; } else node.style.top = `${Math.max(8, place.top - own.height - 5)}px`;
    document.addEventListener("mousedown", outside, true);
    document.addEventListener("keydown", keys, true);
    open = { anchor, close, show };
  }

  function filters(anchor) {
    popover(anchor, "Filter notes", () => {
      const change = values => { Object.assign(filter, values); choose(); open.show(); };
      const pill = (name, on, click, extra) => h("button", { type: "button", class: `pill ${on ? "on" : ""}`, "aria-pressed": String(on), onclick: click }, extra, name);
      const used = data.sections.filter(section => data.notes.some(note => note.section === section));
      const writers = [...new Set(data.notes.filter(note => note.by !== "user" && note.writer).map(note => note.writer))].filter(id => bot(id));
      const amount = values => data.notes.filter(note => fits(note, { ...filter, ...values })).length;
      return [
        h("h4", {}, "Category"), h("div", { class: "row wrap" }, used.length ? used.map(section => pill(section, filter.sections.has(section), () => { filter.sections.has(section) ? filter.sections.delete(section) : filter.sections.add(section); change({}); }, h("i", { style: `background:${data.hues[section].hex}` }))) : h("span", { class: "small faint" }, "There are no notes yet")),
        h("h4", {}, "Read or edited"), h("div", { class: "row wrap" }, TIMES.map(([days, name]) => pill(name, filter.days === days, () => change({ days })))),
        !data.lab && [h("h4", {}, "Written by"), h("div", { class: "row wrap" }, pill("Anyone", !filter.by, () => change({ by: "" })), pill("You", filter.by === "user", () => change({ by: "user" })), writers.length > 1 ? writers.map(id => pill(bot(id).name, filter.by === id, () => change({ by: id }), face(bot(id), 16))) : pill(bot(writers[0] || key.replace("bot:", ""))?.name || "Bots", filter.by === "bots", () => change({ by: "bots" })))],
        h("h4", {}, "More"), h("div", { class: "row wrap" }, pill("With a picture", filter.picture, () => change({ picture: !filter.picture }), icon("image"))),
        h("div", { class: "row foot-row" }, h("span", { class: "small faint grow" }, `${amount({})} of ${total()}`), button("Clear", { kind: "tiny plain", disabled: !active(), click: () => change(none()) }), button("Done", { kind: "tiny main", click: () => open.close() })),
      ];
    });
  }

  function recolour(anchor, section) {
    const low = section.toLowerCase(), now = (S.settings.brain_colours || {})[low];
    const save = async name => { const next = { ...(S.settings.brain_colours || {}) }; if (name) next[low] = name; else delete next[low]; open?.close(); S.settings.brain_colours = next; paint(); choose(); if (chosen) read(); await set({ brain_colours: next }); };
    popover(anchor, `Colour of ${section}`, () => [h("h4", {}, section), h("div", { class: "swatches" }, Object.entries(HUES).map(([name, shades]) => h("button", { type: "button", title: name, "aria-label": name, class: data.hues[section].name === name ? "on" : "", style: `--c:${shades[night() ? 0 : 1]}`, onclick: () => save(name) }))), h("div", { class: "row foot-row" }, h("span", { class: "grow" }), button("Usual colour", { kind: "tiny plain", disabled: !now, click: () => save("") }))]);
  }

  function sidebar() {
    const kept = panel.scrollTop, wanted = matches && new Set(matches), shared = key === "shared" || key.startsWith("group:") || data.lab;
    const lately = data.notes.filter(note => !wanted || wanted.has(note.id)).sort((one, two) => two.last - one.last).slice(0, 40);
    const used = data.sections.filter(section => data.words[section] !== undefined).sort((one, two) => data.words[two] - data.words[one] || one.localeCompare(two)), most = data.words[used[0]] || 1;
    const line = note => {
      const seen = (note.read || 0) > note.updated, added = !seen && note.updated - note.created < 2, who = seen ? note.reader : note.by === "user" ? "" : note.writer, one = shared && who ? bot(who) : null, by = seen ? "" : note.by === "user" ? " by you" : data.lab && note.by ? ` by ${note.by}` : "";
      return h("button", { type: "button", class: `late ${note.id === chosen?.id ? "on" : ""}`, title: note.title, onclick: () => { pick(note); if (slim) { over = false; shape(); } } }, h("i", { style: `background:${data.hues[note.section].hex}` }), h("span", { class: "cut" }, note.title), h("small", { class: "faint cut" }, icon(seen ? "eye" : added ? "plus" : "edit"), `${seen ? "Read" : added ? "Added" : "Edited"}${one ? ` by ${one.name}` : by}, ${ago(note.last)}`), one && face(one, 20));
    };
    fill(panel,
      h("section", { class: "lately" }, h("h3", {}, "Recently worked on"), lately.length ? lately.map(line) : h("p", { class: "small faint" }, matches ? "Nothing found" : "Notes that are read or edited show up here")),
      h("section", { class: "kinds" }, h("h3", {}, "Categories", h("small", { class: "faint" }, "most text first")), used.length ? used.map(section => h("div", { class: `kind ${filter.sections.has(section) ? "on" : ""}`, style: `--c:${data.hues[section].hex}` },
        h("button", { type: "button", class: "drop", title: "Change the colour", "aria-label": `Change the colour of ${section}`, onclick: event => recolour(event.currentTarget, section) }, h("i")),
        h("button", { type: "button", class: "name", "aria-pressed": String(filter.sections.has(section)), title: filter.sections.has(section) ? "Show every category again" : `Show only ${section}`, onclick: () => { filter.sections.has(section) ? filter.sections.delete(section) : filter.sections.add(section); choose(); } }, h("span", { class: "cut" }, section), h("small", { class: "faint num" }, `${compact(data.words[section])} word${data.words[section] === 1 ? "" : "s"}`), h("em", {}, h("b", { style: `width:${Math.max(2, data.words[section] / most * 100)}%` }))))) : h("p", { class: "small faint" }, "There are no notes yet")));
    panel.scrollTop = kept;
  }

  function draw() {
    const old = stage.querySelector(".note-list:not(.leaving)"), move = stood !== view && !document.documentElement.classList.contains("still"), place = name => LOOKS.findIndex(([id]) => id === name), way = stood && place(view) < place(stood) ? -1 : 1;
    stood = view;
    if (view === "list") {
      const flight = move && drawing ? voyage({ way, time: 1.5, to: new Map() }) : null;
      flight ? drawing.board.leave(flight) : drawing?.stop();
      drawing = null;
      const kept = old?.scrollTop || 0, rest = [], shown = matches ? matches.map(id => data.notes.find(note => note.id === id)).filter(Boolean) : data.notes;
      let made = 0;
      const list = h("div", { class: "note-list" }, !shown.length && h("div", { class: "empty" }, icon("brain"), matches ? "Nothing found" : "Nothing here yet"), data.sections.map((section, order) => {
        const mine = shown.filter(note => note.section === section);
        if (!mine.length) return false;
        const box = h("section", { style: `--wait:${(flight ? 450 : 0) + Math.min(order, 9) * 55}ms` }, h("h3", {}, h("span", { class: "dot", style: `background:${data.hues[section].hex}` }), section, h("span", { class: "faint num" }, ` ${mine.length}`)));
        for (const note of mine) move && ++made > 40 ? rest.push([box, note]) : box.append(strip(note));
        return box;
      }));
      settle(stage, list);
      list.scrollTop = kept;
      if (flight) for (const [id, spot] of seats(list)) flight.to.set(id, spot);
      list.classList.toggle("arriving", move);
      const more = () => { if (!list.isConnected) return; for (const [box, note] of rest.splice(0, 25)) box.append(strip(note)); if (rest.length) setTimeout(more, 30); };
      if (rest.length) setTimeout(more, flight ? 1500 : 500);
      return;
    }
    if (drawing?.kind !== view) {
      const flight = move ? voyage(drawing || old ? { way } : { way, start: 0.3 }) : null;
      if (flight && old) {
        for (const [id, spot] of seats(old)) flight.from.set(id, spot);
        old.classList.add("leaving");
        setTimeout(() => old.remove(), 340);
      }
      flight && drawing ? drawing.board.leave(flight) : drawing?.stop();
      drawing = makers[view](stage, pick, () => data.name || "");
      if (flight) drawing.board.enter(flight);
    }
    drawing.set(data, matches && new Set(matches), chosen);
    stage.querySelector(".empty")?.remove();
    if (!data.notes.length && view !== "nebula") stage.append(h("div", { class: `empty ${view === "mind" ? "low" : ""}` }, view !== "mind" && icon("brain"), "Nothing here yet"));
    else if (matches && !matches.length) stage.append(h("div", { class: "empty low" }, "Nothing found"));
  }

  function seats(list) {
    const frame = stage.getBoundingClientRect(), found = new Map();
    for (const row of list.querySelectorAll("[data-note]")) {
      const box = row.getBoundingClientRect(), y = (box.top - frame.top + box.height / 2) / frame.height;
      if (y > 0 && y < 1) found.set(row.dataset.note, [(box.left - frame.left + 5) / frame.width, y]);
    }
    return found;
  }

  const strip = note => h("button", { type: "button", class: `note-line ${note.id === chosen?.id ? "on" : ""}`, "data-note": note.id, onclick: () => pick(note) }, h("b", { class: "cut" }, shot(note) && h("img", { class: "note-thumb", src: shot(note), alt: "" }), note.title), h("span", { class: "small soft cut" }, note.body.slice(0, 600).replace(/\s+/g, " ").slice(0, 140)), h("small", { class: "faint" }, ago(note.updated)));

  function pick(note) {
    chosen = note;
    read();
    if (view === "list") draw(); else drawing.set(data, matches && new Set(matches), chosen);
    sidebar();
  }

  function read() {
    box.classList.toggle("reading", !!chosen);
    if (!chosen) return fill(reader);
    const kept = shown === chosen.id ? reader.scrollTop : 0;
    shown = chosen.id;
    fill(reader, h("header", { class: "row" }, h("span", { class: "tag tinted", style: `--c:${data.hues[chosen.section]?.hex || "var(--soft)"}` }, h("i"), chosen.section), h("span", { class: "grow" }), data.editable !== false && iconButton("edit", "Edit", () => edit(chosen)), data.editable !== false && iconButton("trash", "Delete", async () => { if (await ask("Delete note", `"${chosen.title}" is removed from this Second Brain.`, "Delete", "danger")) { await run("brain.delete", { key, id: chosen.id }); chosen = null; load(); } }), iconButton("close", "Close", () => pick(null))),
      h("h2", {}, chosen.title), h("small", { class: "faint" }, `Changed ${when(chosen.updated)}${chosen.by === "user" ? " by you" : data.lab && chosen.by ? ` by ${chosen.by}` : ""}${chosen.read ? `. Read ${ago(chosen.read)}${(key === "shared" || key.startsWith("group:")) && bot(chosen.reader) ? ` by ${bot(chosen.reader).name}` : ""}` : ""}`), shot(chosen) && h("img", { class: "note-picture", src: shot(chosen), alt: chosen.title }), !data.lab && chosen.section === "Skills" && skillTools(key, chosen, load), h("div", { class: "text" }, markdown(chosen.body)));
    reader.scrollTop = kept;
  }

  const shot = note => note?.picture ? `/media?path=${encodeURIComponent(note.picture)}` : "";

  function edit(note) {
    box.classList.add("reading");
    const title = h("input", { type: "text", value: note?.title || "", maxlength: 120 });
    const other = h("input", { type: "text", maxlength: 40, placeholder: "Name of your category, for example Recipes", "aria-label": "Name of your category", hidden: true });
    const section = h("select", { onchange: () => { other.hidden = section.value !== ""; if (!other.hidden) other.focus(); } }, data.sections.map(name => h("option", { value: name, selected: name === (note?.section || "Knowledge") }, name)), h("option", { value: "" }, "Other, choose your own name"));
    const body = h("textarea", { rows: 16, class: "mono" });
    body.value = note?.body || "";
    let file = null, plain = false;
    const picture = h("div", { class: "row wrap" });
    const show = () => {
      const source = file ? URL.createObjectURL(file) : plain ? "" : shot(note);
      fill(picture, source && h("img", { class: "note-picture small-picture", src: source, alt: "" }), button(source ? "Replace" : "Add a picture", { icon: "image", kind: "tiny", click: async () => { const [chosen] = await chooseFile("image/*"); if (chosen) { file = chosen; plain = false; if (!note && section.value === "Knowledge" && data.sections.includes("Pictures")) section.value = "Pictures"; show(); } } }), source && button("Remove", { kind: "tiny plain", click: () => { file = null; plain = true; show(); } }));
    };
    show();
    fill(reader, h("form", { class: "stack", onsubmit: async event => {
      event.preventDefault();
      if (!section.value && !other.value.trim()) return other.focus();
      let sent = "";
      if (file) { try { sent = (await upload(file)).name; } catch (error) { toast(error.message, "error"); return; } }
      const id = await run("brain.save", { upload: sent, plain, key, id: note?.id, title: title.value, section: section.value || other.value.trim(), body: body.value });
      if (!id) return;
      fill(reader);
      chosen = { id };
      await load();
    } }, h("h2", {}, note ? "Edit note" : "New note"), field("Title", title), field("Category", h("span", { class: "stack", style: "gap:8px" }, section, other)), h("div", { class: "field" }, h("span", {}, "Picture"), picture), field("Text", body, "Bots read plain text. Markdown is fine too. With a picture, write what it shows, so that the bot finds it again."), h("div", { class: "row" }, h("button", { class: "btn main", type: "submit" }, "Save"), button("Cancel", { kind: "plain", click: read }))));
    title.focus();
  }

  function more(event) {
    menu(event.currentTarget, [
      { name: "Export", icon: "download", about: "Save all notes in one file", run: async () => { const result = await run("brain.export", { key }); if (result) toast(`Saved as ${result.path}`, "", { name: "Show", run: () => run("open", { path: result.path, folder: true }) }); } },
      data.editable !== false && { name: "Import", icon: "upload", about: "Add notes from a file", run: bring },
      !data.lab && { name: "Add a skill", icon: "bolt", about: "Ready-made instructions from GitHub or a file", run: () => addSkill(key, load) },
      ...(data.lab ? [] : [
      { name: "Backup now", icon: "archive", run: () => run("brain.backup", { key }, "Backup saved") },
      { name: "Restore a backup", icon: "refresh", run: restore }, "-",
      { name: "Open folder", icon: "folder", run: () => run("open", { path: data.folder }) }]),
    ]);
  }

  async function bring() {
    const [file] = await chooseFile(".atlasbrain,.zip");
    if (!file) return;
    let replace = false;
    const handle = dialog("Import notes", [h("p", { class: "soft" }, `Add the notes from ${file.name} to this Second Brain, or replace everything with them.${data.lab ? " Everyone in the lab can read them." : " A backup is made before replacing."}`)], [
      { name: "Cancel", kind: "plain" }, { name: "Replace all", kind: "danger", run: () => { replace = true; go(); } }, { name: "Add", kind: "main", run: () => go() }]);
    async function go() {
      try { const sent = await upload(file); const total = await api("brain.import", { key, upload: sent.name, replace }); toast(`${total} notes imported`); load(false); } catch (error) { toast(error.message, "error"); }
    }
    return handle;
  }

  async function restore() {
    const saved = await run("brain.backups", { key });
    if (!saved) return;
    const handle = dialog("Restore a backup", saved.length ? h("div", { class: "list" }, saved.map(item => h("button", { type: "button", class: "item", onclick: async () => { handle.close(); if (await ask("Restore backup", `All notes are replaced with the state from ${when(item.time)}. The current state is backed up first.`, "Restore")) { await run("brain.restore", { key, name: item.name }, "Restored"); load(false); } } }, icon("clock"), h("span", { class: "grow" }, when(item.time)), h("span", { class: "small faint" }, bytes(item.size))))) : h("p", { class: "soft" }, "There are no backups yet. ATLAS makes one every day."));
  }

  load();
  press();
  shape();
  const early = setTimeout(build, 2400);
  let later, tints = JSON.stringify(S.settings.brain_colours || {});
  const again = setInterval(sidebar, 60000);
  const stops = [
    on("brain", event => { if (event.brain === key) { clearTimeout(later); later = setTimeout(load, 250); } }),
    on("brain_read", event => {
      if (event.brain !== key) return;
      for (const note of data.notes) if (event.notes.includes(note.id)) { note.read = event.time; note.reader = event.reader; note.last = Math.max(note.read, note.updated); }
      choose();
      drawing?.board.pulse(event.notes);
    }),
    on("settings", () => { const next = JSON.stringify(S.settings.brain_colours || {}); if (next !== tints) { tints = next; paint(); choose(); } }),
    on("theme", () => { drawing?.stop(); drawing = null; paint(); draw(); sidebar(); })];
  return () => { drawing?.stop(); open?.close(); watch.disconnect(); clearInterval(again); clearTimeout(later); clearTimeout(early); clearTimeout(timer); stops.forEach(stop => stop()); };
}

function graph(stage, pick) {
  let nodes = [], links = [], matches = null, chosen = null, heat = 1, panX = 0, panY = 0, stamp = "";
  const self = board(stage, "graph", {
    pick(note) { pick(note); }, drop() { nodes.forEach(node => { node.held = false; }); },
    drag(board, x, y, spot) { const node = spot && nodes.find(entry => spot.note && entry.note === spot.note); if (node) { node.x += x / board.zoom; node.y += y / board.zoom; node.held = true; heat = Math.max(heat, 0.35); } else { panX += x; panY += y; } },
    draw(board) {
      const { pen, tones, wide, high } = board;
      if (heat > 0.01) {
        for (let round = 0; round < (heat > 0.6 ? 3 : 1); round++) step();
        heat *= 0.985;
      }
      const { shown } = board;
      for (const node of nodes) { node.at = [wide / 2 + panX + node.x * board.zoom, high / 2 + panY + node.y * board.zoom]; node.light = node.note ? board.fly(node.note.id, node.at, node.tone) : (board.warp(node.at), shown); }
      board.comets();
      pen.lineWidth = 1;
      const lit = board.hover?.id || chosen?.id;
      pen.globalAlpha = shown;
      if (shown > 0.01) for (const link of links) {
        const strong = lit && (link.a.note?.id === lit || link.b.note?.id === lit);
        pen.strokeStyle = strong ? mix(tones.accent, 0.8) : mix(tones.line, matches ? 0.35 : link.soft ? 0.65 : 1);
        pen.beginPath(); pen.moveTo(...link.a.at); pen.lineTo(...link.b.at); pen.stroke();
      }
      for (const node of nodes) {
        if (node.light < 0.01) continue;
        pen.globalAlpha = node.light;
        const [x, y] = node.at, hit = !matches || !node.note || matches.has(node.note.id), active = node.note && (chosen?.id === node.note.id || board.hover === node.note);
        const size = node.size * Math.sqrt(board.zoom) * (active ? 1.35 : 1);
        pen.fillStyle = mix(node.tone, hit ? 1 : 0.22);
        pen.beginPath(); pen.arc(x, y, size, 0, 7); pen.fill();
        if (active || matches && hit && node.note) { pen.strokeStyle = mix(tones.accent, 1); pen.lineWidth = 1.5; pen.beginPath(); pen.arc(x, y, size + 3.5, 0, 7); pen.stroke(); }
        if (!node.note || board.zoom > 1.35 && hit || nodes.length < 40 && hit) { pen.globalAlpha = Math.min(node.light, board.named); pen.fillStyle = mix(node.note ? tones.soft : tones.text, hit ? 0.95 : 0.3); pen.font = `${node.note ? "11px" : "600 12.5px"} ${colour("sans") || "sans-serif"}`; pen.textAlign = "center"; const text = node.note ? node.note.title : node.section; pen.fillText(text.length > 28 ? `${text.slice(0, 27)}…` : text, x, y + size + 13); }
        if (node.note && hit) board.spots.push({ x, y, r: size, note: node.note });
      }
      pen.globalAlpha = 1;
    },
  });
  function step() {
    for (let one = 0; one < nodes.length; one++) for (let two = one + 1; two < nodes.length; two++) {
      const a = nodes[one], b = nodes[two];
      let x = b.x - a.x, y = b.y - a.y, gap = x * x + y * y;
      if (gap > 90000) continue;
      if (gap < 1) { x = Math.random() - 0.5; y = Math.random() - 0.5; gap = 1; }
      const force = (a.note && b.note ? 900 : 2600) / gap * heat;
      const far = Math.sqrt(gap);
      a.vx -= x / far * force; a.vy -= y / far * force; b.vx += x / far * force; b.vy += y / far * force;
    }
    for (const link of links) {
      const x = link.b.x - link.a.x, y = link.b.y - link.a.y, far = Math.hypot(x, y) || 1, force = (far - (link.soft ? 95 : 70)) * (link.soft ? 0.012 : 0.05) * heat;
      link.a.vx += x / far * force; link.a.vy += y / far * force; link.b.vx -= x / far * force; link.b.vy -= y / far * force;
    }
    for (const node of nodes) {
      node.vx -= node.x * 0.006 * heat; node.vy -= node.y * 0.009 * heat;
      if (!node.held) { node.x += Math.max(-14, Math.min(14, node.vx)); node.y += Math.max(-14, Math.min(14, node.vy)); }
      node.vx *= 0.8; node.vy *= 0.8;
    }
  }
  return { kind: "graph", board: self, stop: () => { self.live = false; }, set(data, found, note) {
    matches = found; chosen = note;
    const next = data.stamp;
    if (next === stamp) return;
    stamp = next;
    const old = new Map(nodes.map(node => [node.note?.id || node.section, node]));
    const sections = data.sections.filter(section => data.notes.some(entry => entry.section === section));
    const make = (id, values, angle, far) => ({ x: old.get(id)?.x ?? Math.cos(angle) * far, y: old.get(id)?.y ?? Math.sin(angle) * far, vx: 0, vy: 0, ...values });
    const hubs = new Map(sections.map((section, place) => [section, make(section, { section, size: 9, tone: data.hues[section].rgb }, place / sections.length * 6.28, 150)]));
    const items = data.notes.slice(0, 320).map((entry, place) => make(entry.id, { note: entry, size: 4 + Math.min(4, entry.body.length / 700), tone: hubs.get(entry.section)?.tone || [128, 128, 128] }, place * 2.4, 190 + place % 60));
    nodes = [...hubs.values(), ...items];
    links = items.filter(item => hubs.has(item.note.section)).map(item => ({ a: hubs.get(item.note.section), b: item }));
    links.push(...related(data.notes.slice(0, 320)).map(([one, two]) => ({ a: items[one], b: items[two], soft: true })));
    heat = 1;
  } };
}
