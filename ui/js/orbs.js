import { hash } from "./sky.js";
import { lights, grow } from "./lights.js";

const ring = (count, make) => Array.from({ length: count }, (_, place) => make(place / count * 6.2832));

export function orbs(stage, pick) {
  let balls = [], settled = false, view = { x: 0, y: 0 }, now = null, ratio = 1;
  const find = section => balls.find(ball => ball.section === section);

  function bounds() {
    if (!balls.length) return { x: 0, y: 0, zoom: 1 };
    const left = Math.min(...balls.map(ball => ball.x - ball.r)), right = Math.max(...balls.map(ball => ball.x + ball.r)), low = Math.min(...balls.map(ball => ball.y - ball.r)) - 0.12, top = Math.max(...balls.map(ball => ball.y + ball.r));
    return { x: (left + right) / 2, y: (top + low) / 2, zoom: Math.min(1.25, 2 * Math.max(1, ratio) / (right - left + 0.16), 2 * Math.max(1, 1 / ratio) / (top - low + 0.12)) };
  }
  function arrange() {
    const room = 4 * Math.max(ratio, 1 / ratio), all = balls.reduce((sum, ball) => sum + ball.weight, 0), part = Math.min(0.52, 0.22 + balls.length * 0.05);
    balls.forEach((ball, place) => {
      ball.r = Math.max(0.17, Math.min(0.62, 0.28 + 0.07 * Math.sqrt(ball.count), Math.sqrt(room * part * ball.weight / all / Math.PI)));
      if (ball.x === undefined) { const turn = place * 2.4, far = 0.3 * Math.sqrt(place); ball.x = Math.cos(turn) * far * ratio; ball.y = Math.sin(turn) * far; }
    });
    for (let round = 0; round < 500; round++) move(0.03);
    for (const ball of balls) ball.vx = ball.vy = 0;
  }
  function move(past) {
    for (let one = 0; one < balls.length; one++) for (let two = one + 1; two < balls.length; two++) {
      const a = balls[one], b = balls[two], x = b.x - a.x, y = b.y - a.y, far = Math.hypot(x, y) || 0.01, low = a.r + b.r + 0.12;
      if (far >= low) continue;
      const push = (low - far) * 52 * past, part = b.r ** 2 / (a.r ** 2 + b.r ** 2);
      if (!a.held) { a.vx -= x / far * push * part; a.vy -= y / far * push * part; }
      if (!b.held) { b.vx += x / far * push * (1 - part); b.vy += y / far * push * (1 - part); }
    }
    const calm = Math.exp(-past * 2.6), clip = value => Math.max(-0.06, Math.min(0.06, value));
    for (const ball of balls) {
      if (ball.held) continue;
      ball.vx = (ball.vx - ball.x * past * 0.9 / Math.max(1, ratio)) * calm; ball.vy = (ball.vy - ball.y * past * 1.5 * Math.min(1, ratio)) * calm;
      ball.x += clip(ball.vx * past); ball.y += clip(ball.vy * past);
    }
  }

  return lights(stage, pick, "orbs", {
    kind: "orbs", follow: 1,
    drop() { for (const ball of balls) ball.held = false; },
    drag(board, x, y, spot, { unit }) {
      const ball = spot && find(spot.section || spot.note?.section), across = x / unit, up = -y / unit;
      if (ball) Object.assign(ball, { held: true, x: ball.x + across, y: ball.y + up, vx: across * 22, vy: up * 22 });
      else { view.x -= across; view.y -= up; }
      return true;
    },
    view(board, state, past) {
      ratio = board.wide / board.high;
      if (!settled && balls.length) { arrange(); settled = true; }
      move(past);
      const frame = bounds(), soft = now ? Math.min(1, past * 4.5) : 1;
      now ||= { ...frame };
      for (const key of ["x", "y", "zoom"]) now[key] += (frame[key] - now[key]) * soft;
      const unit = Math.min(board.wide, board.high) / 2 * now.zoom * board.zoom, ball = find(state.focus);
      if (ball) state.closer = Math.max(0, Math.min(2.2, 0.72 / (ball.r * now.zoom) - 1));
      return { unit, x: board.wide / 2 - (now.x + view.x) * unit, y: board.high / 2 + (now.y + view.y) * unit, far: 5, close: state.closer };
    },
    move([x, y, z, still], section, { time }, facing) {
      const ball = find(section), turn = still ? 0 : time * 0.13 * ball.way + ball.phase, cos = Math.cos(turn), sin = Math.sin(turn), a = x * cos + z * sin, b = z * cos - x * sin, up = still ? y : y * 0.94 - b * 0.34, near = still ? z : b * 0.94 + y * 0.34;
      return facing ? [a, up, near] : [ball.x + a * ball.r, ball.y + up * ball.r + 0.016 * Math.sin(time * 0.7 + ball.phase), near * ball.r];
    },
    label: ({ section }, look, unit) => { const [x, y, , scale] = look([0, 0, 0, true], section); return [x, y + find(section).r * unit * scale + 17]; },
    area: ({ section }, look, unit) => { const [x, y, , scale] = look([0, 0, 0, true], section); return { x, y, r: find(section).r * unit * scale }; },
    build(parts, data) {
      const old = new Map(balls.map(ball => [ball.section, ball])), stars = [], nerves = [], dots = [], marks = [];
      balls = parts.map(({ section, notes }) => ({ section, weight: (260 + data.sizes[section]) ** 0.55, phase: hash(section) * 6, way: hash(`w${section}`) > 0.5 ? 1 : -1, x: old.get(section)?.x, y: old.get(section)?.y, vx: 0, vy: 0, count: notes.length })).sort((one, two) => two.weight - one.weight);
      settled = false;
      for (const { section, notes } of parts) {
        const spots = notes.map((note, place) => { const up = notes.length > 1 ? 1 - 2 * (place + 0.5) / notes.length : 0.2, turn = place * 2.39996, wide = Math.sqrt(1 - up * up), far = 0.9 + 0.08 * hash(note.id); return [Math.cos(turn) * wide * far, up * far, Math.sin(turn) * wide * far]; });
        const bow = (one, two) => { const half = one.map((value, axis) => (value + two[axis]) / 2), long = Math.hypot(...half); return long < 0.3 ? half : half.map(value => value * (1.9 / long - 1)); };
        const seen = new Set(), join = (from, to, light) => { const key = Math.min(from, to) * 1000 + Math.max(from, to); if (from === to || seen.has(key)) return; seen.add(key); nerves.push({ section, from: notes[from].id, to: notes[to].id, bend: bow(spots[from], spots[to]), light }); };
        notes.forEach((note, place) => stars.push({ note, section, spot: spots[place] }));
        for (const [from, to] of grow(spots[0], spots, 0)) if (from >= 0) join(from, to, 1);
        spots.forEach((spot, place) => spots.map((other, index) => [index, Math.hypot(...spot.map((value, axis) => value - other[axis]))]).filter(([index]) => index !== place).sort((one, two) => one[1] - two[1]).slice(0, notes.length > 60 ? 2 : 3).forEach(([index]) => join(place, index, 0.6)));
        const size = data.sizes[section] > 3000 ? 40 : 28;
        for (const spot of ring(size, turn => [Math.cos(turn), Math.sin(turn), 0, true])) dots.push({ section, spot, light: 0.5, size: 1.4 });
        for (const spot of ring(Math.max(12, size - notes.length), turn => [Math.cos(turn), 0, Math.sin(turn)])) dots.push({ section, spot, light: 0.3, size: 1.2 });
        marks.push({ section, spot: [0, 0, 0, true], reach: 0 });
      }
      for (const mark of marks) Object.defineProperty(mark, "reach", { get: () => (find(mark.section)?.r || 0) * 0.95 });
      return { stars, nerves, dots, marks };
    },
  });
}
