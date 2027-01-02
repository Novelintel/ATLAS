import { S, on, fire, api, run, h, fill, icon, logo, face, toast, dialog, ask, button, bot, chatOf, go, set } from "./core.js";
import { theme } from "./theme.js";
import { lessonCard } from "./teach.js";
import { chatView, approvalCard } from "./chat.js";
import { profileView } from "./profile.js";
import { groupView } from "./groups.js";
import { todayView } from "./today.js";
import { tasksView, sharedView, inboxView, hardwareView } from "./pages.js";
import { modelsView, setupView } from "./models.js";
import { settingsView } from "./settings.js";
import { watchCalls } from "./call.js";
import { labView } from "./lab.js";
import { supportView } from "./support.js";
import { greet } from "./welcome.js";

const NAV = [["today", "Today", "today"], ["chat", "Chat", "chat"], ["tasks", "Tasks", "tasks"], ["brain", "Second Brain", "brain"], ["inbox", "Inbox", "inbox"], ["models", "Models", "models"], ["hardware", "Hardware", "hardware"], ["lab", "Lab", "lab"]];
const main = document.getElementById("main"), side = document.getElementById("side");
let leave = null, place = "";

function navigation() {
  const active = S.tasks.filter(task => task.state === "running" || task.state === "waiting").length, waiting = S.approvals.length;
  const now = place.split("/")[1] || "chat";
  const item = ([key, name, mark], extra) => h("a", { class: `nav ${now === key || key === "chat" && ["new", "bot", "group"].includes(now) ? "on" : ""}`, href: `#/${key}`, title: name }, icon(mark), h("span", {}, name), extra);
  side.className = S.settings.sidebar === false ? "small-side" : "";
  fill(side, h("button", { type: "button", class: "brand", title: S.settings.sidebar === false ? "Expand" : "Minimise", "aria-expanded": String(S.settings.sidebar !== false), onclick: () => set({ sidebar: S.settings.sidebar === false }) }, logo(), h("span", { class: "name" }, h("b", {}, "ATLAS"), h("small", {}, "made by NOVELINTEL"))),
    NAV.filter(entry => entry[0] !== "lab" || S.settings.lab).map(entry => item(entry, entry[0] === "tasks" && (waiting ? h("span", { class: "badge" }, waiting) : active ? h("span", { class: "badge quiet" }, active) : null) || entry[0] === "models" && [...S.jobs.values()].some(job => job.state === "running") && h("span", { class: "dot live right" }))), h("span", { class: "grow" }),
    S.online === false && h("a", { class: "nav offline", href: "#/settings/internet", title: "This computer is offline. See what still works" }, icon("offline"), h("span", {}, "Offline")),
    S.newer && h("button", { type: "button", class: "nav fresh", title: `ATLAS ${S.newer} is installed. Restart to use it`, onclick: restart }, icon("refresh"), h("span", {}, "Restart to update")),
    h("a", { class: `nav ${now === "support" ? "on" : ""}`, href: "#/support", title: "Ask how ATLAS works" }, icon("help"), h("span", {}, "Support")),
    h("a", { class: `nav ${now === "settings" ? "on" : ""}`, href: "#/settings", title: "Settings" }, S.settings.user_avatar ? face({ name: S.settings.user_name || "You", avatar: S.settings.user_avatar, colour: "slate" }, 24) : icon("settings"), h("span", {}, "Settings"), S.updates > 0 && h("span", { class: "dot warn right", title: "Updates are waiting in the settings" })));
}

async function restart() {
  if (S.runs.size && !await ask("Restart ATLAS", "Bots are still working. Their progress is saved and you can press Resume in the Tasks panel later.", "Restart")) return;
  run("window.restart");
}

function show() {
  place = decodeURIComponent(location.hash.slice(1)) || (S.settings.start_today ? "/today" : "/chat");
  if (!S.settings.setup_done && place !== "/setup") return go("/setup");
  if (place.startsWith("/lab") && !S.settings.lab) return go("/settings/more");
  const [, kind, one, two, three] = place.split("/");
  document.querySelector(".menu")?.remove();
  leave?.();
  fill(main);
  main.className = `at-${kind}`;
  side.hidden = kind === "setup";
  const views = { today: () => todayView(main), chat: () => chatView(main, "chat", one), new: () => chatView(main, "new", one), bot: () => profileView(main, one, two, three), group: () => groupView(main, one, two, three), tasks: () => tasksView(main), brain: () => sharedView(main), inbox: () => inboxView(main), models: () => modelsView(main), hardware: () => hardwareView(main), settings: () => settingsView(main, one), setup: () => setupView(main), lab: () => labView(main, one), support: () => supportView(main) };
  try { leave = (views[kind] || views.chat)(); } catch (error) { console.error(error); fill(main, h("div", { class: "empty grow" }, icon("warn"), `This page could not be shown: ${error.message}`)); leave = null; }
  navigation();
  corner();
}

const cards = new Map();
function corner() {
  const open = place.startsWith("/chat/") ? place.split("/")[2] : "";
  const wanted = place === "/today" ? [] : S.approvals.filter(item => item.chat_id !== open);
  for (const [id, node] of cards) if (!wanted.some(item => item.id === id)) { node.remove(); cards.delete(id); }
  for (const item of wanted) if (!cards.has(item.id)) { const node = h("div", { class: "corner" }, approvalCard(item, true)); cards.set(item.id, node); document.getElementById("toasts").prepend(node); }
}

async function fresh() {
  const now = await api("state");
  const { runs, jobs, ...rest } = now;
  Object.assign(S, rest);
  S.runs = new Map(runs.map(item => [item.chat_id, item]));
  S.jobs = new Map(jobs.map(item => [item.key, item]));
  theme();
  lessonCard();
  fire("fresh");
}

const waiting = {};
function reload(name, target = name) {
  clearTimeout(waiting[name]);
  waiting[name] = setTimeout(async () => { try { S[target] = await api(name); fire(target); navigation(); } catch (error) { console.error(error); } }, 60);
}

function receive(event) {
  const { type } = event;
  if (type === "chats" || type === "bots" || type === "groups" || type === "routines" || type === "tasks") return reload(type);
  if (type === "models") return api("models").then(now => { S.models = now.models; S.studio = now.studio; S.settings.default_model = now.default; S.engine_info = now.engine; fire("models"); });
  if (type === "settings") { const lab = S.settings.lab; S.settings = event.settings; theme(); if (lab && !S.settings.lab && place.startsWith("/lab")) go("/settings/more"); navigation(); return fire("settings"); }
  if (type === "task") { const at = S.tasks.findIndex(item => item.id === event.task.id); at >= 0 ? S.tasks[at] = event.task : S.tasks.unshift(event.task); navigation(); return fire("tasks"); }
  if (type === "run") { event.fresh = !S.runs.has(event.chat_id); event.state === "idle" ? S.runs.delete(event.chat_id) : S.runs.set(event.chat_id, event); }
  if (type === "place") { const now = S.runs.get(event.chat_id); if (now) now.place = event.place; }
  if (type === "continued") {
    const old = chatOf(event.chat_id), at = S.chats.findIndex(item => item.id === event.chat.id);
    if (old) old.next = event.chat.id;
    at >= 0 ? S.chats[at] = event.chat : S.chats.unshift(event.chat);
    S.runs.delete(event.chat_id);
    S.runs.set(event.chat.id, event.run);
  }
  if (type === "job") { S.jobs.set(event.job.key, event.job); navigation(); if (event.job.state === "failed") toast(`${event.job.label}: ${event.job.error}`, "error", { name: "Try again", run: () => run("job.again", { key: event.job.key }) }); if (event.job.state === "done") toast(`${event.job.label} is ready`); }
  if (type === "job_gone") { S.jobs.delete(event.key); return fire("job", { job: { key: event.key, state: "gone" } }); }
  if (type === "online") { S.online = event.online; navigation(); }
  if (type === "newer") { S.newer = event.version; navigation(); }
  if (type === "bridge") S.bridge = event.on;
  if (type === "teach") { S.teach = event.lesson; lessonCard(); }
  if (type === "engine") S.engine = event.engine;
  if (type === "voice") S.voice = event.status;
  if (type === "channel") S.channels[event.channel.id] = event.channel;
  if (type === "approval") { S.approvals.push(event.approval); corner(); navigation(); return fire("approvals"); }
  if (type === "approval_closed") { S.approvals = S.approvals.filter(item => item.id !== event.id); corner(); navigation(); return fire("approvals"); }
  if (type === "toast") toast(event.text, event.kind);
  if (type === "goto") chatOf(event.chat_id) ? go(`/chat/${event.chat_id}`) : api("chats").then(found => { S.chats = found; go(`/chat/${event.chat_id}`); }).catch(() => {});
  if (type === "finished" && !place.endsWith(event.task.chat_id) && event.task.background && !event.task.part) toast(`${event.bot.name} completed ${event.task.title}`, "", { name: "Open", run: () => go(`/chat/${event.task.chat_id}`) });
  if (type === "closing") dialog("Bots are still working", h("p", { class: "soft" }, "If you quit now, their progress is saved and you can press Resume in the Tasks panel later. Or let them go on in the background."), [{ name: "Quit", kind: "danger", run: () => { api("window.close", { keep: false }).catch(() => {}); } }, { name: "Keep working", kind: "main", run: () => run("window.close", { keep: true }) }]);
  fire(type, event);
}

async function notice() {
  const now = await api("notice");
  const parts = [];
  if (now.database === "backup") parts.push("The database was damaged and was restored from the last backup. The damaged file is kept in the backups folder.");
  if (now.database === "new") parts.push("The database was damaged. ATLAS saved what was readable and kept the damaged file in the backups folder.");
  if (now.files?.includes("settings.json")) parts.push("Your settings were damaged and were restored from their last copy.");
  if (now.files?.includes("secrets.json")) parts.push("The saved passwords and keys were damaged and were restored from their last copy. If an app does not connect, enter its key again.");
  if (parts.length) return dialog("ATLAS repaired itself", parts.map(text => h("p", { class: "soft" }, text)), [{ name: "OK", kind: "main" }]);
  if (now.crashed) toast(`ATLAS did not close properly last time. Everything saved is still there${now.tasks ? `, and ${now.tasks} interrupted task${now.tasks > 1 ? "s are" : " is"} waiting in Tasks` : ""}.`, "", { name: now.tasks ? "Show" : "Details", run: () => go(now.tasks ? "/tasks" : "/settings/problems") });
}

function listen() {
  const source = new EventSource("/events");
  let lost = false, cover = null;
  source.onmessage = message => receive(JSON.parse(message.data));
  source.onopen = async () => { if (!lost) return; lost = false; cover?.remove(); cover = null; await fresh(); show(); };
  source.onerror = () => { lost = true; setTimeout(() => { if (lost && !cover) { cover = h("div", { class: "lost" }, icon("power"), "ATLAS was closed. Start it again from the app menu."); document.body.append(cover); } }, 2500); };
}

document.addEventListener("keydown", event => {
  if (!(event.ctrlKey || event.metaKey) || event.altKey) return;
  if (event.key === "n" && S.settings.last_bot) { event.preventDefault(); go(`/new/${S.settings.last_bot}`); }
  if (event.key === "k") { event.preventDefault(); document.querySelector("#main input[type=search]")?.focus(); }
  if (event.key === ",") { event.preventDefault(); go("/settings"); }
  if (event.key === "b") { event.preventDefault(); set({ sidebar: S.settings.sidebar === false }); }
});
for (const kind of ["dragover", "drop"]) document.addEventListener(kind, event => event.preventDefault());
document.addEventListener("visibilitychange", () => { if (!S.window) api("seen", { active: !document.hidden }).catch(() => {}); });
matchMedia("(prefers-color-scheme: light)").addEventListener("change", theme);
addEventListener("hashchange", show);

watchCalls();
on("app_calls", event => { S.settings.app_calls = event.items; });
Promise.all([fresh(), api("welcome").catch(() => false)]).then(([, first]) => { const seen = first ? greet() : Promise.resolve(); listen(); show(); seen.then(notice).catch(() => {}); }).catch(error => fill(main, h("div", { class: "empty grow" }, icon("warn"), error.message)));
