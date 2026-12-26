import { h, icon, run } from "./core.js";

const INLINE = /(`+)([\s\S]*?[^`])\1(?!`)|\*\*([\s\S]+?)\*\*|__([^_]+?)__|(?<![\w*])\*([^\s*][^*]*?)\*(?!\w)|(?<!\w)_([^\s_][^_]*?)_(?!\w)|~~([^~]+?)~~|!?\[([^\]]*)\]\(([^)\s]+)(?:\s+"[^"]*")?\)|(https?:\/\/[^\s<>()\[\]]+[^\s<>()\[\].,;:!?'"])/g;

function link(address, text) {
  return h("a", { href: address, onclick: event => { event.preventDefault(); if (/^(https?|mailto):/.test(address)) run("link", { url: address }); else if (/^[~/]/.test(address)) run("open", { path: address }); } }, text);
}

function inline(text) {
  const parts = [];
  let last = 0;
  for (const match of text.matchAll(INLINE)) {
    if (match.index > last) parts.push(text.slice(last, match.index));
    if (match[2] !== undefined) parts.push(h("code", {}, match[2].trim() || match[2]));
    else if (match[3] || match[4]) parts.push(h("strong", {}, inline(match[3] || match[4])));
    else if (match[5] || match[6]) parts.push(h("em", {}, inline(match[5] || match[6])));
    else if (match[7]) parts.push(h("s", {}, inline(match[7])));
    else if (match[9]) parts.push(link(match[9], match[8] || match[9]));
    else if (match[10]) parts.push(link(match[10], match[10].replace(/^https?:\/\/(www\.)?/, "")));
    last = match.index + match[0].length;
  }
  if (last < text.length) parts.push(text.slice(last));
  return parts;
}

function lines(text) {
  return text.split("\n").flatMap((line, place) => place ? [h("br"), ...inline(line)] : inline(line));
}

function code(language, text) {
  const copy = h("button", { type: "button", class: "copy", onclick: () => { copyText(text); copy.replaceChildren(icon("check"), "Copied"); setTimeout(() => copy.replaceChildren(icon("copy"), "Copy"), 1500); } }, icon("copy"), "Copy");
  return h("div", { class: "code" }, h("div", { class: "code-head" }, h("span", {}, language || "text"), copy), h("pre", {}, h("code", {}, text)));
}

export async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const area = h("textarea", { style: "position:fixed;opacity:0" });
    area.value = text;
    document.body.append(area);
    area.select();
    document.execCommand("copy");
    area.remove();
  }
}

const cells = line => line.trim().replace(/^\||\|$/g, "").split(/(?<!\\)\|/).map(cell => cell.trim().replace(/\\\|/g, "|"));

function list(rows) {
  const root = [];
  const levels = [];
  for (const row of rows) {
    const match = row.match(/^(\s*)([-*+]|\d+[.)])\s+(.*)$/);
    if (!match) {
      if (levels.length) levels.at(-1).last.append(h("br"), ...inline(row.trim()));
      continue;
    }
    const depth = match[1].replace(/\t/g, "    ").length;
    while (levels.length && levels.at(-1).depth > depth) levels.pop();
    if (!levels.length || levels.at(-1).depth < depth - 1) {
      const ordered = /\d/.test(match[2]);
      const node = h(ordered ? "ol" : "ul", ordered ? { start: parseInt(match[2]) } : {});
      levels.length ? levels.at(-1).last.append(node) : root.push(node);
      levels.push({ depth, node, last: null });
    }
    const box = match[3].match(/^\[([ xX])\]\s+(.*)$/);
    const item = h("li", box ? { class: "box" } : {}, box && h("span", { class: `tickbox ${box[1] === " " ? "" : "done"}` }, box[1] === " " ? "" : icon("check")), ...inline(box ? box[2] : match[3]));
    levels.at(-1).node.append(item);
    levels.at(-1).last = item;
  }
  return root;
}

export function markdown(text) {
  const rows = String(text || "").replace(/\r/g, "").split("\n");
  const out = [];
  let place = 0;
  while (place < rows.length) {
    const row = rows[place];
    const fence = row.match(/^\s*(```+|~~~+)\s*([\w+#.-]*)/);
    if (fence) {
      const body = [];
      place++;
      while (place < rows.length && !rows[place].trim().startsWith(fence[1])) body.push(rows[place++]);
      place++;
      out.push(code(fence[2], body.join("\n")));
      continue;
    }
    if (!row.trim()) { place++; continue; }
    const head = row.match(/^(#{1,6})\s+(.*?)\s*#*$/);
    if (head) { out.push(h(`h${Math.min(6, head[1].length + 2)}`, {}, inline(head[2]))); place++; continue; }
    if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(row)) { out.push(h("hr")); place++; continue; }
    if (row.includes("|") && /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/.test(rows[place + 1] || "") && rows[place + 1].includes("-")) {
      const sides = cells(rows[place + 1]).map(cell => cell.endsWith(":") ? (cell.startsWith(":") ? "center" : "right") : "left");
      const body = h("tbody");
      const table = h("table", {}, h("thead", {}, h("tr", {}, cells(row).map((cell, at) => h("th", { style: `text-align:${sides[at] || "left"}` }, inline(cell))))), body);
      place += 2;
      while (place < rows.length && rows[place].includes("|") && rows[place].trim()) body.append(h("tr", {}, cells(rows[place++]).map((cell, at) => h("td", { style: `text-align:${sides[at] || "left"}` }, inline(cell)))));
      out.push(h("div", { class: "table" }, table));
      continue;
    }
    if (/^\s*>/.test(row)) {
      const body = [];
      while (place < rows.length && /^\s*>/.test(rows[place])) body.push(rows[place++].replace(/^\s*>\s?/, ""));
      out.push(h("blockquote", {}, markdown(body.join("\n"))));
      continue;
    }
    if (/^\s*([-*+]|\d+[.)])\s+/.test(row)) {
      const body = [];
      while (place < rows.length && (/^\s*([-*+]|\d+[.)])\s+/.test(rows[place]) || /^\s{2,}\S/.test(rows[place]) || !rows[place].trim() && /^\s*([-*+]|\d+[.)])\s+/.test(rows[place + 1] || ""))) { if (rows[place].trim()) body.push(rows[place]); place++; }
      out.push(...list(body));
      continue;
    }
    const body = [];
    while (place < rows.length && rows[place].trim() && !/^\s*(```|~~~|#{1,6}\s|>|([-*+]|\d+[.)])\s+)/.test(rows[place])) body.push(rows[place++]);
    if (!body.length) body.push(rows[place++]);
    out.push(h("p", {}, lines(body.join("\n"))));
  }
  return out;
}
