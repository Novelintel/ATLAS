import { appIcon, S, on, api, run, h, fill, icon, button, iconButton, toggle, set, face, toast, dialog, field, ago, memory, bytes, cost, clock, canCall, bot, chatOf, groupOf, go } from "./core.js";
import { brainView } from "./brain.js";
import { reachable } from "./profile.js";
import { peopleText } from "./people.js";

function sentence(task, name) {
  if (task.state === "running") return h("p", {}, h("b", {}, name), ` is currently ${task.activity || "working"}`);
  if (task.state === "waiting") return h("p", {}, h("b", {}, name), ` is ${task.activity || "waiting for you"}`);
  if (task.state === "completed") return h("p", {}, h("b", {}, name), ` completed ${task.title}`);
  if (task.state === "failed") return h("p", {}, h("b", {}, name), ` failed: ${task.title}`);
  return h("p", {}, h("b", {}, name), ` stopped: ${task.title}`);
}

export function taskRow(task) {
  const who = bot(task.bot_id), squad = groupOf(chatOf(task.chat_id)?.group), active = task.state === "running" || task.state === "waiting";
  const failed = task.state === "failed", over = failed && (task.tries > 6 || Date.now() / 1000 - task.updated > 172800), again = failed && S.settings.auto_resume && !over && task.retry_at;
  return h("div", { class: "item task" }, face(who, 34), h("div", { class: "grow" }, sentence(task, who?.name || "A bot"),
    h("p", { class: "small" }, active ? `${squad ? `${squad.name}: ` : ""}${task.title}, started ${ago(task.started)}${task.until ? `, works until ${new Date(task.until * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}` : ""}` : ago(task.finished || task.updated)),
    task.state === "failed" && h("p", { class: "small bad" }, `Reason: ${task.reason}`), again && h("p", { class: "small faint" }, task.retry_at * 1000 > Date.now() ? `ATLAS tries again in ${Math.max(1, Math.round((task.retry_at - Date.now() / 1000) / 60))} min` : "ATLAS tries again shortly"), over && h("p", { class: "small faint" }, "ATLAS tried it several times and stopped. Press Resume to try again"), task.state === "stopped" && task.reason && task.reason !== "You stopped it" && h("p", { class: "small faint" }, task.reason)),
    h("span", { class: `tag ${task.state === "completed" ? "good" : task.state === "failed" ? "bad" : active ? "accent" : ""}` }, active && h("span", { class: "dot live" }), { running: "Working", waiting: "Needs your OK", completed: "Completed", failed: "Failed", stopped: "Stopped" }[task.state]),
    active && button("Stop", { icon: "stop", kind: "tiny", click: () => run("task.stop", { id: task.id }) }),
    (task.state === "failed" || task.state === "stopped") && button("Resume", { icon: "play", kind: "tiny main", click: () => run("task.resume", { id: task.id }) }),
    chatOf(task.chat_id) && iconButton("chat", "Open chat", () => go(`/chat/${task.chat_id}`)), !active && iconButton("trash", "Remove from list", () => run("task.remove", { id: task.id })));
}

export function tasksView(root) {
  const inner = h("div", { class: "inner" });
  root.append(h("div", { class: "page" }, inner));
  let shown = 40;
  const groups = h("div", { class: "stack", style: "gap:26px" }), renew = h("span", {});
  const switchRenew = () => fill(renew, toggle(S.settings.auto_resume, value => set({ auto_resume: value }), "Resume failed tasks by itself"));
  switchRenew();
  inner.append(h("div", { class: "head" }, h("div", { class: "grow" }, h("h1", {}, "Tasks"), h("p", {}, "What your bots are doing, and what they have done.")), button("New task", { icon: "plus", kind: "main", click: newTask })), h("div", { class: "list" }, h("div", { class: "item" }, icon("refresh"), h("div", { class: "grow" }, h("b", {}, "Resume failed tasks by itself"), h("p", { class: "small" }, "ATLAS presses Resume for you when a task failed. Tasks that you stopped stay stopped.")), renew)), groups);

  function draw() {
    const active = S.tasks.filter(task => task.state === "running" || task.state === "waiting"), failed = S.tasks.filter(task => task.state === "failed"), done = S.tasks.filter(task => task.state === "completed" || task.state === "stopped");
    if (!S.tasks.length) return fill(groups, h("div", { class: "empty" }, icon("tasks"), h("h2", {}, "No tasks yet"), h("p", {}, "Give a bot something to do in a chat, or start a task here. It keeps working in the background, also for hours.")));
    fill(groups, [["Working now", active], ["Needs attention", failed], ["Finished", done.slice(0, shown)]].map(([name, list]) => list.length > 0 && h("section", {}, h("h3", { class: "group-name" }, name), h("div", { class: "list" }, list.map(taskRow)))), done.length > shown && button("Show more", { kind: "plain", click: () => { shown += 60; draw(); } }));
  }

  function newTask() {
    if (!S.bots.length) return toast("Create a bot first");
    const who = h("select", {}, S.bots.map(item => h("option", { value: item.id, selected: item.id === S.settings.last_bot }, item.name)));
    const title = h("input", { type: "text", placeholder: "Wiki search on frogs" }), text = h("textarea", { rows: 5, placeholder: "Describe what should be done and where the result should go." });
    const long = h("select", {}, [[0, "Until it is finished"], [30, "Keep working for 30 minutes"], [60, "Keep working for 1 hour"], [180, "Keep working for 3 hours"], [480, "The whole night, 8 hours"], [720, "12 hours"]].map(([value, name]) => h("option", { value }, name)));
    dialog("New task", [field("Bot", who), field("Title", title), field("Task", text), field("How long", long)], [{ name: "Cancel", kind: "plain" }, { name: "Start", kind: "main", run: async () => await run("task.start", { bot_id: who.value, title: title.value, instructions: text.value, minutes: Number(long.value) }) ? undefined : false }]);
  }
  draw();
  const timer = setInterval(draw, 30000);
  const stops = [on("tasks", draw), on("bots", draw), on("settings", () => { switchRenew(); draw(); })];
  return () => { clearInterval(timer); stops.forEach(stop => stop()); };
}

export function sharedView(root) {
  const page = h("div", { class: "page full profile" }, h("div", { class: "profile-top" }, h("div", { class: "grow" }, h("h1", {}, "Second Brain"), h("p", { class: "soft" }, "Shared by all bots. They collect skills, tips and lessons here that help the others. Nothing personal gets in."))));
  const body = h("div", { class: "profile-body" });
  page.append(body);
  root.append(page);
  return brainView(body, "shared");
}

export function inboxView(root) {
  const inner = h("div", { class: "inner" });
  root.append(h("div", { class: "page" }, inner));
  const chip = (mark, name, state, about, click) => h("button", { type: "button", class: `link-chip ${state}`, title: about, "aria-label": `${name}: ${about}`, onclick: click }, icon(mark), name, h("span", { class: "dot" }));
  const line = ({ mark, name, way, about, state, click, chips = [] }) => h("div", { class: "item inbox-line" }, h("button", { type: "button", class: "inbox-main", onclick: click }, mark, h("span", { class: "grow" }, h("b", {}, name, way && h("small", { class: "tag" }, way)), h("span", { class: "small cut soft" }, about))), chips, !chips.length && state && h("span", { class: `dot ${state}` }));

  function talks(who) {
    const now = Date.now() / 1000, calls = (S.settings.app_calls || []).filter(item => item.bot_id === who.id && (!item.until || item.until > now)), used = new Set(), more = () => go("/settings/more"), here = () => go(`/bot/${who.id}/channels`);
    const missing = !S.settings.desktop ? "Switch on “See and control the desktop” under Settings, Safety" : !S.settings.call_bridge ? "Switch on “Call microphone for other apps” under Settings, Optional features" : "";
    const picks = list => { const end = list.every(item => item.until) ? `, until ${clock(Math.max(...list.map(item => item.until)))}` : ""; return chip("phone", "Calls", missing ? "warn" : "good", missing || `${who.name} picks up when ${[...new Set(list.map(item => item.caller))].join(" or ")} calls${end}`, more); };
    const lines = (who.channels || []).map(item => {
      const state = S.channels[item.id] || {}, app = item.kind === "app", chat = S.chats.find(entry => entry.channel === item.id && entry.kind === "channel" && !entry.next && !entry.guest), tone = state.state === "online" ? "good" : state.state === "error" ? "bad" : "warn";
      const own = app ? calls.filter(entry => entry.app.toLowerCase() === (item.app || item.name).toLowerCase()) : [];
      own.forEach(entry => used.add(entry.id));
      const about = state.problem || (item.owner ? [app && !item.caller ? "" : `Messages with ${item.owner_name || "you"}`, peopleText(item)].filter(Boolean).join(". ") : "Waiting for the pairing code"), open = () => chat ? go(`/chat/${chat.id}`) : app ? more() : here();
      const phone = app ? own.length ? picks(own) : chip("phone", "Calls", "off", "Off. Set it up under Settings, Optional features", more) : canCall(item) && chip("phone", "Calls", item.calls ? tone : "off", item.calls ? item.caller ? `${who.name} picks up when ${item.caller} calls` : `On. ${who.name} joins you in the voice channel${item.room ? ` ${item.room}` : ""}` : "Off. Switch them on in the profile under Messaging", here);
      return line({ mark: appIcon(item.kind, item.name, item.url || ""), name: item.name, way: app ? "App on this computer" : item.kind === "website" ? "Website" : "Direct connection", about, click: open, chips: [chip("chat", "Messages", tone, about, open), phone].filter(Boolean) });
    });
    const rest = new Map();
    for (const item of calls) if (!used.has(item.id)) rest.set(item.app.toLowerCase(), [...(rest.get(item.app.toLowerCase()) || []), item]);
    for (const list of rest.values()) lines.push(line({ mark: appIcon("app", list[0].app), name: list[0].app, way: "App on this computer", about: missing || `Calls from ${[...new Set(list.map(item => item.caller))].join(", ")}`, click: more, chips: [chip("chat", "Messages", "off", "Off. Set it up under Settings, Optional features", more), picks(list)] }));
    return lines;
  }

  function draw() {
    const groups = S.bots.map(who => {
      const spoken = talks(who), linked = [
        ...(who.apps || []).map(item => line({ mark: appIcon(item.app, item.name), name: item.name, about: item.who ? `Connected as ${item.who}` : "Connected app", state: "good", click: () => go(`/bot/${who.id}/apps`) })),
        ...(who.accounts || []).map(item => line({ mark: appIcon("", item.name, item.url || ""), name: item.name, about: `${item.user}${item.url ? `, ${item.url.replace(/^https?:\/\//, "")}` : ""}`, click: () => item.url ? run("account.open", { bot_id: who.id, url: item.url }) : go(`/bot/${who.id}/accounts`) })),
      ];
      return h("section", {}, h("button", { type: "button", class: "row group-bot", onclick: () => go(`/bot/${who.id}`) }, face(who, 28), h("h2", {}, who.name)),
        spoken.length > 0 && [linked.length > 0 && h("h3", { class: "group-name" }, "Messages and calls"), h("div", { class: "list" }, spoken)],
        linked.length > 0 && [spoken.length > 0 && h("h3", { class: "group-name", style: "margin-top:16px" }, "Apps and accounts"), h("div", { class: "list" }, linked)],
        !spoken.length && !linked.length && h("div", { class: "row soft small" }, "Nothing linked yet.", button("Link a messaging app", { kind: "tiny plain", click: () => go(`/bot/${who.id}/channels`) }), button("Link another app", { kind: "tiny plain", click: () => go(`/bot/${who.id}/apps`) })));
    });
    fill(inner, h("div", { class: "head" }, h("div", { class: "grow" }, h("h1", {}, "Inbox"), h("p", {}, "Every app and website your bots are linked to, whether directly, through its website or through the app on this computer."))), S.bots.some(who => who.channels?.length) && reachable(), S.bots.length ? groups : h("div", { class: "empty" }, icon("inbox"), "Create a bot first, then link its apps in the profile."));
  }
  draw();
  const timer = setInterval(draw, 60000), stops = ["bots", "channel", "chats", "settings", "app_calls", "bridge"].map(kind => on(kind, draw));
  return () => { clearInterval(timer); stops.forEach(stop => stop()); };
}

function track(title) {
  const past = [];
  const now = h("span", { class: "figure num" }), about = h("p", { class: "small soft" });
  const area = h("div", { class: "track" });
  const tip = h("div", { class: "tip" });
  const node = h("section", { class: "gauge" }, h("header", {}, h("h3", {}, title), now), area, about);
  const NS = "http://www.w3.org/2000/svg";
  const make = (tag, values) => { const part = document.createElementNS(NS, tag); for (const [key, value] of Object.entries(values)) part.setAttribute(key, value); return part; };
  const svg = make("svg", { viewBox: "0 0 300 74", preserveAspectRatio: "none", role: "img", "aria-label": `${title} in the last two minutes` });
  const fillPart = make("path", { class: "area" }), linePart = make("path", { class: "line" }), cross = make("line", { class: "cross", y1: 0, y2: 74, visibility: "hidden" });
  for (const y of [1, 37, 73]) svg.append(make("line", { class: "grid", x1: 0, x2: 300, y1: y, y2: y }));
  svg.append(fillPart, linePart, cross);
  area.append(svg, tip);
  const COUNT = 80;
  area.onpointermove = event => {
    const box = area.getBoundingClientRect(), place = Math.round((event.clientX - box.left) / box.width * (COUNT - 1)) - (COUNT - past.length), item = past[place];
    if (!item) return area.onpointerleave();
    const x = (place + COUNT - past.length) / (COUNT - 1);
    cross.setAttribute("x1", x * 300); cross.setAttribute("x2", x * 300); cross.setAttribute("visibility", "visible");
    tip.textContent = `${Math.round(item.value)} %, ${Math.round((Date.now() - item.time) / 1000)} s ago`;
    tip.style.left = `${Math.min(78, Math.max(0, x * 100 - 12))}%`;
    tip.classList.add("show");
  };
  area.onpointerleave = () => { cross.setAttribute("visibility", "hidden"); tip.classList.remove("show"); };
  return { node, add(value, text, detail) {
    past.push({ value, time: Date.now() });
    if (past.length > COUNT) past.shift();
    now.textContent = text;
    about.textContent = detail;
    const points = past.map((item, place) => `${((place + COUNT - past.length) / (COUNT - 1) * 300).toFixed(1)},${(73 - Math.min(100, item.value) * 0.72).toFixed(1)}`);
    linePart.setAttribute("d", `M${points.join("L")}`);
    fillPart.setAttribute("d", `M${points.join("L")}L300,74L${((COUNT - past.length) / (COUNT - 1) * 300).toFixed(1)},74Z`);
  } };
}

export function hardwareView(root) {
  const inner = h("div", { class: "inner" }), grid = h("div", { class: "gauges" }), engine = h("div", {}), system = h("p", {});
  inner.append(h("div", { class: "head" }, h("div", { class: "grow" }, h("h1", {}, "Hardware"), system)), grid, engine);
  root.append(h("div", { class: "page" }, inner));
  const tracks = {};
  const add = (key, title, ...values) => { if (!tracks[key]) { tracks[key] = track(title); grid.append(tracks[key].node); } tracks[key].add(...values); };
  let live = true;
  async function tick() {
    if (!live) return;
    try {
      const now = await api("hardware");
      system.textContent = `${now.cpu}, ${now.cores} cores, ${memory(now.memory.total)} memory${now.gpus.length ? `, ${now.gpus.map(gpu => gpu.name).join(", ")}` : ""}`;
      add("cpu", "Processor", now.busy, `${Math.round(now.busy)} %`, `${now.threads} threads${now.heat ? `, ${now.heat} °C` : ""}`);
      add("ram", "Memory (RAM)", now.memory.used / now.memory.total * 100, memory(now.memory.used), `of ${memory(now.memory.total)}${now.engine_memory ? `, the model uses ${memory(now.engine_memory)}${now.engine_ready > 1e9 ? ` and keeps ${memory(now.engine_ready)} ready` : ""}` : ""}`);
      now.gpus.forEach((gpu, place) => {
        const name = now.gpus.length > 1 ? ` ${place + 1}` : "";
        if (gpu.busy !== null) add(`gpu${place}`, `Graphics card${name}`, gpu.busy, `${gpu.busy} %`, `${gpu.name}${gpu.heat ? `, ${gpu.heat} °C` : ""}${gpu.watts ? `, ${Math.round(gpu.watts)} W` : ""}`);
        add(`vram${place}`, gpu.shared ? `Shared graphics memory${name}` : `Graphics memory (VRAM)${name}`, gpu.used / gpu.total * 100, memory(gpu.used), `of ${memory(gpu.total)}`);
      });
      const use = now.power, watts = use.graphics + use.processor, price = cost(watts * 3600);
      add("power", "Electricity", watts / use.limit * 100, `${Math.round(watts)} W`, [use.both ? "graphics and processor" : [use.graphics > 0 && `graphics card ${Math.round(use.graphics)} W`, `processor ${use.exact ? "" : "about "}${Math.round(use.processor)} W`].filter(Boolean).join(", "), price && `${price} an hour`].filter(Boolean).join(", "));
      const model = S.models.find(item => item.id === now.engine.model), plan = now.engine.plan, on = now.engine.state === "ready" || now.engine.state === "on" || now.engine.model && now.engine.state !== "off";
      fill(engine, h("section", {}, h("h3", { class: "group-name" }, "How the work is shared"), h("div", { class: "list" }, h("div", { class: "item" }, icon("models"), h("div", { class: "grow" }, h("b", {}, on && model ? model.name : "No model is loaded"), h("p", { class: "small" }, on && now.engine.summary ? now.engine.summary : "ATLAS loads the model with your next message and frees the memory again after a while.")), now.engine.speed > 0 && on && h("span", { class: "tag num" }, `${now.engine.speed} tokens/s`), on && model && button("Free memory", { kind: "tiny", click: async () => { const done = await run("model.unload"); if (done === false) toast("The model is working at the moment"); } })),
        on && plan && h("div", { class: "item" }, h("div", { class: "split grow" }, h("div", { style: `flex:${Math.max(1, plan.vram || 0)}`, class: plan.vram ? "" : "none" }, h("i", { class: "one" }), h("span", { class: "small" }, `Graphics card ${bytes(plan.vram || 0)}`)), h("div", { style: `flex:${Math.max(1, plan.ram || 0)}`, class: plan.ram > 5e7 ? "" : "none" }, h("i", { class: "two" }), h("span", { class: "small" }, `Memory ${bytes(plan.ram || 0)}`)))),
        h("div", { class: "item" }, icon("folder"), h("div", { class: "grow" }, h("b", {}, "Disk"), h("p", { class: "small" }, `${bytes(now.disk.free)} free of ${bytes(now.disk.total)}`))))));
    } catch { system.textContent = "No data at the moment"; }
    setTimeout(tick, 1500);
  }
  tick();
  return () => { live = false; };
}
