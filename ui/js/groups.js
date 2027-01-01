import { S, on, run, h, fill, icon, button, iconButton, toggle, face, dialog, ask, menu, field, bot, groupOf, modelFor, go, set } from "./core.js";
import { needVoice } from "./call.js";
import { createBot, notesOf } from "./profile.js";

const TABS = [["members", "Members", "users"], ["brain", "Second Brain", "brain"], ["briefing", "Daily briefing", "sun"]];
const TEAM = "The bots call each other with @ and the name, give each other work and go on without you. The first bot leads the team.";
export const crewOf = team => (team?.members || []).map(bot).filter(Boolean);

function placeBot(made) {
  if (!bot(made.id)) S.bots.push(made);
}

export function addMenu(anchor) {
  menu(anchor, [{ name: "Create a bot", icon: "user", about: "One assistant with its own chats and Second Brain", run: () => createBot() }, { name: "Create a group", icon: "users", about: "Several bots in one chat, with a shared Second Brain", run: createGroup }]);
}

function createGroup() {
  const name = h("input", { type: "text", maxlength: 40, placeholder: "Film team, Household, Study group" }), about = h("textarea", { rows: 2, placeholder: "They plan and make my videos" });
  const chosen = new Set(), list = h("div", { class: "starters" });
  let team = false;
  const draw = () => fill(list, S.bots.map(item => h("button", { type: "button", class: chosen.has(item.id) ? "on" : "", "aria-pressed": String(chosen.has(item.id)), onclick: () => { chosen.has(item.id) ? chosen.delete(item.id) : chosen.add(item.id); draw(); } }, face(item, 24), h("span", { class: "cut grow" }, item.name), chosen.has(item.id) && icon("check"))),
    h("button", { type: "button", onclick: () => createBot(made => { placeBot(made); chosen.add(made.id); draw(); }) }, icon("plus"), h("span", { class: "cut" }, "New bot")));
  draw();
  dialog("Create a group", [field("Name", name), field("What is the group for?", about, "Optional."), h("div", { class: "field stack", style: "gap:6px" }, h("span", { style: "font-weight:500;font-size:.92em" }, "Bots in this group"), list, h("small", { class: "soft" }, "Each bot keeps its own model, permissions, apps and accounts. They work one after another, so your computer never runs two models at once.")),
    h("div", { class: "list" }, h("div", { class: "item" }, h("div", { class: "grow" }, h("b", {}, "Work as a team"), h("p", { class: "small" }, TEAM)), toggle(false, value => { team = value; return true; }, "Work as a team")))],
    [{ name: "Cancel", kind: "plain" }, { name: "Create", kind: "main", run: async () => {
      const made = await run("group.create", { name: name.value, about: about.value, members: [...chosen], team });
      if (!made) return false;
      if (!groupOf(made.id)) S.groups.push(made);
      go(`/new/${made.id}`);
    } }]);
}

export function groupView(root, id, tab = "members", extra) {
  if (!groupOf(id)) { go("/chat"); return; }
  const stops = [], body = h("div", { class: "profile-body" }), top = h("div", { class: "profile-top" });
  root.append(h("div", { class: `page profile ${tab === "brain" ? "full" : ""}` }, top, h("nav", { class: "tabs", "aria-label": "Group" }, TABS.map(([key, name, mark]) => h("button", { type: "button", class: key === tab ? "on" : "", onclick: () => go(`/group/${id}/${key}`) }, icon(mark), name))), body));
  const change = values => run("group.update", { group_id: id, ...values });
  const head = () => {
    const now = groupOf(id);
    if (!now) return;
    fill(top, iconButton("back", "Back to chat", () => { const last = S.chats.find(chat => chat.bot_id === id && !chat.archived); go(last ? `/chat/${last.id}` : `/new/${id}`); }), face(now, 54), h("div", { class: "grow" }, h("h1", { class: "cut" }, now.name), h("p", { class: "soft cut" }, now.about || crewOf(now).map(item => item.name).join(", ") || "No bots yet")), button("Chat", { icon: "chat", kind: "main", click: () => go(`/new/${id}`) }), iconButton("more", "Options", event => menu(event.currentTarget, [
      { name: "Delete group", icon: "trash", kind: "danger", run: async () => { if (await ask(`Delete ${now.name}`, "The group, its chats and its Second Brain are deleted. The bots stay, with everything of their own.", "Delete", "danger")) { await run("group.delete", { group_id: id }); go("/chat"); } } },
    ])));
  };
  head();
  stops.push(on("groups", head), on("bots", head));

  function members() {
    const name = h("input", { type: "text", maxlength: 40, value: groupOf(id).name, onchange: () => change({ name: name.value }) }), about = h("textarea", { rows: 2, placeholder: "What the group is for", onchange: () => change({ about: about.value }) }), list = h("div", { class: "stack", style: "gap:12px" }), pace = h("div", { class: "list" });
    about.value = groupOf(id).about || "";
    const shown = h("div", { class: "list" });
    const role = (item, place) => {
      const roles = groupOf(id).roles || {};
      return h("input", { type: "text", class: "role", maxlength: 200, value: roles[item.id] || "", placeholder: place ? "Role, for example: writes the texts" : "Role, for example: plans and hands out the work", "aria-label": `Role of ${item.name}`, onchange: event => change({ roles: { ...groupOf(id).roles, [item.id]: event.target.value } }) });
    };
    const draw = () => {
      if (shown.contains(document.activeElement) && document.activeElement.classList.contains("role")) return;
      const crew = crewOf(groupOf(id)), ids = crew.map(item => item.id), rest = S.bots.filter(item => !ids.includes(item.id));
      const swap = place => { const next = [...ids]; [next[place - 1], next[place]] = [next[place], next[place - 1]]; change({ members: next }); };
      fill(shown, crew.map((item, place) => h("div", { class: "item" }, face(item, 34), h("div", { class: "grow" }, h("b", {}, item.name, groupOf(id).team && !place && h("small", { class: "tag lead" }, "Leads")), h("p", { class: "small cut" }, [modelFor(null, item)?.name || "No model yet", modelFor(null, item)?.online && "online", item.bio].filter(Boolean).join(", ")), role(item, place)), place > 0 && iconButton("up", `Let ${item.name} answer earlier`, () => swap(place)), button("Profile", { kind: "tiny plain", click: () => go(`/bot/${item.id}`) }), iconButton("close", `Take ${item.name} out of the group`, () => change({ members: ids.filter(other => other !== item.id) })))));
      fill(list, shown, h("div", {}, button("Add a bot", { icon: "plus", click: event => menu(event.currentTarget, [...rest.map(item => ({ name: item.name, about: item.bio, run: () => change({ members: [...ids, item.id] }) })), rest.length && "-", { name: "Create a new bot", icon: "plus", run: () => createBot(made => { placeBot(made); change({ members: [...ids, made.id] }); }) }]) })));
    };
    const speed = () => {
      const now = groupOf(id), own = new Set(crewOf(now).map(item => modelFor(null, item)).filter(model => model?.kind === "local").map(model => model.id)), mixed = own.size > 1 ? " Bots with different models still take turns, because only one model fits into the graphics memory at a time." : "";
      fill(pace, h("div", { class: "item" }, h("div", { class: "grow" }, h("b", {}, "Work as a team"), h("p", { class: "small" }, `${TEAM} They stop when the work is done, or work for as long as you choose below the message field. Each bot keeps its own permissions. One with many permissions can do things for one with few.`)), toggle(!!now.team, value => change({ team: value }), "Work as a team")), h("div", { class: "item" }, h("div", { class: "grow" }, h("b", {}, "Work at the same time"), h("p", { class: "small" }, `Every bot does its work in the background, so several work at once and the chat stays free. This needs more power.${mixed}`)), toggle(!!now.parallel, async value => { if (value && !await ask("Work at the same time", `This needs more power. Your graphics card and processor are busier, the computer can get warmer and louder, and other programs can get slower. Each bot works a little slower than alone, but together they finish sooner.${mixed}`, "Switch on")) return undefined; return change({ parallel: value }); }, "Work at the same time")));
    };
    const show = () => { if (groupOf(id)) { draw(); speed(); } };
    show();
    stops.push(on("groups", show), on("bots", show), on("models", show));
    const hint = h("p", { class: "small soft" });
    const explain = () => fill(hint, `Call a bot by its name and only that bot answers, for example "Susan, what did you find?". ${groupOf(id)?.team ? "Without a name the first bot answers and hands out the work. @all asks everybody." : "Without a name all of them answer in this order, one after another."} Model, permissions, apps, messaging and routines are set in the profile of each bot.`);
    explain();
    stops.push(on("groups", explain));
    fill(body, h("div", { class: "stack", style: "gap:22px" }, field("Name", name), field("What is the group for?", about, "Every bot in the group reads this."), h("section", {}, h("h3", { class: "group-name" }, "Members"), list), pace, hint));
  }

  const views = { members, brain: () => notesOf(body, stops, `/group/${id}/brain`, `group:${id}`, id, groupOf(id).name, extra), briefing: () => { const card = briefingCard("group", id); stops.push(card.stop); fill(body, card.node); } };
  const stop = (views[tab] || members)();
  if (stop) stops.push(stop);
  return () => stops.forEach(item => item());
}

export function briefingCard(kind, id) {
  const node = h("div", { class: "stack", style: "gap:12px" });
  const plan = () => S.settings.briefing || {}, mine = () => plan().id === id;
  const save = values => run("briefing.set", { kind, id, startup: !!plan().startup && mine(), voice: !!plan().voice && mine(), wish: mine() ? plan().wish || "" : "", ...values });
  const wish = h("textarea", { rows: 2, placeholder: "The weather in Rome, new emails, news about football", onchange: () => save({ wish: wish.value }) });
  const line = (name, about, control) => h("div", { class: "item" }, h("div", { class: "grow" }, h("b", {}, name), h("p", { class: "small" }, about)), control);
  const draw = () => {
    const now = plan(), owner = now.kind === "group" ? groupOf(now.id) : bot(now.id), name = (kind === "group" ? groupOf(id) : bot(id))?.name || "";
    if (document.activeElement !== wish) wish.value = mine() ? now.wish || "" : "";
    fill(node, h("div", { class: "list" },
      line("Daily briefing", mine() ? `${kind === "group" ? `The bots of ${name} tell you one after another` : `${name} tells you`} what was done last, what is planned today and what needs you.` : owner ? `${owner.name} gives it at the moment. Only one bot or one group can have it, so switching it on here takes it over.` : `${name} tells you what was done, what is planned and what needs you. Only one bot or one group can have it.`, toggle(mine(), async value => { if (value && owner && !mine() && !await ask("Take over the daily briefing", `${owner.name} gives it at the moment.`, `Give it to ${name}`)) return undefined; return save({ on: value }); }, "Daily briefing")),
      mine() && line("At startup", "Once a day, when ATLAS starts or when you first unlock the computer.", toggle(now.startup, value => save({ startup: value }), "At startup")),
      mine() && now.startup && line("Say it aloud", now.voice ? "You hear it. The text is in the chat too." : "ATLAS opens and writes it in the chat.", toggle(now.voice, async value => { if (value && !await needVoice()) return undefined; return save({ voice: value }); }, "Say it aloud"))),
      mine() && now.startup && !S.settings.autostart && h("div", { class: "note" }, icon("info"), h("span", { class: "grow" }, "ATLAS does not start with your computer yet, so the briefing comes when you open ATLAS."), button("Start with the computer", { kind: "tiny", click: () => set({ autostart: true }) })),
      mine() && field("What else should be in it?", wish, "Optional. The bot looks it up with its tools and apps."),
      mine() && h("div", { class: "row wrap" }, button("Give it now", { icon: "sun", kind: "tiny", click: async () => { const chat = await run("briefing.now", { aloud: !!now.voice }); if (chat?.id) { if (!S.chats.some(item => item.id === chat.id)) S.chats.unshift(chat); go(`/chat/${chat.id}`); } } }), h("span", { class: "small soft" }, "Or ask in a chat: \"Give me the daily briefing\" or \"Read me the daily briefing\".")));
  };
  draw();
  const stops = [on("settings", draw), on("groups", draw)];
  return { node, stop: () => stops.forEach(stop => stop()) };
}
