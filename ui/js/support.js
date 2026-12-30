import { S, on, api, run, h, fill, icon, button, iconButton, toggle, orbit, dialog, go } from "./core.js";
import { markdown } from "./markdown.js";

const IDEAS = ["How do I connect my bot to a website for work?", "Which model fits my computer?", "How can I write to my bot or call it from my phone?", "What can a bot see on my screen?", "What is new in this version?", "Give me some tips and tricks"];
let draft = "";

function target(place) {
  if (!place.startsWith("bot/")) return `/${place}`;
  const who = S.bots.find(item => item.id === S.settings.last_bot) || S.bots[0];
  return who ? `/bot/${who.id}/${place.slice(4)}` : "/chat";
}

async function read(page) {
  const found = await run("support.read", { id: page.id });
  if (found) dialog(found.title, h("div", { class: "text" }, markdown(found.text)), [found.go && { name: "Take me there", kind: "main", run: () => go(target(found.go)) }, { name: "Close", kind: found.go ? "" : "main" }].filter(Boolean), true);
}

export async function supportRights() {
  const view = await run("support");
  if (!view) return;
  dialog("What Support may read", h("div", { class: "stack" }, h("p", { class: "soft" }, "Everything is off at first. Switch on what Support may use to help you. It only reads, it never changes anything."),
    h("div", { class: "list" }, view.reads.map(item => h("div", { class: "item" }, h("div", { class: "grow" }, h("b", {}, item.name), h("p", { class: "small" }, item.about)), toggle(item.on, value => run("support.allow", { key: item.id, on: value }), item.name)))),
    h("p", { class: "note" }, icon(view.away ? "warn" : "shield"), h("span", {}, view.away ? `Your model ${view.model} runs at ${view.away}. The parts that Support uses for an answer are sent there.` : "Your model runs on this computer, so nothing leaves it. Passwords and keys are never read."))), [{ name: "Done", kind: "main" }], true);
}

export function supportView(root) {
  let view = { rows: [], pages: [], reads: [] }, text = "", frame = 0, node = null;
  const thread = h("div", { class: "thread" }), scroll = h("div", { class: "scroll" }, thread);
  const input = h("textarea", { rows: 1, placeholder: "Ask anything about ATLAS", "aria-label": "Ask anything about ATLAS" });
  const send = iconButton("send", "Ask", submit, "send");
  const about = h("p", { class: "small faint", style: "text-align:center;margin-top:8px" });
  const fresh = button("New conversation", { icon: "refresh", kind: "tiny plain", click: () => run("support.clear") });
  const rights = button("What Support may read", { icon: "shield", kind: "tiny plain", click: supportRights });
  const mark = () => h("span", { class: "support-mark" }, icon("help"));
  input.value = draft;

  function grow() {
    input.style.height = "auto";
    input.style.height = `${Math.min(input.scrollHeight, 180)}px`;
  }

  function submit() {
    if (view.busy) return run("support.stop");
    const words = input.value.trim();
    if (words) ask(words);
  }

  async function ask(words) {
    if (view.busy) return;
    if (await run("support.ask", { text: words })) { input.value = draft = ""; grow(); }
  }

  const chips = pages => pages?.length > 0 && h("div", { class: "row wrap support-pages" }, h("span", { class: "small faint" }, "Read more in the guide:"), pages.map(page => h("button", { type: "button", class: "chip", onclick: () => read(page) }, icon("file"), h("span", { class: "cut" }, page.title))));
  const places = found => found?.length > 0 && h("div", { class: "row wrap support-pages" }, h("span", { class: "small faint" }, "Found in:"), found.map(item => h("button", { type: "button", class: "chip", onclick: () => item.go ? go(`/${item.go}`) : run("open", { path: item.open }) }, icon(item.icon), h("span", { class: "cut" }, item.name))));
  const reply = (...parts) => h("article", { class: "turn" }, mark(), h("div", { class: "body" }, parts));

  function guide() {
    const groups = [...new Set(view.pages.map(page => page.way))];
    dialog("The guide", h("div", { class: "stack" }, groups.map(name => h("section", { class: "stack", style: "gap:8px" }, h("h3", { class: "group-name" }, name), h("div", { class: "row wrap" }, view.pages.filter(page => page.way === name).map(page => button(page.title, { kind: "tiny", click: () => read(page) })))))), [{ name: "Close", kind: "main" }], true);
  }

  function write() {
    frame = 0;
    if (!node) return;
    fill(node, text ? h("div", { class: "text writing" }, markdown(text)) : h("div", { class: "thinking" }, orbit(), h("span", { class: "words" }, "Looking it up")));
    scroll.scrollTop = scroll.scrollHeight;
  }

  function draw(next) {
    view = next;
    fresh.hidden = !view.rows.length;
    about.textContent = view.away ? `Answers come from your connected model ${view.model} at ${view.away}.` : view.model ? `Runs on this computer with ${view.model}. Models can be wrong, the pages of the guide are exact.` : "Works without a model too, then it shows you the right page of the guide.";
    fill(send, icon(view.busy ? "stop" : "send"));
    send.title = view.busy ? "Stop" : "Ask";
    node = null;
    fill(thread, view.rows.length ? view.rows.map(row => row.role === "user" ? h("article", { class: "turn own" }, h("div", { class: "body" }, h("div", { class: "bubble" }, row.text))) : reply(h("div", { class: "text" }, markdown(row.text)), places(row.found), chips(row.pages), row.closed && h("div", { class: "support-pages" }, button("What Support may read", { icon: "shield", kind: "tiny", click: supportRights }))))
      : h("div", { class: "hello" }, h("span", { class: "support-mark large" }, icon("help")), h("h1", {}, "ATLAS Support"), h("p", { class: "soft" }, `Ask how something works, what is possible or why something does not work. ${view.reads.some(item => item.on) ? `It may read: ${view.reads.filter(item => item.on).map(item => item.name).join(", ")}.` : "It can also help with your chats, notes and files if you allow it."}`), h("div", { class: "ideas" }, IDEAS.map(words => h("button", { type: "button", onclick: () => ask(words) }, words)))));
    if (view.busy) { node = h("div", {}); text = view.live || ""; thread.append(reply(node)); write(); }
    scroll.scrollTop = scroll.scrollHeight;
  }

  input.oninput = () => { draft = input.value; grow(); };
  input.onkeydown = event => { if (event.key === "Enter" && !event.shiftKey && !event.isComposing) { event.preventDefault(); if (!view.busy) submit(); } };
  root.append(h("section", { class: "room" }, h("header", { class: "room-head" }, h("b", { class: "grow", style: "padding-left:14px" }, "ATLAS Support"), fresh, rights, button("Read the guide", { icon: "file", kind: "tiny", click: guide })), scroll,
    h("div", { class: "foot" }, h("div", { class: "composer" }, h("div", { class: "line" }, input, send)), about)));
  const stops = [on("support", event => draw(event.view)), on("support_text", event => { text += event.text; if (!frame) frame = requestAnimationFrame(write); }), on("models", () => api("support").then(draw).catch(() => {}))];
  api("support").then(draw).catch(error => fill(thread, h("p", { class: "bad" }, error.message)));
  requestAnimationFrame(() => { grow(); input.focus(); });
  return () => stops.forEach(stop => stop());
}
