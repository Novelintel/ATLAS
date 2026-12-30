const ROUND = Math.PI * 2, lit = (px, part) => Math.min(px * part, 0.8 + px * part * 0.45);

const MODELS = {
  sedan: { wide: 0.0172, roof: 0.0132, belt: 0.0205, shapes: [[[0.0448, 0.0065], [0.0462, 0.0128], [0.0412, 0.0172], [0.0188, 0.0203], [0.0045, 0.0312], [-0.0172, 0.0318], [-0.0332, 0.0222], [-0.0452, 0.0207], [-0.0466, 0.0128], [-0.0452, 0.0065]]], across: [1, 3, 4, 5, 6, 8], glass: [[0.0138, 0.0213], [0.0036, 0.0297], [-0.0168, 0.0303], [-0.0285, 0.0224]], posts: [-0.0075], doors: [0.0128, -0.0075, -0.0232], wheels: [0.0282, -0.0288], front: [0.0458, 0.0142], back: [-0.0462, 0.0168] },
  hatch: { wide: 0.0166, roof: 0.0132, belt: 0.0208, shapes: [[[0.0372, 0.0065], [0.0388, 0.0128], [0.0345, 0.0176], [0.0172, 0.0207], [0.0052, 0.0322], [-0.0262, 0.0322], [-0.0362, 0.0222], [-0.0384, 0.0128], [-0.0372, 0.0065]]], across: [1, 3, 4, 5, 6, 7], glass: [[0.0128, 0.0216], [0.0045, 0.0305], [-0.0242, 0.0305], [-0.0318, 0.0226]], posts: [-0.0072], doors: [0.0118, -0.0072], wheels: [0.0232, -0.0242], front: [0.0384, 0.0145], back: [-0.038, 0.0185] },
  van: { wide: 0.0182, roof: 0.0165, belt: 0.0235, shapes: [[[0.0458, 0.0065], [0.0474, 0.0135], [0.0448, 0.0192], [0.0335, 0.0236], [0.0228, 0.0386], [-0.0442, 0.0396], [-0.0466, 0.0366], [-0.0466, 0.0065]]], across: [1, 3, 4, 5, 6], glass: [[0.0288, 0.0246], [0.0212, 0.0364], [0.0088, 0.0366], [0.0088, 0.0246]], posts: [], doors: [0.0062, -0.019], wheels: [0.0296, -0.0292], front: [0.0468, 0.0155], back: [-0.0468, 0.0155] },
  bus: { wide: 0.0196, roof: 0.0184, belt: 0.0245, shapes: [[[0.0656, 0.0065], [0.0676, 0.024], [0.0634, 0.0458], [-0.0638, 0.0462], [-0.0662, 0.0436], [-0.0662, 0.0065]]], across: [1, 2, 3, 4], glass: [[0.0612, 0.0248], [0.0584, 0.0404], [-0.0602, 0.0404], [-0.0602, 0.0248]], posts: [0.041, 0.0222, 0.0034, -0.0154, -0.0342], doors: [0.0592, 0.0412], wheels: [0.0312, -0.0398], front: [0.0672, 0.0122], back: [-0.0664, 0.0135], seats: 6 },
  truck: { wide: 0.0192, roof: 0.0178, belt: 0.0215, shapes: [[[0.058, 0.0065], [0.0598, 0.0205], [0.0548, 0.0242], [0.0488, 0.0382], [0.0342, 0.0386], [0.0342, 0.0065]], [[0.0302, 0.0118], [0.0302, 0.0496], [-0.0592, 0.0496], [-0.0592, 0.0118]]], across: [1, 2, 3, 4], glass: [[0.0532, 0.0246], [0.0478, 0.0358], [0.038, 0.036], [0.038, 0.0246]], posts: [], doors: [0.0362], wheels: [0.0452, -0.0302, -0.0462], front: [0.0592, 0.0132], back: [-0.0594, 0.0142] },
};
MODELS.taxi = { ...MODELS.sedan, sign: true };

export const REACH = Object.fromEntries(Object.entries(MODELS).map(([kind, { front }]) => [kind, front[0]]));

export function seat(look, { x, z, dx, dz }, y, high = 0, roll = 0) {
  const from = look([x, y, z]), cos = Math.cos(roll), sin = Math.sin(roll);
  const way = (a, b, c) => { const to = look([x + a * 0.04, y + b * 0.04, z + c * 0.04]); return [0, 1, 2].map(axis => (to[axis] - from[axis]) / 0.04); };
  const f = way(dx, 0, dz), s = way(-dz * cos, -sin, dx * cos), u = way(-dz * sin, cos, dx * sin);
  return Object.assign((front, side = 0, up = 0) => [from[0] + f[0] * front + s[0] * side + u[0] * up, from[1] + f[1] * front + s[1] * side + u[1] * up, f[2] * front + s[2] * side + (high === null ? 0 : u[2] * (up - high))], { from, f, s, u });
}

export function sheet(pen, light, fine) {
  const kept = new Map(), dots = [];
  const path = (tone, strong, wide) => {
    const key = `${tone}|${Math.round(strong * 20) / 20}|${wide}`;
    if (!kept.has(key)) kept.set(key, new Path2D());
    return kept.get(key);
  };
  return {
    line(spots, tone, strong, wide = 1) { const on = path(tone, strong, wide); spots.forEach(([x, y], place) => place ? on.lineTo(x, y) : on.moveTo(x, y)); },
    wire(spot, points, tone, strong, shut = false, wide = 1) {
      const front = path(tone, strong, wide), rear = path(tone, strong * 0.36, wide), spots = points.map(point => spot(...point));
      if (shut) spots.push(spots[0]);
      let last = null;
      for (let place = 1; place < spots.length; place++) {
        const on = spots[place][2] + spots[place - 1][2] >= -0.0004 ? front : rear;
        if (on !== last) on.moveTo(spots[place - 1][0], spots[place - 1][1]);
        on.lineTo(spots[place][0], spots[place][1]);
        last = on;
      }
    },
    fade(spots, tone, strong, wide = 1) {
      const one = spots[0], two = spots[spots.length - 1], shade = pen.createLinearGradient(one[0], one[1], two[0], two[1]);
      shade.addColorStop(0, `rgba(${tone},${strong * light})`); shade.addColorStop(1, `rgba(${tone},0)`);
      pen.strokeStyle = shade; pen.lineWidth = fine * wide;
      pen.beginPath(); spots.forEach(([x, y], place) => place ? pen.lineTo(x, y) : pen.moveTo(x, y)); pen.stroke();
    },
    dot([x, y], tone, size, strong = 1) { dots.push([x, y, tone, size, strong]); },
    finish() {
      for (const [key, line] of kept) {
        const [tone, strong, wide] = key.split("|");
        pen.strokeStyle = `rgba(${tone},${strong * light})`; pen.lineWidth = fine * wide; pen.stroke(line);
      }
      for (const [x, y, tone, size, strong] of dots) { pen.fillStyle = `rgba(${tone},${strong * light})`; pen.beginPath(); pen.arc(x, y, size, 0, 7); pen.fill(); }
      kept.clear(); dots.length = 0;
    },
  };
}

const ring = (front, side, up, size, count, turn = 0) => Array.from({ length: count }, (_, place) => { const a = turn + place / count * ROUND; return [front + size * Math.cos(a), side, up + size * Math.sin(a)]; });

export function person(draw, spot, px, { tone, strong, size = 1, cycle, moving, time, beat = 0, wear = "", hold }) {
  const tall = px * size, close = tall > 430, thin = close ? 0.72 : 1, p = (front, side, up) => spot(front * size, side * size, up * size), wire = (points, part = 1, shut) => draw.wire(spot, points.map(point => point.map(value => value * size)), tone, strong * part, shut, thin), line = (spots, part = 1, wide = 1) => draw.line(spots, tone, strong * part, thin * wide);
  if (tall < 150) { draw.line([p(0, 0, 0), p(0, 0, 0.038)], tone, strong); draw.dot(p(0, 0, 0.043), tone, Math.max(0.7, tall * 0.0036), strong); return; }
  const bob = -0.0009 * Math.cos(cycle * ROUND * 2) * moving, hip = 0.0236 + bob, chest = 0.0374 + bob, half = (wide, deep) => Math.hypot(wide * spot.s[0], deep * spot.f[0]) * size, skirt = wear === "dress";
  const limb = (points, widths, part) => {
    const spots = points.map(point => p(...point));
    if (!close) { line(spots, part, 1.25); return; }
    const sides = [[], []];
    spots.forEach(([x, y], place) => {
      const [a, b] = [spots[Math.max(0, place - 1)], spots[Math.min(spots.length - 1, place + 1)]], long = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1, wide = widths[place] * tall / long;
      sides[0].push([x - (b[1] - a[1]) * wide, y + (b[0] - a[0]) * wide]); sides[1].push([x + (b[1] - a[1]) * wide, y - (b[0] - a[0]) * wide]);
    });
    line([...sides[0], ...sides[1].reverse()], part);
  };
  for (const side of [-1, 1]) {
    const part = ((cycle + (side > 0 ? 0.5 : 0)) % 1 + 1) % 1, swing = part * 2 - 1, foot = 0.0092 * moving * (part < 0.5 ? 1 - 4 * part : 2 * swing - 1), lift = part < 0.5 ? 0 : 0.0052 * Math.sin(swing * Math.PI) * moving, near = spot.s[2] * side < -0.25 * px ? 0.5 : 1;
    const down = hip - lift - 0.0014, long = Math.hypot(foot, down), bend = Math.sqrt(Math.max(0, 0.0115 ** 2 - long * long / 4)), leg = side * 0.0025, knee = [foot / 2 + down / long * bend, leg, (hip + lift + 0.0014) / 2 + foot / long * bend], sole = lift + 0.0004, heel = part < 0.5 ? Math.max(0, part - 0.32) * 0.012 * moving : 0.001 * moving;
    limb([...skirt ? [] : [[0, leg, hip]], knee, [foot, leg, lift + 0.0018 + heel]], skirt ? [0.0014, 0.0009] : [0.0021, 0.0015, 0.001], near);
    line([p(foot - 0.0012, leg, sole + heel), p(foot + 0.0012, leg, sole + heel * 0.6 + (close ? 0.0014 : 0)), p(foot + 0.0044, leg, sole), p(foot - 0.0012, leg, sole + heel)].slice(0, close ? 4 : 3), near);
    const arm = -0.52 * Math.cos(part * ROUND) * moving, edge = side * 0.0066, top = chest - 0.0012;
    let elbow = [Math.sin(arm) * 0.0082, edge + side * 0.0006, top - 0.0082 * Math.cos(arm)], hand = [elbow[0] + 0.0078 * Math.sin(arm + 0.35), edge + side * 0.0002, elbow[2] - 0.0078 * Math.cos(arm + 0.35)];
    if (wear === "phone" && side > 0) { elbow = [0.0022, 0.0072, top - 0.0079]; hand = [0.0092, 0.0036, top - 0.0036]; }
    if (wear === "talk" && side > 0) { const wave = 0.5 + 0.5 * Math.sin(time * 2.1 + beat * 9); elbow = [0.0036, 0.0076, top - 0.0071]; hand = [0.0104, 0.0062, top - 0.0071 + 0.0068 * wave]; }
    if (hold && side === hold[0]) { elbow = [0.0012, side * 0.008, top - 0.0078]; hand = [hold[1] / size, hold[2] / size, hold[3] / size]; }
    limb([[0, edge, top], elbow, hand], [0.0014, 0.0012, 0.0009], near * 0.95);
    if (close) draw.dot(p(...hand), tone, tall * 0.0011, strong * near);
    if (wear === "phone" && side > 0) draw.dot(p(0.0104, 0.0034, top - 0.0024), draw.cool, Math.max(0.6, lit(tall, 0.0022)), strong);
    if (wear === "bag" && side > 0) {
      const [x, y, z] = hand;
      wire([[x - 0.0024, y, z - 0.0026], [x, y, z], [x + 0.0024, y, z - 0.0026]], 0.8);
      for (const deep of close ? [-0.0014, 0.0014] : [0]) wire([[x - 0.0052, y + deep, z - 0.0026], [x + 0.0052, y + deep, z - 0.0026], [x + 0.0052, y + deep, z - 0.0094], [x - 0.0052, y + deep, z - 0.0094]], 0.9, true);
    }
  }
  const body = [[0.0022, 0.0018, chest + 0.0016], [0.0062, 0.0031, chest], [0.0058, 0.0033, chest - 0.0042], [0.0039, 0.0025, hip + 0.0042], [0.0044, 0.003, hip - 0.0012]].map(([wide, deep, up]) => { const [x, y] = p(0, 0, up); return [x, y, half(wide, deep)]; });
  line([...body.map(([x, y, wide]) => [x - wide, y]), ...[...body].reverse().map(([x, y, wide]) => [x + wide, y]), [body[0][0] - body[0][2], body[0][1]]]);
  if (close) {
    const waist = body[4]; if (!skirt) line([[body[3][0] - body[3][2] * 1.03, (body[3][1] * 0.35 + waist[1] * 0.65)], [body[3][0] + body[3][2] * 1.03, (body[3][1] * 0.35 + waist[1] * 0.65)]], 0.5);
    if (spot.f[2] > 0) { wire([[0.0022, -0.0018, chest + 0.0012], [0.0034, 0, chest - 0.0042], [0.0022, 0.0018, chest + 0.0012]], 0.7); wire([[0.0034, 0, chest - 0.0042], [0.0028, 0, hip + 0.001]], 0.45); }
  }
  if (skirt) {
    const [x, y] = p(0.0008 * Math.sin(cycle * ROUND) * moving, 0, 0.0138), wide = half(0.0072, 0.0068), [from, to] = [body[3][0] - body[3][2], body[3][0] + body[3][2]], [, top] = body[3];
    line([[from, top], [x - wide, y]]); line([[to, top], [x + wide, y]]);
    wire(Array.from({ length: 12 }, (_, place) => [0.0068 * Math.cos(place / 12 * ROUND) + 0.0008 * Math.sin(cycle * ROUND) * moving, 0.0072 * Math.sin(place / 12 * ROUND), 0.0138]), 0.9, true);
    if (close) for (const fold of [-0.4, 0.05, 0.45]) line([[body[3][0] + body[3][2] * fold * 0.6, top + 1], [x + wide * fold, y + 1]], 0.4);
  }
  if (wear === "pack") {
    for (const side of [-0.0038, 0.0038]) wire([[-0.0028, side, chest - 0.0006], [-0.0074, side, chest - 0.0022], [-0.0084, side, chest - 0.0112], [-0.0026, side, chest - 0.0118]], 0.9, true);
    for (const [front, up] of [[-0.0074, 0.0022], [-0.0084, 0.0112], [-0.0079, 0.0066]]) wire([[front, -0.0038, chest - up], [front, 0.0038, chest - up]], 0.8);
  }
  const top = chest + 0.0064, [x, y] = p(0.0008, 0, top), head = tall * 0.0033;
  if (!close) draw.dot([x, y], tone, Math.max(0.9, tall * 0.0033), Math.min(1, strong * 1.2));
  else {
    const face = spot.f[0] / px, oval = (from, to, grow, count = 14) => Array.from({ length: count + 1 }, (_, place) => { const a = from + (to - from) * place / count; return [x + head * grow * Math.cos(a) * (0.86 + 0.08 * Math.abs(face)), y - head * grow * 1.14 * Math.sin(a)]; }), ahead = face >= 0 ? 0 : Math.PI, way = face >= 0 ? 1 : -1, open = 0.9 * Math.abs(face);
    draw.dot([x, y], tone, head * 0.94, strong * 0.4); line(oval(0, ROUND, 1));
    if (Math.abs(face) > 0.35) line([[x + way * head * 0.9, y - head * 0.22], [x + way * head * 1.2, y + head * 0.14], [x + way * head * 0.86, y + head * 0.24]], 0.9);
    if (wear !== "hat") {
      const hair = oval(ahead + way * (0.35 + open * 0.4), ahead + way * (skirt ? Math.PI * 1.12 : Math.PI * (0.65 + 0.42 * Math.abs(face))), 1.16, 9);
      if (skirt) hair.push([x - way * head * 1.25 * Math.abs(face) - (1 - Math.abs(face)) * head * way, y + head * 1.7]);
      line(hair, 1, 1.5);
    }
  }
  if (wear === "hat") {
    const brim = Array.from({ length: 12 }, (_, place) => [0.0009 + 0.0062 * Math.cos(place / 12 * ROUND), 0.0054 * Math.sin(place / 12 * ROUND), top + 0.0014]), crown = half(0.0032, 0.0034), up = p(0.0008, 0, top + 0.0014), high = p(0.0008, 0, top + 0.0052);
    wire(brim, 1, true); line([[up[0] - crown, up[1]], [high[0] - crown * 0.86, high[1]], [high[0] + crown * 0.86, high[1]], [up[0] + crown, up[1]]]);
  }
}

export function dog(draw, spot, px, { tone, strong, cycle, moving, time, hand }) {
  const at = 0.027, side = 0.004, base = spot(at, side, 0)[2], own = (...place) => { const on = spot(...place); on[2] -= base; return on; }, wire = (points, part = 1, shut) => draw.wire(own, points, tone, strong * part, shut);
  if (px < 150) { draw.line([spot(at - 0.007, side, 0.006), spot(at + 0.008, side, 0.009)], tone, strong); return; }
  for (const wide of px > 520 ? [-0.0018, 0.0018] : [0]) wire([[at - 0.0082, side + wide, 0.0088], [at + 0.0058, side + wide, 0.0092], [at + 0.0064, side + wide, 0.0058], [at - 0.0078, side + wide, 0.0056]], 1, true);
  wire([[at + 0.0058, side, 0.0092], [at + 0.0088, side, 0.0124], [at + 0.0094, side, 0.0142], [at + 0.0104, side, 0.0128], [at + 0.0142, side, 0.0112], [at + 0.0104, side, 0.0102], [at + 0.0064, side, 0.0066]]);
  wire([[at - 0.0082, side, 0.0088], [at - 0.0112, side + 0.0012 * Math.sin(time * 9), 0.0118], [at - 0.0122, side + 0.0028 * Math.sin(time * 9), 0.0148]]);
  for (const [front, wide, late] of [[0.0052, -0.0016, 0], [0.0052, 0.0016, 0.5], [-0.0068, -0.0016, 0.5], [-0.0068, 0.0016, 0]]) { const step = 0.0032 * Math.cos((cycle * 2 + late) * ROUND) * moving, lift = 0.0016 * Math.max(0, Math.sin((cycle * 2 + late) * ROUND)) * moving; wire([[at + front, side + wide, 0.0058], [at + front - 0.0008 + step / 2, side + wide, 0.0032], [at + front + step, side + wide, lift + 0.0004]], 0.9); }
  wire(Array.from({ length: 7 }, (_, place) => { const way = place / 6; return [hand[0] + (at + 0.0078 - hand[0]) * way, hand[1] + (side - hand[1]) * way, hand[2] + (0.0106 - hand[2]) * way - 0.0062 * way * (1 - way) * 2]; }), 0.6);
}

export function car(draw, spot, px, { kind, tone, strong, gone, brake, turn, time, beat }) {
  const { wide, roof, belt, shapes, across, glass, posts, doors, wheels, front, back, sign, seats } = MODELS[kind], { warm, red, amber } = draw, wire = (points, part = 1, shut) => draw.wire(spot, points, tone, strong * part, shut);
  if (px < 150) {
    const [body] = shapes, top = Math.max(...body.map(point => point[1]));
    wire([[front[0], -wide, 0.012], [front[0], wide, 0.012], [back[0], wide, 0.012], [back[0], -wide, 0.012]], 0.9, true);
    wire([[front[0], 0, 0.012], [front[0] * 0.2, 0, top], [back[0] * 0.5, 0, top], [back[0], 0, 0.012]], 0.7);
    draw.dot(spot(front[0], 0, 0.014), warm, Math.max(0.8, px * 0.0044), 0.8 * strong); draw.dot(spot(back[0], 0, 0.014), red, Math.max(0.8, px * 0.0044), 0.8 * strong);
    return;
  }
  const crown = Math.max(...shapes[0].map(point => point[1])), broad = up => up <= belt ? wide : wide + (roof - wide) * Math.min(1, (up - belt) / (crown - belt)), close = px > 480, size = 0.0084;
  for (const side of [-1, 1]) {
    shapes.forEach((shape, place) => wire(shape.map(([x, up]) => [x, side * (place ? wide : broad(up)), up]), 1, place > 0));
    let from = front[0] - 0.001;
    for (const wheel of wheels) { wire([[from, side * wide, 0.0065], [wheel + size * 1.2, side * wide, 0.0065]]); from = wheel - size * 1.2; }
    wire([[from, side * wide, 0.0065], [back[0] + 0.001, side * wide, 0.0065]]);
    for (const wheel of wheels) {
      wire(ring(wheel, side * wide, size, size, close ? 14 : 9), 1, true);
      if (!close) { draw.dot(spot(wheel, side * wide, size), tone, Math.max(0.5, px * 0.0014), spot.s[2] * side > 0 ? strong : strong * 0.3); continue; }
      wire(ring(wheel, side * wide, size, size * 0.5, 10), 0.6, true);
      for (let spoke = 0; spoke < 5; spoke++) { const a = -gone / size + spoke / 5 * ROUND; wire([[wheel, side * wide, size], [wheel + size * 0.5 * Math.cos(a), side * wide, size + size * 0.5 * Math.sin(a)]], 0.6); }
    }
    wire(glass.map(([x, up]) => [x, side * broad(up), up]), 0.7, true);
    const [low, high] = [glass[0][1], glass[1][1]];
    for (const post of posts) wire([[post, side * broad(low), low], [post, side * broad(high), high]], 0.7);
    if (close) {
      for (const door of doors) wire([[door, side * wide, 0.0085], [door, side * wide, belt]], 0.45);
      wire([[shapes[0][1][0] - 0.004, side * wide, 0.0125], [back[0] + 0.004, side * wide, 0.0135]], 0.35);
      if (kind !== "bus") { const mirror = glass[0][0] - 0.001; wire([[mirror, side * wide, belt + 0.001], [mirror + 0.001, side * (wide + 0.0042), belt + 0.0022], [mirror - 0.0018, side * (wide + 0.0042), belt + 0.0036], [mirror - 0.0018, side * wide, belt + 0.0024]], 0.8); }
    }
  }
  shapes.forEach((shape, place) => (place ? [0, 1, 2, 3] : across).forEach(mark => { const [x, up] = shape[mark], half = place ? wide : broad(up); wire([[x, -half, up], [x, half, up]], 0.9); }));
  if (close) { const plate = back[0] - 0.0004; wire([[plate, -0.005, 0.0118], [plate, 0.005, 0.0118], [plate, 0.005, 0.0092], [plate, -0.005, 0.0092]], 0.6, true); for (const up of [0.0102, 0.0122]) wire([[front[0], -wide * 0.55, up], [front[0], wide * 0.55, up]], 0.45); }
  if (sign) { for (const side of [-0.0052, 0.0052]) wire([[-0.0042, side, crown], [-0.0052, side, crown + 0.0046], [-0.0088, side, crown + 0.0046], [-0.0098, side, crown]], 0.9); wire([[-0.0052, -0.0052, crown + 0.0046], [-0.0052, 0.0052, crown + 0.0046]]); wire([[-0.0088, -0.0052, crown + 0.0046], [-0.0088, 0.0052, crown + 0.0046]]); draw.dot(spot(-0.007, 0, crown + 0.0026), amber, Math.max(0.9, lit(px, 0.0034)), strong); }
  if (seats) for (let place = 0; place < seats; place++) for (const side of [-0.0095, 0.0095]) { if ((Math.sin((place + 1) * 12.9 + side * 900 + beat * 60) + 1) / 2 > 0.45) draw.dot(spot(0.05 - place * 0.0188, side, 0.0302), tone, Math.max(0.6, px * 0.0026), 0.7 * strong); }
  else draw.dot(spot(kind === "truck" ? 0.0425 : kind === "van" ? 0.0145 : -0.0008, -0.0068, belt + 0.0042), tone, Math.max(0.6, px * 0.0027), 0.6 * strong);
  const lamp = Math.max(0.8, lit(px, 0.0032)), blink = turn && time % 0.8 < 0.45;
  for (const side of [-1, 1]) {
    const head = spot(front[0], side * wide * 0.74, front[1]), tail = spot(back[0], side * wide * 0.78, back[1]);
    draw.dot(head, warm, lamp, strong); draw.dot(tail, red, lamp * (brake ? 1.45 : 1), brake ? strong : 0.8 * strong);
    for (const wider of [0.55, 1.35]) draw.fade([head, spot(front[0] + 0.085, side * wide * wider, 0.001)], warm, 0.34 * strong, 0.9);
    if (blink && side === turn) { draw.dot(spot(front[0] - 0.003, side * wide, front[1]), amber, lamp * 1.1, strong); draw.dot(spot(back[0] + 0.002, side * wide, back[1]), amber, lamp * 1.1, strong); }
  }
}

function tube(draw, spot, px, parts, tone, strong) {
  const long = Math.hypot(spot.f[0], spot.f[1]), widest = parts.reduce((best, part) => part[1] > best[1] ? part : best);
  const hoop = ([front, size, up = 0], count, part) => draw.wire(spot, Array.from({ length: count }, (_, place) => [front, size * Math.cos(place / count * ROUND), up + size * Math.sin(place / count * ROUND)]), tone, strong * part, true);
  if (long < px * 0.45) hoop(widest, 14, 1);
  if (long > px * 0.12) for (const side of [-1, 1]) draw.line(parts.map(([front, size, up = 0]) => { const [x, y] = spot(front, 0, up); return [x - spot.f[1] / long * size * px * side, y + spot.f[0] / long * size * px * side]; }), tone, strong);
  return hoop;
}

export function jet(draw, spot, px, { tone, strong, clock }) {
  const { warm, red, green, white } = draw, wire = (points, part = 1, shut) => draw.wire(spot, points, tone, strong * part, shut), close = px > 420, near = spot.s[2] > 0 ? 1 : -1;
  if (px > 150) {
    const hoop = tube(draw, spot, px, [[0.104, 0.0006, -0.002], [0.1005, 0.0044, -0.0012], [0.092, 0.0076, -0.0004], [0.078, 0.0098], [-0.046, 0.0098], [-0.074, 0.0066, 0.0026], [-0.1, 0.0016, 0.0054]], tone, strong);
    for (const front of close ? [0.078, 0.056, 0.034, 0.012, -0.012, -0.034, -0.056] : [0.056, -0.034]) hoop([front, front < -0.05 ? 0.0088 : 0.0098], 12, 0.32);
    for (const side of [-1, 1]) wire([[0.0985, 0, 0.0026], [0.0935, side * 0.0056, 0.0036], [0.0905, side * 0.0066, 0.0018]], 0.8);
    if (Math.abs(spot.s[2]) > 0.2) for (let front = 0.082; front > -0.062; front -= 0.0082) draw.dot(spot(front, near * 0.0092, 0.003), warm, Math.max(0.45, px * 0.00105), 0.75 * strong);
  } else wire([[0.104, 0, 0], [-0.1, 0, 0.005]]);
  for (const side of [-1, 1]) {
    const inner = side * 0.0092, tip = [[-0.0335, side * 0.099, 0.0072], [-0.0452, side * 0.099, 0.0072]];
    wire([[0.0312, inner, -0.0036], [-0.0066, side * 0.056, 0.0018], tip[0], [-0.0432, side * 0.1022, 0.0186], [-0.0502, side * 0.1022, 0.0186], tip[1], [-0.0286, side * 0.04, 0], [-0.0268, inner, -0.0036]]);
    wire([[-0.0735, side * 0.0056, 0.0036], [-0.0928, side * 0.0372, 0.0062], [-0.1012, side * 0.0372, 0.0062], [-0.0932, side * 0.0032, 0.0042]]);
    if (px < 150) continue;
    wire([[-0.0168, inner, -0.0036], [-0.0202, side * 0.04, 0], [-0.0412, side * 0.095, 0.0068]], 0.4);
    if (close) for (const way of [0.3, 0.5, 0.7]) { const out = side * (0.0092 + 0.0898 * way); wire([[0.0312 - 0.0647 * way, out, -0.0036 + 0.0108 * way], [-0.0268 - 0.0184 * way, out, -0.0036 + 0.0108 * way]], 0.3); }
    const pod = (front, size) => Array.from({ length: 10 }, (_, place) => [front, side * 0.0352 + size * Math.cos(place / 10 * ROUND), -0.0092 + size * Math.sin(place / 10 * ROUND)]);
    wire(pod(0.0252, 0.0062), 1, true); wire(pod(0.001, 0.0042), 0.7, true);
    for (const place of [0, 2.5, 5, 7.5]) { const a = place / 10 * ROUND; wire([[0.0252, side * 0.0352 + 0.0062 * Math.cos(a), -0.0092 + 0.0062 * Math.sin(a)], [0.001, side * 0.0352 + 0.0042 * Math.cos(a), -0.0092 + 0.0042 * Math.sin(a)]], 0.75); }
    if (close) for (let blade = 0; blade < 6; blade++) { const a = clock * 9 + blade / 6 * ROUND; wire([[0.0244, side * 0.0352, -0.0092], [0.0244, side * 0.0352 + 0.0056 * Math.cos(a), -0.0092 + 0.0056 * Math.sin(a)]], 0.4); }
    wire([[0.012, side * 0.0352, -0.0036], [-0.002, side * 0.0352, -0.0012]], 0.7);
  }
  wire([[-0.0586, 0, 0.0092], [-0.0662, 0, 0.0128], [-0.0894, 0, 0.0412], [-0.1012, 0, 0.0412], [-0.0948, 0, 0.0082]]);
  if (px > 150) wire([[-0.0815, 0, 0.0088], [-0.0966, 0, 0.0408]], 0.45);
  const size = Math.max(0.9, lit(px, 0.0036)), beat = clock % 1.3, flash = beat < 0.07 || beat > 0.16 && beat < 0.23;
  draw.dot(spot(-0.036, -0.1, 0.0074), red, size, strong); draw.dot(spot(-0.036, 0.1, 0.0074), green, size, strong); draw.dot(spot(-0.1008, 0, 0.0056), white, size * 0.8, 0.8 * strong);
  if (flash) for (const side of [-0.1022, 0.1022]) draw.dot(spot(-0.0468, side, 0.0186), white, size * 1.6, strong);
  if ((clock + 0.6) % 1.3 < 0.12) draw.dot(spot(0.004, 0, 0.0108), red, size * 1.4, strong);
  for (const side of [-0.0105, 0.0105]) draw.dot(spot(0.0292, side, -0.0038), warm, size * 0.7, 0.9 * strong);
}

export function propeller(draw, spot, px, { tone, strong, clock }) {
  const { warm, red, green, white } = draw, wire = (points, part = 1, shut) => draw.wire(spot, points, tone, strong * part, shut), close = px > 420;
  if (px > 150) {
    const hoop = tube(draw, spot, px, [[0.0512, 0.0012], [0.0478, 0.0056], [0.034, 0.0078, 0.0004], [0.012, 0.0094, 0.0012], [-0.012, 0.0082, 0.0014], [-0.034, 0.0044, 0.002], [-0.0602, 0.0014, 0.0028]], tone, strong);
    if (close) for (const [front, size, up] of [[0.034, 0.0078, 0.0004], [0.012, 0.0094, 0.0012], [-0.012, 0.0082, 0.0014], [-0.034, 0.0044, 0.002]]) hoop([front, size, up], 10, 0.35);
    for (const side of [-1, 1]) {
      wire([[0.0252, side * 0.0066, 0.0042], [0.0172, side * 0.0068, 0.0112]], 0.8); wire([[0.0252, side * 0.0066, 0.0042], [-0.0062, side * 0.0076, 0.0044], [-0.0062, side * 0.0064, 0.0112]], 0.6);
      wire([[0.0112, side * 0.0074, -0.0062], [0.0102, side * 0.0372, 0.0118]], 0.8);
      wire([[0.0092, side * 0.0052, -0.0068], [0.0072, side * 0.0138, -0.0152]], 0.9); wire(ring(0.0072, side * 0.0142, -0.0162, 0.0036, 9), 1, true);
    }
    wire([[0.0412, 0, -0.0058], [0.0432, 0, -0.0142]], 0.9); wire(ring(0.0432, 0, -0.0162, 0.003, 8), 1, true);
  } else wire([[0.05, 0, 0], [-0.06, 0, 0.003]]);
  wire([[0.0202, -0.0632, 0.0126], [0.0172, -0.0688, 0.0128], [0.0002, -0.0688, 0.0128], [-0.0026, -0.0632, 0.0126], [-0.0052, 0, 0.0118], [-0.0026, 0.0632, 0.0126], [0.0002, 0.0688, 0.0128], [0.0172, 0.0688, 0.0128], [0.0202, 0.0632, 0.0126], [0.0212, 0, 0.0118]], 1, true);
  if (px > 150) { wire([[0.0012, -0.0632, 0.0126], [-0.0002, 0, 0.0118], [0.0012, 0.0632, 0.0126]], 0.4); if (close) for (const side of [-0.0474, -0.0316, -0.0158, 0.0158, 0.0316, 0.0474]) wire([[0.0206, side, 0.0122], [-0.004, side, 0.0122]], 0.3); }
  wire([[-0.0472, 0, 0.0032], [-0.0522, -0.0232, 0.0036], [-0.0602, -0.0232, 0.0036], [-0.0598, 0, 0.0032], [-0.0602, 0.0232, 0.0036], [-0.0522, 0.0232, 0.0036]], 1, true);
  wire([[-0.0392, 0, 0.0056], [-0.0542, 0, 0.0232], [-0.0622, 0, 0.0232], [-0.0606, 0, 0.0036]]);
  const disc = turn => [0.0522, 0.0186 * Math.cos(turn), 0.0186 * Math.sin(turn)];
  for (let blade = 0; blade < 3; blade++) wire([disc(clock * 21 + blade * 1.05), disc(clock * 21 + blade * 1.05 + Math.PI)], 0.42);
  if (px > 150) wire(Array.from({ length: 16 }, (_, place) => disc(place / 16 * ROUND)), 0.4, true);
  const size = Math.max(0.8, lit(px, 0.0032));
  draw.dot(spot(0.0082, -0.0688, 0.0128), red, size, strong); draw.dot(spot(0.0082, 0.0688, 0.0128), green, size, strong); draw.dot(spot(0.0412, 0, -0.0042), warm, size * 0.9, strong);
  if (clock % 1.1 < 0.1) draw.dot(spot(-0.0582, 0, 0.0246), white, size * 1.6, strong);
}
