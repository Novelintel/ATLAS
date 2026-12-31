import { S, on, h, logo, rgb } from "./core.js";
import { between, soft, stars, night, mix } from "./sky.js";

const REST = 2.75, STEPS = 5;
const along = (from, to, count) => Array.from({ length: count }, (_, place) => from.map((value, axis) => value + (to[axis] - value) * place / (count - 1)));

function seats() {
  const ring = Array.from({ length: 84 }, (_, place) => { const turn = 0.913 + 5.043 * place / 83; return [16 + Math.cos(turn) * 11.5, 16.5 + Math.sin(turn) * 11.5]; });
  const ball = [[24.3, 8.3], ...Array.from({ length: 9 }, (_, place) => [24.3 + Math.cos(place * 0.698) * 1.5, 8.3 + Math.sin(place * 0.698) * 1.5])];
  const bar = along([0], [1], 14).map(([part]) => [12.8 + 6.4 * part, 18.8 + 3.6 * part * (1 - part)]);
  return { accent: [...ring, ...ball], text: [...along([10, 23.5], [16, 9], 34), ...along([16, 9], [22, 23.5], 34), ...bar] };
}

function swarm(canvas, mark) {
  const pen = canvas.getContext("2d"), dark = night(), dots = [];
  let wide = 0, high = 0, scale = 1, box = null;
  for (const [name, spots] of Object.entries(seats())) {
    const tone = rgb(name), light = stars(tone, dark);
    for (const spot of spots) {
      dots.push({ tone, light, spot, from: [Math.random() * 1.1 - 0.05, Math.random() * 1.1 - 0.05], bow: (Math.random() - 0.5) * 0.7, wait: Math.random() * 0.4, time: 1.05 + Math.random() * 0.25, size: 0.7 + Math.random() * 0.7, beat: Math.random() * 6 });
    }
  }
  const at = ({ spot, from, bow, wait, time }, clock) => {
    const part = between((clock - wait) / time), way = soft(soft(part) * 0.7 + part * 0.3), arc = bow * way * (1 - way), start = [from[0] * wide, from[1] * high], x = box.left + spot[0] * box.width / 32 - start[0], y = box.top + spot[1] * box.width / 32 - start[1];
    return [start[0] + x * way - y * arc, start[1] + y * way + x * arc];
  };
  return clock => {
    if (wide !== innerWidth || high !== innerHeight) { wide = innerWidth; high = innerHeight; scale = Math.min(devicePixelRatio || 1, 2); canvas.width = wide * scale; canvas.height = high * scale; }
    box = mark.getBoundingClientRect();
    pen.setTransform(scale, 0, 0, scale, 0, 0);
    pen.clearRect(0, 0, wide, high);
    const shown = soft(clock / 0.35) * (1 - soft((clock - 1.45) / 0.45));
    if (shown < 0.01) return;
    pen.globalCompositeOperation = dark ? "lighter" : "source-over";
    for (const dot of dots) {
      let one = at(dot, clock);
      const landed = soft((clock - dot.wait) / dot.time), size = (9.5 - 4.5 * landed) * dot.size * (1 + 0.12 * Math.sin(clock * 5 + dot.beat));
      pen.globalAlpha = shown;
      for (let step = 0; step < STEPS; step++) {
        const two = at(dot, Math.max(0, clock - (step + 1) * 0.022)), part = 1 - step / STEPS;
        if (Math.hypot(one[0] - two[0], one[1] - two[1]) > 0.6) { pen.strokeStyle = mix(dot.tone, 0.34 * part ** 1.5); pen.lineWidth = 0.4 + 1.3 * part; pen.beginPath(); pen.moveTo(...one); pen.lineTo(...two); pen.stroke(); }
        one = two;
      }
      const [x, y] = at(dot, clock);
      pen.globalAlpha = shown * (0.55 + 0.45 * landed);
      pen.drawImage(dot.light, x - size, y - size, size * 2, size * 2);
    }
  };
}

export function greet() {
  if (document.querySelector(".welcome") || S.call || S.rings?.length) return Promise.resolve();
  const calm = document.documentElement.classList.contains("still") || matchMedia("(prefers-reduced-motion: reduce)").matches, name = (S.settings.user_name || "").trim();
  const back = h("div", { class: "welcome-back" }), canvas = h("canvas", { "aria-hidden": "true" }), mark = logo();
  const words = [h("span", {}, h("i", { class: "soft" }, name ? "Welcome," : "Welcome")), name && h("span", {}, h("i", {}, name))].filter(Boolean), text = h("h1", { dir: "auto" }, words);
  const node = h("div", { class: "welcome", role: "status" }, back, canvas, h("div", { class: "welcome-middle" }, mark, text));
  document.body.append(node);
  return new Promise(done => {
    let left = false, clock = 0, last = null, draw = null;
    const guard = setTimeout(() => leave(), calm ? 1700 : 6000);
    const skip = () => leave(true), quiet = on("ring", skip);
    const finish = () => { node.remove(); done(); };
    function leave(quick) {
      if (left) return;
      left = true;
      clearTimeout(guard);
      removeEventListener("keydown", skip, true);
      quiet();
      if (calm) return finish();
      const time = quick === true ? 420 : 780, seat = document.querySelector("#side:not([hidden]) .brand svg"), ease = "cubic-bezier(.6,0,.2,1)";
      node.style.pointerEvents = "none";
      text.animate([{ opacity: 1, transform: "none" }, { opacity: 0, transform: "translateY(-8px)" }], { duration: time * 0.45, easing: "ease-in", fill: "forwards" });
      canvas.animate([{ opacity: 1 }, { opacity: 0 }], { duration: time * 0.4, fill: "forwards" });
      back.animate([{ opacity: 1 }, { opacity: 0 }], { duration: time * 0.75, delay: time * 0.2, easing: "ease-in-out", fill: "both" });
      if (seat) {
        const from = mark.getBoundingClientRect(), to = seat.getBoundingClientRect();
        mark.animate([{ transform: "none" }, { transform: `translate(${to.left - from.left}px,${to.top - from.top}px) scale(${to.width / from.width})` }], { duration: time, easing: ease, fill: "forwards" });
      } else mark.animate([{ opacity: getComputedStyle(mark).opacity }, { opacity: 0 }], { duration: time * 0.6, fill: "forwards" });
      setTimeout(finish, time);
    }
    node.addEventListener("pointerdown", skip);
    addEventListener("keydown", skip, true);
    if (calm) return;
    mark.style.opacity = 0;
    const play = (part, frames, wait, time) => part.animate(frames, { duration: time * 1000, delay: wait * 1000, easing: "cubic-bezier(.2,.7,.2,1)", fill: "both" });
    for (const { firstChild } of words) firstChild.style.opacity = 0;
    let written = false;
    const frame = now => {
      if (left || !node.isConnected) return;
      clock += last === null ? 0 : Math.min(0.05, (now - last) / 1000);
      last = now;
      draw ||= swarm(canvas, mark);
      draw(clock);
      mark.style.opacity = soft((clock - 1.2) / 0.45);
      if (!written && clock > 1.05) { written = true; words.forEach(({ firstChild }, place) => play(firstChild, [{ opacity: 0, transform: "translateY(70%)" }, { opacity: 1, transform: "none" }], place * 0.13, 0.75)); }
      if (clock >= REST) return leave();
      requestAnimationFrame(frame);
    };
    requestAnimationFrame(() => requestAnimationFrame(frame));
  });
}
