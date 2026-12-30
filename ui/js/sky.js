import { S, h, fill, rgb, colour, ago } from "./core.js";

export const TONES = ["sand", "moss", "slate", "plum", "clay", "teal", "brick", "ink"];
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

let flown = new Map();

export function board(stage, kind, work) {
  const canvas = h("canvas", { class: "sky", tabindex: 0, "aria-label": `Notes shown as ${kind}. The list shows them as text` });
  const label = h("div", { class: "sky-label" });
  fill(stage, canvas, label);
  const pen = canvas.getContext("2d");
  const tones = Object.fromEntries(TONES.map(name => [name, rgb(name)]));
  Object.assign(tones, { text: rgb("text"), soft: rgb("soft"), line: rgb("line"), accent: rgb("accent"), faint: rgb("faint"), panel: rgb("panel"), side: rgb("side") });
  const self = { kind, canvas, pen, tones, wide: 0, high: 0, mouse: null, hover: null, spots: [], zoom: 1, turn: 0, tilt: 0.42, live: true, touched: performance.now(), cost: 0, label, flash: new Map(), still: document.documentElement.classList.contains("still") };
  let last = performance.now(), held = null, moved = 0, origin = null, told = null;
  self.age = 0;
  const frame = now => {
    if (!self.live) { if (self.wide) flown = self.where(); return; }
    requestAnimationFrame(frame);
    const idle = now - self.touched > 1200;
    if (now - last < (idle && self.still ? 240 : idle && self.cost > 8 ? Math.max(30, self.cost * 2.2) : 0)) return;
    const past = Math.min(0.05, (now - last) / 1000), start = performance.now();
    last = now;
    const scale = Math.min(devicePixelRatio || 1, 2);
    if (canvas.clientWidth && (self.wide !== canvas.clientWidth || self.high !== canvas.clientHeight)) { self.wide = canvas.clientWidth; self.high = canvas.clientHeight; canvas.width = self.wide * scale; canvas.height = self.high * scale; }
    if (self.wide) { origin ||= flown; self.age += self.still ? 9 : past; pen.setTransform(scale, 0, 0, scale, 0, 0); pen.clearRect(0, 0, self.wide, self.high); self.spots = []; work.draw(self, past); pulse(now); point(); self.cost += (performance.now() - start - self.cost) * 0.05; }
  };
  self.where = () => new Map(self.spots.filter(spot => spot.note && !spot.again).map(spot => [spot.note.id, [spot.x / self.wide, spot.y / self.high]]));
  self.launch = start => { origin = start; self.age = 0; };
  self.fly = (id, at) => {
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
  canvas.onpointerdown = event => { held = { x: event.offsetX, y: event.offsetY, spot: self.best }; moved = 0; canvas.setPointerCapture(event.pointerId); };
  canvas.onpointermove = event => {
    self.mouse = { x: event.offsetX, y: event.offsetY };
    if (!held) return;
    const x = event.offsetX - held.x, y = event.offsetY - held.y;
    moved += Math.abs(x) + Math.abs(y);
    if (moved > 5) { held.far = true; work.drag(self, x, y, held.spot); }
    held.x = event.offsetX; held.y = event.offsetY;
  };
  canvas.onpointerup = () => { const spot = held?.spot; const far = held?.far; held = null; work.drop?.(self); if (!far) spot?.note ? work.pick(spot.note) : work.section?.(self, spot?.section || null); };
  canvas.onpointerleave = () => { if (!held) self.mouse = null; };
  canvas.onwheel = event => { event.preventDefault(); self.zoom = Math.max(0.4, Math.min(5, self.zoom * Math.exp(-event.deltaY * 0.0012))); };
  canvas.onkeydown = event => { const step = { ArrowLeft: [-24, 0], ArrowRight: [24, 0], ArrowUp: [0, -24], ArrowDown: [0, 24] }[event.key]; if (step) { event.preventDefault(); work.drag(self, ...step); } if (event.key === "+") self.zoom *= 1.15; if (event.key === "-") self.zoom /= 1.15; };
  requestAnimationFrame(frame);
  return self;
}

export const hash = text => { let value = 2166136261; for (const char of text) value = Math.imul(value ^ char.charCodeAt(0), 16777619); value ^= value >>> 15; value = Math.imul(value, 2246822519); value ^= value >>> 13; value = Math.imul(value, 3266489917); return ((value ^ value >>> 16) >>> 0) / 4294967296; };

export function related(notes) {
  const found = [];
  if (notes.length >= 200) return found;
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
