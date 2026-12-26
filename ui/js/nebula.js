import { colour } from "./core.js";
import { TONES, mix, board, hash, related } from "./sky.js";

function glow(tone, core, power = 1) {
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

function cloud(tone, strength) {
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

export function nebula(stage, pick, name) {
  let rings = [], links = [], matches = null, chosen = null, time = 0, focus = null, near = 0, stamp = "", known = new Map();
  const dust = Array.from({ length: 220 }, (_, place) => ({ side: hash(`a${place}`) * 6.283, high: (hash(`b${place}`) - 0.5) * 3, far: 1.5 + hash(`c${place}`) * 1.6, size: hash(`d${place}`) }));
  const self = board(stage, "nebula", {
    pick, drag(board, x, y) { board.turn += x * 0.005; board.tilt = Math.max(-1.45, Math.min(1.45, board.tilt + y * 0.005)); },
    section(board, section) { focus = focus === section ? null : section; },
    draw(board, past) {
      const { pen, tones, wide, high } = board;
      time += board.still ? 0 : past * (board.hover ? 0.2 : 1);
      near += ((focus ? 1 : 0) - near) * Math.min(1, past * 4);
      const unit = Math.min(wide * 0.4, high * 0.7) * board.zoom * (1 + near * 0.12), middleX = wide / 2, middleY = high / 2;
      const spin = board.turn + time * 0.018, sideways = [Math.cos(spin), Math.sin(spin)], over = [Math.cos(board.tilt), Math.sin(board.tilt)];
      const look = (x, y, z) => {
        const a = x * sideways[0] - z * sideways[1], b = x * sideways[1] + z * sideways[0];
        const c = y * over[0] - b * over[1], depth = y * over[1] + b * over[0], scale = 2.9 / Math.max(0.5, 2.9 + depth);
        return [middleX + a * unit * scale, middleY + c * unit * scale, depth, scale];
      };
      const shine = dark ? "lighter" : "source-over";

      for (const grain of dust) {
        const [x, y, depth] = look(Math.cos(grain.side) * grain.far, grain.high, Math.sin(grain.side) * grain.far);
        if (depth < -2.2) continue;
        pen.fillStyle = mix(tones.faint, 0.15 + grain.size * 0.45 * (0.75 + 0.25 * Math.sin(time * 0.8 + grain.size * 50)));
        pen.fillRect(x, y, 0.6 + grain.size, 0.6 + grain.size);
      }

      const spots = new Map(), names = [];
      pen.globalCompositeOperation = shine;
      for (const ring of rings) {
        const calm = focus && ring.section !== focus ? 1 - near * 0.75 : 1;
        const turning = time * ring.speed;
        const at = (angle, far, lift) => {
          const x = Math.cos(angle) * far, z = Math.sin(angle) * far, y = lift + z * ring.lean[1], flat = z * ring.lean[0];
          return look(x * ring.node[0] - flat * ring.node[1], y, x * ring.node[1] + flat * ring.node[0]);
        };
        for (const puff of ring.gas) {
          const [x, y, , scale] = at(puff.angle + turning * 0.6, ring.orbit + puff.off, puff.lift), size = puff.size * unit * scale;
          pen.globalAlpha = calm * (0.75 + 0.25 * Math.sin(time * 0.4 + puff.angle * 3));
          pen.drawImage(ring.cloud, x - size, y - size * 0.8, size * 2, size * 1.6);
        }
        pen.globalAlpha = calm;
        pen.lineWidth = 1;
        for (let part = 0; part < 60; part++) {
          const one = at(part / 60 * 6.2832, ring.orbit, 0), two = at((part + 1) / 60 * 6.2832, ring.orbit, 0);
          pen.strokeStyle = mix(tones[ring.tone], 0.1 + 0.2 * Math.max(0, Math.min(1, (0.9 - one[2]) / 1.8)));
          pen.beginPath(); pen.moveTo(one[0], one[1]); pen.lineTo(two[0], two[1]); pen.stroke();
        }
        for (const star of ring.stars) spots.set(star.note.id, { star, ring, calm, at: at(star.angle + turning, ring.orbit + star.off, star.lift) });
        const all = [0, 1, 2, 3, 4, 5, 6, 7].map(step => at(ring.sign + step * 0.785, ring.orbit, 0)).sort((one, two) => one[1] - two[1]);
        names.push({ ring, calm, spot: all[0] });
      }
      pen.globalAlpha = 1;

      const lit = typeof board.hover === "object" && board.hover?.id || chosen?.id;
      for (const link of links) {
        const one = spots.get(link.one), two = spots.get(link.two);
        if (!one || !two) continue;
        const strong = lit && (link.one === lit || link.two === lit), calm = Math.min(one.calm, two.calm) * (matches && !(matches.has(link.one) && matches.has(link.two)) ? 0.25 : 1);
        const bendX = (one.at[0] + two.at[0]) / 2 * 0.72 + middleX * 0.28, bendY = (one.at[1] + two.at[1]) / 2 * 0.72 + middleY * 0.28;
        pen.strokeStyle = strong ? mix(tones.accent, 0.75) : mix(tones.soft, 0.2 * calm);
        pen.lineWidth = strong ? 1.4 : 0.8;
        pen.beginPath(); pen.moveTo(one.at[0], one.at[1]); pen.quadraticCurveTo(bendX, bendY, two.at[0], two.at[1]); pen.stroke();
        const way = (time * link.speed + link.start) % 1, back = 1 - way;
        const beadX = back * back * one.at[0] + 2 * back * way * bendX + way * way * two.at[0], beadY = back * back * one.at[1] + 2 * back * way * bendY + way * way * two.at[1];
        pen.fillStyle = mix(strong ? tones.accent : tones.text, (strong ? 1 : 0.42) * calm);
        pen.beginPath(); pen.arc(beadX, beadY, strong ? 2 : 1.2, 0, 7); pen.fill();
      }

      const order = [...spots.values()].sort((one, two) => two.at[2] - one.at[2]);
      let sun = false;
      const title = [];
      for (const { star, ring, calm, at } of order) {
        if (!sun && at[2] < 0) { heart(); sun = true; }
        const hit = !matches || matches.has(star.note.id), active = chosen?.id === star.note.id, hovered = board.hover === star.note;
        const size = star.size * at[3] * Math.sqrt(unit / 300) * (active || hovered ? 1.5 : 1) * (1 + 0.08 * Math.sin(time * 1.8 + star.angle * 9)) * 5;
        pen.globalAlpha = (hit ? Math.max(0.35, Math.min(1, 1.05 - at[2] * 0.42)) : 0.16) * calm;
        pen.drawImage(ring.glow, at[0] - size, at[1] - size, size * 2, size * 2);
        if (active || matches && hit) { pen.globalAlpha = 1; pen.strokeStyle = mix(tones.accent, 0.9); pen.lineWidth = 1.3; pen.beginPath(); pen.arc(at[0], at[1], size * 0.42 + 4, 0, 7); pen.stroke(); }
        if (hit && calm > 0.5) board.spots.push({ x: at[0], y: at[1], r: Math.max(3, size * 0.25), note: star.note });
        if (hit && (ring.section === focus && near > 0.5 && ring.stars.length < 30 || active)) title.push({ text: star.note.title, x: at[0] + size * 0.3 + 6, y: at[1] + 4 });
      }
      if (!sun) heart();
      pen.globalAlpha = 1;
      pen.globalCompositeOperation = "source-over";

      const sans = colour("sans") || "sans-serif", taken = [];
      pen.textAlign = "center";
      for (const { ring, calm, spot } of names.sort((one, two) => one.spot[2] - two.spot[2])) {
        const bright = board.hover === ring.section || ring.section === focus;
        pen.font = `500 12px ${sans}`;
        const text = `${ring.section}  ${ring.stars.length}`, half = pen.measureText(text).width / 2 + 6;
        const box = [0, 18, -18, 36, -36].map(step => [spot[0] - half, spot[1] - 23 + step, spot[0] + half, spot[1] - 5 + step]).find(one => taken.every(other => one[0] > other[2] || one[2] < other[0] || one[1] > other[3] || one[3] < other[1]));
        if (!box) continue;
        taken.push(box);
        pen.fillStyle = mix(tones[ring.tone], calm);
        pen.beginPath(); pen.arc(box[0] + 1, box[1] + 9, 2.4, 0, 7); pen.fill();
        pen.fillStyle = mix(bright ? tones.text : tones.soft, calm);
        pen.fillText(text, spot[0] + 5, box[1] + 13);
        board.spots.push({ x: spot[0], y: box[1] + 9, r: 14, section: ring.section });
      }
      pen.textAlign = "left";
      pen.font = `11px ${sans}`;
      for (const { text, x, y } of title.slice(0, 40)) { pen.fillStyle = mix(tones.soft, 0.95); pen.fillText(text.length > 28 ? `${text.slice(0, 27)}…` : text, x, y); }

      function heart() {
        const size = Math.sqrt(unit / 300) * 26, beat = 1 + 0.03 * Math.sin(time * 1.3);
        pen.globalAlpha = 1;
        const wideGlow = size * 5.2 * beat;
        pen.drawImage(halo, middleX - wideGlow, middleY - wideGlow, wideGlow * 2, wideGlow * 2);
        for (let layer = 0; layer < 3; layer++) {
          pen.fillStyle = mix(tones.accent, dark ? 0.16 : 0.13);
          pen.beginPath();
          for (let step = 0; step <= 72; step++) {
            const angle = step / 72 * 6.2832, wave = Math.sin(angle * (3 + layer) + time * (0.5 + layer * 0.23)) * 0.5 + Math.sin(angle * (7 - layer) - time * (0.8 + layer * 0.17)) * 0.32 + Math.sin(angle * 11 + time * 1.4) * 0.12;
            const far = size * (1.32 + layer * 0.17 + wave * 0.15) * beat;
            step ? pen.lineTo(middleX + Math.cos(angle) * far, middleY + Math.sin(angle) * far) : pen.moveTo(middleX + far, middleY);
          }
          pen.fill();
        }
        pen.globalCompositeOperation = "source-over";
        const light = pen.createRadialGradient(middleX - size * 0.25, middleY - size * 0.3, size * 0.1, middleX, middleY, size);
        light.addColorStop(0, mix(tones.accent.map(value => Math.round(value + (255 - value) * 0.55)), 1));
        light.addColorStop(0.6, mix(tones.accent, 1));
        light.addColorStop(1, mix(tones.accent.map(value => Math.round(value * 0.82)), 1));
        pen.fillStyle = light;
        pen.beginPath(); pen.arc(middleX, middleY, size, 0, 7); pen.fill();
        pen.fillStyle = dark ? "#1a1a1b" : "#fff";
        pen.textAlign = "center";
        pen.font = `600 ${Math.max(10, Math.round(size * 0.44))}px ${colour("sans") || "sans-serif"}`;
        pen.fillText(name().slice(0, 9), middleX, middleY + size * 0.15);
        pen.globalCompositeOperation = shine;
      }
    },
  });
  const dark = self.tones.panel[0] < 128, halo = cloud(self.tones.accent, dark ? 0.3 : 0.28);
  self.tilt = -0.42;
  return { kind: "nebula", stop: () => { self.live = false; }, set(data, found, note) {
    matches = found; chosen = note;
    const next = data.notes.map(entry => entry.id + entry.updated).join();
    if (next === stamp) return;
    stamp = next;
    const used = data.sections.filter(section => data.notes.some(entry => entry.section === section));
    rings = used.map((section, place) => {
      const notes = data.notes.filter(entry => entry.section === section).slice(0, 300), tone = TONES[data.sections.indexOf(section) % 8];
      const lean = (place % 2 ? -1 : 1) * (0.06 + hash(`lean${section}`) * 0.34), node = hash(`node${section}`) * 6.283, orbit = 0.36 + 0.64 * (place + 0.5) / Math.max(1, used.length);
      const saved = known.get(tone) || { glow: glow(self.tones[tone], self.tones[tone].map(value => dark ? Math.round(value + (255 - value) * 0.55) : value), dark ? 1 : 0.8), cloud: cloud(self.tones[tone], dark ? 0.085 : 0.1) };
      known.set(tone, saved);
      return {
        section, tone, orbit, ...saved, lean: [Math.cos(lean), Math.sin(lean)], node: [Math.cos(node), Math.sin(node)], sign: hash(`sign${section}`) * 6.283, speed: 0.07 / (0.6 + orbit) * (place % 2 ? -1 : 1),
        gas: Array.from({ length: 15 }, (_, index) => ({ angle: index / 15 * 6.283 + hash(`${section}g${index}`) * 0.4, off: (hash(`${section}o${index}`) - 0.5) * 0.09, lift: (hash(`${section}l${index}`) - 0.5) * 0.06, size: 0.11 + hash(`${section}s${index}`) * 0.12 })),
        stars: notes.map((entry, index) => ({ note: entry, angle: index / notes.length * 6.283 + (hash(`${entry.id}a`) - 0.5) * Math.min(0.5, 3 / notes.length), off: (hash(`${entry.id}o`) - 0.5) * Math.min(0.13, 0.03 + notes.length * 0.004), lift: (hash(`${entry.id}l`) - 0.5) * 0.07, size: 2 + Math.min(1.8, entry.body.length / 900) })),
      };
    });
    const shown = data.notes.slice(0, 320);
    links = related(shown).slice(0, 260).map(([one, two]) => ({ one: shown[one].id, two: shown[two].id, start: hash(shown[one].id + shown[two].id), speed: 0.05 + hash(shown[two].id) * 0.06 }));
  } };
}
