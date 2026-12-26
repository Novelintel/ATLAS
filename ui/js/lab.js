import { S, on, api, run, h, fill, icon, button, iconButton, face, orbit, toast, dialog, ask, field, clock } from "./core.js";
import { markdown, copyText } from "./markdown.js";

export function labView(root) {
  const box = h("div", { class: "lab" });
  root.append(box);
  let now = null, talk = null;

  function start() {
    talk = null;
    fill(box, h("div", { class: "page" }, h("div", { class: "inner" }, h("div", { class: "head" }, h("div", {}, h("h1", {}, "Lab"), h("p", {}, "A separate room for you, your friends and copies of your bots. Nothing in it touches your own bots, their Second Brains or your settings, and it is gone when you leave."))),
      now?.role === "asking" ? h("div", { class: "note" }, orbit(), h("span", { class: "grow" }, "Connected and encrypted. Waiting until the host lets you in."), button("Cancel", { kind: "tiny", click: () => run("lab.leave") })) : h("div", { class: "advices" },
        h("button", { type: "button", class: "advice", onclick: create }, h("b", {}, "Open a lab"), h("p", { class: "soft" }, "You get a code for your friends and decide who comes in.")), h("button", { type: "button", class: "advice", onclick: join }, h("b", {}, "Join a lab"), h("p", { class: "soft" }, "Paste the code a friend gave you."))),
      h("p", { class: "note" }, icon("shield"), "The connection runs directly between your computers and is encrypted from end to end. ATLAS has no server that could help or listen. If a router blocks direct connections, it only works in the same network, over IPv6, through your own VPN or with a forwarded port. Friends see your name and network address."))));
  }

  function create() {
    const name = h("input", { type: "text", placeholder: "Frog research", maxlength: 40 }), address = h("input", { type: "text", placeholder: "Optional" });
    dialog("Open a lab", [field("Name", name), field("Public address", address, "Only needed for friends outside your network, together with a forwarded port in your router.")], [{ name: "Cancel", kind: "plain" }, { name: "Open", kind: "main", run: async () => await run("lab.create", { name: name.value, address: address.value }) ? undefined : false }]);
  }
  function join() {
    const code = h("textarea", { rows: 3, class: "mono", placeholder: "atlas-lab-…" });
    dialog("Join a lab", field("Code", code), [{ name: "Cancel", kind: "plain" }, { name: "Join", kind: "main", run: async () => await run("lab.join", { code: code.value }) ? undefined : false }]);
  }
  function add() {
    const name = h("input", { type: "text", maxlength: 40 }), persona = h("textarea", { rows: 4, placeholder: "Personality, goals and how it talks" });
    const handle = dialog("Add a bot", [h("p", { class: "soft" }, "Only a copy of name, picture colour and persona goes into the lab. It can chat there, but has no tools and no memories."), S.bots.length > 0 && h("div", { class: "tiles" }, S.bots.map(item => h("button", { type: "button", class: "tile", onclick: async () => { if (await run("lab.bot", { bot_id: item.id })) handle.close(); } }, face(item, 30), h("b", {}, item.name)))), h("h3", {}, "Or create one for the lab"), field("Name", name), field("Persona", persona)], [{ name: "Cancel", kind: "plain" }, { name: "Create", kind: "main", run: async () => await run("lab.bot", { name: name.value, persona: persona.value }) ? undefined : false }]);
  }

  function room() {
    const thread = h("div", { class: "thread" }), scroll = h("div", { class: "scroll" }, thread), people = h("aside", { class: "lab-side" }), doors = h("div", { class: "approvals" });
    const input = h("textarea", { rows: 1, placeholder: "Message to the lab", "aria-label": "Message to the lab" });
    const send = async () => { const text = input.value.trim(); if (!text) return; input.value = ""; if (!await run("lab.say", { text })) input.value = text; };
    input.onkeydown = event => { if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); send(); } };
    const title = h("b", {}), busy = h("div", { class: "status" });
    fill(box, h("section", { class: "room" }, h("header", { class: "room-head" }, icon("lab"), title, h("span", { class: "tag good" }, icon("shield"), "direct and encrypted"), h("span", { class: "grow" }), button("Leave", { kind: "tiny danger", click: async () => { if (await ask("Leave the lab", now.role === "host" ? "The lab closes for everyone and its messages are gone." : "The messages are gone for you.", "Leave", "danger")) run("lab.leave"); } })), scroll, h("div", { class: "foot" }, doors, h("div", { class: "composer" }, h("div", { class: "line" }, input, h("button", { type: "button", class: "send", onclick: send, title: "Send", "aria-label": "Send" }, icon("send")))))), people);
    scroll.append(busy);
    const seen = new Set();
    return () => {
      title.textContent = now.name;
      const near = scroll.scrollHeight - scroll.scrollTop - scroll.clientHeight < 120;
      for (const item of now.messages) if (!seen.has(item.id)) {
        seen.add(item.id);
        const own = item.owner === now.me && !item.bot;
        thread.append(h("article", { class: `turn ${own ? "own" : ""}` }, !own && face({ name: item.name, colour: S.colours.includes(item.colour) ? item.colour : "slate" }, 30), h("div", { class: "body" }, !own && h("small", { class: "soft" }, item.name, item.bot && " · bot", ` · ${clock(item.time)}`), own ? h("div", { class: "bubble" }, item.text) : h("div", { class: "text" }, markdown(item.text)))));
      }
      const working = now.bots.filter(item => now.busy.includes(item.id));
      fill(busy, working.length > 0 && h("div", { class: "thinking" }, orbit(), h("span", { class: "soft" }, `${working.map(item => item.name).join(" and ")} ${working.length > 1 ? "are" : "is"} thinking`)));
      fill(doors, now.waiting.map(item => h("div", { class: "approval" }, h("div", { class: "row" }, icon("user"), h("div", { class: "grow" }, h("b", {}, `${item.name} wants to come in`), h("p", {}, `From ${item.place}. Only let in people you know.`)), button("No", { kind: "tiny danger", click: () => run("lab.accept", { id: item.id, answer: false }) }), button("Let in", { kind: "tiny main", click: () => run("lab.accept", { id: item.id, answer: true }) })))));
      fill(people, now.code && h("section", { class: "stack", style: "gap:8px" }, h("h3", { class: "group-name" }, "Code for friends"), h("code", { class: "code-box mono small" }, now.code), button("Copy code", { icon: "copy", kind: "tiny", click: () => { copyText(now.code); toast("Copied. Send it to your friend in a private message"); } }), h("small", { class: "faint" }, `Port ${now.port}, TCP`)), h("section", {}, h("h3", { class: "group-name" }, "People"), now.people.map(item => h("div", { class: "row line-item" }, face({ name: item.name, colour: "slate" }, 26), h("span", { class: "grow cut" }, item.name, item.id === now.me && " (you)"), item.host && h("span", { class: "tag" }, "host")))),
        h("section", {}, h("h3", { class: "group-name" }, "Bots"), now.bots.map(item => h("div", { class: "row line-item" }, face({ name: item.name, colour: S.colours.includes(item.colour) ? item.colour : "teal" }, 26), h("span", { class: "grow cut" }, item.name), now.mine.includes(item.id) && iconButton("close", "Remove", () => run("lab.drop", { id: item.id }), "tiny"))), button("Add a bot", { icon: "plus", kind: "tiny", click: add }), h("p", { class: "small faint", style: "margin-top:8px" }, "Bots answer when someone says their name.")));
      if (near) scroll.scrollTop = scroll.scrollHeight;
    };
  }

  function show(next) {
    now = next;
    if (now?.role === "host" || now?.role === "guest") { talk ||= room(); talk(); } else start();
  }
  api("lab").then(show).catch(error => toast(error.message, "error"));
  return on("lab", event => show(event.lab));
}
