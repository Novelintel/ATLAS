import { S, on, api, run, h, fill, icon, button, iconButton, orbit, toast, dialog, ask, field, menu, compact, set, toggle } from "./core.js";

const SIZES = [32000, 64000, 128000, 200000, 500000], ROUND = [16384, 32768, 65536, 131072, 262144];
const LIMITS = [[1, "1 million tokens"], [3, "3 million tokens"], [5, "5 million tokens"], [10, "10 million tokens"], [20, "20 million tokens"], [50, "50 million tokens"], [100, "100 million tokens"], [0, "No limit"]];
const k = size => size >= 1e6 ? `${(size / 1e6).toFixed(size % 1e6 > 5e4 ? 1 : 0)} million` : `${Math.round(size / (size % 1024 ? 1000 : 1024))}k`;
const money = value => `$${value >= 1 ? value.toFixed(2) : value.toFixed(3)}`;
const line = (name, about, control) => h("div", { class: "item" }, h("div", { class: "grow" }, h("b", {}, name), h("p", { class: "small" }, about)), control);

export function contextField(model) {
  const most = model.most || 2e6, chosen = model.context || 32768, options = [...new Set([...(model.provider ? SIZES : ROUND).filter(item => item < most), chosen, ...(model.most ? [most] : [])])].sort((one, two) => one - two);
  return h("select", { style: "width:auto", "aria-label": `Context of ${model.name}`, title: `How much of a chat the model keeps in mind at once. ${model.online ? "More costs more, because all of it is sent with every step" : "Choose the same as in the other program"}`, onchange: event => run("online.window", { id: model.id, size: Number(event.target.value) }) }, options.map(item => h("option", { value: item, selected: item === chosen }, `${k(item)} context`)));
}

export async function makeDefault(model) {
  if (model.online && !await ask(`Use ${model.name} as the default`, `All bots without a model of their own then work with it. What they read goes to ${model.by}, and ${model.by} charges you for it. You can also choose it only for one bot or one chat.`, "Make default")) return;
  run("model.default", { id: model.id });
}

function choose(provider, offers) {
  const text = h("input", { type: "search", placeholder: `Search ${offers.length} models`, "aria-label": "Search online models" });
  const list = h("div", { class: "list quants" });
  const draw = () => {
    const words = text.value.toLowerCase().split(/\s+/).filter(Boolean);
    const found = offers.filter(item => words.every(word => `${item.name} ${item.model}`.toLowerCase().includes(word)));
    fill(list, found.length ? found.slice(0, 80).map(item => h("div", { class: "item" }, h("div", { class: "grow" }, h("b", { class: "cut", style: "display:block" }, item.name), h("p", { class: "small" }, [item.vision ? "sees images" : "text only", !item.tools && "cannot use tools", `up to ${k(item.most)} tokens`, item.price.length && (item.price[0] || item.price[1] ? `$${item.price[0]} read, $${item.price[1]} written for 1 million tokens` : "free")].filter(Boolean).join(", "))), item.have ? h("span", { class: "tag good" }, "Added") : button("Add", { kind: "tiny main", icon: "plus", click: async event => {
      const node = event.currentTarget;
      if (!item.tools && !await ask(`Add ${item.name}`, "This model cannot use tools. It can chat, but your bots cannot do tasks with it.", "Add anyway")) return;
      node.disabled = true;
      item.have = !!await run("online.add", { provider: provider.id, model: item.model }, `${item.name} is ready. Choose it in a chat or in the profile of a bot`);
      draw();
    } }))) : h("div", { class: "empty" }, icon("search"), "Nothing found"), found.length > 80 && h("div", { class: "empty" }, "Write a part of the name to see more"));
  };
  text.oninput = draw;
  draw();
  dialog(`Models from ${provider.name}`, h("div", { class: "stack" }, text, list), [{ name: "Done", kind: "main" }], true);
}

async function open(provider, anew) {
  if (provider.ready && !anew) {
    const wait = dialog(`Models from ${provider.name}`, h("div", { class: "row soft" }, orbit(), `Asking ${provider.by} for its models`));
    const offers = await api("online.models", { provider: provider.id }).catch(error => error);
    wait.close();
    if (!(offers instanceof Error)) return choose(provider, offers);
    toast(offers.message, "error");
    if (!/key/.test(offers.message)) return;
  }
  const secret = h("input", { type: "password", placeholder: "Paste your key", autocomplete: "off" });
  dialog(`Connect ${provider.name}`, [
    h("p", { class: "soft" }, `You need your own account at ${provider.by} and a key from there. ${provider.by} charges you for what your bots use. A subscription to a chat app is not enough.`),
    h("div", {}, button(`Get a key from ${provider.by}`, { icon: "link", kind: "tiny", click: () => run("link", { url: provider.keys }) })),
    field("Key", secret, "It is stored only on this computer and sent only to this company."),
    h("p", { class: "note" }, icon("shield"), `Everything a bot reads while it works with such a model goes to ${provider.by}: your messages, its notes, the files it opens and the pictures of your screen. Your local models send nothing.`),
  ], [{ name: "Cancel", kind: "plain" }, { name: "Connect", kind: "main", run: async () => {
    if (!secret.value.trim()) { toast("Paste your key first", "error"); return false; }
    const offers = await run("online.models", { provider: provider.id, key: secret.value });
    if (!offers) return false;
    refresh();
    setTimeout(() => choose(provider, offers), 180);
  } }]);
}

let refresh = () => {};

export function onlineSection(root) {
  let now = { providers: [], used: {}, today: 0 };
  const load = async () => { now = await api("online").catch(() => now); draw(); };
  refresh = load;
  const spent = model => {
    const used = now.used[model.name];
    return used ? [used.today > 0 && `${compact(used.today)} tokens today`, `${compact(used.month)} in 30 days`, used.cost > 0 && money(used.cost)].filter(Boolean).join(", ") : "not used yet";
  };
  const own = model => h("div", { class: "item" }, icon("cloud"), h("div", { class: "grow" }, h("b", {}, model.name), h("p", { class: "small" }, [model.by, model.vision ? "sees images" : "text only", model.tools === false && "cannot use tools", spent(model)].filter(Boolean).join(", "))), contextField(model), model.id === S.settings.default_model ? h("span", { class: "tag accent" }, "Default") : button("Make default", { kind: "tiny", click: () => makeDefault(model) }), iconButton("trash", "Remove", async () => { if (await ask(`Remove ${model.name}`, S.models.some(item => item !== model && item.provider && item.provider === model.provider) || !model.provider ? "The connection to this model is removed." : `This is your last model from ${model.by}. Its key is removed too.`, "Remove", "danger")) run("model.remove", { id: model.id }); }));
  const company = item => h("div", { class: "item" }, icon(item.ready ? "key" : "cloud"), h("div", { class: "grow" }, h("b", {}, item.name), h("p", { class: "small" }, item.ready ? "Connected" : item.about)), item.ready ? [button("Add a model", { kind: "tiny", icon: "plus", click: () => open(item) }), iconButton("more", `Options for ${item.name}`, event => menu(event.currentTarget, [{ name: "Change the key", icon: "key", run: () => open(item, true) }, { name: "Disconnect", about: "Removes the key and its models", icon: "trash", kind: "danger", run: async () => { if (await ask(`Disconnect ${item.name}`, "The key and all models of this company are removed from ATLAS. Your chats and notes stay.", "Disconnect", "danger")) { await run("online.forget", { provider: item.id }); load(); } } }]))] : button("Connect", { kind: "tiny", click: () => open(item) }));
  function draw() {
    const mine = S.models.filter(item => item.online), active = mine.length > 0 || now.providers.some(item => item.ready);
    fill(root, h("section", {}, h("h3", { class: "group-name" }, "Online models, optional"), h("p", { class: "small soft", style: "margin:-4px 0 10px" }, "For tasks that are too hard for this computer. Bots can do everything with them that they can do with a local model. You need your own key and pay the company for what you use. Your local models stay first."),
      mine.length > 0 && h("div", { class: "list", style: "margin-bottom:10px" }, mine.map(own)),
      h("div", { class: "list" }, now.providers.map(company)),
      active && h("div", { class: "list", style: "margin-top:10px" },
        line("Daily limit", `For all online models together, so that a long task cannot become expensive. ${now.today ? `${compact(now.today)} tokens were used today.` : "Nothing was used today."}`, h("select", { style: "width:auto", "aria-label": "Daily limit", onchange: event => set({ online_limit: Number(event.target.value) }) }, LIMITS.map(([value, name]) => h("option", { value, selected: value === Number(S.settings.online_limit ?? 10) }, name)))),
        line("Go on with a local model", "If there is no internet, the daily limit is reached or the company does not answer, a model on this computer finishes the work.", toggle(S.settings.online_standby, value => set({ online_standby: value }), "Go on with a local model")))));
  }
  draw();
  load();
  const stops = [on("models", load), on("settings", draw), on("run", event => event.state === "idle" && load())];
  return () => stops.forEach(stop => stop());
}
