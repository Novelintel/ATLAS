import { S, h, fill, rgb, colour, ago } from "./core.js";

const TONES = ["sand", "moss", "slate", "plum", "clay", "teal", "brick", "ink"];
export const HUES = { red: ["#e56a61", "#b93a32"], orange: ["#e8935a", "#b1561a"], amber: ["#e3b859", "#8d680f"], lime: ["#b3c76a", "#64771b"], green: ["#6fbf83", "#2f7d46"], teal: ["#55bdb0", "#16776c"], cyan: ["#62b6dd", "#1d7199"], blue: ["#6a95ec", "#2f5fc0"], violet: ["#a68aec", "#6a49c0"], magenta: ["#d67fd0", "#99378f"], rose: ["#ee8aa8", "#b73a62"], brown: ["#b89878", "#7b5836"], grey: ["#a9adb5", "#5d626b"] };
const USUAL = { "about me": "red", "about you": "amber", skills: "green", knowledge: "violet", lessons: "orange", tasks: "teal", progress: "cyan", logs: "grey", pictures: "magenta", tips: "amber", work: "blue" };
const FREE = ["rose", "lime", "brown", "blue", "cyan", "orange", "magenta", "green", "violet", "amber", "teal", "red"];
export const tint = hex => [1, 3, 5].map(place => parseInt(hex.slice(place, place + 2), 16));
export const blend = (one, two, part) => one.map((value, place) => Math.round(value + (two[place] - value) * part));
export const night = () => rgb("panel")[0] < 128;

export function hues(data) {
  const chosen = S.settings.brain_colours || {}, first = new Map(), found = {}, shade = night() ? 0 : 1;
  for (const note of data.notes) first.set(note.section, Math.min(first.get(note.section) ?? Infinity, note.created));
  const own = data.sections.filter(section => !USUAL[section.toLowerCase()]).sort((one, two) => (first.get(one) ?? Infinity) - (first.get(two) ?? Infinity) || one.localeCompare(two));
  const taken = new Set(data.sections.map(section => USUAL[section.toLowerCase()])), spare = FREE.filter(name => !taken.has(name)), order = [...spare, ...FREE.filter(name => taken.has(name))];
  for (const section of data.sections) {
    const name = [chosen[section.toLowerCase()], USUAL[section.toLowerCase()], order[own.indexOf(section) % order.length]].find(item => HUES[item]);
    found[section] = { name, hex: HUES[name][shade], rgb: tint(HUES[name][shade]) };
  }
  return found;
}

export function glow(tone, core, power = 1) {
  const picture = document.createElement("canvas");
  picture.width = picture.height = 64;
  const pen = picture.getContext("2d"), light = pen.createRadialGradient(32, 32, 0, 32, 32, 32);
  light.addColorStop(0, mix(core, 1));
  light.addColorStop(0.14, mix(core, 0.95));
  light.addColorStop(0.2, mix(tone, 0.55 * power));
  light.addColorStop(0.5, mix(tone, 0.14 * power));
  light.addColorStop(1, mix(tone, 0));
  pen.fillStyle = light;
  pen.fillRect(0, 0, 64, 64);
  return picture;
}

export function cloud(tone, strength) {
  const picture = document.createElement("canvas");
  picture.width = picture.height = 128;
  const pen = picture.getContext("2d"), light = pen.createRadialGradient(64, 64, 0, 64, 64, 64);
  light.addColorStop(0, mix(tone, strength));
  light.addColorStop(0.45, mix(tone, strength * 0.45));
  light.addColorStop(1, mix(tone, 0));
  pen.fillStyle = light;
  pen.fillRect(0, 0, 128, 128);
  return picture;
}

export function stars(tone, dark) {
  const core = dark ? blend(tone, [255, 255, 255], 0.6) : tone;
  return glow(tone, core, dark ? 1 : 0.8);
}

export function pill(board, { x, y, text, tone, section, calm = 1, bright, side = 0, to }) {
  const { pen, tones } = board;
  pen.font = `500 12px ${colour("sans") || "sans-serif"}`;
  const long = pen.measureText(text).width + 26, left = side ? Math.max(6, Math.min(board.wide - long - 6, side < 0 ? x - long : x)) : x - long / 2;
  if (to) {
    pen.strokeStyle = mix(tone, (bright ? 0.9 : 0.42) * calm); pen.lineWidth = 1;
    pen.beginPath(); pen.moveTo(side < 0 ? left + long : left, y); pen.lineTo(...to); pen.stroke();
  }
  pen.fillStyle = mix(tones.side, 0.85 * calm);
  pen.beginPath(); pen.roundRect(left, y - 11, long, 22, 8); pen.fill();
  if (bright || side) { pen.strokeStyle = mix(tone, (bright ? 0.9 : 0.38) * calm); pen.lineWidth = 1; pen.stroke(); }
  pen.fillStyle = mix(tone, calm);
  pen.beginPath(); pen.arc(left + 10, y, 3.2, 0, 7); pen.fill();
  pen.textAlign = "left";
  pen.fillStyle = mix(bright ? tones.text : tones.soft, calm);
  pen.fillText(text, left + 18, y + 4);
  board.spots.push({ x: left + long / 2, y, r: 14, section, poly: [[left, y - 11], [left + long, y - 11], [left + long, y + 11], [left, y + 11]] });
}

export function tags(board, names) {
  const taken = [];
  board.pen.font = `500 12px ${colour("sans") || "sans-serif"}`;
  for (const name of names) {
    const half = board.pen.measureText(name.text).width / 2 + 13;
    const y = [0, 22, -22, 44, -44, 66].map(step => name.y + step).find(level => taken.every(other => name.x - half > other[2] || name.x + half < other[0] || level - 10 > other[3] || level + 10 < other[1]));
    if (y === undefined) continue;
    taken.push([name.x - half, y - 10, name.x + half, y + 10]);
    pill(board, { ...name, y });
  }
}

export function titles(board, rows) {
  const { pen, tones } = board, taken = board.spots.filter(spot => spot.poly).map(({ poly }) => [poly[0][0] - 3, poly[0][1] - 1, poly[2][0] + 3, poly[2][1] + 1]);
  pen.textAlign = "left";
  pen.font = `11.5px ${colour("sans") || "sans-serif"}`;
  for (const { x, y, text, left } of rows.slice(0, 60)) {
    const short = text.length > 30 ? `${text.slice(0, 29)}…` : text, wide = pen.measureText(short).width;
    const start = [x, left === undefined ? x : left - wide].find(from => taken.every(other => from >= other[2] || from + wide <= other[0] || y - 9 >= other[3] || y + 5 <= other[1]));
    if (start === undefined) continue;
    taken.push([start, y - 9, start + wide, y + 5]);
    pen.lineJoin = "round"; pen.lineWidth = 3.5; pen.strokeStyle = mix(tones.side, 0.75);
    pen.strokeText(short, start, y);
    pen.fillStyle = mix(tones.text, 0.92);
    pen.fillText(short, start, y);
  }
}

export function stream(seed) {
  let value = seed >>> 0;
  return () => { value = value + 0x6D2B79F5 | 0; let next = Math.imul(value ^ value >>> 15, 1 | value); next = next + Math.imul(next ^ next >>> 7, 61 | next) ^ next; return ((next ^ next >>> 14) >>> 0) / 4294967296; };
}
export const mix = (tone, alpha) => `rgba(${tone.join(",")},${alpha})`;

export const soft = value => value <= 0 ? 0 : value >= 1 ? 1 : value * value * (3 - 2 * value);
const within = (shape, x, y) => { let inside = false; for (let one = 0, two = shape.length - 1; one < shape.length; two = one++) { const [ax, ay] = shape[one], [bx, by] = shape[two]; if (ay > y !== by > y && x < (bx - ax) * (y - ay) / (by - ay) + ax) inside = !inside; } return inside; };

const ROUND = Math.PI * 2, SHIFT = 0.14, GONE = 0.42, TAIL = 6;
export const between = value => Math.max(0, Math.min(1, value));
let flown = new Map();

export function voyage({ time = 1.8, start = 0, from = new Map(), to = null } = {}) {
  let last = null;
  const seed = Math.random() * 1e9, order = Math.floor(Math.random() * 3), side = Math.random() * ROUND, plans = new Map();
  return { from, to, start, clock: start,
    tick(now) { if (last !== null && now > last) this.clock = Math.min(1, this.clock + Math.min(0.05, (now - last) / 1000) / time); last = Math.max(last ?? now, now); },
    plan(id, spot, { wide, high }) {
      if (plans.has(id)) return plans.get(id);
      const luck = stream(hash(id) * 4294967296 + seed), x = spot[0] / wide - 0.5, y = spot[1] / high - 0.5;
      const turn = between([luck(), 0.5 + x * Math.cos(side) + y * Math.sin(side), Math.hypot(x, y) * 1.6][order]), late = turn * 0.55 + luck() * 0.45, away = luck() * ROUND, apart = high * (0.08 + 0.24 * luck());
      const plan = { leave: SHIFT + late * 0.1, land: 0.73 + late * 0.12 + luck() * 0.13, bow: (luck() - 0.5) * 1.2, far: high * (0.03 + 0.12 * luck() ** 1.5), aim: luck() * ROUND, twist: (luck() - 0.5) * 9, off: [Math.cos(away) * apart, Math.sin(away) * apart] };
      plans.set(id, plan);
      return plan;
    },
    path({ leave, land, bow, far, aim, twist }, one, two, clock) {
      const way = soft((clock - leave) / (land - leave)), arc = bow * way * (1 - way) * 2, x = two[0] - one[0], y = two[1] - one[1], angle = aim + twist * clock, drift = far * 6.75 * clock * (1 - clock) ** 2;
      return [one[0] + x * way - y * arc + Math.cos(angle) * drift, one[1] + y * way + x * arc + Math.sin(angle) * drift];
    },
    sway(at, part) {
      if (part < 0.005) return;
      const [x, y] = at, much = 30 * part, turn = seed % 97;
      at[0] = x + much * (Math.sin(y * 0.013 + turn) + 0.6 * Math.sin(y * 0.031 + x * 0.011 - turn));
      at[1] = y + much * (Math.sin(x * 0.012 - turn * 2) + 0.6 * Math.sin(x * 0.027 - y * 0.013 + turn));
    } };
}

export function settle(stage, ...nodes) {
  for (const node of [...stage.children]) if (!node.classList.contains("leaving")) node.remove();
  stage.prepend(...nodes);
}

export function board(stage, kind, work) {
  const canvas = h("canvas", { class: "sky", tabindex: 0, "aria-label": `Notes shown as ${kind}. The list shows them as text` });
  const label = h("div", { class: "sky-label" });
  settle(stage, canvas, label);
  const pen = canvas.getContext("2d");
  const tones = Object.fromEntries(TONES.map(name => [name, rgb(name)]));
  Object.assign(tones, { text: rgb("text"), soft: rgb("soft"), line: rgb("line"), accent: rgb("accent"), faint: rgb("faint"), panel: rgb("panel"), side: rgb("side") });
  const self = { kind, canvas, pen, tones, wide: 0, high: 0, mouse: null, hover: null, spots: [], zoom: 1, near: 1, turn: 0, tilt: 0.42, live: true, shown: 1, named: 1, coming: null, going: null, touched: performance.now(), cost: 0, label, flash: new Map(), still: document.documentElement.classList.contains("still") };
  let last = performance.now(), held = null, moved = 0, origin = null, told = null, slide = null, trails = new Map();
  self.age = 0;
  const frame = now => {
    if (!self.live) { if (self.wide) flown = self.where(); return; }
    if (self.going && (self.going.clock >= (self.going.to ? 1 : GONE) || !canvas.isConnected)) { self.live = false; canvas.remove(); return; }
    requestAnimationFrame(frame);
    if (self.coming || self.going) self.touched = now;
    const idle = now - self.touched > 1200;
    if (now - last < (idle && self.still ? 240 : idle && self.cost > 8 ? Math.max(30, self.cost * 2.2) : 0)) return;
    const past = Math.min(0.05, (now - last) / 1000), start = performance.now();
    last = now;
    const scale = Math.min(devicePixelRatio || 1, 2);
    if (canvas.clientWidth && (self.wide !== canvas.clientWidth || self.high !== canvas.clientHeight)) { self.wide = canvas.clientWidth; self.high = canvas.clientHeight; canvas.width = self.wide * scale; canvas.height = self.high * scale; }
    if (self.wide) { travel(now); drift(past); origin ||= flown; self.age += self.still ? 9 : past; pen.setTransform(scale, 0, 0, scale, 0, 0); pen.clearRect(0, 0, self.wide, self.high); self.spots = []; work.draw(self, past); pulse(now); point(); self.cost += (performance.now() - start - self.cost) * 0.05; }
  };
  self.where = () => new Map(self.spots.filter(spot => spot.note && !spot.again).map(spot => [spot.note.id, [spot.x / self.wide, spot.y / self.high]]));
  self.launch = start => { if (self.coming) return; origin = start; self.age = 0; };
  self.enter = flight => { self.coming = flight; self.age = 9; };
  self.leave = flight => { self.going = flight; self.mouse = held = null; label.remove(); canvas.classList.add("leaving"); canvas.tabIndex = -1; canvas.setAttribute("aria-hidden", "true"); };
  function travel(now) {
    const { coming, going } = self;
    coming?.tick(now); going?.tick(now);
    self.shown = (coming ? soft((coming.clock - 0.42) / 0.5) : 1) * (going ? 1 - soft(going.clock / GONE) : 1);
    self.named = (coming ? soft((coming.clock - 0.8) / 0.2) : 1) * (going ? 1 - soft(going.clock / 0.12) : 1);
    if (coming?.clock >= 1) self.coming = null;
  }
  function drift(past) {
    self.zoom += (self.near - self.zoom) * (self.still ? 1 : 1 - Math.exp(-past * 13));
    if (!slide) return;
    work.drag(self, slide[0] * past, slide[1] * past, null);
    const calm = Math.exp(-past * 4.2);
    slide = Math.hypot(...slide) < 6 ? null : slide.map(speed => speed * calm);
  }
  const zoom = part => { self.near = Math.max(0.4, Math.min(5, self.near * part)); };
  self.warp = at => { const { coming, going } = self; coming?.sway(at, 1 - soft((coming.clock - 0.4) / 0.56)); going?.sway(at, soft(going.clock / GONE)); return at; };
  function pass(flight, plan, at, start, goal, tone) {
    const along = clock => flight.path(plan, start, goal, clock), now = along(flight.clock);
    if (tone) {
      const key = tone.join(), paths = trails.get(key) || { tone, steps: Array.from({ length: TAIL }, () => new Path2D()) };
      trails.set(key, paths);
      for (let step = 0, one = now; step < (self.cost > 13 ? 3 : TAIL); step++) { const two = along(Math.max(flight.start, flight.clock - (step + 1) * 0.013)); paths.steps[step].moveTo(one[0], one[1]); paths.steps[step].lineTo(two[0], two[1]); one = two; }
    }
    at[0] = now[0]; at[1] = now[1];
  }
  self.fly = (id, at, tone) => {
    const { coming, going, wide, high } = self, place = spot => [spot[0] * wide, spot[1] * high];
    let light = glide(id, at);
    if (coming) {
      const from = coming.from.get(id), start = from ? place(from) : [at[0], at[1]], goal = [at[0], at[1]], plan = coming.plan(id, start, self);
      if (!from) { start[0] += plan.off[0]; start[1] += plan.off[1]; }
      light *= soft((coming.clock - coming.start) / (from ? 0.1 : 0.35));
      pass(coming, plan, at, start, goal, light > 0.4 && tone);
    }
    if (going) {
      const goal = going.to?.get(id), start = [at[0], at[1]];
      going.from.set(id, [at[0] / wide, at[1] / high]);
      light *= !going.to ? 1 - soft((going.clock - 0.05) / 0.1) : goal ? 1 - soft((going.clock - 0.88) / 0.12) : 1 - soft((going.clock - 0.1) / 0.4);
      pass(going, going.plan(id, start, self), at, start, goal ? place(goal) : start, going.to && light > 0.02 && tone);
    }
    return light;
  };
  self.comets = () => {
    for (const { tone, steps } of trails.values()) steps.forEach((path, step) => { const part = 1 - step / TAIL; pen.strokeStyle = mix(tone, 0.42 * part ** 1.4); pen.lineWidth = 0.5 + 2.1 * part; pen.stroke(path); });
    trails.clear();
  };
  const glide = (id, at) => {
    if (self.age > 1.3) return 1;
    const part = soft((self.age - hash(id) * 0.35) / 0.95), start = origin?.get(id);
    if (part >= 1) return 1;
    const x = start ? start[0] * self.wide : self.wide / 2 + (at[0] - self.wide / 2) * 0.25, y = start ? start[1] * self.high : self.high / 2 + (at[1] - self.high / 2) * 0.25;
    at[0] = x + (at[0] - x) * part; at[1] = y + (at[1] - y) * part;
    return start ? 1 : part;
  };
  function pulse(now) {
    if (!self.flash.size) return;
    for (const [id, start] of self.flash) {
      const age = (now - start) / 1000;
      if (age > 4) { self.flash.delete(id); continue; }
      const spot = self.spots.find(entry => entry.note?.id === id && !entry.again);
      if (!spot) continue;
      for (let ring = 0; ring < 3; ring++) {
        const way = age - ring * 0.7;
        if (way < 0 || way > 1.9) continue;
        pen.strokeStyle = mix(tones.accent, 0.9 * (1 - way / 1.9)); pen.lineWidth = 2;
        pen.beginPath(); pen.arc(spot.x, spot.y, spot.r + 4 + way * 24, 0, 7); pen.stroke();
      }
    }
  }
  self.pulse = ids => { for (const id of ids) self.flash.set(id, performance.now()); };
  function point() {
    let best = null, near = 1e9;
    if (self.mouse && !held?.far) for (const [place, spot] of self.spots.entries()) {
      if (spot.poly) { const worth = (spot.area ? 1e6 : -1e6) - place; if (worth < near && within(spot.poly, self.mouse.x, self.mouse.y)) { best = spot; near = worth; } continue; }
      const gap = Math.hypot(spot.x - self.mouse.x, spot.y - self.mouse.y), worth = gap - spot.r + (spot.area ? 1e6 : 0);
      if (gap < (spot.area ? spot.r : Math.max(13, spot.r + 6)) && worth < near) { best = spot; near = worth; }
    }
    self.best = best;
    self.hover = best?.note || best?.section || null;
    canvas.style.cursor = best ? "pointer" : held ? "grabbing" : "grab";
    if (best?.note) {
      const { note } = best;
      if (told !== note) { told = note; const text = note.body.replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1").replace(/[#*`>_|]+/g, "").replace(/\s+/g, " ").trim(); fill(label, h("b", {}, note.title), text && h("span", {}, text.length > 120 ? `${text.slice(0, 119)}…` : text), h("small", {}, `${note.section}, changed ${ago(note.updated)}`)); }
      const left = best.x + best.r + 12, across = left + label.offsetWidth > self.wide - 8 ? Math.max(8, best.x - best.r - 12 - label.offsetWidth) : left;
      label.style.transform = `translate(${across}px,${Math.max(8, Math.min(self.high - label.offsetHeight - 8, best.y - 18))}px)`;
    }
    label.classList.toggle("show", !!best?.note);
  }
  for (const kind of ["pointermove", "pointerdown", "wheel", "keydown"]) canvas.addEventListener(kind, () => { self.touched = performance.now(); }, { passive: true });
  canvas.onpointerdown = event => { slide = null; held = { x: event.offsetX, y: event.offsetY, spot: self.best, pace: [0, 0], time: event.timeStamp }; moved = 0; canvas.setPointerCapture(event.pointerId); };
  canvas.onpointermove = event => {
    self.mouse = { x: event.offsetX, y: event.offsetY };
    if (!held) return;
    const x = event.offsetX - held.x, y = event.offsetY - held.y;
    moved += Math.abs(x) + Math.abs(y);
    if (moved > 5) { held.far = true; work.drag(self, x, y, held.spot); }
    const past = Math.max(4, event.timeStamp - held.time) / 1000, part = Math.min(1, past * 18);
    held.pace = [held.pace[0] + (x / past - held.pace[0]) * part, held.pace[1] + (y / past - held.pace[1]) * part];
    held.time = event.timeStamp;
    held.x = event.offsetX; held.y = event.offsetY;
  };
  canvas.onpointerup = event => { const spot = held?.spot, far = held?.far; if (far && !spot && !self.still && event.timeStamp - held.time < 60) slide = held.pace.map(speed => Math.max(-1600, Math.min(1600, speed))); held = null; work.drop?.(self); if (!far) spot?.note ? work.pick(spot.note) : work.section?.(self, spot?.section || null); };
  canvas.onpointerleave = () => { if (!held) self.mouse = null; };
  canvas.onwheel = event => { event.preventDefault(); zoom(Math.exp(-event.deltaY * 0.0012)); };
  canvas.onkeydown = event => { const step = { ArrowLeft: [-24, 0], ArrowRight: [24, 0], ArrowUp: [0, -24], ArrowDown: [0, 24] }[event.key]; if (step) { event.preventDefault(); work.drag(self, ...step); } if (event.key === "+") zoom(1.15); if (event.key === "-") zoom(1 / 1.15); };
  requestAnimationFrame(frame);
  return self;
}

export const hash = text => { let value = 2166136261; for (const char of text) value = Math.imul(value ^ char.charCodeAt(0), 16777619); value ^= value >>> 15; value = Math.imul(value, 2246822519); value ^= value >>> 13; value = Math.imul(value, 3266489917); return ((value ^ value >>> 16) >>> 0) / 4294967296; };

const kept = [];

export function related(notes) {
  const found = [];
  if (notes.length >= 200) return found;
  const key = notes.map(note => note.id + note.updated).join(), old = kept.find(item => item.key === key);
  if (old) return old.found;
  kept.unshift({ key, found });
  kept.length = Math.min(4, kept.length);
  const terms = notes.map(note => new Set((note.title + " " + note.body.slice(0, 1500)).toLowerCase().match(/[\p{L}]{5,}/gu) || []));
  const spread = new Map();
  terms.forEach(set => set.forEach(word => spread.set(word, (spread.get(word) || 0) + 1)));
  for (let one = 0; one < notes.length; one++) for (let two = one + 1; two < notes.length; two++) {
    let score = 0;
    for (const word of terms[one]) if (terms[two].has(word)) score += 1 / spread.get(word);
    if (score > 1.1 || notes[two].title.length > 5 && notes[one].body.toLowerCase().includes(notes[two].title.toLowerCase())) found.push([one, two]);
  }
  return found;
}
