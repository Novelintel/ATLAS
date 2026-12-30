import { stream } from "./sky.js";
import { lights, trace, spread, share, grow } from "./lights.js";

const HULL = [[1, 0], [0.98, 0.2], [0.88, 0.41], [0.69, 0.59], [0.4, 0.72], [0.06, 0.77], [-0.28, 0.73], [-0.59, 0.6], [-0.82, 0.39], [-0.96, 0.13], [-0.99, -0.1], [-0.91, -0.27], [-0.7, -0.33], [-0.44, -0.37], [-0.2, -0.49], [0.08, -0.57], [0.33, -0.56], [0.52, -0.46], [0.59, -0.33], [0.7, -0.27], [0.88, -0.2], [0.97, -0.1], [1, 0]];
const FOLDS = [
  [[0.56, -0.36], [0.4, -0.2], [0.16, -0.12], [-0.1, -0.04], [-0.32, 0.06], [-0.44, 0.2]],
  [[-0.13, 0.74], [-0.04, 0.58], [-0.07, 0.45], [0.04, 0.31], [0.03, 0.17], [0.12, 0.02]],
  [[0.12, 0.75], [0.17, 0.57], [0.13, 0.43], [0.24, 0.27], [0.23, 0.12], [0.3, -0.02]],
  [[-0.32, 0.71], [-0.24, 0.55], [-0.28, 0.41], [-0.16, 0.27], [-0.17, 0.12]],
  [[0.2, 0.55], [0.36, 0.55], [0.5, 0.48], [0.66, 0.44], [0.8, 0.3]],
  [[0.27, 0.36], [0.42, 0.33], [0.56, 0.27], [0.7, 0.23], [0.86, 0.08]],
  [[0.33, 0.15], [0.45, 0.16], [0.57, 0.07], [0.7, 0.03], [0.82, -0.11]],
  [[0.42, -0.17], [0.43, -0.05], [0.5, 0.03]], [[0.6, -0.24], [0.64, -0.12], [0.75, -0.13]],
  [[0.4, 0.71], [0.42, 0.63]], [[0.63, 0.61], [0.58, 0.52]], [[0.93, 0.27], [0.85, 0.2], [0.93, 0.08]],
  [[-0.3, 0.33], [-0.42, 0.42], [-0.56, 0.38], [-0.68, 0.3], [-0.8, 0.27]],
  [[-0.46, 0.65], [-0.44, 0.54], [-0.56, 0.48]], [[-0.72, 0.5], [-0.7, 0.4]],
  [[0.52, -0.43], [0.34, -0.33], [0.1, -0.27], [-0.14, -0.18], [-0.36, -0.08], [-0.53, 0.03], [-0.6, 0.18]],
  [[0.36, -0.51], [0.16, -0.43], [-0.08, -0.38], [-0.3, -0.27], [-0.5, -0.17], [-0.66, -0.1]],
  [[-0.74, 0.16], [-0.72, 0.02], [-0.8, -0.1], [-0.76, -0.24]], [[-0.94, 0.1], [-0.88, 0], [-0.93, -0.13]],
];
const STEM = [[[0.04, -0.46], [0.07, -0.57], [0.0, -0.7], [-0.1, -0.8], [-0.12, -0.95]], [[-0.2, -0.46], [-0.21, -0.62], [-0.2, -0.78], [-0.2, -0.95]]];
const CORD = [[-0.16, -0.92], [-0.19, -1.1], [-0.24, -1.24], [-0.24, -1.38], [-0.18, -1.51], [-0.1, -1.62]], TOP = [-0.1, -0.5, 0];
const arch = (one, two) => one.map((value, axis) => (value + two[axis]) / 2 * 1.07 + (axis === 1 ? 0.012 : 0));
const flat = points => points.map(([x, y]) => [x, y, 0]);

let body = null;
function build() {
  if (body) return body;
  const next = stream(11), edge = trace(flat(HULL), 0.01).map(([x, y]) => [Math.atan2(y - 0.05, x), Math.hypot(x, y - 0.05)]).sort((one, two) => one[0] - two[0]);
  const reach = (x, y) => { const turn = Math.atan2(y - 0.05, x); let low = 0, high = edge.length - 1; while (low < high) { const middle = low + high >> 1; edge[middle][0] < turn ? low = middle + 1 : high = middle; } return Math.hypot(x, y - 0.05) / edge[low][1]; };
  const lift = (x, y) => { const part = Math.min(1, reach(x, y)); return 0.05 + 0.72 * (1 - 0.24 * Math.max(0, x) ** 1.6) * (1 - part ** 2.5) ** 0.56 + (y < -0.1 && x > -0.3 ? 0.07 * (1 - part) : 0); };
  const face = (x, y) => { const step = 0.03, z = lift(x, y), a = (z - lift(x + step, y)) / step, b = (z - lift(x, y + step)) / step, long = Math.hypot(a, b, 1); return [a / long, b / long, 1 / long]; };
  const dots = [], put = (spot, light, facing, size) => dots.push({ spot, light, face: facing, size });
  const creases = FOLDS.flatMap((line, order) => trace(flat(line), 0.027).map(([x, y], place) => { const wave = Math.sin(place * 0.68 + order * 2) * 0.012; return [x + wave, y + wave * 0.6]; })).filter(([x, y]) => reach(x, y) < 0.995);
  for (const side of [1, -1]) {
    for (const [x, y] of trace(flat(HULL), 0.036)) put([x, y, side * 0.05], 0.75, [x * 0.5, y * 0.5, side * 0.3], 1.7);
    for (const [x, y] of creases) { const [a, b, c] = face(x, y); put([x * 0.985, y * 0.985, side * lift(x, y) * 0.97], 0.78, [a, b, c * side], 1.6); }
    for (let row = -2; row <= 2; row++) for (let step = 0; step <= 15; step++) {
      const v = row * 0.31, turn = Math.PI * (0.02 + 0.96 * step / 15), wide = Math.sqrt(1 - v * v), x = Math.cos(turn) * wide, z = Math.sin(turn) * wide;
      put([-0.61 + x * 0.35, -0.54 + v * 0.21 - x * 0.03 + 0.012 * Math.sin(step), side * z * 0.5], 0.42, [x, v, side * z], 1.2);
    }
  }
  for (let step = 0; step < 34; step++) { const turn = step / 34 * 6.283; put([-0.61 + Math.cos(turn) * 0.36, -0.54 + Math.sin(turn) * 0.22 - Math.cos(turn) * 0.03, 0], 0.55, null, 1.4); }
  for (const line of STEM) for (const spot of trace(flat(line), 0.04)) dots.push({ spot, light: 0.6, size: 1.5, stem: true });
  const pool = [];
  while (pool.length < 1700) {
    const turn = next() * 6.283, far = next() < 0.3 ? 0.9 + next() * 0.07 : Math.sqrt(next()) * 0.95, aim = [Math.cos(turn), Math.sin(turn)], long = far / reach(aim[0], aim[1] + 0.05), x = aim[0] * long, y = aim[1] * long + 0.05;
    if (creases.some(([a, b]) => Math.hypot(a - x, b - y) < 0.022)) continue;
    pool.push([x, y, (pool.length % 2 ? 1 : -1) * lift(x, y)]);
  }
  const small = Array.from({ length: 420 }, () => { const v = next() * 2 - 1, turn = next() * 6.283, wide = Math.sqrt(1 - v * v); return [-0.61 + Math.cos(turn) * wide * 0.33, -0.54 + v * 0.2, Math.sin(turn) * wide * 0.47]; });
  return body = { dots, pool, small, cord: trace(flat(CORD), 0.004) };
}

export function mind(stage, pick) {
  const { dots, pool, small, cord } = build();
  return lights(stage, pick, "a brain", {
    kind: "mind", turn: 0.24, tilt: 0.1, low: -0.8, top: 0.8, sides: 1.22,
    view(board, { time, near }) {
      const unit = Math.min(board.high / 2.7, board.wide / 3.5) * board.zoom, close = Math.max(0, Math.min(1, (board.zoom - 1) * 1.4));
      return { unit, x: board.wide / 2 + unit * 0.02, y: board.high / 2 - unit * 0.4 * (1 - close), spin: board.turn + (board.still ? 0 : Math.sin(time * 0.17) * 0.36), tilt: board.tilt };
    },
    bend: (one, two, look) => { const [x, y] = look([-0.05, -0.12, 0]); return [(one[0] + two[0]) / 2 * 0.62 + x * 0.38, (one[1] + two[1]) / 2 * 0.62 + y * 0.38]; },
    build(parts, data) {
      const total = parts.reduce((sum, part) => sum + part.notes.length, 0), skill = parts.find(part => part.section === "Skills" && part.notes.length < total * 0.36), rest = parts.filter(part => part !== skill);
      const homes = share(spread(pool, total - (skill?.notes.length || 0)), rest), stars = [], nerves = [], marks = [];
      if (skill) homes.push([skill, spread(small, skill.notes.length)]);
      for (const [{ section, notes }, spots] of homes) {
        const sum = spots.reduce((all, spot) => all.map((value, axis) => value + spot[axis]), [0, 0, 0]).map(value => value / spots.length), centre = [sum[0], sum[1], 0], root = centre.map((value, axis) => value * 0.55 + TOP[axis] * 0.45);
        notes.forEach((note, place) => stars.push({ note, section, spot: spots[place] }));
        for (const [from, to] of grow(root, spots, 0.3)) nerves.push({ section, from: from < 0 ? root : notes[from].id, to: notes[to].id, light: from < 0 ? 0.8 : 1, bend: arch(from < 0 ? root : spots[from], spots[to]) });
        nerves.push({ section, from: TOP, to: root, light: 0.9, wide: 1.2, bend: [root[0] * 0.35 - 0.06, root[1] * 0.75 - 0.05, 0] });
        marks.push({ section, spot: centre, sign: spots.reduce((best, spot) => Math.abs(spot[0]) + spot[2] * 0.3 > Math.abs(best[0]) + best[2] * 0.3 ? spot : best), reach: 0.16 + 0.42 * Math.sqrt(spots.length / total) });
      }
      const order = stars.map(({ note, section }) => ({ note, section })).sort((one, two) => two.note.created - one.note.created).slice(0, 140), across = order.length > 70 ? 4 : 2, down = Math.ceil(order.length / across);
      const at = part => cord[Math.min(cord.length - 1, Math.round(part * cord.length))];
      const beads = order.map((entry, place) => {
        const row = Math.floor(place / across), side = place % 2 ? 1 : -1, deep = Math.floor(place % across / 2) - (across / 2 - 1) / 2, [x, y] = at((row + 0.5) / down), out = (0.035 + Math.min(0.1, Math.sqrt(entry.note.body.length) / 420)) * (1 - row / down * 0.6), spot = [x + side * out, y - out * 0.42, deep * 0.09];
        nerves.push({ from: [x, y, 0], to: spot, light: 0.85, wide: 0.7 });
        return { ...entry, size: 5.4, spot };
      });
      for (let step = 0; step < 12; step++) nerves.push({ from: at(step / 12), to: at((step + 1) / 12), light: 1.3, wide: 1.1 });
      nerves.push({ from: TOP, to: at(0), bend: [-0.05, -0.75, 0], light: 1.3, wide: 1.1 });
      const near = spot => stars.reduce((best, star) => { const far = Math.hypot(...star.spot.map((value, axis) => value - spot[axis])); return far < best.far ? { far, section: star.section } : best; }, { far: Infinity }).section;
      return { stars, nerves, marks, beads, dots: dots.map(dot => ({ ...dot, section: dot.stem ? undefined : near(dot.spot) })) };
    },
  });
}
