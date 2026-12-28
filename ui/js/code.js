import { h } from "./core.js";

export function diffRows(rows, old = 0, fresh = 0) {
  const numbers = old > 0;
  return h("div", { class: `diff ${numbers ? "numbered" : ""}` }, rows.map(([mark, text]) => {
    const row = h("div", { class: mark === "+" ? "added" : mark === "-" ? "removed" : mark === "⋯" ? "gap" : "" }, numbers && h("i", {}, mark === "+" ? "" : old++), numbers && h("i", {}, mark === "-" ? "" : fresh++), h("b", {}, mark === "-" ? "−" : mark), h("span", {}, text || " "));
    return row;
  }));
}

export const diffText = text => diffRows(text.split("\n").map(line => line === "⋯" ? ["⋯", ""] : [line[0] || " ", line.slice(2)]));
