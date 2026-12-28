import { S, api, run, upload, chooseFile, h, fill, icon, button, iconButton, toast, dialog, ask, field, bytes, when } from "./core.js";

export function addSkill(key, done = () => {}) {
  const box = h("div", { class: "stack" }), address = h("input", { type: "text", placeholder: "https://github.com/name/project", "aria-label": "Address" });
  let token = "", found = [], busy = false;
  const view = dialog("Add a skill", box, [], true);

  const look = async values => {
    if (busy) return;
    busy = true;
    start("Looking at it");
    const result = await run("skill.look", values);
    busy = false;
    if (!result) return start();
    token = result.token;
    found = result.skills;
    found.length > 1 ? several() : detail(found[0]);
  };
  const file = async () => {
    const [chosen] = await chooseFile(".zip,.skill,.md");
    if (!chosen) return;
    try { look({ upload: (await upload(chosen)).name }); } catch (error) { toast(error.message, "error"); }
  };
  function start(word = "") {
    fill(box, h("p", { class: "soft" }, "Give the link to a GitHub project, to one folder in it, or to a file called SKILL.md. You can also take a ZIP file or a SKILL.md from this computer."), field("Address", address),
      h("div", { class: "row wrap" }, button(word || "Look at it", { kind: "main", disabled: !!word, click: () => address.value.trim() ? look({ address: address.value }) : address.focus() }), button("Choose a file", { icon: "upload", disabled: !!word, click: file })));
    if (!word) address.focus();
  }
  address.onkeydown = event => { if (event.key === "Enter") look({ address: address.value }); };
  function several() {
    fill(box, h("div", { class: "row" }, iconButton("back", "Back", () => start()), h("p", { class: "soft grow" }, `${found.length} skills are in there. Choose one to read it.`)),
      h("div", { class: "list" }, found.map(item => h("button", { type: "button", class: "item", onclick: () => detail(item) }, h("span", { class: "grow" }, h("b", {}, item.title), h("p", { class: "small clamp" }, item.about)), icon("next")))));
  }
  function detail(item) {
    const who = h("select", { "aria-label": "Who gets it" }, h("option", { value: "shared" }, "All bots"), S.bots.map(one => h("option", { value: `bot:${one.id}` }, one.name)));
    if (key) who.value = key;
    fill(box, h("div", { class: "row" }, iconButton("back", "Back", () => found.length > 1 ? several() : start()), h("h3", { class: "grow", style: "margin:0" }, item.title)), h("p", {}, item.about),
      item.needs && h("p", { class: "small soft" }, `Needs: ${item.needs}`), item.warnings.map(text => h("p", { class: "note" }, icon("warn"), h("span", {}, text))),
      h("pre", { class: "skill-text" }, item.text),
      item.files.length > 0 && h("details", { class: "small" }, h("summary", {}, `${item.files.length} more file${item.files.length === 1 ? "" : "s"}, ${bytes(item.files.reduce((sum, one) => sum + one.size, 0))}`), h("p", { class: "soft mono" }, item.files.map(one => one.name).join(", "))),
      h("p", { class: "small faint" }, `From ${item.source}${item.licence ? `. Licence: ${item.licence}` : ""}. Read it first: your bot will follow what it says.`),
      h("div", { class: "row wrap" }, key ? h("span", { class: "grow" }) : [h("span", { class: "small soft" }, "For"), h("span", {}, who), h("span", { class: "grow" })], button("Cancel", { kind: "plain", click: view.close }), button("Add", { kind: "main", click: async () => {
        const title = await run("skill.add", { token, number: item.number, key: key || who.value });
        if (title) { toast(`${title} was added`); view.close(); done(); }
      } })));
  }
  start();
}

export function skillTools(key, note, done) {
  const row = h("div", { class: "row wrap small" });
  if (note.files) row.append(button("Files", { kind: "tiny", icon: "folder", click: () => run("open", { path: note.files }) }));
  api("skill.history", { key, title: note.title }).then(about => {
    const uses = about.uses.length, failed = about.uses.filter(use => use.failed).length;
    if (uses) row.append(h("span", { class: "soft" }, `Used ${uses} time${uses === 1 ? "" : "s"}${failed ? `, ${failed} with problems` : ""}`));
    if (about.versions.length) row.append(button("Earlier versions", { kind: "tiny", icon: "clock", click: () => {
      const view = dialog(`Earlier versions of ${note.title}`, h("div", { class: "stack" }, about.versions.map((item, number) => ({ item, number })).reverse().map(({ item, number }) => h("details", { class: "version" }, h("summary", { class: "row" }, h("span", { class: "grow" }, h("b", {}, `Until ${when(item.time)}`), h("p", { class: "small soft" }, `Then changed: ${item.why}`))), h("pre", { class: "skill-text" }, item.text), button("Go back to this version", { kind: "tiny", icon: "undo", click: async () => {
        if (await ask("Go back", "The skill gets this earlier text again. The present text is kept as an earlier version.", "Go back") && await run("skill.back", { key, title: note.title, number })) { view.close(); done(); }
      } })))), [{ name: "Close" }], true);
    } }));
    row.hidden = !row.children.length;
  }).catch(() => {});
  row.hidden = !note.files;
  return row;
}
