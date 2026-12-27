import { S, api, run, h, fill, icon, button, segment, dialog, field, bot, go, toast } from "./core.js";

let card = null, clockwork = 0;

export function teachDialog(id) {
  const who = bot(id);
  let place = "computer";
  const website = h("input", { type: "text", placeholder: "https://example.com" }), web = field("Which page do you start on?", website, `The browser of ${who.name} opens there. Do the task in that window.`);
  const about = h("p", { class: "small faint" });
  const draw = () => { web.hidden = place !== "website"; about.textContent = place === "website" ? "ATLAS notes the links, buttons and texts you use on the page." : "ATLAS notes which windows you use, what you press and type in them, and which files you move, rename or create in your personal folders. Some programs do not tell what is pressed inside them. You can add missing steps by hand afterwards."; };
  draw();
  dialog(`Teach ${who.name}`, [h("p", { class: "soft" }, `Do a task once, and ${who.name} remembers the steps. It can repeat them later on its own.`), segment([{ id: "computer", name: "On this computer" }, { id: "website", name: "On a website" }], place, value => { place = value; draw(); }), web, about,
    h("p", { class: "note" }, icon("shield"), "Passwords are never recorded. You see all steps before anything is saved, and everything stays on this computer.")],
    [{ name: "Cancel", kind: "plain" }, { name: "Start recording", kind: "main", run: async () => {
      if (place === "website" && !website.value.trim()) { toast("Enter the address of the page", "error"); return false; }
      return await run("teach.start", { bot_id: id, website: place === "website" ? website.value : "" }) ? undefined : false;
    } }]);
}

function review(lesson) {
  const who = bot(lesson.bot_id);
  if (!who) return;
  if (!lesson.steps.length) return dialog("Nothing was recorded", h("p", { class: "soft" }, "ATLAS did not notice any steps. Programs that were open before may need a restart, because they only describe their buttons after that. You can also just explain the task in a chat."), [{ name: "OK", kind: "main" }]);
  const title = h("input", { type: "text", maxlength: 100, placeholder: "Sort my invoices" }), when = h("input", { type: "text", placeholder: "Optional, for example: new invoices arrived" }), steps = h("textarea", { rows: 11 });
  steps.value = lesson.steps.map((step, place) => `${place + 1}. ${step}`).join("\n");
  const save = now => async () => {
    const done = await run("teach.save", { bot_id: who.id, title: title.value, steps: steps.value, when: when.value, now });
    if (!done) return false;
    toast(now ? `${who.name} tries it now` : `${who.name} knows this now. Just ask for "${title.value.trim()}"`, "", now && done.chat_id ? { name: "Watch", run: () => go(`/chat/${done.chat_id}`) } : undefined);
  };
  dialog("What you showed", [field("Name of the task", title), field("Steps", steps, "Remove what does not belong there and add what is missing. Short notes such as 'for every file' help a lot."), field("When should it be used?", when)],
    [{ name: "Discard", kind: "plain" }, { name: "Save and try it", run: save(true) }, { name: "Save", kind: "main", run: save(false) }], true);
}

export function lessonCard() {
  const lesson = S.teach;
  if (!lesson) { card?.remove(); card = null; clearInterval(clockwork); return; }
  if (!card) {
    card = h("div", { class: "lesson" });
    document.body.append(card);
    clearInterval(clockwork);
    clockwork = setInterval(lessonCard, 1000);
  }
  const past = Math.max(0, Math.floor(Date.now() / 1000 - lesson.started));
  const title = `Recording for ${bot(lesson.bot_id)?.name || "your bot"}, ${Math.floor(past / 60)}:${String(past % 60).padStart(2, "0")}`, note = lesson.last || "Do the task now. Come back here when you are done.";
  if (!card.children.length) fill(card, h("span", { class: "dot live" }), h("div", { class: "grow" }, h("b"), h("p", { class: "small soft cut" })), button("Cancel", { kind: "tiny plain", click: () => run("teach.cancel") }), button("Finish", { kind: "tiny main", click: async () => { const found = await api("teach.finish").catch(error => { toast(error.message, "error"); }); if (found) review(found); } }));
  card.querySelector("b").textContent = title;
  card.querySelector("p").textContent = lesson.count ? `${lesson.count} step${lesson.count === 1 ? "" : "s"}: ${note}` : note;
}
