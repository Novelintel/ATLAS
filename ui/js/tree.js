import { hash, stream } from "./sky.js";
import { lights, spread, share, grow } from "./lights.js";

const FORK = [0, -0.18, 0];

export function tree(stage, pick) {
  const next = stream(5), pool = [];
  while (pool.length < 1500) {
    const v = next() * 2 - 1, turn = next() * 6.283, wide = Math.sqrt(1 - v * v), far = 0.5 + 0.5 * next() ** 0.6, bump = 1 + 0.09 * Math.sin(turn * 4 + v * 3) * Math.cos(v * 5);
    if (v * far > -0.42) pool.push([Math.cos(turn) * wide * far * bump, 0.36 + v * far * 0.66 * bump - (v < 0 ? 0.08 * wide : 0), Math.sin(turn) * wide * far * bump]);
  }
  return lights(stage, pick, "a tree", {
    kind: "tree", tilt: 0.08, low: -0.5, top: 1.1, sides: 1.2, closer: 0.35,
    view(board, { time }) {
      const unit = Math.min(board.high / 2.42, board.wide / 3.3) * board.zoom;
      return { unit, x: board.wide / 2, y: board.high / 2 - unit * 0.06, spin: board.turn + (board.still ? 0 : time * 0.05), tilt: board.tilt };
    },
    move([x, y, z], section, { time }) { const high = Math.max(0, y + 1) ** 2; return [x + 0.007 * high * Math.sin(time * 0.9 + z * 2), y, z + 0.005 * high * Math.sin(time * 0.7 + x * 2)]; },
    bend: (one, two, look) => { const [x, y] = look([0, 0.1, 0]); return [(one[0] + two[0]) / 2 * 0.65 + x * 0.35, (one[1] + two[1]) / 2 * 0.65 + y * 0.35]; },
    build(parts) {
      const total = parts.reduce((sum, part) => sum + part.notes.length, 0), stars = [], nerves = [], dots = [], marks = [], fine = Math.min(3, Math.max(0, Math.round(170 / Math.max(1, total))));
      let strand = 0;
      for (const [{ section, notes }, raw] of share(spread(pool, total), parts, [0, 2, 1])) {
        const middle = raw.reduce((all, spot) => all.map((value, axis) => value + spot[axis] / raw.length), [0, 0, 0]), spots = raw.map(spot => spot.map((value, axis) => middle[axis] + (value - middle[axis]) * 0.86)), hub = middle.map((value, axis) => FORK[axis] + (value - FORK[axis]) * 0.55);
        notes.forEach((note, place) => {
          stars.push({ note, section, spot: spots[place] });
          for (let leaf = 0; leaf < fine; leaf++) { const turn = hash(`${note.id}${leaf}`) * 6.283, up = hash(`${note.id}u${leaf}`) * 2 - 1, far = 0.045 + 0.05 * hash(`${note.id}f${leaf}`); dots.push({ section, light: 0.55, size: 1.5, spot: [spots[place][0] + Math.cos(turn) * far, spots[place][1] + up * far, spots[place][2] + Math.sin(turn) * far] }); }
        });
        for (const [from, to] of grow(hub, spots, 0.55)) { const start = from < 0 ? hub : spots[from]; nerves.push({ section, from: from < 0 ? hub : notes[from].id, to: notes[to].id, light: from < 0 ? 1.25 : 1, bend: start.map((value, axis) => (value + spots[to][axis]) / 2 + (axis === 1 ? 0.03 : 0)) }); }
        for (let line = 0; line < Math.min(14, 1 + Math.ceil(notes.length / 2)); line++, strand++) {
          const turn = strand * 2.4, wide = 0.03 + 0.045 * hash(`t${strand}`), at = (far, y, twist = 0) => [Math.cos(turn + twist) * far, y, Math.sin(turn + twist) * far];
          nerves.push({ section, from: at(wide + 0.09, -1.02), to: hub, ends: [at(wide, -0.62, 0.5), [hub[0] * 0.12 + at(wide, 0)[0], -0.12, hub[2] * 0.12 + at(wide, 0)[2]]], light: 1.1 });
          if (strand < 18) nerves.push({ section, from: at(wide + 0.09, -1.02), to: at(0.24 + 0.2 * hash(`r${strand}`), -1.09, 0.3), bend: at(0.17, -1.04, 0.1), light: 0.7 });
        }
        const far = spot => Math.hypot(...spot.map((value, axis) => value - middle[axis]));
        marks.push({ section, spot: middle, sign: spots.reduce((best, spot) => far(spot) < far(best) ? spot : best), reach: 0.14 + 0.36 * Math.sqrt(notes.length / total) });
      }
      for (let step = 0; step < 48; step++) { const turn = step / 48 * 6.283; dots.push({ spot: [Math.cos(turn) * 0.5, -1.08, Math.sin(turn) * 0.5], light: 0.45, size: 1.3 }); }
      return { stars, nerves, dots, marks };
    },
  });
}
