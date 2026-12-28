import { api, run, h, fill, icon, button, dialog } from "./core.js";

const NAMES = { docx: "Word", docm: "Word", doc: "Word", odt: "Document", rtf: "Document", xlsx: "Excel", xlsm: "Excel", xls: "Excel", ods: "Spreadsheet", pptx: "PowerPoint", ppt: "PowerPoint", odp: "Presentation", pdf: "PDF" };
const ending = path => (path.match(/\.([a-z]+)$/i) || [])[1]?.toLowerCase();
const source = path => `/media?path=${encodeURIComponent(path)}`;

export const isPaper = path => ending(path) in NAMES;

export function openPaper(path, start = 1) {
  const pages = h("div", { class: "paper-pages" }, h("p", { class: "soft" }, "Opening the document"));
  const note = h("p", { class: "small soft", hidden: true }, "This is a simple preview. With LibreOffice installed you see the real design.");
  const before = button("Show the pages before", { kind: "tiny", click: () => { view.close(); openPaper(path); } });
  let next = start, total = 0, busy = false;
  const more = async () => {
    if (busy || total && next > total) return;
    busy = true;
    try {
      const found = await api("document.preview", { path, first: next, count: 4, wide: 1100 });
      if (!total) { fill(pages); note.hidden = found.exact; }
      total = found.pages;
      next = found.first + 4;
      pages.append(...found.pictures.map((picture, at) => h("figure", {}, h("img", { src: source(picture), alt: `Page ${found.first + at}`, loading: "lazy" }), h("figcaption", { class: "small faint" }, `${found.first + at} of ${total}`))));
    } catch (error) {
      if (!total) fill(pages, h("p", { class: "soft" }, error.message));
      next = Infinity;
    }
    busy = false;
  };
  const view = dialog(path.split("/").pop(), [note, h("div", { class: "row", style: "justify-content:center;margin-bottom:10px", hidden: start < 2 }, before), pages], [{ name: "Show in folder", kind: "plain", run: () => run("open", { path, folder: true }) }, { name: "Open", run: () => run("open", { path }) }], true);
  view.box.classList.add("paper");
  view.box.querySelector(".body").onscroll = event => { const body = event.target; if (body.scrollHeight - body.scrollTop - body.clientHeight < 1200) more(); };
  more();
}

export function paperCard(path, settled) {
  const kind = NAMES[ending(path)], slides = kind.startsWith("P") && kind !== "PDF";
  const about = h("small", { class: "soft" }, kind), cover = h("span", { class: `cover ${slides ? "slide" : ""}` }, icon("file"));
  api("document.preview", { path, first: 1, count: 1, wide: 420 }).then(found => {
    about.textContent = `${kind}, ${found.pages} ${slides ? "slide" : "page"}${found.pages === 1 ? "" : "s"}`;
    fill(cover, h("img", { src: source(found.pictures[0]), alt: "", onload: settled }));
  }).catch(() => {});
  return h("button", { type: "button", class: "paper-card", title: path, onclick: () => openPaper(path) }, cover, h("span", { class: "grow" }, h("b", { class: "cut" }, path.split("/").pop()), about));
}
