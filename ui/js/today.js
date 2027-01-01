import { S, on, api, run, h, fill, icon, button, iconButton, face, appIcon, toast, memory, clock, when, bot, someone, chatOf, go } from "./core.js";
import { approvalCard } from "./chat.js";
import { needVoice } from "./call.js";
import { taskRow } from "./pages.js";
import { createBot } from "./profile.js";

const ORDERS = [
  ["Plan my day", "tasks", "Plan my day with me. Look at your open tasks, your routines and your notes, and at my calendar if you are connected to it. Do not search my files. Suggest the three most important things for today in a short list. If you find too little, ask me what I have to do instead of guessing. Remember the plan when I agree."],
  ["Wrap up the day", "check", "Wrap up my day. Look at your summary of today and your open tasks. Do not search my files. Tell me in a few short sentences what was done and what is still open. Then ask me what matters tomorrow, and remember my answer."],
];
const midnight = (days = 0) => { const day = new Date(); day.setHours(0, 0, 0, 0); day.setDate(day.getDate() + days); return day.getTime() / 1000; };
let draft = "";

export function todayView(root) {
  const stops = [], cards = new Map();
  let agenda = { linked: false, items: [], problem: "" }, live = true, recording = false, sending = false, again = 0, who = null;

  const hello = h("h1", {}), day = h("p", {});
  const portrait = h("span"), names = h("select", { title: "Who should answer", "aria-label": "Who should answer", onchange: () => choose(names.value) });
  const input = h("input", { type: "text", value: draft, autocomplete: "off", "aria-label": "Ask or give a task", oninput: () => { draft = input.value; ready(); }, onkeydown: event => { if (event.key === "Enter" && !event.isComposing) { event.preventDefault(); submit(); } } });
  const micro = iconButton("mic", "Speak instead of typing", dictate), send = h("button", { type: "button", class: "send", title: "Send", "aria-label": "Send", onclick: () => submit() }, icon("send"));
  const line = h("div", { class: "composer today-ask" }, h("label", { class: "quick-who" }, portrait, names), input, micro, send);
  const orders = h("div", { class: "row wrap today-orders" });
  const need = h("section", { hidden: true }), work = h("section"), done = h("section", { hidden: true }), plan = h("section");
  const board = h("button", { type: "button", class: "vitals", title: "Open Hardware", hidden: true, onclick: () => go("/hardware") }), meters = new Map();
  const asking = h("div", { class: "stack" }), broken = h("div", { class: "list" });
  fill(need, h("h3", { class: "group-name" }, "Needs you"), asking, broken);
  root.append(h("div", { class: "page" }, h("div", { class: "inner today" }, h("div", { class: "head" }, h("div", { class: "grow" }, hello, day), board), h("div", { class: "stack" }, line, orders), h("div", { class: "today-grid" }, h("div", { class: "stack" }, need, work, done), h("div", { class: "stack" }, plan)))));

  const last = new Map();
  function draw(node, key, ...parts) {
    const now = JSON.stringify(key);
    if (last.get(node) === now) return;
    last.set(node, now);
    fill(node, ...parts.map(part => typeof part === "function" ? part() : part));
  }

  function greeting() {
    const hour = new Date().getHours(), name = (S.settings.user_name || "").trim();
    hello.textContent = `${hour >= 5 && hour < 12 ? "Good morning" : hour >= 12 && hour < 18 ? "Good afternoon" : "Good evening"}${name ? `, ${name}` : ""}`;
    day.textContent = new Date().toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" });
  }

  function choose(id) {
    const all = [...S.bots, ...S.groups];
    who = all.find(item => item.id === id) || someone(S.settings.last_bot) || S.bots[0] || null;
    fill(portrait, who ? face(who, 30) : icon("chat"));
    fill(names, all.map(item => h("option", { value: item.id, selected: item.id === who?.id }, item.name)));
    ready();
    const giver = someone(S.settings.briefing?.id);
    line.hidden = !who;
    fill(orders, who ? [
      button("Daily briefing", { icon: "sun", kind: "tiny", title: giver ? `${giver.name} tells you what was done and what is planned` : "Choose the bot that gives it", click: brief }),
      ORDERS.map(([name, mark, text]) => button(name, { icon: mark, kind: "tiny", title: `Ask ${who.name}`, click: () => submit(text) })),
    ] : h("div", { class: "note grow" }, icon("info"), h("span", { class: "grow" }, "Create a bot first. Then you can ask it here, and this page shows what it does."), button("Create a bot", { kind: "tiny main", click: () => createBot() })));
  }

  function ready() {
    input.placeholder = recording ? "Speak now, then press Enter" : who ? `Ask ${who.name}, or give a task` : "";
    send.disabled = sending || !recording && !input.value.trim();
  }

  async function brief() {
    const now = S.settings.briefing;
    if (!someone(now?.id)) return go(S.bots.length ? `/bot/${(bot(S.settings.last_bot) || S.bots[0]).id}/about` : "/chat");
    const chat = await run("briefing.now", { aloud: !!now.voice });
    if (chat?.id) open(chat);
  }

  function open(chat) {
    if (!S.chats.some(item => item.id === chat.id)) S.chats.unshift(chat);
    go(`/chat/${chat.id}`);
  }

  async function dictate() {
    if (!recording) {
      if (!await needVoice() || await run("dictation.start") === undefined) return;
      if (!live) return run("dictation.stop", { use: false });
      recording = true;
    } else {
      recording = false;
      const text = await run("dictation.stop");
      if (typeof text === "string" && text) draft = input.value = `${input.value} ${text}`.trim();
      else toast("Nothing was heard");
    }
    line.classList.toggle("recording", recording);
    fill(micro, icon(recording ? "check" : "mic"));
    micro.title = recording ? "Finish" : "Speak instead of typing";
    ready();
    input.focus();
  }

  async function submit(order) {
    if (recording) await dictate();
    const text = (order || input.value).trim();
    if (!who || !text || sending) return;
    if (!S.models.length) { go("/models"); return toast("Download a model first, then you can start"); }
    sending = true;
    ready();
    try {
      const chat = await run("chat.new", { bot_id: who.id, effort: who.effort || "medium" });
      if (!chat || !await run("chat.send", { chat_id: chat.id, text })) return;
      if (!order) draft = input.value = "";
      if (live) open(chat);
    } finally {
      sending = false;
      ready();
    }
  }

  function needs() {
    for (const [id, node] of cards) if (!S.approvals.some(item => item.id === id)) { node.remove(); cards.delete(id); }
    for (const item of S.approvals) if (!cards.has(item.id)) { const node = approvalCard(item, true); cards.set(item.id, node); asking.append(node); }
    const failed = S.tasks.filter(task => task.state === "failed" && task.updated > midnight(-1)).slice(0, 5);
    asking.hidden = !cards.size;
    broken.hidden = !failed.length;
    draw(broken, [Math.floor(Date.now() / 60000), S.settings.auto_resume, failed], () => failed.map(taskRow));
    need.hidden = !cards.size && !failed.length;
  }

  function works() {
    const asked = new Set(S.approvals.map(item => item.chat_id));
    const active = S.tasks.filter(task => (task.state === "running" || task.state === "waiting") && !asked.has(task.chat_id));
    const talking = [...S.runs.values()].filter(item => !asked.has(item.chat_id) && !active.some(task => task.id === item.task_id || task.chat_id === item.chat_id));
    draw(work, [Math.floor(Date.now() / 60000), active, talking.map(item => [item.chat_id, item.bot_id, item.label, !!chatOf(item.chat_id)]), S.bots.length], h("h3", { class: "group-name" }, "Working now"),
      () => active.length + talking.length ? h("div", { class: "list" }, active.map(taskRow), talking.map(item => h("div", { class: "item" }, face(bot(item.bot_id), 34), h("p", { class: "grow" }, h("b", {}, bot(item.bot_id)?.name || "A bot"), ` is ${item.label || "answering"}`), chatOf(item.chat_id) && iconButton("chat", "Open chat", () => go(`/chat/${item.chat_id}`)))))
        : h("div", { class: "list" }, h("div", { class: "item soft" }, icon("check"), h("p", { class: "grow" }, asked.size ? "Everybody is waiting for your answer above." : "Nobody is working at the moment."))));
    const ended = S.tasks.filter(task => task.state === "completed" && !task.part && (task.finished || task.updated) >= midnight()).sort((one, two) => (two.finished || two.updated) - (one.finished || one.updated)), shown = ended.slice(0, 5);
    done.hidden = !ended.length;
    draw(done, [shown.map(task => [task.id, task.title, task.finished]), ended.length], h("div", { class: "row today-title" }, h("h3", { class: "group-name grow" }, "Done today"), ended.length > shown.length && button(`All ${ended.length}`, { kind: "tiny plain", click: () => go("/tasks") })),
      () => h("div", { class: "list" }, shown.map(task => h("button", { type: "button", class: "item", onclick: () => go(chatOf(task.chat_id) ? `/chat/${task.chat_id}` : "/tasks") }, face(bot(task.bot_id), 28), h("span", { class: "grow cut" }, task.title), h("span", { class: "small num" }, clock(task.finished || task.updated))))));
  }

  function plans() {
    const now = Date.now() / 1000, start = midnight(), end = midnight(1), rows = [];
    for (const item of agenda.items) {
      if (item.end <= start && item.end > item.start) continue;
      const over = !item.whole && item.end <= now && item.end > item.start, going = !item.whole && item.start <= now && item.end > now;
      rows.push({ at: item.whole ? 0 : item.start, time: item.whole ? "All day" : item.start < start ? `To ${clock(item.end)}` : clock(item.start), mark: appIcon("gcalendar", "Google Calendar"), name: item.title, about: [going && `now, until ${clock(item.end)}`, item.place].filter(Boolean).join(", "), over, going, click: item.link && (() => run("link", { url: item.link })) });
    }
    for (const item of S.routines) {
      const owner = bot(item.bot_id);
      if (!owner) continue;
      const often = item.plan.kind === "interval", next = item.enabled && item.next_run >= start && item.next_run < end, before = item.last_run >= start && item.last_run < end, task = before && S.tasks.find(entry => entry.id === item.last_task), home = () => go(`/bot/${owner.id}/routines`);
      if (before && !(often && next)) rows.push({ at: item.last_run, time: clock(item.last_run), mark: face(owner, 24), name: item.title, about: { running: "working on it", waiting: "needs your OK", failed: "failed", stopped: "stopped" }[task?.state] || "", bad: task?.state === "failed", over: !["running", "waiting", "failed"].includes(task?.state), going: task?.state === "running", click: task && chatOf(task.chat_id) ? () => go(`/chat/${task.chat_id}`) : home });
      if (next) rows.push({ at: Math.max(item.next_run, now), time: clock(item.next_run), mark: face(owner, 24), name: item.title, about: often ? item.text : owner.name, click: home });
    }
    rows.sort((one, two) => one.at - two.at);
    const coming = S.routines.filter(item => item.enabled && item.next_run >= end && bot(item.bot_id)).sort((one, two) => one.next_run - two.next_run)[0];
    const open = rows.some(item => !item.over);
    const home = `/bot/${(bot(S.settings.last_bot) || S.bots[0])?.id}/routines`;
    draw(plan, [rows.map(({ mark, click, at, ...rest }) => rest), coming?.id, coming?.next_run, coming?.title, agenda.problem, S.bots.map(item => [item.name, item.avatar, item.colour]), home], h("div", { class: "row today-title" }, h("h3", { class: "group-name grow" }, "Planned for today"), S.bots.length > 0 && iconButton("plus", "Add a routine", () => go(home), "tiny")),
      () => h("div", { class: "list" }, rows.map(item => h(item.click ? "button" : "div", { class: `item plan ${item.over ? "over" : ""} ${item.going ? "going" : ""}`, ...(item.click ? { type: "button", onclick: item.click } : {}) }, h("span", { class: "small num plan-time" }, item.time), h("span", { class: "plan-mark" }, item.mark), h("span", { class: "grow" }, h("span", { class: "plan-name" }, item.name), item.about && h("small", { class: item.bad ? "bad" : "soft" }, item.about)), item.over && h("span", { class: "faint", title: "Over" }, icon("check")))),
        !rows.length && h("div", { class: "item plan-none soft small" }, "Nothing is planned. Tell a bot, for example, “every day at 7, read me the news”."),
        !open && coming && h("button", { type: "button", class: "item plan", onclick: () => go(`/bot/${coming.bot_id}/routines`) }, h("span", { class: "grow" }, h("small", { class: "soft" }, `Next, ${when(coming.next_run)}`), h("span", { class: "plan-name" }, coming.title)))),
      () => agenda.problem && h("div", { class: "note" }, icon("warn"), h("span", { class: "grow" }, agenda.problem)));
  }

  function meter(key, name, part, text) {
    if (!meters.has(key)) {
      const value = h("span", { class: "small num" }), bar = h("i");
      meters.set(key, { value, bar });
      board.append(h("span", { class: "vital" }, h("span", { class: "small faint" }, name), h("span", { class: "bar" }, bar), value));
    }
    meters.get(key).value.textContent = text;
    meters.get(key).bar.style.width = `${Math.max(0, Math.min(100, part))}%`;
  }

  async function measure() {
    if (!live) return;
    if (!document.hidden) try {
      const now = await api("hardware");
      meter("cpu", "Processor", now.busy, `${Math.round(now.busy)} %`);
      meter("ram", "Memory", now.memory.used / now.memory.total * 100, `${memory(now.memory.used)} of ${memory(now.memory.total)}`);
      const gpu = now.gpus.reduce((best, item) => !best || item.total > best.total ? item : best, null);
      if (gpu && gpu.busy !== null) meter("gpu", "Graphics card", gpu.busy, `${gpu.busy} %`);
      if (gpu?.total) meter("vram", "Graphics memory", gpu.used / gpu.total * 100, `${memory(gpu.used)} of ${memory(gpu.total)}`);
      board.hidden = false;
    } catch {}
    if (live) setTimeout(measure, 3000);
  }

  async function appointments() {
    try { agenda = await api("today"); } catch { return; }
    if (!live) return;
    plans();
    clearTimeout(again);
    if (agenda.problem) again = setTimeout(appointments, 50000);
  }

  function all() { greeting(); needs(); works(); plans(); }
  let soon = 0;
  const later = () => { if (!soon) soon = setTimeout(() => { soon = 0; if (live) all(); }, 200); };
  const pick = () => { if (document.activeElement !== names) choose(who?.id); later(); };
  choose();
  all();
  measure();
  appointments();
  const minute = setInterval(all, 30000), calendar = setInterval(() => { if (!document.hidden) appointments(); }, 200000);
  stops.push(...["tasks", "approvals", "run", "routines", "chats"].map(kind => on(kind, later)), ...["bots", "groups", "settings", "fresh"].map(kind => on(kind, pick)), on("bots", appointments), on("online", appointments));
  input.focus();
  return () => { live = false; clearInterval(minute); clearInterval(calendar); clearTimeout(soon); clearTimeout(again); stops.forEach(stop => stop()); if (recording) run("dictation.stop", { use: false }); };
}
