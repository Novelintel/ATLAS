import { S, on, h, fill, icon, dialog, clock, bot, run } from "./core.js";

const host = address => { try { return new URL(address).host || address; } catch { return address; } };

export function words(place) {
  if (!place) return ["shield", "Not looking at your screen", ""];
  if (place.kind === "page") return ["globe", "In its own browser", host(place.address) || place.name];
  return ["eye", "On your screen", place.live ? "Sees everything, live" : place.name || (place.whole ? "Sees the whole screen" : "")];
}

function explain(place) {
  if (!place) return "It works in the background, for example with files, the terminal or a web search. It gets no picture of your screen and reads no window.";
  if (place.kind === "page") return "It only gets this page from its own browser window. It does not see your screen or your other windows.";
  if (place.live) return "Live view is on, so it gets a new picture of your whole screen at every step.";
  if (place.whole) return "It took a picture of your whole screen, so it saw every window that was visible.";
  return place.name ? "It read the buttons and text of this window, without a picture. It also knows the titles of your other open windows." : "It is using your screen, mouse and keyboard.";
}

function details(id) {
  const body = h("div", { class: "stack" });
  const show = () => {
    const now = S.runs.get(id), place = now?.place, [sign, where, what] = words(place);
    if (!now) return fill(body, h("p", { class: "soft" }, "The bot is done and does not look at anything now."));
    fill(body, h("div", { class: "row" }, icon(sign), h("div", { class: "grow" }, h("b", {}, where), what && h("p", { class: "soft", style: "overflow-wrap:anywhere" }, place.kind === "page" && place.name ? `${place.name} (${what})` : what)), place && h("span", { class: "small faint num" }, clock(place.at))),
      h("p", { class: "small soft" }, explain(place)),
      place?.picture && h("img", { class: "place-shot", src: `/media?path=${encodeURIComponent(place.picture)}`, alt: "The last picture the bot saw" }));
  };
  show();
  const stops = [on("place", event => event.chat_id === id && show()), on("run", event => event.chat_id === id && event.state === "idle" && show())];
  dialog(`What ${bot(S.runs.get(id)?.bot_id)?.name || "the bot"} sees`, body, [{ name: "Stop the bot", kind: "danger", run: () => run("chat.stop", { chat_id: id }) }, { name: "Close", kind: "main" }], true).closed = () => stops.forEach(stop => stop());
}

export function placeLine(id) {
  const node = h("div", { class: "place" });
  let last = "";
  const show = () => {
    const now = S.runs.get(id), place = now?.place;
    const parts = now && (place || S.settings.desktop) ? words(place) : null;
    const key = JSON.stringify(parts);
    if (key === last) return;
    last = key;
    fill(node, parts && h("button", { type: "button", class: `place-line ${place?.kind === "screen" ? "screen" : ""}`, title: "Show what the bot sees", onclick: () => details(id) }, icon(parts[0]), h("b", {}, parts[1]), h("span", { class: "cut grow soft" }, parts[2]), icon("next")));
  };
  show();
  return { node, show, stops: [on("place", event => event.chat_id === id && show()), on("run", event => event.chat_id === id && show()), on("settings", show)] };
}
