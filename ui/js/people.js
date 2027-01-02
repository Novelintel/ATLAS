import { S, on, run, h, fill, icon, button, iconButton, segment, dialog, field, bot } from "./core.js";

const LEVELS = [{ id: "read", name: "Only read" }, { id: "act", name: "Execute" }];
const WHO = {
  telegram: ["@anna", "The user name in Telegram. People who already wrote to the bot are listed below."],
  discord: ["anna", "The user name in Discord, not the display name."],
  slack: ["U012ABCDEF", "The member ID. It is in the profile of the person in Slack, under More."],
  matrix: ["@anna:matrix.org", "The full Matrix name."],
  email: ["anna@example.com or @firm.com", "An address, or @firm.com for everybody at this firm."],
  sms: ["+1 555 123 4567", "The phone number with country code."],
  imessage: ["+1 555 123 4567", "The phone number with country code, or the Apple email."],
  bluebubbles: ["+1 555 123 4567", "The phone number with country code, or the Apple email."],
  app: ["Anna Miller", "The name exactly as the app shows it in its notifications. A group counts as a name too."],
};

const named = list => list.length > 3 ? `${list.slice(0, 3).join(", ")} and ${list.length - 3} more` : list.join(", ").replace(/, ([^,]*)$/, " and $1");

export function peopleText(item) {
  const rule = item.trust || {}, people = rule.people || [];
  if (item.kind === "website") return rule.here === "read" ? "Only read" : "";
  const act = people.filter(one => one.level === "act").map(one => one.name), read = people.filter(one => one.level !== "act").map(one => one.name);
  const all = people.length ? "Everyone else" : "Everyone";
  return [act.length && `${named(act)} may give tasks`, read.length && `Only read: ${named(read)}`, rule.all === "act" ? `${all} may give tasks` : rule.all === "read" && `${all} is only read`].filter(Boolean).join(". ");
}

export function peopleDialog(id, item) {
  const who = bot(id), page = item.kind === "website", app = item.kind === "app", mine = !app || item.caller;
  const rule = item.trust || {}, plan = { here: rule.here || "act", all: rule.all || "", people: (rule.people || []).map(one => ({ ...one })) };
  const state = () => S.channels[item.id] || {};
  const box = h("div", { class: "stack people", style: "gap:15px" }), rows = h("div", { class: "list" }), known = h("div", {}), hints = h("div", { class: "stack", style: "gap:8px" });
  const [example, help] = WHO[item.kind] || ["", ""];
  const name = h("input", { type: "text", autocomplete: "off", placeholder: example }), called = h("input", { type: "text", autocomplete: "off", placeholder: "Name, optional" });
  const places = (who.channels || []).filter(one => one.owner && one.kind !== "email" && (one.id !== item.id || mine && !page) && (one.kind !== "website" || one.trust?.here !== "read") && (one.kind !== "app" || one.caller));
  const tell = h("select", {}, [["no", "Nowhere, only note them in the Second Brain"], ["atlas", "As a notification in ATLAS"], ...places.map(one => [one.id, `As a message on ${one.name}`])].map(([value, text]) => h("option", { value, selected: value === (state().tell || "no") }, text)));
  const add = (entry, level = "read") => { if (!plan.people.some(one => one.id.toLowerCase() === entry.id.toLowerCase())) plan.people.push({ id: entry.id, name: entry.name || entry.id, level }); };
  const take = () => { const text = name.value.trim(); if (!text) return; add({ id: text, name: called.value.trim() }); name.value = called.value = ""; draw(); };
  for (const input of [name, called]) input.onkeydown = event => { if (event.key === "Enter") { event.preventDefault(); take(); } };

  const draw = () => {
    if (page) return;
    fill(rows, mine && h("div", { class: "item" }, h("div", { class: "grow" }, h("b", {}, item.owner_name || "You"), h("p", { class: "small" }, "This is you. You may always give tasks")), h("span", { class: "small soft" }, "Execute")),
      plan.people.map((one, place) => h("div", { class: "item" }, h("div", { class: "grow" }, h("b", { class: "cut" }, one.name), one.name !== one.id && h("p", { class: "small cut" }, one.id)), segment(LEVELS, one.level, value => { one.level = value; warn(); }), iconButton("trash", `Remove ${one.name}`, () => { plan.people.splice(place, 1); draw(); }))),
      h("div", { class: "item" }, h("div", { class: "grow" }, h("b", {}, "Trust everyone"), h("p", { class: "small" }, plan.people.length ? "All others who write there, also strangers" : "All who write there, also strangers")), segment([{ id: "", name: "Off" }, ...(app ? LEVELS.slice(0, 1) : LEVELS)], plan.all, value => { plan.all = value; warn(); })));
    suggest();
    warn();
  };
  const suggest = () => {
    const found = (state().knocks || []).filter(one => !plan.people.some(each => each.id.toLowerCase() === one.id.toLowerCase()));
    fill(known, found.length > 0 && h("div", { class: "stack", style: "gap:8px" }, h("span", { class: "small soft" }, "They wrote and are not trusted yet"), h("div", { class: "row wrap" }, found.map(one => h("button", { type: "button", class: "chip", title: one.id, onclick: () => { add(one); draw(); } }, icon("plus"), h("span", { class: "cut" }, one.name))))));
  };
  const warn = () => {
    const act = plan.people.some(one => one.level === "act"), open = plan.all === "act";
    fill(hints,
      (act || open) && h("div", { class: "note" }, icon("shield"), h("div", { class: "grow" }, h("p", {}, act && `People with Execute can have ${who.name} do everything it may do by itself under Permissions, for example read files. `, open && `For strangers ${who.name} asks you first, except for answers, web search and pictures. `, "Files that already exist are only sent after your yes."),
        item.kind === "sms" && h("p", {}, "The sender of an SMS can be faked. Somebody who knows a trusted number could give tasks in its name."),
        item.kind === "email" && !open && h("p", {}, "ATLAS checks that a mail really comes from this address. A faked one is only read."))),
      item.kind === "telegram" && h("details", { class: "small soft" }, h("summary", { class: "row", style: "gap:6px" }, icon("next"), "Also read what others write to you"), h("p", {}, "Normally the bot only sees what people write to the bot itself. To let it see what others write to your own Telegram account: open BotFather, send /mybots, choose your bot, then Bot Settings, and switch on Secretary Mode. Older versions call it Business Mode. Then open the settings of your Telegram app, Edit, Chat Automation, and add the bot there. From then on the choices above count for them too. With Execute the bot answers in your name.")),
      item.kind === "email" && h("p", { class: "small soft" }, "The bot sees the mailbox that you connected here. If it should read your own mails, connect your own address as the address of the bot. Nothing is marked as read."),
      app && h("p", { class: "small soft" }, "The bot sees what the app shows in its notifications, not older messages. If you are signed in with your own account, this covers everybody who writes to you there."));
  };

  if (page) fill(box, h("p", { class: "soft" }, `${who.name} sees the one conversation that is open in its browser. It cannot tell there who writes, so this counts for everybody in it.`), h("div", { class: "row" }, h("b", { class: "grow" }, "Open conversation"), segment(LEVELS, plan.here, value => { plan.here = value; })), field("Tell me about messages that are only read", tell), h("p", { class: "small soft" }, `To have all chats of your own account read, add “App on this computer” with the app, or with the browser in which you use ${item.name}.`));
  else fill(box, h("p", { class: "soft" }, `Choose whose messages ${who.name} gets to see. Only read: it reads and notes them, and tells you. Execute: it also answers, and does what they ask. Nobody else gets an answer.`), rows,
    h("div", { class: "stack", style: "gap:8px" }, h("div", { class: "row add-person" }, name, !app && called, button("Add", { icon: "plus", click: take })), h("small", { class: "faint" }, help)), known,
    field("Tell me about messages that are only read", tell), hints);
  draw();
  const stop = on("channel", suggest);
  const window = dialog(page ? `Trust on ${item.name}` : `Trusted people on ${item.name}`, box, [{ name: "Cancel", kind: "plain" }, { name: "Save", kind: "main", run: async () => {
    take();
    return await run("channel.trust", { bot_id: id, id: item.id, values: { ...plan, tell: tell.value } }, "Saved") === undefined ? false : undefined;
  } }]);
  window.closed = stop;
  return window;
}
