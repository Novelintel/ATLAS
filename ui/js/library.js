import { S, on, api, run, h, fill, icon, button, iconButton, toast, dialog, ask, menu, ago, bytes } from "./core.js";
import { isPaper, openPaper } from "./papers.js";

export const tidy = path => S.home && (path === S.home || path.startsWith(`${S.home}/`)) ? `~${path.slice(S.home.length)}` : path;
const plain = text => text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
const count = (number, word) => `${number.toLocaleString()} ${word}${number === 1 ? "" : "s"}`;

export function pickFolder(title, yes = "Choose this folder", start = "") {
  return new Promise(resolve => {
    let now = null, chosen = "";
    const way = h("b", { class: "grow cut" }), rows = h("div", { class: "list folder-list" });
    const up = iconButton("back", "One folder up", () => now?.parent && open(now.parent));
    const open = async path => {
      now = await run("folders", { path }) || now;
      if (!now) return;
      way.textContent = now.path === S.home ? "Home folder" : tidy(now.path);
      up.disabled = !now.parent;
      fill(rows, now.folders.length ? now.folders.map(name => h("button", { type: "button", class: "item", onclick: () => open(`${now.path === "/" ? "" : now.path}/${name}`) }, icon("folder"), h("span", { class: "grow cut" }, name), icon("next"))) : h("p", { class: "item soft" }, "No folders in here"));
      rows.scrollTop = 0;
    };
    dialog(title, h("div", { class: "stack" }, h("div", { class: "row" }, up, way, button("Home", { kind: "tiny plain", click: () => open("") })), rows), [{ name: "Cancel", kind: "plain" }, { name: yes, kind: "main", run: () => { chosen = now?.path || ""; } }]).closed = () => resolve(chosen);
    open(start);
  });
}

function openSource(path, place, anchor) {
  if (isPaper(path)) return openPaper(path, Number((String(place).match(/^(?:page|slide) (\d+)$/i) || [])[1]) || 1);
  if (!anchor) return run("open", { path });
  menu(anchor, [{ name: "Open", icon: "file", run: () => run("open", { path }) }, { name: "Show in folder", icon: "folder", run: () => run("open", { path, folder: true }) }]);
}

export function sourceChips(sources) {
  return h("div", { class: "files sources" }, h("span", { class: "small faint" }, "From"), sources.map(item => h("button", { type: "button", class: "file", title: tidy(item.path), onclick: event => openSource(item.path, item.places[0], event.currentTarget) }, icon("file"), h("span", { class: "cut" }, item.name), item.places[0] && !item.places[0].startsWith("line ") && h("span", { class: "faint cut" }, item.places.join(", ")))));
}

function excerpt(item) {
  const text = item.text.replace(/\s+/g, " ").replace(/\|[-| ]+\|/g, "|"), words = item.words.filter(Boolean);
  const parts = [...text.matchAll(/[\p{L}\p{N}\p{M}]+/gu)].filter(found => words.some(word => plain(found[0]).includes(word)));
  const near = Math.max(0, (parts[0]?.index || 0) - 90), start = near && text.indexOf(" ", near) + 1, end = Math.min(text.length, start + 330), out = [start > 0 && "… "];
  let at = start;
  for (const part of parts) {
    if (part.index < at || part.index + part[0].length > end) continue;
    out.push(text.slice(at, part.index), h("mark", {}, part[0]));
    at = part.index + part[0].length;
  }
  return h("p", { class: "small" }, out, text.slice(at, end), end < text.length && " …");
}

export function libraryPart(body, title, list, line) {
  const box = h("div", { class: "stack", style: "gap:14px" }), results = h("div", { class: "stack" });
  const words = h("input", { type: "search", placeholder: "Try a search", "aria-label": "Search your files" });
  let timer = 0, asked = 0;

  const problems = async () => {
    const found = await run("library.problems");
    if (found) dialog("Files without readable text", [h("p", { class: "soft", style: "margin-bottom:12px" }, "Your bots can still open these one by one. A model that sees images can read scanned pages."), h("div", { class: "list" }, found.map(item => h("button", { type: "button", class: "item", onclick: () => run("open", { path: item.path, folder: true }) }, h("span", { class: "grow cut" }, h("b", { class: "cut", style: "display:block" }, item.path.split("/").pop()), h("small", { class: "soft" }, item.problem)))))], [{ name: "Close" }], true);
  };
  const add = async () => {
    const path = await pickFolder("Which folder may your bots search?", "Add this folder");
    if (path && await run("library.add", { path })) toast("The files are read now. You can go on working");
  };
  const draw = async () => {
    const now = await api("library").catch(() => null);
    if (!now) return;
    const part = now.total ? now.done / now.total : 0;
    fill(box,
      now.folders.length > 0 && list(now.folders.map(item => line(tidy(item.path), item.away ? "This folder is not there at the moment" : count(item.files, "file"), iconButton("trash", "Stop searching this folder", async () => { if (await ask("Stop searching this folder", `${tidy(item.path)} is no longer searched. The files themselves stay as they are.`, "Stop searching")) run("library.remove", { path: item.path }); })))),
      h("div", { class: "row wrap" }, button("Add a folder", { icon: "plus", kind: now.folders.length ? "" : "main", click: add }), now.folders.length > 0 && !now.running && button("Look for changes", { kind: "plain", icon: "refresh", click: () => run("library.check") })),
      now.running && h("div", { class: "job" }, h("div", { class: "row" }, h("b", { class: "grow cut" }, now.total ? `Reading ${now.done.toLocaleString()} of ${count(now.total, "file")}` : "Looking for files")), h("div", { class: "bar" }, h("i", { style: `width:${(part * 100).toFixed(1)}%` })), h("p", { class: "small soft cut" }, now.name || "This runs in the background and gives way to everything else")),
      now.problem && h("p", { class: "note" }, icon("warn"), now.problem),
      !now.running && now.files > 0 && h("p", { class: "small soft" }, `${count(now.files, "file")}, ${bytes(now.size)} on this computer, checked ${ago(now.checked)}. ATLAS looks for changes every ten minutes.`, now.problems > 0 && [" ", h("button", { type: "button", class: "link", onclick: problems }, `${count(now.problems, "file")} without readable text`)]));
    words.hidden = !now.files;
    if (!now.files) fill(results);
  };
  const look = async () => {
    const own = ++asked, text = words.value.trim();
    const found = text.length > 1 ? await run("library.search", { text }) : [];
    if (own !== asked || !Array.isArray(found)) return;
    fill(results, text.length > 1 && !found.length && h("p", { class: "soft" }, "Nothing was found"), found.length > 0 && h("div", { class: "list hits" }, found.map(item => h("button", { type: "button", class: "item", title: tidy(item.path), onclick: () => openSource(item.path, item.place) }, h("span", { class: "grow" }, h("b", {}, item.name), h("small", { class: "faint" }, ` ${item.place}`), excerpt(item))))));
  };
  words.oninput = () => { clearTimeout(timer); timer = setTimeout(look, 220); };
  fill(body, title("Your files", "Choose folders your bots may search. Then you can ask things like “What does my rental contract say about pets?”, and the answer names the file it comes from. Everything stays on this computer."), box, h("section", { class: "stack" }, words, results));
  words.hidden = true;
  draw();
  return on("library", draw);
}
