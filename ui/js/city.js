import { hash } from "./sky.js";
import { lights, share } from "./lights.js";
import { traffic } from "./traffic.js";

const PITCH = 0.37, MOST = 14, CORNERS = [[-1, -1], [1, -1], [1, 1], [-1, 1]];

export function city(stage, pick) {
  let radius = 1, tall = 1, moving = null;
  return lights(stage, pick, "a city", {
    kind: "city", turn: 0.5, tilt: 0.27, low: 0.04, top: 1.35, closer: 0.4,
    view(board, { time }) {
      const lean = Math.sin(board.tilt), unit = Math.min(Math.max(board.wide * 0.45, board.wide - 330) / (radius * 1.8), board.high / (radius * 2.2 * lean + tall * Math.cos(board.tilt) + 0.3)) * board.zoom;
      return { unit, x: board.wide / 2, y: board.high / 2 + unit * (tall * 0.46 * Math.cos(board.tilt) + 0.05), spin: board.turn + (board.still ? 0 : time * 0.04), tilt: board.tilt, far: 5 * Math.max(1, radius), sides: radius * 1.04 + 0.16 };
    },
    bend: (one, two) => [(one[0] + two[0]) / 2, Math.min(one[1], two[1]) - 0.22 * Math.hypot(one[0] - two[0], one[1] - two[1]) - 12],
    live(board, look, state, light) { moving?.(board, look, state, light); },
    build(parts) {
      const plots = parts.map(part => {
        const notes = [...part.notes].sort((one, two) => one.created - two.created), sizes = [];
        for (let left = notes.length, size = Math.min(MOST, Math.max(6, Math.ceil(left * 0.45))); left > 0; size = Math.max(5, Math.round(size * 0.8))) { const take = left - size < 3 ? left : size; sizes.push(take); left -= take; }
        let from = 0;
        return { section: part.section, notes: sizes.map(size => notes.slice(from, from += size)) };
      });
      const count = plots.reduce((sum, plot) => sum + plot.notes.length, 0), cells = [];
      for (let x = -12; x <= 12; x++) for (let z = -12; z <= 12; z++) cells.push([x * PITCH, 0, z * PITCH]);
      const near = cells.sort((one, two) => Math.hypot(one[0] - 0.07, one[2] - 0.05) - Math.hypot(two[0] - 0.07, two[2] - 0.05)).slice(0, count), stars = [], nerves = [], dots = [], marks = [], streets = new Set();
      for (const axis of [0, 2]) { const off = near.reduce((sum, cell) => sum + cell[axis] / near.length, 0); for (const cell of near) cell[axis] -= off; }
      radius = Math.max(0.5, ...near.map(cell => Math.hypot(cell[0], cell[2]) + PITCH * 0.6)); tall = 0;
      for (const [{ section, notes }, spots] of share(near, plots, [0, 2])) {
        const homes = [...spots].sort((one, two) => Math.hypot(one[0], one[2]) - Math.hypot(two[0], two[2]));
        let best = null;
        notes.sort((one, two) => two.length - one.length).forEach((tower, place) => {
          const [x, , z] = homes[place], kind = hash(tower[0].id), half = 0.07 + 0.026 * hash(`${tower[0].id}w`), step = kind > 0.5 && tower.length > 4 ? Math.ceil(tower.length * 0.55) : 99;
          const at = (corner, y, wide = half) => [x + CORNERS[corner % 4][0] * wide, y, z + CORNERS[corner % 4][1] * wide], line = (from, to, light) => nerves.push({ section, from, to, light }), size = floor => floor >= step ? half * 0.62 : half;
          let high = 0.03;
          const levels = tower.map(note => { const from = high; high += 0.075 + Math.min(0.1, Math.sqrt(note.body.length) * 0.002); return (from + high) / 2; }), last = tower.length - 1, roof = Math.max(0.2, last ? levels[last - 1] + 0.05 : 0), top = [x, roof + (kind < 0.35 ? 0.09 : 0.15), z];
          const frame = (y, wide, light) => { for (let corner = 0; corner < 4; corner++) line(at(corner, y, wide), at(corner + 1, y, wide), light); };
          tower.forEach((note, floor) => {
            stars.push({ note, section, size: 0.86, spot: floor === last ? top : at(floor, levels[floor], size(floor)) });
            if (floor < last) frame(levels[floor], size(floor), 0.42);
          });
          const ledge = step < last ? levels[step] - 0.05 : roof, slim = size(last - 1);
          for (let corner = 0; corner < 4; corner++) {
            line(at(corner, 0), at(corner, ledge), 0.9);
            if (ledge < roof) line(at(corner, ledge, slim), at(corner, roof, slim), 0.9);
            if (kind < 0.35) line(at(corner, roof, slim), top, 0.8);
          }
          frame(roof, slim, 0.9);
          if (ledge < roof) { frame(ledge, half, 0.9); frame(ledge, slim, 0.6); }
          if (kind >= 0.35) line([x, roof, z], top, 1.1);
          for (const [a, b] of CORNERS) for (let step = 0; step < 4; step++) { const way = step / 4 * PITCH - PITCH / 2; for (const [m, n] of [[a * PITCH / 2, way], [way, b * PITCH / 2]]) streets.add(`${(x + m).toFixed(2)},${(z + n).toFixed(2)}`); }
          tall = Math.max(tall, top[1]);
          if (!best || top[1] > best[1]) best = top;
        });
        const middle = homes.reduce((all, spot) => all.map((value, axis) => value + spot[axis] / homes.length), [0, 0, 0]);
        marks.push({ section, spot: [middle[0], best[1] * 0.35, middle[2]], sign: best, reach: 0.18 + 0.1 * Math.sqrt(homes.length) });
      }
      for (const street of streets) { const [x, z] = street.split(",").map(Number); dots.push({ spot: [x, 0, z], light: 0.38, size: 1.3 }); }
      moving = traffic(near, PITCH, radius, tall);
      return { stars, nerves, dots, marks };
    },
  });
}
