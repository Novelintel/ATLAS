export const S = { bots: [], groups: [], chats: [], tasks: [], models: [], routines: [], approvals: [], runs: new Map(), jobs: new Map(), channels: {}, settings: {}, engine: {} };
const listeners = new Map();

export function on(kind, handler) {
  if (!listeners.has(kind)) listeners.set(kind, new Set());
  listeners.get(kind).add(handler);
  return () => listeners.get(kind).delete(handler);
}

export function fire(kind, data = {}) {
  for (const handler of [...(listeners.get(kind) || [])]) {
    try { handler(data); } catch (error) { console.error(kind, error); }
  }
}

export async function api(name, values = {}) {
  let answer;
  try {
    answer = await fetch(`/api/${name}`, { method: "POST", headers: { "X-Atlas": "1", "Content-Type": "application/json" }, body: JSON.stringify(values) });
  } catch {
    throw new Error("ATLAS is not running anymore. Start it again from the app menu");
  }
  const body = await answer.json();
  if (!answer.ok) throw new Error(body.error || "Something went wrong");
  return body.result;
}

export async function run(name, values, done) {
  try {
    const result = await api(name, values);
    if (done) toast(done);
    return result === null || result === undefined ? true : result;
  } catch (error) {
    toast(error.message, "error");
    return undefined;
  }
}

export async function upload(file, progress) {
  return new Promise((resolve, reject) => {
    const call = new XMLHttpRequest();
    call.open("POST", `/upload?name=${encodeURIComponent(file.name || "picture.png")}`);
    call.setRequestHeader("X-Atlas", "1");
    call.upload.onprogress = event => progress?.(event.loaded / event.total);
    call.onload = () => {
      const body = JSON.parse(call.responseText || "{}");
      call.status === 200 ? resolve(body.result) : reject(new Error(body.error || "Upload failed"));
    };
    call.onerror = () => reject(new Error("Upload failed"));
    call.send(file);
  });
}

export function chooseFile(accept, many = false) {
  return new Promise(resolve => {
    const input = h("input", { type: "file", accept, multiple: many, style: "display:none" });
    input.onchange = () => { resolve([...input.files]); input.remove(); };
    input.oncancel = () => { resolve([]); input.remove(); };
    document.body.append(input);
    input.click();
  });
}

export function h(tag, props, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key === "value") node.value = value;
    else if (key === "html") node.innerHTML = value;
    else if (key === "ref") value(node);
    else node.setAttribute(key, value === true ? "" : value);
  }
  add(node, children);
  return node;
}

function add(node, children) {
  for (const child of children.flat(Infinity)) {
    if (child === undefined || child === null || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

export function fill(node, ...children) {
  node.replaceChildren();
  return add(node, children);
}

const PATHS = {
  up: "M7 14l5-5 5 5", users: "M9 6a3 3 0 100 6 3 3 0 000-6zM3 19c.400-3.500 3-5 6-5s5.600 1.500 6 5M15.500 6.500a2.700 2.700 0 010 5.300M17 14.300c2.300.400 3.700 1.900 4 4.700", sun: "M12 8a4 4 0 100 8 4 4 0 000-8zM12 3v2M12 19v2M3 12h2M19 12h2M5.600 5.600L7 7M17 17l1.400 1.400M18.400 5.600L17 7M7 17l-1.400 1.400",
  undo: "M9 6L4.500 10.500 9 15M5 10.500h9a5 5 0 010 10h-3", branch: "M7 8a2 2 0 100-4 2 2 0 000 4zM7 20a2 2 0 100-4 2 2 0 000 4zM17 10a2 2 0 100-4 2 2 0 000 4zM7 8v8M17 10c0 4-10 2-10 6", teach: "M9 11V5.500a1.500 1.500 0 013 0V11M12 10.500V9a1.500 1.500 0 013 0v2M15 11a1.500 1.500 0 013 0v4a5.500 5.500 0 01-5.500 5.500c-2.500 0-3.700-1-5-3L5 14.500a1.500 1.500 0 012.500-1.700L9 14.500V11", bolt: "M13 3L5 14h6l-1 7 8-11h-6z", ear: "M7 10a5 5 0 0110 0c0 3.500-3.500 4-3.500 7a3 3 0 01-5.500 1.700M10 10.500a2 2 0 114 0c0 1.500-1.500 1.700-1.500 3",
  cloud: "M7.500 18.500a4.300 4.300 0 01-.6-8.550A5.600 5.600 0 0117.700 11a3.800 3.800 0 01-.7 7.500z", today: "M5 6h14v14H5zM5 10.500h14M9 3.500v4M15 3.500v4M9.300 15.200l2 2 3.600-3.700", chat: "M4 5h16v11H9l-5 4z", tasks: "M4 6l1.5 1.5L8 5M4 12l1.5 1.5L8 11M4 18l1.5 1.5L8 17M12 6.5h8M12 12.5h8M12 18.5h8", brain: "M12 9.5a2.5 2.5 0 100 5 2.5 2.5 0 000-5zM3 12c0-2.8 4-5 9-5s9 2.200 9 5-4 5-9 5-9-2.200-9-5zM17.500 5.500v.01M6 18.500v.01",
  inbox: "M4 13l2.500-8h11L20 13v6H4zM4 13h5l1 2.500h4l1-2.500h5", hardware: "M7 7h10v10H7zM10 3v4M14 3v4M10 17v4M14 17v4M3 10h4M3 14h4M17 10h4M17 14h4", settings: "M4 7h9M17 7h3M4 17h3M11 17h9M15 4.800a2.200 2.200 0 100 4.400 2.200 2.200 0 000-4.400zM9 14.800a2.200 2.200 0 100 4.400 2.200 2.200 0 000-4.400z",
  models: "M12 3l8 4.500v9L12 21l-8-4.500v-9zM4 7.500l8 4.500 8-4.500M12 12v9", lab: "M9 3h6M10 3v6l-5 9a2 2 0 002 3h10a2 2 0 002-3l-5-9V3M7.500 15h9", plus: "M12 5v14M5 12h14", send: "M12 19V5M6 11l6-6 6 6", stop: "M7 7h10v10H7z", mic: "M12 4a3 3 0 013 3v4a3 3 0 01-6 0V7a3 3 0 013-3zM6 11a6 6 0 0012 0M12 17v3", micoff: "M9 5.500A3 3 0 0115 7v4M9 9v2a3 3 0 004.500 2.600M6 11a6 6 0 009.500 4.900M12 17v3M4 4l16 16",
  eye: "M2.500 12s3.500-6.500 9.500-6.500 9.500 6.500 9.500 6.500-3.500 6.500-9.500 6.500S2.500 12 2.500 12zM12 9a3 3 0 100 6 3 3 0 000-6z",
  phone: "M6 4h3l1.500 4.500L8.500 10a11 11 0 005.500 5.500l1.500-2L20 15v3a2 2 0 01-2 2A14 14 0 014 6a2 2 0 012-2z", copy: "M9 9h10v11H9zM5 15V4h10", speaker: "M5 10v4h3l4 3.500v-11L8 10zM15.500 9.500a3.500 3.500 0 010 5M18 7a7 7 0 010 10", more: "M5 12v.01M12 12v.01M19 12v.01", close: "M6 6l12 12M18 6L6 18", check: "M5 12.500l4.500 4.500L19 7.500", down: "M7 10l5 5 5-5", next: "M10 7l5 5-5 5", back: "M14 7l-5 5 5 5",
  search: "M11 5a6 6 0 100 12 6 6 0 000-12zM15.500 15.500L20 20", trash: "M5 7h14M10 7V4.500h4V7M7 7l1 13h8l1-13", edit: "M5 19l1-4L16 5l3 3L9 18zM14 7l3 3", archive: "M4 5h16v4H4zM5.500 9v10h13V9M10 13h4", file: "M7 3h7l4 4v14H7zM14 3v4h4", folder: "M3 6h6l2 2.500h10V19H3z", image: "M4 5h16v14H4zM4 16l5-5 4 4 3-2.500 4 3.500M15.500 9v.01", download: "M12 4v11M7.500 11l4.500 4.500 4.500-4.500M5 20h14", upload: "M12 15V4M7.500 8.500L12 4l4.500 4.500M5 20h14",
  clock: "M12 4a8 8 0 100 16 8 8 0 000-16zM12 8v4.500l3 2", play: "M8 5l11 7-11 7z", refresh: "M19 12a7 7 0 11-2-5l2 2M19 4v5h-5", shield: "M12 3l8 3v6c0 4.500-3.500 7.500-8 9-4.500-1.500-8-4.500-8-9V6z", link: "M10 14a4 4 0 005.700 0l3-3a4 4 0 00-5.700-5.700l-1 1M14 10a4 4 0 00-5.700 0l-3 3a4 4 0 005.700 5.700l1-1", user: "M12 5a3.500 3.500 0 100 7 3.500 3.500 0 000-7zM5 20c.500-4 3.500-6 7-6s6.500 2 7 6", spark: "M12 4c.500 4.500 3 7 7.500 8-4.500.500-7 3-7.500 8-.500-4.500-3-7.500-7.500-8C9 11 11.500 8.500 12 4z",
  help: "M12 4a8 8 0 100 16 8 8 0 000-16zM9.700 10a2.300 2.300 0 113.400 2c-.700.400-1.100.900-1.100 1.700M12 16.300v.01",
  tool: "M14.500 6a4 4 0 01-5 5L5 15.500a2 2 0 003 3L12.500 14a4 4 0 005-5L15 11.500 12.500 9z", side: "M4 5h16v14H4zM9.500 5v14", info: "M12 4a8 8 0 100 16 8 8 0 000-16zM12 11v5M12 8v.01", warn: "M12 4l9 16H3zM12 10v4M12 17v.01", list: "M8 6h12M8 12h12M8 18h12M4 6v.01M4 12v.01M4 18v.01", graph: "M6 6a2 2 0 100 .01M18 8a2 2 0 100 .01M10 18a2 2 0 100 .01M7.500 7l8.500 1M7 8l2.500 8M16.500 9.500L11.500 16.500", bell: "M6 16V11a6 6 0 0112 0v5l1.500 2h-15zM10 20.500h4", power: "M12 4v8M7 7a7 7 0 1010 0", globe: "M12 4a8 8 0 100 16 8 8 0 000-16zM4 12h16M12 4c-5 5-5 11 0 16M12 4c5 5 5 11 0 16", key: "M8 11a4 4 0 100 8 4 4 0 000-8zM11 12.500L19 4.500M16 7.500l2.500 2.500",
  offline: "M3 9.500a14 14 0 014-2.600M10.500 6.100A14 14 0 0121 9.500M6.500 13a9 9 0 013.500-2M14.500 11.200a9 9 0 013 1.800M9.500 16.500a4 4 0 015 0M12 19.500v.01M4 4l16 16", online: "M3 9.500a14 14 0 0118 0M6.500 13a9 9 0 0111 0M9.500 16.500a4 4 0 015 0M12 19.500v.01", flask: "M9 3h6M10 3v6l-5 9a2 2 0 002 3h10a2 2 0 002-3l-5-9V3M7.500 15h9", orbits: "M12 10a2 2 0 100 4 2 2 0 000-4zM3.500 16.500C2 14 5 9 10.500 6S21 4.500 21.500 7.500 19 15 13.500 18 5 19 3.500 16.500zM19 17v.01M6 6v.01",
  mind: "M9.500 4.500a2.800 2.800 0 00-2.800 2.700A3 3 0 004.500 10c0 .800.300 1.500.800 2a3.200 3.200 0 001.200 5.400A2.800 2.800 0 0012 18.500V6.500a2.300 2.300 0 00-2.500-2zM14.500 4.500a2.800 2.800 0 012.800 2.700A3 3 0 0119.500 10c0 .800-.300 1.500-.800 2a3.200 3.200 0 01-1.200 5.400A2.800 2.800 0 0112 18.500M9 9.500c-1 0-1.700.500-2 1.300M15 13.500c1 0 1.700-.400 2-1.200",
  orbs: "M9 5a5.500 5.500 0 100 11A5.500 5.500 0 009 5zM17.500 12a3.500 3.500 0 100 7 3.500 3.500 0 000-7zM17.500 4.500a1.700 1.700 0 100 3.400 1.700 1.700 0 000-3.400zM6.500 9.500A2.800 2.800 0 018.800 7.700",
  tree: "M12 21v-8M12 16.500l3.500-3M12 14.500L9 12M7.500 15A4 4 0 016 7.500 6 6 0 0117.500 7 4.200 4.200 0 0117 15", city: "M4 20V11h5v9M9 20V4h6v16M15 20V9h5v11M3 20h18M12 7.500v.01M12 11v.01M12 14.500v.01M17.500 12.500v.01M17.500 16v.01M6.500 14.500v.01", filter: "M4 6h16M7 12h10M10.500 18h3",
  puzzle: "M4 9h4a2 2 0 114 0h4v4a2 2 0 110 4v3H4z", chart: "M5 20V10M11 20V4M17 20v-7M3 20h18", sliders: "M4 7h9M17 7h3M4 17h3M11 17h9M15 4.800a2.200 2.200 0 100 4.400 2.200 2.200 0 000-4.400zM9 14.800a2.200 2.200 0 100 4.400 2.200 2.200 0 000-4.400z",
};

export function icon(name) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  node.setAttribute("viewBox", "0 0 24 24");
  node.setAttribute("class", "i");
  node.setAttribute("aria-hidden", "true");
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path.setAttribute("d", PATHS[name] || PATHS.info);
  node.append(path);
  return node;
}

export function logo() {
  return h("span", { html: '<svg viewBox="0 0 32 32" fill="none" stroke-linecap="round" stroke-linejoin="round"><circle cx="16" cy="16.500" r="11.500" stroke="var(--accent)" stroke-width="1.700" stroke-dasharray="58 14.200" stroke-dashoffset="-10.500"/><path d="M10 23.500l6-14.500 6 14.500M12.800 18.800q3.200 1.800 6.400 0" stroke="currentColor" stroke-width="2.200"/><circle cx="24.300" cy="8.300" r="2" fill="var(--accent)"/></svg>' }).firstChild;
}

export function button(text, options = {}) {
  const { icon: mark, kind = "", click, ...rest } = options;
  return h("button", { type: "button", class: `btn ${kind}`, onclick: click, ...rest }, mark && icon(mark), text);
}

export function iconButton(name, title, click, kind = "") {
  return h("button", { type: "button", class: `icon ${kind}`, title, "aria-label": title, onclick: click }, icon(name));
}

export function toggle(value, change, label) {
  const node = h("button", { type: "button", role: "switch", class: "switch", "aria-checked": String(!!value), "aria-label": label });
  node.onclick = async () => {
    const next = node.getAttribute("aria-checked") !== "true";
    node.setAttribute("aria-checked", String(next));
    if (await change(next) === undefined) node.setAttribute("aria-checked", String(!next));
  };
  return node;
}

export function segment(options, value, change) {
  const node = h("div", { class: "seg", role: "group" });
  for (const option of options) {
    const part = h("button", { type: "button", class: option.id === value ? "on" : "", "aria-pressed": String(option.id === value) }, option.icon && icon(option.icon), option.name);
    part.onclick = () => {
      for (const other of node.children) { other.classList.toggle("on", other === part); other.setAttribute("aria-pressed", String(other === part)); }
      change(option.id);
    };
    node.append(part);
  }
  return node;
}

export function field(name, control, help) {
  return h("label", { class: "field" }, h("span", {}, name), control, help && h("small", {}, help));
}

export function face(who, size = 34) {
  if (who?.members) {
    const crew = who.members.map(bot).filter(Boolean).slice(0, 4), part = Math.floor(size * (crew.length > 2 ? 0.47 : 0.64));
    return h("span", { class: `crowd n${crew.length}`, style: `width:${size}px;height:${size}px`, "aria-hidden": "true" }, crew.length ? crew.map(item => face(item, part)) : icon("users"));
  }
  const name = who?.name || "?";
  const node = h("span", { class: "face", style: `width:${size}px;height:${size}px;font-size:${Math.round(size * 0.44)}px;--c:var(--${who?.colour || "sand"})`, "aria-hidden": "true" });
  if (who?.avatar) node.append(h("img", { src: `/media?path=${encodeURIComponent(who.avatar)}`, alt: "" }));
  else node.append([...name][0]?.toUpperCase() || "?");
  return node;
}

const LOGOS = new Set("airtable app asana calendly clickup cloudflare coingecko currency custom deepl discord email figma gcalendar gcontacts gdocs gdrive github gitlab gmail grafana gsheets gtasks homeassistant hubspot huggingface intercom jira linear mail mailchimp matrix mcp metabase notion pexels pipedrive plausible posthog sentry slack sqlite stripe supabase telegram messages sms imessage bluebubbles todoist trello typeform unsplash vercel weather webflow website wikipedia wise wordpress ynab youtube zendesk dropbox facebook instagram linkedin messenger outlook paypal proton reddit signal spotify teams whatsapp".split(" "));
const SITES = { "mail.google.com": "gmail", "gmail.com": "gmail", "calendar.google.com": "gcalendar", "drive.google.com": "gdrive", "docs.google.com": "gdocs", "web.telegram.org": "telegram", "outlook.live.com": "outlook", "outlook.office.com": "outlook", "outlook.com": "outlook", "teams.microsoft.com": "teams", "teams.live.com": "teams", "app.element.io": "matrix", "teams.cloud.microsoft": "teams", "messages.google.com": "messages" };

export function appIcon(id, name = "", url = "") {
  let known = LOGOS.has(id) ? id : "";
  if (!known || known === "website" || known === "app") {
    const host = (url.match(/^(?:https?:\/\/)?(?:www\.)?([^/:?#]+)/) || [])[1] || "", first = host.split(".").at(-2) || "";
    const title = name.toLowerCase().replace(/[^a-z]/g, ""), word = name.toLowerCase().split(/[^a-z]+/)[0];
    known = SITES[host] || [first, title, word].find(item => LOGOS.has(item)) || known;
  }
  return h("span", { class: `letter ${known ? "logo" : ""}`, "aria-hidden": "true" }, known ? h("img", { src: `/icons/${known}.svg`, alt: "" }) : (name || "?")[0].toUpperCase());
}

export function orbit() {
  return h("span", { class: "orbit", "aria-hidden": "true" }, h("i"), h("i"));
}

export function toast(text, kind = "", act) {
  const node = h("div", { class: `toast ${kind}` }, h("span", { class: "grow" }, text), act && button(act.name, { kind: "tiny", click: () => { act.run(); leave(); } }));
  const leave = () => { node.classList.add("leave"); setTimeout(() => node.remove(), 220); };
  document.getElementById("toasts").append(node);
  setTimeout(leave, act ? 9000 : kind === "error" ? 7000 : 3600);
}

export function dialog(title, body, actions = [], wide = false) {
  const layer = document.getElementById("layer");
  const before = document.activeElement;
  const box = h("div", { class: `dialog ${wide ? "wide" : ""}`, role: "dialog", "aria-modal": "true", "aria-label": title });
  const veil = h("div", { class: "veil" }, box);
  let left = false;
  const close = () => {
    if (left) return;
    left = true;
    veil.classList.add("leave");
    document.removeEventListener("keydown", keys, true);
    setTimeout(() => veil.remove(), 160);
    before?.focus?.();
    handle.closed?.();
  };
  const handle = { close, box, veil };
  const keys = event => {
    if (layer.lastElementChild !== veil) return;
    if (event.key === "Escape") { event.stopPropagation(); close(); }
    if (event.key === "Tab") {
      const stops = [...box.querySelectorAll("button:not(:disabled),input,textarea,select,a[href]")].filter(node => node.offsetParent);
      if (!stops.length) return;
      if (event.shiftKey && document.activeElement === stops[0]) { event.preventDefault(); stops.at(-1).focus(); }
      else if (!event.shiftKey && document.activeElement === stops.at(-1)) { event.preventDefault(); stops[0].focus(); }
    }
  };
  box.append(h("header", {}, h("h2", { class: "grow" }, title), iconButton("close", "Close", close)), h("div", { class: "body" }, body));
  if (actions.length) box.append(h("footer", {}, actions.map(item => button(item.name, { kind: item.kind || "", click: async event => {
    const node = event.currentTarget;
    node.disabled = true;
    try { if (await item.run?.() !== false) close(); } finally { node.disabled = false; }
  } }))));
  veil.addEventListener("mousedown", event => { if (event.target === veil) close(); });
  document.addEventListener("keydown", keys, true);
  layer.append(veil);
  (box.querySelector(".body input:not([type=file]),.body textarea") || box.querySelector("footer button:last-child"))?.focus();
  return handle;
}

export function ask(title, text, yes = "OK", kind = "main") {
  return new Promise(resolve => {
    let answer = false;
    dialog(title, h("p", { class: "soft" }, text), [{ name: "Cancel", kind: "plain" }, { name: yes, kind, run: () => { answer = true; } }]).closed = () => resolve(answer);
  });
}

export function menu(anchor, items) {
  document.querySelector(".menu")?.remove();
  const node = h("div", { class: "menu", role: "menu" });
  const close = () => { node.remove(); document.removeEventListener("mousedown", outside, true); document.removeEventListener("keydown", keys, true); };
  const outside = event => { if (!node.contains(event.target)) close(); };
  const keys = event => {
    const stops = [...node.querySelectorAll("button")];
    const place = stops.indexOf(document.activeElement);
    if (event.key === "Escape") { event.stopPropagation(); close(); anchor.focus?.(); }
    else if (event.key === "ArrowDown") { event.preventDefault(); stops[(place + 1) % stops.length]?.focus(); }
    else if (event.key === "ArrowUp") { event.preventDefault(); stops[(place - 1 + stops.length) % stops.length]?.focus(); }
  };
  for (const item of items.filter(Boolean)) {
    if (item === "-") { node.append(h("hr")); continue; }
    node.append(h("button", { type: "button", role: "menuitem", class: item.kind || "", onclick: () => { close(); item.run(); } }, item.icon && icon(item.icon), h("span", { class: "grow" }, item.name, item.about && h("small", {}, item.about)), item.on && h("span", { class: "tick" }, icon("check"))));
  }
  document.body.append(node);
  const place = anchor.getBoundingClientRect(), own = node.getBoundingClientRect();
  node.style.left = `${Math.max(8, Math.min(place.left, innerWidth - own.width - 8))}px`;
  node.style.top = place.bottom + own.height + 10 < innerHeight ? `${place.bottom + 5}px` : `${Math.max(8, place.top - own.height - 5)}px`;
  document.addEventListener("mousedown", outside, true);
  document.addEventListener("keydown", keys, true);
  node.querySelector("button")?.focus({ preventScroll: true });
}

export const bytes = value => value >= 1e9 ? `${(value / 1e9).toFixed(1)} GB` : value >= 1e6 ? `${Math.round(value / 1e6)} MB` : `${Math.max(1, Math.round(value / 1e3))} KB`;
export const memory = value => `${(value / 2 ** 30).toFixed(1)} GB`;
export const compact = value => value >= 1e6 ? `${(value / 1e6).toFixed(1)}M` : value >= 1e3 ? `${Math.round(value / 1e3)}k` : String(Math.round(value));
export const energy = joules => { const value = joules / 3600; return value >= 1000 ? `${(value / 1000).toFixed(2)} kWh` : `${value.toFixed(value >= 100 ? 0 : value >= 1 ? 1 : 2)} Wh`; };
export function cost(joules) {
  const found = String(S.settings.power_price || "").match(/^\s*([^\d\s.,]*)\s*(\d+(?:[.,]\d+)?)\s*(.*?)\s*$/);
  if (!found) return "";
  const value = joules / 3.6e6 * Number(found[2].replace(",", ".")), text = value >= 0.01 || !value ? value.toFixed(2) : "0.01";
  return `${value && value < 0.01 ? "less than " : ""}${found[1]}${text}${found[3] && ` ${found[3]}`}`;
}
export function ago(moment) {
  const seconds = Math.max(0, Date.now() / 1000 - moment);
  if (seconds < 50) return "just now";
  for (const [size, name] of [[86400, "day"], [3600, "hour"], [60, "min"]]) {
    if (seconds >= size) { const count = Math.floor(seconds / size); return `${count} ${name}${count > 1 && name !== "min" ? "s" : ""} ago`; }
  }
  return "1 min ago";
}
export const clock = moment => new Date(moment * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
export const when = moment => new Date(moment * 1000).toLocaleString([], { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
export const bot = id => S.bots.find(item => item.id === id);
export const groupOf = id => S.groups.find(item => item.id === id);
export const someone = id => bot(id) || groupOf(id);
export const homeOf = id => `/${groupOf(id) ? "group" : "bot"}/${id}`;
export const canCall = item => !!S.kinds?.find(kind => (kind.as || kind.id) === item.kind)?.calls && !/messages\.google/.test(item.url || "");
export const chatOf = id => S.chats.find(item => item.id === id);
const modelOf = id => S.models.find(item => item.id === id);
export const colour = name => getComputedStyle(document.documentElement).getPropertyValue(`--${name}`).trim();
export function rgb(name) {
  const value = document.createElement("canvas").getContext("2d");
  value.fillStyle = colour(name) || "#888";
  const text = value.fillStyle;
  return [1, 3, 5].map(place => parseInt(text.slice(place, place + 2), 16));
}
export const go = address => { location.hash = address; };
export const modelFor = (chat, who) => modelOf(chat?.model) || modelOf(who?.model) || modelOf(S.settings.default_model) || S.models[0];
export const set = values => run("settings.set", values);
