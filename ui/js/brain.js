import { S, on, api, run, set, chooseFile, upload, h, fill, icon, button, iconButton, segment, toast, dialog, ask, menu, field, ago, when, colour, bytes } from "./core.js";
import { markdown } from "./markdown.js";
import { nebula } from "./nebula.js";
import { TONES, mix, board, related } from "./sky.js";
import { addSkill, skillTools } from "./skills.js";

export function brainView(root, key, compactHead = false) {
  let data = { notes: [], sections: [] }, matches = null, chosen = null, drawing = null, view = S.settings.brain_view || "nebula", timer;
  const search = h("input", { type: "search", placeholder: "Search every note", "aria-label": "Search the Second Brain" });
  const count = h("span", { class: "small faint num" });
  const stage = h("div", { class: "stage" });
  const reader = h("aside", { class: "reader" });
  const fresh = button("New note", { icon: "plus", click: () => edit(null) });
  const box = h("div", { class: `brain ${compactHead ? "inside" : ""}` },
    h("div", { class: "brain-bar row" }, h("div", { class: "find" }, icon("search"), search), count, h("span", { class: "grow" }), segment([{ id: "list", name: "List", icon: "list" }, { id: "graph", name: "Graph", icon: "graph" }, { id: "nebula", name: "Nebula", icon: "orbits" }], view, value => { view = value; set({ brain_view: value }); draw(); }), fresh, iconButton("more", "Backup, import and export", more)),
    h("div", { class: "brain-body" }, stage, reader));
  root.append(box);

  async function load(keep = true) {
    try { data = await api("brain.notes", { key }); } catch (error) { fill(stage, h("div", { class: "empty" }, error.message)); return; }
    fresh.hidden = data.editable === false;
    chosen = keep && chosen ? data.notes.find(note => note.id === chosen.id) || null : null;
    count.textContent = `${data.notes.length} note${data.notes.length === 1 ? "" : "s"}`;
    if (search.value.trim()) await look(); else draw();
    if (!reader.querySelector("form")) read();
  }

  async function look() {
    const text = search.value.trim();
    matches = text ? await api("brain.search", { key, text }) : null;
    if (matches) count.textContent = `${matches.length} found`;
    else count.textContent = `${data.notes.length} note${data.notes.length === 1 ? "" : "s"}`;
    draw();
  }
  search.oninput = () => { clearTimeout(timer); timer = setTimeout(look, 160); };

  function draw() {
    if (view === "list") {
      drawing?.stop(); drawing = null;
      const shown = matches ? matches.map(id => data.notes.find(note => note.id === id)).filter(Boolean) : data.notes;
      fill(stage, h("div", { class: "note-list" }, !shown.length && h("div", { class: "empty" }, icon("brain"), matches ? "Nothing found" : "Nothing here yet"), data.sections.map(section => {
        const mine = shown.filter(note => note.section === section);
        return mine.length > 0 && h("section", {}, h("h3", {}, h("span", { class: "dot", style: `background:var(--${TONES[data.sections.indexOf(section) % 8]})` }), section, h("span", { class: "faint num" }, ` ${mine.length}`)), mine.map(note => h("button", { type: "button", class: `note-line ${note.id === chosen?.id ? "on" : ""}`, onclick: () => pick(note) }, h("b", { class: "cut" }, shot(note) && h("img", { class: "note-thumb", src: shot(note), alt: "" }), note.title), h("span", { class: "small soft cut" }, note.body.replace(/\s+/g, " ").slice(0, 140)), h("small", { class: "faint" }, ago(note.updated)))));
      })));
      return;
    }
    if (drawing?.kind !== view) { drawing?.stop(); drawing = (view === "nebula" ? nebula : graph)(stage, pick, () => data.name || ""); }
    drawing.set(data, matches && new Set(matches), chosen);
    stage.querySelector(".empty")?.remove();
    if (view === "graph" && !data.notes.length) stage.append(h("div", { class: "empty" }, icon("brain"), "Nothing here yet"));
  }

  function pick(note) {
    chosen = note;
    read();
    if (view === "list") draw(); else drawing.set(data, matches && new Set(matches), chosen);
  }

  function read() {
    box.classList.toggle("reading", !!chosen);
    if (!chosen) return fill(reader);
    fill(reader, h("header", { class: "row" }, h("span", { class: "tag" }, chosen.section), h("span", { class: "grow" }), data.editable !== false && iconButton("edit", "Edit", () => edit(chosen)), data.editable !== false && iconButton("trash", "Delete", async () => { if (await ask("Delete note", `"${chosen.title}" is removed from this Second Brain.`, "Delete", "danger")) { await run("brain.delete", { key, id: chosen.id }); chosen = null; load(); } }), iconButton("close", "Close", () => pick(null))),
      h("h2", {}, chosen.title), h("small", { class: "faint" }, `Changed ${when(chosen.updated)}${chosen.by === "user" ? " by you" : data.lab && chosen.by ? ` by ${chosen.by}` : ""}`), shot(chosen) && h("img", { class: "note-picture", src: shot(chosen), alt: chosen.title }), !data.lab && chosen.section === "Skills" && skillTools(key, chosen, load), h("div", { class: "text" }, markdown(chosen.body)));
  }

  const shot = note => note?.picture ? `/media?path=${encodeURIComponent(note.picture)}` : "";

  function edit(note) {
    box.classList.add("reading");
    const title = h("input", { type: "text", value: note?.title || "", maxlength: 120 });
    const other = h("input", { type: "text", maxlength: 40, placeholder: "Name of your section, for example Recipes", "aria-label": "Name of your section", hidden: true });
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
    } }, h("h2", {}, note ? "Edit note" : "New note"), field("Title", title), field("Section", h("span", { class: "stack", style: "gap:8px" }, section, other)), h("div", { class: "field" }, h("span", {}, "Picture"), picture), field("Text", body, "Bots read plain text. Markdown is fine too. With a picture, write what it shows, so that the bot finds it again."), h("div", { class: "row" }, h("button", { class: "btn main", type: "submit" }, "Save"), button("Cancel", { kind: "plain", click: read }))));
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
  let later;
  const stops = [on("brain", event => { if (event.brain === key) { clearTimeout(later); later = setTimeout(load, 250); } }), on("theme", () => { drawing?.stop(); drawing = null; draw(); })];
  return () => { drawing?.stop(); stops.forEach(stop => stop()); };
}

function graph(stage, pick) {
  let nodes = [], links = [], matches = null, chosen = null, heat = 1, panX = 0, panY = 0, stamp = "";
  const self = board(stage, "graph", {
    pick(note) { pick(note); }, drop() { nodes.forEach(node => { node.held = false; }); },
    drag(board, x, y, spot) { const node = spot && nodes.find(entry => entry.note === spot.note); if (node) { node.x += x / board.zoom; node.y += y / board.zoom; node.held = true; heat = Math.max(heat, 0.35); } else { panX += x; panY += y; } },
    draw(board) {
      const { pen, tones, wide, high } = board;
      if (heat > 0.01) {
        for (let round = 0; round < (heat > 0.6 ? 3 : 1); round++) step();
        heat *= 0.985;
      }
      const at = node => [wide / 2 + panX + node.x * board.zoom, high / 2 + panY + node.y * board.zoom];
      pen.lineWidth = 1;
      const lit = board.hover?.id || chosen?.id;
      for (const link of links) {
        const strong = lit && (link.a.note?.id === lit || link.b.note?.id === lit);
        pen.strokeStyle = strong ? mix(tones.accent, 0.8) : mix(tones.line, matches ? 0.35 : link.soft ? 0.65 : 1);
        pen.beginPath(); pen.moveTo(...at(link.a)); pen.lineTo(...at(link.b)); pen.stroke();
      }
      for (const node of nodes) {
        const [x, y] = at(node), hit = !matches || !node.note || matches.has(node.note.id), active = node.note && (chosen?.id === node.note.id || board.hover === node.note);
        const size = node.size * Math.sqrt(board.zoom) * (active ? 1.35 : 1);
        pen.fillStyle = mix(tones[node.tone], hit ? 1 : 0.22);
        pen.beginPath(); pen.arc(x, y, size, 0, 7); pen.fill();
        if (active || matches && hit && node.note) { pen.strokeStyle = mix(tones.accent, 1); pen.lineWidth = 1.5; pen.beginPath(); pen.arc(x, y, size + 3.5, 0, 7); pen.stroke(); }
        if (!node.note || board.zoom > 1.35 && hit || nodes.length < 40 && hit) { pen.fillStyle = mix(node.note ? tones.soft : tones.text, hit ? 0.95 : 0.3); pen.font = `${node.note ? "11px" : "600 12.5px"} ${colour("sans") || "sans-serif"}`; pen.textAlign = "center"; const text = node.note ? node.note.title : node.section; pen.fillText(text.length > 28 ? `${text.slice(0, 27)}…` : text, x, y + size + 13); }
        if (node.note && hit) board.spots.push({ x, y, r: size, note: node.note });
      }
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
  return { kind: "graph", stop: () => { self.live = false; }, set(data, found, note) {
    matches = found; chosen = note;
    const next = data.notes.map(entry => entry.id + entry.updated).join();
    if (next === stamp) return;
    stamp = next;
    const old = new Map(nodes.map(node => [node.note?.id || node.section, node]));
    const sections = data.sections.filter(section => data.notes.some(entry => entry.section === section));
    const make = (id, values, angle, far) => ({ x: old.get(id)?.x ?? Math.cos(angle) * far, y: old.get(id)?.y ?? Math.sin(angle) * far, vx: 0, vy: 0, ...values });
    const hubs = new Map(sections.map((section, place) => [section, make(section, { section, size: 9, tone: TONES[data.sections.indexOf(section) % 8] }, place / sections.length * 6.28, 150)]));
    const items = data.notes.slice(0, 320).map((entry, place) => make(entry.id, { note: entry, size: 4 + Math.min(4, entry.body.length / 700), tone: hubs.get(entry.section)?.tone || "ink" }, place * 2.4, 190 + place % 60));
    nodes = [...hubs.values(), ...items];
    links = items.filter(item => hubs.has(item.note.section)).map(item => ({ a: hubs.get(item.note.section), b: item }));
    links.push(...related(data.notes.slice(0, 320)).map(([one, two]) => ({ a: items[one], b: items[two], soft: true })));
    heat = 1;
  } };
}
