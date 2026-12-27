import { S, api, colour, fire } from "./core.js";

export function theme() {
  const values = S.settings, root = document.documentElement;
  root.dataset.theme = values.theme === "system" ? (matchMedia("(prefers-color-scheme: light)").matches ? "paper" : "graphite") : values.theme;
  root.dataset.accent = values.accent;
  root.dataset.density = values.density;
  root.style.setProperty("--size", `${values.text_size || 15}px`);
  root.classList.toggle("still", values.motion === false);
  const look = [root.dataset.theme, values.accent, values.motion].join();
  if (theme.last !== look) {
    theme.last = look;
    const plain = name => { const value = colour(name); return value.length === 4 ? `#${[...value.slice(1)].map(char => char + char).join("")}` : value; };
    api("window.paint", { back: plain("side"), text: plain("text"), line: plain("line") }).catch(() => {});
    fire("theme");
  }
}
