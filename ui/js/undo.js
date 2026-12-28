import { S, on, api, run, h, fill, icon, button, dialog, ask, toast, ago } from "./core.js";
import { diffRows } from "./code.js";

async function back(values) {
  const done = await run("undo.back", values);
  if (!done) return;
  if (done.asks.length && await ask("Changed in the meantime", `${done.asks.join(". ")}. If you undo it anyway, the newer version goes to the trash.`, "Undo anyway")) {
    const more = await run("undo.back", { ...values, force: true });
    if (more) { done.done.push(...more.done); done.problems.push(...more.problems); }
  }
  if (done.problems.length) toast(done.problems.join(". "), "error");
  else if (done.done.length) toast(done.done.length === 1 ? "Taken back" : `${done.done.length} changes taken back`);
}

function line(change) {
  const open = change.state === "done" && !change.lost;
  return h("div", { class: "item" }, icon({ create: "plus", delete: "trash", move: "folder", rename: "edit" }[change.kind] || "file"), h("div", { class: "grow" }, h("b", { class: "cut" }, change.text), h("p", { class: "small cut", title: change.path }, change.lost || `${change.path.startsWith(S.home) ? `~${change.path.slice(S.home.length)}` : change.path}, ${ago(change.created)}`)),
    change.state === "undone" ? h("span", { class: "tag" }, "Undone") : open && button("Undo", { kind: "tiny", icon: "undo", click: () => back({ id: change.id }) }));
}

const closedFiles = new Set();

function compared(file, turn) {
  const node = h("details", { class: "compared" }, h("summary", { class: "row" }, icon(file.fresh ? "plus" : "edit"), h("span", { class: "grow cut", title: file.path }, h("b", {}, file.name), h("small", { class: "faint" }, ` ${file.path.startsWith(S.home) ? `~${file.path.slice(S.home.length)}` : file.path}`)), h("span", { class: "good num" }, `+${file.added}`), h("span", { class: "bad num" }, `−${file.removed}`), icon("next")),
    file.parts.map(part => h("div", { class: "part" }, h("div", { class: "row small faint" }, h("span", { class: "grow" }, `Line ${part.new}`), !file.fresh && button("Undo this part", { kind: "tiny plain", icon: "undo", click: async () => {
      const token = await run("undo.part", { turn, path: file.path, number: part.number, mark: file.mark });
      if (token) toast("This part is taken back", "", { name: "Put it back", run: () => run("undo.again", { token }) });
    } })), diffRows(part.rows, part.old, part.new))));
  node.open = !closedFiles.has(file.path) && file.added + file.removed < 400;
  node.ontoggle = () => node.open ? closedFiles.delete(file.path) : closedFiles.add(file.path);
  return node;
}

export function changesList(turn = "") {
  const body = h("div", { class: "list" }, h("div", { class: "item soft" }, "Looking")), code = h("div", { class: "stack" });
  const draw = async () => {
    const [found, files] = await Promise.all([api("undo.list", { turn }).catch(() => []), turn ? api("undo.compare", { turn }).catch(() => []) : []]);
    fill(code, files.map(file => compared(file, turn)));
    code.hidden = !files.length;
    fill(body, found.length ? found.map(line) : h("div", { class: "item soft" }, "No bot has changed a file yet"));
  };
  draw();
  const stop = on("changes", draw);
  dialog(turn ? "Changed files" : "Files changed by bots", [h("p", { class: "soft" }, "Files that bots created, changed, moved, renamed or deleted with their file tools in the last 14 days. What they did in the terminal or inside other programs cannot be taken back here."), code, body], [{ name: "Close" }], true).closed = stop;
}

export function changesCard(row) {
  const node = h("div", { class: "changed row" });
  const draw = async () => {
    const [found, files] = await Promise.all([api("undo.list", { turn: row.turn }).catch(() => []), api("undo.compare", { turn: row.turn }).catch(() => [])]);
    if (!found.length) return node.remove();
    const added = files.reduce((sum, file) => sum + file.added, 0), removed = files.reduce((sum, file) => sum + file.removed, 0);
    const open = found.filter(item => item.state === "done" && !item.lost).length;
    fill(node, icon("undo"), h("button", { type: "button", class: "grow cut", title: "Show the changes", onclick: () => changesList(row.turn) }, found.length === 1 ? found[0].text : `${new Set(found.map(item => item.path)).size} files changed`), files.length > 0 && [h("span", { class: "good num small" }, `+${added}`), h("span", { class: "bad num small" }, `−${removed}`), button("Look", { kind: "tiny", click: () => changesList(row.turn) })],
      open ? button(open > 1 ? "Undo all" : "Undo", { kind: "tiny", click: async () => { if (open === 1 || await ask("Undo everything", `${open} changes of this step are taken back.`, "Undo all")) back({ turn: row.turn }); } }) : h("span", { class: "small faint" }, "Undone"));
  };
  draw();
  return { node, stop: on("changes", draw) };
}
