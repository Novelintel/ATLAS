import { mix, soft, board, hash, related, stars, cloud, night, blend, pill, tags, titles } from "./sky.js";

const LIMIT = 300, STEPS = 8;
const gap = (one, two) => Math.hypot(one[0] - two[0], one[1] - two[1], one[2] - two[2]);
export const apart = (one, two) => (one[0] - two[0]) ** 2 + (one[1] - two[1]) ** 2 + (one[2] - two[2]) ** 2;

function groups(data) {
  return data.sections.map(section => ({ section, notes: data.notes.filter(note => note.section === section).slice(0, LIMIT) })).filter(group => group.notes.length);
}

export function trace(points, step) {
  const found = [];
  let left = 0;
  for (let place = 0; place < points.length - 1; place++) {
    const [a, b, c, d] = [points[place - 1] || points[place], points[place], points[place + 1], points[place + 2] || points[place + 1]];
    let last = b;
    for (let part = 1; part <= 24; part++) {
      const t = part / 24, spot = b.map((value, axis) => 0.5 * (2 * value + (c[axis] - a[axis]) * t + (2 * a[axis] - 5 * value + 4 * c[axis] - d[axis]) * t * t + (3 * value - a[axis] - 3 * c[axis] + d[axis]) * t * t * t));
      left -= Math.hypot(...spot.map((value, axis) => value - last[axis]));
      if (left <= 0) { found.push(spot); left += step; }
      last = spot;
    }
  }
  return found;
}

export function spread(pool, count) {
  if (!count || !pool.length) return [];
  const far = pool.map(() => Infinity), found = [];
  let next = 0;
  while (found.length < count) {
    const spot = pool[next];
    found.push(found.length < pool.length ? spot : spot.map((value, axis) => value + (hash(`${axis}${found.length}`) - 0.5) * 0.05));
    let best = -1;
    for (let place = 0; place < pool.length; place++) {
      const way = apart(pool[place], spot);
      if (way < far[place]) far[place] = way;
      if (far[place] > best) { best = far[place]; next = place; }
    }
  }
  return found;
}

function halve(spots, parts, axes) {
  if (parts.length < 2) return parts.map(part => [part, spots]);
  const total = parts.reduce((sum, part) => sum + part.notes.length, 0), size = axes.map(axis => { const line = spots.map(spot => spot[axis]); return Math.max(...line) - Math.min(...line); });
  let sum = 0, cut = 0;
  while (cut < parts.length - 1 && (!cut || sum + parts[cut].notes.length / 2 < total / 2)) sum += parts[cut++].notes.length;
  const long = axes[size.indexOf(Math.max(...size))], order = [...spots].sort((one, two) => two[long] - one[long]);
  return [...halve(order.slice(0, sum), parts.slice(0, cut), axes), ...halve(order.slice(sum), parts.slice(cut), axes)];
}

export function share(spots, parts, axes = [0, 1]) {
  const homes = halve(spots, parts, axes).map(([part, mine]) => [part, [...mine]]), centres = [];
  const far = (spot, home) => axes.reduce((sum, axis, place) => sum + (spot[axis] - centres[home][place]) ** 2, 0);
  for (let round = 0; round < 6; round++) {
    homes.forEach(([, mine], home) => { centres[home] = axes.map(axis => mine.reduce((sum, spot) => sum + spot[axis], 0) / mine.length); });
    for (let one = 0; one < homes.length; one++) for (let two = one + 1; two < homes.length; two++) {
      const a = homes[one][1], b = homes[two][1], leave = a.map(spot => far(spot, one) - far(spot, two)), come = b.map(spot => far(spot, two) - far(spot, one));
      const out = a.map((_, place) => place).sort((x, y) => leave[y] - leave[x]), back = b.map((_, place) => place).sort((x, y) => come[y] - come[x]);
      for (let place = 0; place < Math.min(out.length, back.length) && leave[out[place]] + come[back[place]] > 1e-9; place++) [a[out[place]], b[back[place]]] = [b[back[place]], a[out[place]]];
    }
  }
  return homes;
}

export function grow(root, spots, balance = 0.35) {
  const way = spots.map(spot => gap(root, spot)), low = [...way], from = spots.map(() => -1), done = spots.map(() => false), found = [];
  for (let round = 0; round < spots.length; round++) {
    let next = -1;
    for (let place = 0; place < spots.length; place++) if (!done[place] && (next < 0 || low[place] < low[next])) next = place;
    done[next] = true;
    way[next] = from[next] < 0 ? gap(root, spots[next]) : way[from[next]] + gap(spots[from[next]], spots[next]);
    found.push([from[next], next]);
    for (let place = 0; place < spots.length; place++) {
      if (done[place]) continue;
      const worth = gap(spots[next], spots[place]) + balance * way[next];
      if (worth < low[place]) { low[place] = worth; from[place] = next; }
    }
  }
  return found;
}

export function lights(stage, pick, kind, plan) {
  const dark = night(), looks = new Map(), levels = new Map(), rows = new Map();
  let matches = null, chosen = null, focus = null, stamp = "", time = 0, near = 0, quiet = 1, links = [], scene = null, hits = new Set(), last = new Map(), pan = [0, 0], few = 1;
  const level = section => section ? levels.get(section) ?? 1 : 1;
  const state = { get time() { return time; }, get focus() { return focus; }, get near() { return near; }, unit: 1 };

  const self = board(stage, kind, {
    pick,
    drop() { plan.drop?.(state); },
    drag(board, x, y, spot) {
      if (plan.drag?.(board, x, y, spot, state)) return;
      board.turn += x * 0.006;
      board.tilt = Math.max(plan.low ?? -1.2, Math.min(plan.top ?? 1.2, board.tilt + y * 0.005));
    },
    section(board, section) { focus = focus === section ? null : section; },
    draw(board, past) {
      if (!scene) return;
      const { pen, tones, wide, high } = board, lit = board.hover?.id || chosen?.id;
      time += board.still ? 0 : past * (board.hover ? 0.25 : 1);
      const ease = Math.min(1, past * 5);
      near += ((focus ? 1 : 0) - near) * ease;
      for (const { section } of scene.marks) {
        const want = matches && !hits.has(section) || focus && focus !== section ? 0.16 : board.hover === section ? 1.3 : 1;
        levels.set(section, level(section) + (want - level(section)) * ease);
      }

      quiet += ((matches || focus ? 0.45 : 1) - quiet) * ease;
      const eye = plan.view(board, state, past), unit = state.unit = eye.unit * (1 + near * (eye.close ?? plan.closer ?? 0.3)), turn = [Math.cos(eye.spin || 0), Math.sin(eye.spin || 0)], lean = [Math.cos(eye.tilt || 0), Math.sin(eye.tilt || 0)], far = eye.far || 4.6;
      const rotate = ([x, y, z]) => { const a = x * turn[0] + z * turn[1], b = z * turn[0] - x * turn[1]; return [a, y * lean[0] - b * lean[1], b * lean[0] + y * lean[1]]; };
      const project = (spot, section) => { const [a, b, depth] = rotate(plan.move ? plan.move(spot, section, state) : spot), scale = far / Math.max(0.4, far - depth); return [eye.x + pan[0] + a * unit * scale, eye.y + pan[1] - b * unit * scale, depth, scale]; };
      const look = (spot, section) => board.warp(project(spot, section));
      const target = focus && scene.marks.find(mark => mark.section === focus), aim = target ? rotate(plan.move ? plan.move(target.spot, focus, state) : target.spot) : null;
      for (const axis of [0, 1]) { const want = aim ? (axis ? high * 0.46 - eye.y + aim[1] * unit : wide / 2 - eye.x - aim[0] * unit) * (plan.follow ?? 0.7) : 0; pan[axis] += (want - pan[axis]) * ease; }
      const shine = dark ? "lighter" : "source-over", shown = board.shown, named = board.named, seen = shown > 0.01, grain = Math.sqrt(unit / 300);

      pen.globalCompositeOperation = shine;
      if (seen) for (const { section, spot, reach } of scene.marks) {
        const [x, y, , scale] = look(spot, section), size = reach * unit * scale * 1.5;
        pen.globalAlpha = Math.min(1, level(section)) * shown;
        pen.drawImage(looks.get(section).mist, x - size, y - size, size * 2, size * 2);
      }
      pen.globalAlpha = 1;
      if (seen) for (const dot of scene.dots) {
        let light = Math.min(0.85, dot.light * few) * level(dot.section) * shown;
        if (dot.face) light *= 0.1 + 0.9 * soft((rotate(plan.move ? plan.move(dot.face, dot.section, state, true) : dot.face)[2] + 0.28) / 0.4);
        const step = Math.min(STEPS, Math.round(light * STEPS));
        if (step < 1) continue;
        const [x, y, , scale] = look(dot.spot, dot.section), size = Math.max(0.9, (dot.size || 1.3) * grain * scale * (0.75 + few * 0.25));
        pen.fillStyle = (looks.get(dot.section) || looks.get("")).steps[step];
        if (size < 1.7) pen.fillRect(x - size / 2, y - size / 2, size, size);
        else { pen.beginPath(); pen.arc(x, y, size * 0.56, 0, 7); pen.fill(); }
      }

      const places = new Map();
      for (const { spot, section, note } of scene.stars) { const at = project(spot, section); at.push(board.fly(note.id, at, looks.get(section).tone)); places.set(note.id, at); }
      last = places;
      const end = (item, section) => typeof item === "string" ? places.get(item) : look(item, section);

      const drawn = new Map();
      if (seen) for (const nerve of scene.nerves) {
        const one = end(nerve.from, nerve.section), two = end(nerve.to, nerve.section);
        if (!one || !two) continue;
        const key = `${nerve.section || ""}|${nerve.light || 1}|${nerve.wide || 0.9}|${one[2] + two[2] > -0.3 ? 1 : 0.5}`;
        if (!drawn.has(key)) drawn.set(key, new Path2D());
        const path = drawn.get(key);
        path.moveTo(one[0], one[1]);
        if (nerve.ends) { const [a, b] = nerve.ends.map(spot => look(spot, nerve.section)); path.bezierCurveTo(a[0], a[1], b[0], b[1], two[0], two[1]); }
        else if (nerve.bend) { const bend = look(nerve.bend, nerve.section); path.quadraticCurveTo(bend[0], bend[1], two[0], two[1]); }
        else path.lineTo(two[0], two[1]);
      }
      for (const [key, path] of drawn) {
        const [section, light, width, depth] = key.split("|");
        pen.strokeStyle = mix(looks.get(section).thread, Math.min(0.9, 0.34 * few * light * depth * Math.min(1.5, level(section)) * shown));
        pen.lineWidth = width * Math.max(0.8, grain) * (0.5 + few / 2);
        pen.stroke(path);
      }

      if (seen) plan.live?.(board, look, state, shown * quiet);
      board.comets();

      if (seen) for (const link of links) {
        const one = places.get(link.one), two = places.get(link.two);
        if (!one || !two) continue;
        const strong = lit && (link.one === lit || link.two === lit), calm = Math.min(1, level(link.home), level(link.away)) * (matches && !(matches.has(link.one) && matches.has(link.two)) ? 0.25 : 1) * shown;
        const [x, y] = plan.bend ? plan.bend(one, two, look, unit) : [(one[0] + two[0]) / 2 * 0.72 + (eye.x + pan[0]) * 0.28, (one[1] + two[1]) / 2 * 0.72 + (eye.y + pan[1]) * 0.28];
        pen.strokeStyle = strong ? mix(tones.accent, 0.8) : mix(tones.soft, 0.17 * few * calm);
        pen.lineWidth = strong ? 1.5 : 0.8;
        pen.beginPath(); pen.moveTo(one[0], one[1]); pen.quadraticCurveTo(x, y, two[0], two[1]); pen.stroke();
        const way = (time * link.speed + link.start) % 1, back = 1 - way;
        pen.fillStyle = mix(strong ? tones.accent : tones.text, (strong ? 1 : 0.5) * calm);
        pen.beginPath(); pen.arc(back * back * one[0] + 2 * back * way * x + way * way * two[0], back * back * one[1] + 2 * back * way * y + way * way * two[1], strong ? 2.1 : 1.2, 0, 7); pen.fill();
      }

      if (plan.area) for (const mark of scene.marks) board.spots.push({ ...plan.area(mark, look, unit), section: mark.section, area: true });
      const text = [], listed = matches && matches.size < 25, crowd = few > 1 ? 0.35 + few * 0.65 : (120 / scene.stars.length) ** 0.24;
      for (const star of [...scene.stars].sort((one, two) => places.get(one.note.id)[2] - places.get(two.note.id)[2])) {
        const at = places.get(star.note.id), { glow, mist } = looks.get(star.section), hit = !matches || matches.has(star.note.id), active = chosen?.id === star.note.id, on = board.hover?.id === star.note.id;
        const size = star.size * at[3] * board.thin * grain * crowd * (active || on ? 1.5 : 1) * (1 + 0.08 * Math.sin(time * 1.8 + star.phase)), calm = Math.min(1, level(star.section)) * at[4];
        if (calm < 0.01) continue;
        pen.globalAlpha = (hit ? Math.max(0.42, Math.min(1, 0.86 + at[2] * 0.4)) : 0.14) * calm;
        if (hit && star.fresh > 0.05) { pen.globalAlpha *= star.fresh; const halo = size * 2.4; pen.drawImage(mist, at[0] - halo, at[1] - halo, halo * 2, halo * 2); pen.globalAlpha = Math.min(1, (0.9 + at[2] * 0.3) * calm); }
        pen.drawImage(glow, at[0] - size, at[1] - size, size * 2, size * 2);
        if (active || matches && hit) { pen.globalAlpha = 1; pen.strokeStyle = mix(tones.accent, 0.9); pen.lineWidth = 1.3; pen.beginPath(); pen.arc(at[0], at[1], size * 0.4 + 4, 0, 7); pen.stroke(); }
        if (hit && calm > 0.5) board.spots.push({ x: at[0], y: at[1], r: Math.max(3, size * 0.26), note: star.note });
        if (hit && calm > 0.5 && (active || listed || focus === star.section && near > 0.5 && scene.count.get(focus) < 30)) text.push({ text: star.note.title, x: at[0] + size * 0.4 + 7, left: at[0] - size * 0.4 - 7, y: at[1] + 4 });
      }
      if (seen) for (const bead of scene.beads || []) {
        const [x, y, , scale] = look(bead.spot), hit = !matches || matches.has(bead.note.id), on = lit === bead.note.id, size = bead.size * scale * grain * few * (on ? 1.8 : 1);
        pen.globalAlpha = (hit ? 0.95 : 0.14) * Math.min(1, level(bead.section)) * shown;
        pen.drawImage(looks.get(bead.section).glow, x - size, y - size, size * 2, size * 2);
        if (hit && level(bead.section) > 0.5) board.spots.push({ x, y, r: Math.max(2.5, size * 0.26), note: bead.note, again: true });
      }
      pen.globalAlpha = 1;
      pen.globalCompositeOperation = "source-over";

      if (named > 0.05) {
        const names = scene.marks.map(mark => { const [x, y] = plan.label ? plan.label(mark, look, unit) : look(mark.sign || mark.spot, mark.section); return { x, y, section: mark.section, text: `${mark.section}  ${scene.count.get(mark.section)}`, tone: looks.get(mark.section).tone, calm: Math.max(0.35, Math.min(1, level(mark.section))) * named, bright: board.hover === mark.section || focus === mark.section }; });
        plan.sides || eye.sides ? signs(board, names, eye, unit, ease) : tags(board, names);
      }
      if (named > 0.5) titles(board, text);
    },
  });
  self.tilt = plan.tilt ?? 0;
  self.turn = plan.turn ?? 0;

  function signs(board, names, eye, unit, ease) {
    const { pen, wide, high } = board, middle = eye.x + pan[0];
    for (const name of names) {
      const row = rows.get(name.section) || { side: name.x < middle ? -1 : 1, y: name.y, new: true };
      if ((name.x - middle) * row.side < -unit * 0.12) row.side = -row.side;
      rows.set(name.section, row);
      name.row = row;
    }
    for (const side of [-1, 1]) {
      const mine = names.filter(name => name.row.side === side).sort((one, two) => one.y - two.y);
      const step = Math.min(27, (high - 40) / Math.max(1, mine.length)), want = [];
      mine.forEach((name, place) => want.push(Math.max(name.y, place ? want[place - 1] + step : 22)));
      for (let place = mine.length - 1, floor = high - 20; place >= 0; place--, floor -= step) want[place] = Math.min(want[place], floor);
      mine.forEach((name, place) => {
        const { row } = name;
        row.y += (want[place] - row.y) * (row.new ? 1 : ease);
        row.new = false;
        const edge = Math.max(10, Math.min(wide - 10, middle + side * (eye.sides || plan.sides) * unit));
        pill(board, { ...name, y: row.y, x: edge, side, to: [name.x, name.y] });
      });
    }
  }

  return { kind: plan.kind, board: self, stop: () => { self.live = false; }, set(data, found, note) {
    if (note && note !== chosen && note.section !== focus) focus = null;
    matches = found; chosen = note;
    if (data.stamp !== stamp) {
      stamp = data.stamp;
      const parts = groups(data), now = Date.now() / 1000, faint = self.tones.faint;
      if (scene) self.launch(new Map([...last].map(([id, at]) => [id, [at[0] / self.wide, at[1] / self.high]])));
      looks.clear();
      few = Math.max(1, Math.min(1.75, (120 / Math.max(1, data.notes.length)) ** 0.38));
      const make = tone => ({ tone, glow: stars(tone, dark), mist: cloud(tone, (dark ? 0.09 : 0.1) * few), thread: dark ? blend(tone, [255, 255, 255], 0.15) : tone, steps: Array.from({ length: STEPS + 1 }, (_, step) => mix(dark ? blend(tone, [255, 255, 255], 0.38) : tone, step / STEPS)) });
      looks.set("", make(faint));
      for (const { section } of parts) looks.set(section, make(data.hues[section].rgb));
      scene = plan.build(parts, data);
      scene.count = new Map(parts.map(part => [part.section, data.notes.filter(entry => entry.section === part.section).length]));
      for (const star of scene.stars) Object.assign(star, { phase: hash(star.note.id) * 6.283, fresh: Math.max(0, 1 - (now - star.note.updated) / 604800), size: (star.size || 1) * (10.5 + Math.min(7.5, Math.sqrt(star.note.body.length) / 5)) });
      if (focus && !scene.count.has(focus)) focus = null;
      const where = new Map(scene.stars.map(star => [star.note.id, star.section])), shown = data.notes.filter(entry => where.has(entry.id)).slice(0, 199);
      const busy = new Map(), free = place => (busy.get(place) || 0) < 4, take = place => busy.set(place, (busy.get(place) || 0) + 1);
      links = related(shown).filter(([one, two]) => free(one) && free(two) && (take(one), take(two), true)).slice(0, 220).map(([one, two]) => ({ one: shown[one].id, two: shown[two].id, home: where.get(shown[one].id), away: where.get(shown[two].id), start: hash(shown[one].id + shown[two].id), speed: 0.05 + hash(shown[two].id) * 0.06 }));
    }
    hits = new Set(scene.stars.filter(star => !matches || matches.has(star.note.id)).map(star => star.section));
  } };
}
