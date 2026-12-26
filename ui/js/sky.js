import { h, fill, rgb } from "./core.js";

export const TONES = ["sand", "moss", "slate", "plum", "clay", "teal", "brick", "ink"];
export const mix = (tone, alpha) => `rgba(${tone.join(",")},${alpha})`;

export function board(stage, kind, work) {
  const canvas = h("canvas", { class: "sky", tabindex: 0, "aria-label": kind === "nebula" ? "Nebula of notes" : "Graph of notes" });
  const label = h("div", { class: "sky-label" });
  fill(stage, canvas, label);
  const pen = canvas.getContext("2d");
  const tones = Object.fromEntries(TONES.map(name => [name, rgb(name)]));
  Object.assign(tones, { text: rgb("text"), soft: rgb("soft"), line: rgb("line"), accent: rgb("accent"), faint: rgb("faint"), panel: rgb("panel") });
  const self = { kind, canvas, pen, tones, wide: 0, high: 0, mouse: null, hover: null, spots: [], zoom: 1, turn: 0, tilt: 0.42, live: true, label, still: document.documentElement.classList.contains("still") };
  let last = performance.now(), held = null, moved = 0;
  const frame = now => {
    if (!self.live) return;
    requestAnimationFrame(frame);
    const past = Math.min(0.05, (now - last) / 1000);
    last = now;
    const scale = Math.min(devicePixelRatio || 1, 2);
    if (canvas.clientWidth && (self.wide !== canvas.clientWidth || self.high !== canvas.clientHeight)) { self.wide = canvas.clientWidth; self.high = canvas.clientHeight; canvas.width = self.wide * scale; canvas.height = self.high * scale; }
    if (self.wide) { pen.setTransform(scale, 0, 0, scale, 0, 0); pen.clearRect(0, 0, self.wide, self.high); self.spots = []; work.draw(self, past); point(); }
  };
  function point() {
    let best = null, near = 1e9;
    if (self.mouse && !held?.far) for (const spot of self.spots) { const gap = Math.hypot(spot.x - self.mouse.x, spot.y - self.mouse.y); if (gap < Math.max(13, spot.r + 6) && gap - spot.r < near) { best = spot; near = gap - spot.r; } }
    self.hover = best?.note || best?.section || null;
    canvas.style.cursor = best ? "pointer" : held ? "grabbing" : "grab";
    if (best) { label.textContent = best.note ? best.note.title : best.section; label.style.transform = `translate(${Math.min(self.wide - 200, best.x + best.r + 9)}px,${best.y - 14}px)`; }
    label.classList.toggle("show", !!best);
  }
  canvas.onpointerdown = event => { held = { x: event.offsetX, y: event.offsetY, spot: self.spots.find(spot => spot.note && spot.note === self.hover) }; moved = 0; canvas.setPointerCapture(event.pointerId); };
  canvas.onpointermove = event => {
    self.mouse = { x: event.offsetX, y: event.offsetY };
    if (!held) return;
    const x = event.offsetX - held.x, y = event.offsetY - held.y;
    moved += Math.abs(x) + Math.abs(y);
    if (moved > 5) { held.far = true; work.drag(self, x, y, held.spot); }
    held.x = event.offsetX; held.y = event.offsetY;
  };
  canvas.onpointerup = () => { const spot = held?.spot; const far = held?.far; held = null; work.drop?.(self); if (!far) { if (spot) work.pick(spot.note); else if (self.hover && typeof self.hover === "string") work.section?.(self, self.hover); else if (!self.hover) work.section?.(self, null); } };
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
