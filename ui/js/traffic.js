import { blend, soft, hash } from "./sky.js";
import { REACH, seat, sheet, person, dog, car, jet, propeller } from "./figures.js";

const LANE = 0.027, PACE = 0.1, LOOP = 120, TICKS = 480, GRAIN = 0.01, STRIDE = 0.037;
const CARS = ["sedan", "taxi", "bus", "hatch", "van", "sedan", "truck", "hatch", "sedan", "taxi", "van", "hatch"], PAINT = ["slate", "sand", "teal", "clay", "ink", "plum", "sand", "moss", "brick", "sand", "ink", "slate"];
const TWO = ["pair", "child"], GROUPS = ["dog", "pair", "bag", "talk", "child", "phone", "pair", "dog", "pack", "talk", "hat"], ALONE = ["pack", "bag", "hat", "dress", "phone", ""], WEAR = ["dress", "", "bag", "hat", "", "pack", "dress"], CLOTHES = ["sand", "slate", "clay", "moss", "plum", "teal", "ink", "brick"];

function path(points) {
  const marks = [0];
  points.forEach((point, place) => { const next = points[(place + 1) % points.length]; marks.push(marks[place] + Math.hypot(next[0] - point[0], next[1] - point[1])); });
  const long = marks[points.length];
  const spot = way => {
    way = (way % long + long) % long;
    let low = 0, high = points.length - 1;
    while (low < high) { const middle = low + high + 1 >> 1; if (marks[middle] <= way) low = middle; else high = middle - 1; }
    const one = points[low], two = points[(low + 1) % points.length], part = (way - marks[low]) / (marks[low + 1] - marks[low] || 1);
    return [one[0] + (two[0] - one[0]) * part, one[1] + (two[1] - one[1]) * part];
  };
  return { long, at(way, round) {
    const back = spot(way - round), front = spot(way + round), x = front[0] - back[0], z = front[1] - back[1], size = Math.hypot(x, z) || 1;
    return { x: (back[0] + front[0]) / 2, z: (back[1] + front[1]) / 2, dx: x / size, dz: z / size };
  } };
}

function streets(blocks) {
  const roads = new Map(), key = (x, z) => `${x},${z}`;
  const join = (one, two) => { for (const [from, to] of [[one, two], [two, one]]) roads.set(key(...from), (roads.get(key(...from)) || new Map()).set(key(...to), to)); };
  for (const [x, z] of blocks) { join([x, z], [x + 1, z]); join([x + 1, z], [x + 1, z + 1]); join([x + 1, z + 1], [x, z + 1]); join([x, z + 1], [x, z]); }
  return { spots: [...roads.keys()].map(name => name.split(",").map(Number)), next: spot => [...roads.get(key(...spot)).values()] };
}

const same = (one, two) => !!one && !!two && one[0] === two[0] && one[1] === two[1];

function tour(town, [x, z], name) {
  for (let round = 0; round < 8; round++) {
    const way = [town.spots[Math.floor(hash(`${name}${round}`) * town.spots.length)]], far = spot => Math.hypot(spot[0] - way[0][0], spot[1] - way[0][1]);
    while (way.length < 80) {
      const now = way[way.length - 1], old = way[way.length - 2], luck = hash(`${name}${round}s${way.length}`);
      if (way.length > 8 && same(now, way[0]) && !same(old, way[1])) return way.slice(0, -1);
      const open = town.next(now).filter(spot => !same(spot, old));
      if (way.length > 12 && luck > 0.3) open.sort((one, two) => far(one) - far(two));
      way.push(open[way.length > 12 && luck > 0.3 ? 0 : Math.floor(luck * open.length * 0.999)]);
    }
  }
  return [[x, z], [x + 1, z], [x + 1, z + 1], [x, z + 1]];
}

function drive(town, block, name, pitch) {
  const way = tour(town, block, name);
  const road = path(way.map((spot, place) => {
    const old = way[(place || way.length) - 1], next = way[(place + 1) % way.length], one = [old[1] - spot[1], spot[0] - old[0]], two = [spot[1] - next[1], next[0] - spot[0]], on = same(one, two) ? one : [one[0] + two[0], one[1] + two[1]];
    return [(spot[0] - 0.5) * pitch + on[0] * LANE, (spot[1] - 0.5) * pitch + on[1] * LANE];
  }));
  const parts = Math.ceil(road.long / GRAIN), grain = road.long / parts, wrap = place => (place % parts + parts) % parts, over = (from, to) => Array.from({ length: to - from + 1 }, (_, place) => from + place);
  const bends = Array.from({ length: parts }, (_, place) => { const one = road.at((place - 4) * grain, 0.03), two = road.at((place + 4) * grain, 0.03); return one.dx * two.dz - one.dz * two.dx; });
  const rough = bends.map((_, place) => 1 - 0.5 * soft(Math.max(...over(-3, 9).map(step => Math.abs(bends[wrap(place + step)]))) * 1.3)), pace = rough.map((_, place) => over(-4, 4).reduce((sum, step) => sum + rough[wrap(place + step)] / 9, 0));
  const turns = bends.map((_, place) => Math.sign(over(-3, 17).map(step => bends[wrap(place + step)]).find(bend => Math.abs(bend) > 0.3) || 0)), times = [0];
  for (const speed of pace) times.push(times[times.length - 1] + grain / speed);
  const whole = times[parts], laps = Math.max(1, Math.round(LOOP * PACE / whole)), lap = LOOP / laps, haste = laps * whole / (LOOP * PACE);
  if (haste < 0.7 || haste > 1.3) return null;
  return time => {
    const round = Math.floor(time / lap), want = (time / lap - round) * whole;
    let low = 0, high = parts - 1;
    while (low < high) { const middle = low + high + 1 >> 1; if (times[middle] <= want) low = middle; else high = middle - 1; }
    const gone = (low + (want - times[low]) / (times[low + 1] - times[low])) * grain;
    return { ...road.at(gone, 0.03), gone: gone + round * road.long, turn: turns[low], brake: pace[wrap(low + 3)] < pace[low] - 0.012 };
  };
}

function* fleet(blocks, pitch, total, cars) {
  const town = streets(blocks);
  for (let place = 0; place < total * 14 && cars.length < total; place++) {
    const kind = CARS[cars.length % CARS.length], long = REACH[kind] - 0.016, discs = long > 0.035 ? [-long, 0, long] : [-long, long], name = `car${place}`, way = drive(town, blocks[place % blocks.length], name, pitch);
    yield;
    if (!way) continue;
    const track = Array.from({ length: TICKS }, (_, tick) => { const at = way(tick * LOOP / TICKS); return [at.x, at.z, ...discs.flatMap(disc => [at.x + at.dx * disc, at.z + at.dz * disc])]; }), first = Math.floor(hash(name) * TICKS);
    for (let tries = 0; tries < 40; tries++) {
      if (tries) yield;
      const late = (first + tries * TICKS / 40) % TICKS;
      const free = cars.every(other => {
        for (let tick = 0; tick < TICKS; tick++) {
          const one = track[(tick + late) % TICKS], two = other.track[(tick + other.late) % TICKS];
          if (Math.abs(one[0] - two[0]) > 0.18 || Math.abs(one[1] - two[1]) > 0.18) continue;
          for (let a = 2; a < one.length; a += 2) for (let b = 2; b < two.length; b += 2) if ((one[a] - two[b]) ** 2 + (one[a + 1] - two[b + 1]) ** 2 < 0.0023) return false;
        }
        return true;
      });
      if (!free) continue;
      cars.push({ kind, track, late, at: time => way(time + late * LOOP / TICKS), paint: PAINT[cars.length % PAINT.length], beat: hash(name), born: null });
      break;
    }
  }
}

export function crowd(blocks, pitch) {
  const walkers = [], order = blocks.slice(0, 30);
  const join = (block, inner, kind, place) => {
    const [x, z] = block.map(value => value * pitch), edge = inner ? 0.107 : 0.119, name = `${block}${inner}`, loop = [[x - edge, z - edge], [x + edge, z - edge], [x + edge, z + edge], [x - edge, z + edge]], back = hash(name) < 0.5 !== inner;
    walkers.push({ kind, way: path(back ? loop.reverse() : loop), out: back ? 1 : -1, start: hash(`${name}o`), beat: hash(`${name}p`), place });
  };
  order.forEach((block, place) => join(block, false, GROUPS[place % GROUPS.length], place));
  order.filter((_, place) => !TWO.includes(GROUPS[place % GROUPS.length]) && (order.length < 3 || hash(`alone${place}`) < 0.75)).forEach((block, place) => join(block, true, "alone", place));
  return walkers;
}

let town = { key: "" };

export function traffic(cells, pitch, radius, tall) {
  if (!cells.length) return null;
  const [ox, , oz] = cells[0], blocks = cells.map(([x, , z]) => [Math.round((x - ox) / pitch), Math.round((z - oz) / pitch)]), count = (each, least, most) => Math.max(least, Math.min(most, Math.round(cells.length * each)));
  if (town.key !== String(blocks)) { const cars = []; town = { key: String(blocks), cars, build: fleet(blocks, pitch, count(0.75, 2, 24), cars), walkers: crowd(blocks, pitch) }; }
  const here = town, { cars, walkers } = here, planes = count(0.12, 1, 4), reach = radius * 1.5 + 1, home = at => ({ ...at, x: at.x + ox, z: at.z + oz });

  return (board, look, { time, unit }, light) => {
    const { pen, tones } = board, dark = tones.panel[0] < 128, ink = dark ? blend(tones.soft, tones.text, 0.4) : tones.text, tint = (name, part) => blend(ink, tones[name], part), draw = sheet(pen, light, Math.max(0.55, Math.sqrt(unit / 300) * 0.78));
    Object.assign(draw, dark ? { warm: [255, 232, 184], red: [255, 104, 88], green: [124, 232, 160], amber: [255, 184, 82], cool: [170, 214, 255], white: [255, 255, 255] } : { warm: [205, 132, 12], red: [206, 44, 34], green: [28, 140, 78], amber: [222, 118, 0], cool: [40, 110, 190], white: tones.text });
    const away = ([x, y]) => x < -80 || y < -80 || x > board.wide + 80 || y > board.high + 80, depth = ([, , near]) => Math.round((0.8 + 0.2 * Math.max(-1, Math.min(1, near / radius))) * 10) / 10;
    pen.lineCap = "round"; pen.lineJoin = "round";
    for (const start = performance.now(); here.build && (board.still || performance.now() - start < 4);) if (here.build.next().done) here.build = null;

    for (const { kind, way, out, start, beat, place } of walkers) {
      const slow = time * 0.33 + beat * 40, still = kind === "talk", gone = start * way.long + (still ? 0 : 0.03 * (time + 2.76 * Math.sin(slow))), at = home(way.at(gone, 0.014)), beside = side => seat(look, { ...at, x: at.x - at.dz * side, z: at.z + at.dx * side }, 0.001, null), spot = beside(TWO.includes(kind) ? -out * (kind === "pair" ? 0.0077 : 0.005) : 0);
      if (away(spot.from)) continue;
      const px = unit * spot.from[3], strong = (px < 420 ? 0.74 : 0.84) * depth(spot.from), moving = still ? 0 : Math.max(0, Math.min(1, 1.15 + 0.91 * Math.cos(slow))), tone = tint(CLOTHES[(place * 3 + (kind === "alone" ? 1 : 0)) % CLOTHES.length], 0.5), other = tint(CLOTHES[(place * 3 + 4) % CLOTHES.length], 0.5), base = { strong, moving, time, beat };
      const cycle = gone / STRIDE + beat;
      if (kind === "talk") {
        person(draw, spot, px, { ...base, tone, cycle: 0.12, wear: "talk" });
        person(draw, seat(look, { x: at.x + at.dx * 0.024, z: at.z + at.dz * 0.024, dx: -at.dx, dz: -at.dz }, 0.001, null), px, { ...base, tone: other, cycle: 0.12, size: 0.94, beat: beat + 0.4, wear: Math.sin(time * 0.4 + beat * 20) > 0 ? "talk" : WEAR[place % WEAR.length] });
      } else if (kind === "pair") {
        person(draw, spot, px, { ...base, tone, cycle, wear: WEAR[place % WEAR.length] });
        person(draw, beside(out * 0.0077), px, { ...base, tone: other, cycle: cycle + 0.42, size: 0.93, wear: WEAR[(place + 3) % WEAR.length] });
      } else if (kind === "child") {
        person(draw, spot, px, { ...base, tone, cycle, wear: "dress", hold: [out, 0.0008, out * 0.0088, 0.0212] });
        person(draw, beside(out * 0.0085), px, { ...base, tone: other, cycle: cycle * 1.6, size: 0.62, hold: [-out, 0.0008, -out * 0.0047, 0.0212] });
      } else if (kind === "dog") {
        person(draw, spot, px, { ...base, tone, cycle, wear: place % 2 ? "hat" : "", hold: [1, 0.0095, 0.0072, 0.0232] });
        dog(draw, spot, px, { ...base, tone: other, cycle, hand: [0.0095, 0.0072, 0.0232] });
      } else person(draw, spot, px, { ...base, tone, cycle, wear: kind === "alone" ? ALONE[place % ALONE.length] : kind });
    }

    for (const one of cars) {
      const { kind, at, paint, beat } = one, seen = board.still ? 1 : soft((time - (one.born ??= time)) / 1.2);
      if (seen < 0.05) continue;
      const now = at(time), spot = seat(look, home(now), 0.001, 0.016);
      if (away(spot.from)) continue;
      car(draw, spot, unit * spot.from[3], { kind, tone: tint(paint, 0.42), strong: (unit < 420 ? 0.7 : 0.8) * depth(spot.from) * seen, gone: now.gone, brake: now.brake, turn: now.turn, time: time + beat, beat });
    }

    for (let place = 0; place < planes; place++) {
      const round = reach * 2 / 0.17 + 4, clock = time + round * (0.4 + place / planes), turn = Math.floor(clock / round), name = `plane${place}.${turn}`, way = (clock - turn * round) * 0.17 - reach, seen = Math.round(soft((reach - Math.abs(way)) / 0.5) * 20) / 20, small = (place + turn) % 3 === 2;
      if (seen < 0.05) continue;
      const angle = hash(name) * 6.283, off = (hash(`${name}o`) - 0.5) * radius, bow = (hash(`${name}b`) - 0.5) * 1.1, bend = 1.3 / reach, high = tall + 0.1 + 0.08 * hash(`${name}h`) + 0.006 * Math.sin(clock * 0.7);
      const fly = along => { const cross = off + bow * Math.cos(along * bend), lean = -bow * bend * Math.sin(along * bend), size = Math.hypot(1, lean), cos = Math.cos(angle), sin = Math.sin(angle); return { x: cos * along - sin * cross, z: sin * along + cos * cross, dx: (cos - sin * lean) / size, dz: (sin + cos * lean) / size }; };
      const at = fly(way), spot = seat(look, at, high, 0, Math.max(-0.42, Math.min(0.42, -bow * bend * bend * Math.cos(way * bend) * 2.6 + 0.03 * Math.sin(clock * 0.9)))), px = unit * spot.from[3];
      if (!small) for (const side of [-0.0352, 0.0352]) draw.fade(Array.from({ length: 14 }, (_, step) => { const old = fly(way + 0.001 - step * 0.055), wide = side * (1 + step * 0.012); return look([old.x - old.dz * wide, high - 0.009, old.z + old.dx * wide]); }), tones.text, 0.36 * seen, 1.2);
      (small ? propeller : jet)(draw, spot, px, { tone: ink, strong: 0.9 * seen, clock });
    }
    draw.finish();
    pen.lineCap = "butt"; pen.lineJoin = "miter";
  };
}
