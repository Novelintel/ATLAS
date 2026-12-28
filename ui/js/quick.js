import { S, on, fire, api, h, fill, icon, iconButton, button, face, orbit, bot } from "./core.js";
import { markdown, copyText } from "./markdown.js";
import { theme } from "./theme.js";

const root = document.getElementById("quick");
const WORDS = { connecting: "One moment", listening: "Listening", thinking: "Thinking", speaking: "Speaking" };
let who = null, chat = "", look = false, talking = false, recording = false, busy = false, text = "", frame = 0, asked = "", spoken = false, tall = 0;

const input = h("input", { type: "text", autocomplete: "off", spellcheck: "false", "aria-label": "Ask your bot", oninput: () => { if (spoken && !input.value) { spoken = false; draw(); } } });
const names = h("select", { title: "Choose the bot", "aria-label": "Bot", onchange: () => { choose(names.value); input.focus(); } }), portrait = h("span"), chooser = h("label", { class: "quick-who" }, portrait, names);
const eye = iconButton("eye", "Let it look at your screen", () => { look = !look; draw(); input.focus(); });
const micro = iconButton("mic", "Speak instead of typing", dictate);
const send = iconButton("send", "Ask", submit);
const bar = h("form", { class: "quick-line", onsubmit: event => { event.preventDefault(); submit(); } }, chooser, input, eye, micro, send);
const question = h("p", { class: "quick-asked cut" }), status = h("div", { class: "quick-state small soft" }), answer = h("div", { class: "quick-answer text" }), problem = h("p", { class: "quick-problem bad small" });
const foot = h("div", { class: "quick-foot row" }, h("span", { class: "small faint grow" }), button("Stop", { kind: "tiny", icon: "stop", click: () => api(talking ? "call.end" : "chat.stop", talking ? {} : { chat_id: chat }).catch(show) }), button("Copy", { kind: "tiny", icon: "copy", click: () => { copyText(chosen()); fill(status, h("span", {}, "Copied")); draw(); } }), button("Insert", { kind: "tiny", icon: "edit", title: "Write this into the app you came from", click: put }), button("Open in ATLAS", { kind: "tiny", icon: "chat", click: () => api("quick.show", { chat_id: chat }).catch(show) }));
const box = h("section", { class: "quick-box" }, bar, question, status, answer, problem, foot);
root.append(box);

function choose(id) {
  who = bot(id) || S.bots[0] || null;
  fill(portrait, who ? face(who, 30) : icon("chat"));
  fill(names, S.bots.map(item => h("option", { value: item.id, selected: item.id === who?.id }, item.name)));
  draw();
}

function show(error) {
  problem.textContent = error?.message || "";
  draw();
}

function draw() {
  input.placeholder = recording ? "Speak now, then press Enter" : who ? look ? `Ask ${who.name} about your screen` : `Ask ${who.name} anything` : "Create a bot in ATLAS first";
  eye.classList.toggle("on", look);
  eye.setAttribute("aria-pressed", String(look));
  micro.classList.toggle("on", recording);
  fill(micro, icon(recording ? "check" : "mic"));
  bar.hidden = talking;
  question.textContent = asked;
  question.hidden = !asked;
  status.hidden = !status.childNodes.length;
  answer.hidden = !text;
  problem.hidden = !problem.textContent;
  const ready = !busy && !talking && !recording && Boolean(text || spoken);
  foot.hidden = !(busy || text || talking || spoken);
  foot.children[0].textContent = talking ? "Esc hangs up." : busy ? "Esc closes this. Your bot goes on working." : spoken && !text ? "Enter asks your bot." : "Esc closes this.";
  foot.children[1].hidden = !busy && !talking;
  foot.children[2].hidden = foot.children[3].hidden = !ready;
  foot.children[4].hidden = !chat;
  requestAnimationFrame(() => {
    const height = Math.ceil(box.getBoundingClientRect().height) + 36;
    if (height !== tall) api("quick.size", { height: tall = height }).catch(() => {});
  });
}

function state(words) {
  fill(status, words && [orbit(), h("span", { class: "cut" }, words)]);
  draw();
}

function write(done) {
  if (frame) return;
  frame = requestAnimationFrame(() => {
    frame = 0;
    fill(answer, markdown(text));
    if (!done) answer.scrollTop = answer.scrollHeight;
    draw();
  });
}

const chosen = () => (text ? answer.innerText : input.value).trim();

async function put() {
  const taken = chosen();
  if (!S.settings.desktop) {
    copyText(taken);
    return fill(status, h("span", {}, "Copied. Paste it with Ctrl + V. If you allow mouse and keyboard in the settings under Safety, ATLAS inserts it by itself.")), draw();
  }
  try {
    await api("quick.put", { text: taken });
    if (!text) { input.value = ""; spoken = false; }
  } catch (error) { show(error); }
}

function clean() {
  text = asked = "";
  busy = spoken = false;
  fill(answer);
  fill(status);
  problem.textContent = "";
}

async function dictate() {
  problem.textContent = "";
  try {
    if (!recording) {
      await api("dictation.start");
      recording = true;
      draw();
      input.focus();
      return;
    }
    recording = false;
    draw();
    const words = await api("dictation.stop");
    if (words) { input.value = `${input.value} ${words}`.trim(); spoken = true; }
    else problem.textContent = "Nothing was heard";
    draw();
    input.focus();
    return words;
  } catch (error) { recording = false; show(error); }
}

async function submit() {
  if (recording && !await dictate()) return;
  const words = input.value.trim();
  if (!who || !words && !look) return;
  clean();
  asked = words || "What do you see on my screen?";
  busy = true;
  state(look ? "Looking at your screen" : "Thinking");
  try {
    const made = await api("quick.ask", { bot_id: who.id, text: words, look });
    chat = made.id;
    input.value = "";
    look = false;
    draw();
  } catch (error) { busy = false; fill(status); asked = ""; show(error); }
}

function close() {
  if (recording) { recording = false; api("dictation.stop", { use: false }).catch(() => {}); }
  if (talking) api("call.end").catch(() => {});
  api("quick.hide").catch(() => {});
}

function join(call) {
  if (!talking) clean();
  talking = true;
  chat = call.chat_id;
  if (who?.id !== call.bot_id) choose(call.bot_id);
  state(WORDS[call.state] || call.state);
}

async function fresh() {
  const now = await api("state");
  Object.assign(S, now);
  theme();
  choose(who?.id && bot(who.id) ? who.id : await api("quick.bot").catch(() => ""));
  if (S.call?.short) join(S.call);
}

function receive(event) {
  const { type } = event;
  if (type === "settings") { S.settings = event.settings; theme(); }
  if (type === "bots") api("bots").then(found => { S.bots = found; choose(who?.id); });
  if (type === "quick") {
    if (!busy) { clean(); chat = ""; }
    talking = event.talking;
    look = false;
    if (event.bot_id) choose(event.bot_id);
    talking ? state("One moment") : draw();
    input.focus();
    input.select();
  }
  if (type === "call" && (talking || event.call.short)) {
    if (event.call.state !== "ended") join(event.call);
    else if (talking) { talking = busy = false; fill(status); draw(); if (!document.hasFocus()) setTimeout(() => { if (!talking && !busy) api("quick.hide").catch(() => {}); }, 2500); }
  }
  if (!event.chat_id || event.chat_id !== chat) return fire(type, event);
  if (type === "heard") { asked = event.text; text = ""; draw(); }
  if (type === "delta" && event.text) { text += event.text; write(); }
  if (type === "continued") chat = event.chat.id;
  if (type === "message" && event.message.role === "assistant" && event.message.content) { text = event.message.content; write(true); }
  if (type === "message" && event.message.role === "error") { problem.textContent = event.message.content; draw(); }
  if (type === "run") {
    busy = event.state !== "idle";
    if (event.state === "thinking" || event.state === "tool") { if (text && event.state === "thinking") text = ""; state(event.label || "Thinking"); }
    else if (event.state === "waiting") state(`Needs your OK in ATLAS: ${event.label}`);
    else { fill(status); draw(); }
  }
}

function listen() {
  const source = new EventSource("/events");
  let lost = false;
  source.onmessage = message => receive(JSON.parse(message.data));
  source.onopen = () => { if (lost) { lost = false; fresh().catch(show); } };
  source.onerror = () => { lost = true; };
}

document.addEventListener("keydown", event => {
  if (event.key !== "Escape") return;
  event.preventDefault();
  close();
});
addEventListener("blur", () => { if (!busy && !talking && !text && !recording) api("quick.hide").catch(() => {}); });
matchMedia("(prefers-color-scheme: light)").addEventListener("change", theme);
on("fresh", draw);
fresh().then(() => { listen(); draw(); input.focus(); }).catch(show);
