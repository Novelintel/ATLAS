import { S, on, api, run, h, fill, icon, button, iconButton, orbit, toast, dialog, ask, field, menu, bytes, compact, memory, go, set, toggle } from "./core.js";
import { onlineSection, makeDefault, contextField } from "./online.js";
import { presetField, starterField } from "./profile.js";

export function jobBar(job) {
  const part = job.size ? job.done / job.size : 0, left = job.speed ? (job.size - job.done) / job.speed : 0;
  const text = job.state === "failed" ? job.error : job.state === "stopped" ? "Paused. What is already downloaded is kept." : `${job.stage || "Preparing"}${job.size && job.speed ? `, ${bytes(job.done)} of ${bytes(job.size)}, ${bytes(job.speed)}/s, ${left > 90 ? `${Math.round(left / 60)} min` : `${Math.max(1, Math.round(left))} s`} left` : ""}`;
  return h("div", { class: "job" }, h("div", { class: "row" }, h("b", { class: "grow cut" }, job.label), job.state === "running" ? button("Pause", { kind: "tiny plain", click: () => run("job.stop", { key: job.key }) }) : [job.drop && button("Discard", { kind: "tiny plain", click: async () => { if (await ask(`Discard ${job.label}`, "The part that is already downloaded is deleted.", "Discard", "danger")) run("job.remove", { key: job.key }); } }), job.again && button(job.state === "failed" ? "Try again" : "Continue", { kind: "tiny", click: () => run("job.again", { key: job.key }) })]), job.state === "running" && h("div", { class: "bar" }, h("i", { style: `width:${(part * 100).toFixed(1)}%` })), h("p", { class: `small num ${job.state === "failed" ? "bad" : "soft"}` }, text));
}

const facts = model => [model.vision && "sees images", model.tools && "uses tools", model.billions ? `${model.billions}B` : "", model.context ? `${Math.round(model.context / 1024)}k context` : ""].filter(Boolean).join(", ");

function pick(model, first) {
  return h("button", { type: "button", class: `advice ${first ? "first" : ""}`, onclick: () => details(model.repo, model.group) }, h("div", { class: "row" }, h("b", { class: "grow cut" }, model.name), first && h("span", { class: "tag accent" }, "Best for this computer")), h("p", { class: "small soft" }, model.reasons.join(", ")), h("p", { class: "small faint num" }, `${bytes(model.size)} download, about ${Math.round(model.speed)} tokens per second`));
}

async function details(repo, wanted) {
  const body = h("div", { class: "stack" }, h("div", { class: "row soft" }, orbit(), "Reading the details from Hugging Face"));
  const handle = dialog(repo.split("/").pop().replace(/[-_.]?GGUF$/i, ""), body, [], true);
  try {
    const model = await api("model.detail", { repo });
    if (!model.quants.length) return fill(body, h("p", { class: "soft" }, "This project has no files that ATLAS can run."));
    let chosen = model.quants.find(item => item.id === wanted) || model.quants.find(item => item.best) || model.quants[0];
    const have = id => S.models.some(item => item.repo === repo && id.includes(item.quant) && item.quant);
    const fit = { gpu: ["Runs on your graphics card", "good"], mixed: ["Graphics card and memory together", "accent"], drive: ["Reads parts from the drive", "accent"], cpu: ["Processor only", ""], no: ["Too large for this computer", "bad"] };
    const list = h("div", { class: "list quants" });
    const start = button("Download", { kind: "main", icon: "download", click: async () => { if (await run("model.download", { repo, group: chosen.id })) { handle.close(); toast("The download has started"); } } });
    const draw = () => {
      fill(list, model.quants.map(item => h("button", { type: "button", class: `item ${item === chosen ? "on" : ""}`, "aria-pressed": String(item === chosen), onclick: () => { chosen = item; draw(); } }, h("span", { class: "grow" }, h("b", {}, item.quant || item.id), item.note && h("span", { class: "small faint", style: "margin-left:8px" }, item.note), item.best && h("span", { class: "tag accent", style: "margin-left:8px" }, "Recommended")), h("span", { class: `small ${fit[item.fits][1]}` }, fit[item.fits][0], item.speed > 0 && h("span", { class: "faint num" }, `, about ${Math.round(item.speed)} tokens/s`)), h("span", { class: "small faint num", style: "width:62px;text-align:right" }, bytes(item.size)))));
      start.disabled = chosen.fits === "no";
    };
    draw();
    fill(body, h("p", { class: "soft" }, [`by ${model.author}`, facts(model), `${compact(model.downloads)} downloads`].filter(Boolean).join(", ")), model.gated && h("p", { class: "note" }, icon("key"), "The authors ask you to accept their terms on Hugging Face first. Add your access token under Settings, Models."), !model.tools && model.arch && h("p", { class: "note" }, icon("info"), "This model is not made for using tools. It can chat, but tasks may not work well."), h("p", { class: "small soft" }, "Smaller versions are faster and need less memory. Larger versions are more accurate."), list, h("div", { class: "row" }, button("Open on Hugging Face", { icon: "link", kind: "plain", click: () => run("link", { url: `https://huggingface.co/${repo}` }) }), h("span", { class: "grow" }), start));
  } catch (error) { fill(body, h("p", { class: "bad" }, error.message)); }
}

function finder() {
  const text = h("input", { type: "search", placeholder: "Search Hugging Face or paste a link", "aria-label": "Search models" });
  const sort = h("select", { "aria-label": "Order", style: "width:auto" }, [["trending", "Trending"], ["downloads", "Most downloads"], ["likes", "Most liked"], ["new", "Newest"]].map(([value, name]) => h("option", { value }, name)));
  const list = h("div", { class: "list" }), more = h("div", { class: "row", style: "justify-content:center" });
  let limit = 30, timer, turn = 0;
  async function look() {
    const mine = ++turn;
    fill(more, orbit());
    try {
      const found = await api("model.search", { text: text.value, sort: sort.value, limit });
      if (mine !== turn) return;
      fill(list, found.length ? found.map(model => h("button", { type: "button", class: "item", onclick: () => details(model.repo) }, h("div", { class: "grow" }, h("b", { class: "cut", style: "display:block" }, model.name), h("p", { class: "small cut" }, [model.author, facts(model)].filter(Boolean).join(", "))), h("span", { class: "small faint num" }, `${compact(model.downloads)} downloads`), icon("next"))) : h("div", { class: "empty" }, icon("search"), "Nothing found"));
      fill(more, found.length >= limit * 0.6 && limit < 200 && button("Show more", { kind: "plain", click: () => { limit += 40; look(); } }));
    } catch (error) { fill(more); fill(list, h("div", { class: "empty" }, icon("warn"), error.message, button("Try again", { kind: "tiny", click: look }))); }
  }
  text.oninput = () => { clearTimeout(timer); timer = setTimeout(() => { limit = 30; look(); }, 350); };
  sort.onchange = look;
  look();
  return h("div", { class: "stack" }, h("div", { class: "row" }, text, sort), list, more);
}

function advice(root, onfound) {
  fill(root, h("div", { class: "row soft", style: "padding:14px 2px" }, orbit(), "Comparing your hardware with current models on Hugging Face"));
  api("model.recommend").then(found => { fill(root, h("div", { class: "advices" }, found.map((model, place) => pick(model, !place)))); onfound?.(found); }).catch(error => fill(root, h("div", { class: "note" }, icon("warn"), h("span", { class: "grow" }, `${error.message}. Models you already have still work offline.`), button("Try again", { kind: "tiny", click: () => advice(root, onfound) }))));
}

function foundModels(root, first) {
  const waiting = new Set();
  let items = [];
  const draw = () => fill(root, items.length > 0 && h("section", {}, h("h3", { class: "group-name" }, "Already on this computer"), h("p", { class: "small soft", style: "margin:-4px 0 10px" }, "Found in other apps and folders. ATLAS uses these files where they are. Nothing is copied or downloaded again."), h("div", { class: "list" }, items.map(item => h("div", { class: "item" }, icon("models"), h("div", { class: "grow" }, h("b", { class: "cut", style: "display:block" }, item.name), h("p", { class: "small", title: item.path || item.url }, item.problem || [item.source === "File" ? item.path.replace(S.home, "~") : item.source, item.size && bytes(item.size), item.eyes && "sees images", !item.tools && "chats, but is not made for tasks"].filter(Boolean).join(", "))), !item.problem && button(waiting.has(item.id) ? "Adding" : "Use", { kind: "tiny main", icon: "check", disabled: waiting.has(item.id), click: async () => {
    waiting.add(item.id); draw();
    const made = await run("model.use", { id: item.id }, `${item.name} is ready to use`);
    waiting.delete(item.id);
    if (made) items = items.filter(other => other !== item);
    draw();
    if (made) first?.(made);
  } }))))));
  return async again => { items = await api("model.found", { again: !!again }).catch(() => []); draw(); return items; };
}

export function modelsView(root) {
  const mine = h("div", {}), nearby = h("div", {}), engineBox = h("div", {}), running = h("div", { class: "stack" }), tips = h("div", {}), cloud = h("div", {}), studio = h("div", {});
  const inner = h("div", { class: "inner" }, h("div", { class: "head" }, h("div", { class: "grow" }, h("h1", {}, "Models"), h("p", {}, "The brains your bots run on. They work on your computer, also without internet once a model is downloaded.")), button("Add another way", { icon: "plus", click: event => menu(event.currentTarget, [{ name: "Look for models on this computer", about: "From LM Studio, Ollama, Jan, GPT4All, Hugging Face and your folders", icon: "search", run: async () => { const found = await search(true); toast(found.length ? `${found.length} model${found.length === 1 ? "" : "s"} found` : "No other models were found on this computer"); } }, { name: "Use a file on this computer", about: "A .gguf model file", icon: "file", run: local }, { name: "Use another engine", about: "Ollama, Strata, Magnitude, LM Studio or any compatible address", icon: "link", run: external }, { name: "Use an online model", about: "Claude, OpenAI, Gemini or OpenRouter with your own key", icon: "cloud", run: () => cloud.scrollIntoView({ behavior: "smooth", block: "center" }) }]) })), running, mine, engineBox, nearby, h("section", {}, h("h3", { class: "group-name" }, "Recommended for this computer"), tips), cloud, h("section", {}, h("h3", { class: "group-name" }, "All models on Hugging Face"), finder()), studio);
  root.append(h("div", { class: "page" }, inner));

  let looking = false;
  const drawn = new Set();
  function draw() {
    const near = S.models.filter(model => !model.online);
    fill(mine, near.length > 0 && h("section", {}, h("div", { class: "row", style: "margin-bottom:9px" }, h("h3", { class: "group-name grow", style: "margin:0" }, "On this computer"), button(looking ? "Checking" : "Check for updates", { icon: "refresh", kind: "tiny", disabled: looking, title: "Asks Hugging Face and GitHub for newer versions. Needs internet", click: check })), h("div", { class: "list" }, near.map(model => h("div", { class: "item" }, icon("models"), h("div", { class: "grow" }, h("b", {}, model.name), h("p", { class: "small" }, [model.kind === "external" ? model.url : bytes(model.size), model.vision ? "sees images" : "text only", model.context && model.kind !== "external" ? `up to ${Math.round(model.context / 1024)}k context` : ""].filter(Boolean).join(", "))), model.update > 0 && S.jobs.get(`model:${model.id}`)?.state !== "running" && button(`Update, ${bytes(model.update)}`, { kind: "tiny main", icon: "download", click: () => run("model.update", { id: model.id }) }), model.kind === "external" && contextField(model), model.id === S.settings.default_model ? h("span", { class: "tag accent" }, "Default") : button("Make default", { kind: "tiny", click: () => makeDefault(model) }), iconButton("trash", "Delete", async () => { if (await ask(`Delete ${model.name}`, model.kind === "external" ? "The connection is removed." : model.id.startsWith("local__") ? "ATLAS forgets this model. The file itself stays where it is." : `This frees ${bytes(model.size)}. You can download it again at any time.`, "Delete", "danger")) run("model.remove", { id: model.id }); }))))));
    const core = S.engine_info;
    fill(engineBox, core && h("div", { class: "list", style: "margin-top:-12px" }, h("div", { class: "item" }, icon("settings"), h("div", { class: "grow" }, h("b", {}, "Engine"), h("p", { class: "small" }, `llama.cpp ${core.tag}, ${core.flavour === "cpu" ? "processor" : core.flavour.startsWith("cuda") ? "NVIDIA graphics" : "graphics card through Vulkan"}${core.new ? `. Version ${core.latest} is available` : ""}`)), core.changed && button("Back to the tested version", { kind: "tiny plain", click: () => run("engine.update", { latest: false }) }), core.new && S.jobs.get("engine")?.state !== "running" && button("Update", { kind: "tiny", icon: "download", click: () => run("engine.update", { latest: true }) }))));
    fill(studio, h("section", {}, h("h3", { class: "group-name" }, "Studio: create pictures and videos"), h("div", { class: "list" }, S.studio.map(item => { const job = S.jobs.get(`studio:${item.id}`); return h("div", { class: "item" }, icon(item.kind === "video" ? "play" : "image"), h("div", { class: "grow" }, h("b", {}, item.name), h("p", { class: "small" }, item.about)), item.ready ? [item.active ? h("span", { class: "tag good" }, "In use") : button("Use", { kind: "tiny", click: () => run("studio.use", { id: item.id }) }), iconButton("trash", "Delete", async () => { if (await ask(`Delete ${item.name}`, `This frees ${bytes(item.size)}.`, "Delete", "danger")) run("studio.remove", { id: item.id }); })] : button(job?.state === "running" ? "Loading" : `Download ${bytes(item.size)}`, { kind: "tiny", disabled: job?.state === "running", click: () => run("studio.install", { id: item.id }) })); }))));
  }
  async function check() {
    looking = true; draw();
    const found = await run("model.check");
    looking = false; draw();
    if (!found) return;
    const fresh = found.models.filter(item => item.state === "new"), gone = found.models.filter(item => item.state === "gone");
    if (gone.length) toast(`${gone.map(item => item.name).join(", ")}: no longer offered on Hugging Face. Your copy keeps working.`);
    toast(fresh.length || found.engine?.new ? `Updates found: ${[...fresh.map(item => item.name), found.engine?.new && "Engine"].filter(Boolean).join(", ")}` : "Everything is up to date");
  }
  const jobs = () => fill(running, [...S.jobs.values()].filter(job => job.state === "running" || job.state === "failed" || job.state === "stopped").map(jobBar));
  function local() {
    const path = h("input", { type: "text", placeholder: `${S.home}/Downloads/model.gguf` });
    dialog("Use a model file", [field("Path of the .gguf file", path, "If a matching mmproj file lies next to it, the model can see images too.")], [{ name: "Cancel", kind: "plain" }, { name: "Add", kind: "main", run: async () => await run("model.local", { path: path.value }) ? undefined : false }]);
  }
  function external() {
    const name = h("input", { type: "text", placeholder: "Ollama" }), url = h("input", { type: "text", placeholder: "http://127.0.0.1:11434" }), model = h("input", { type: "text", placeholder: "Name of the model there" }), secret = h("input", { type: "password", placeholder: "Optional" });
    let sees = false;
    dialog("Use another engine", [h("p", { class: "soft" }, "For programs with an OpenAI compatible address. Your chats are sent to this address."), field("Name", name), field("Address", url), field("Model", model), field("Key", secret), h("div", { class: "row" }, h("span", { class: "grow" }, "This model understands images"), toggle(false, value => { sees = value; return true; }, "Images"))], [{ name: "Cancel", kind: "plain" }, { name: "Add", kind: "main", run: async () => await run("model.external", { name: name.value, url: url.value, model: model.value, key: secret.value, vision: sees }) ? undefined : false }]);
  }
  const search = foundModels(nearby);
  draw(); jobs(); advice(tips); search();
  const stops = [onlineSection(cloud), on("models", draw), on("settings", draw), on("job", event => { jobs(); if (event.job.state !== "running" || !drawn.has(event.job.key)) { event.job.state === "running" ? drawn.add(event.job.key) : drawn.delete(event.job.key); draw(); } })];
  return () => stops.forEach(stop => stop());
}

export function setupView(root) {
  const card = h("div", { class: "setup-card" });
  root.append(h("div", { class: "page setup" }, card));
  const stops = [];
  let chosen = null;
  const steps = (place) => h("div", { class: "setup-dots", "aria-hidden": "true" }, [0, 1, 2].map(item => h("i", { class: item <= place ? "on" : "" })));

  async function scan() {
    const lines = h("div", { class: "scan" });
    fill(card, steps(0), h("h1", {}, "Welcome to ATLAS"), h("p", { class: "soft" }, "Your bots live on this computer. No account and no cloud. First, a look at your hardware."), lines);
    const now = await api("hardware");
    const list = [["hardware", now.cpu, `${now.cores} cores, ${now.threads} threads`], ["models", memory(now.memory.total), "memory"], ...(now.gpus.length ? now.gpus.map(gpu => ["image", gpu.name, `${memory(gpu.total)} graphics memory`]) : [["image", "No graphics card found", "the processor does the work"]]), ["folder", bytes(now.disk.free), "free disk space"]];
    for (const [mark, name, about] of list) { await new Promise(done => setTimeout(done, 260)); lines.append(h("div", { class: "row" }, icon(mark), h("b", {}, name), h("span", { class: "soft" }, about), h("span", { class: "right good" }, icon("check")))); }
    const nearby = h("div", { class: "stack" }), tips = h("div", {}), ready = S.models.find(item => item.id === S.settings.default_model);
    card.append(nearby, h("h2", { style: "margin-top:12px" }, "Models that suit it"), tips, h("div", { class: "row wrap" }, button("Search for another model", { icon: "search", kind: "plain", click: browse }), h("span", { class: "grow" }), button(ready ? `Continue with ${ready.name}` : "Skip", { kind: ready ? "" : "plain", click: profile })));
    foundModels(nearby, model => { chosen ||= model.id; profile(); })();
    advice(tips);
  }
  function browse() {
    fill(card, steps(0), h("div", { class: "row" }, iconButton("back", "Back", scan), h("h1", {}, "All models")), h("p", { class: "soft" }, "Type a name, paste a link from Hugging Face or scroll."), finder(), h("div", { class: "row" }, h("span", { class: "grow" }), button("Skip", { kind: "plain", click: profile })));
  }
  function profile() {
    const name = h("input", { type: "text", placeholder: "Optional", value: S.settings.user_name || "", maxlength: 60 }), who = h("input", { type: "text", value: S.bots.length ? "" : "Fred", maxlength: 40 }), about = h("textarea", { rows: 2, placeholder: "Helps me with everyday things" });
    let preset = "balanced", starter = "";
    const rules = h("div", {}), showRules = () => fill(rules, presetField(preset, value => { preset = value; }));
    showRules();
    const ready = starterField(item => { const before = S.starters.find(other => other.id === starter); if (!who.value.trim() || who.value === "Fred" || who.value === before?.name) who.value = item.name || "Fred"; if (!about.value.trim() || about.value === before?.about) about.value = item.id ? item.about : ""; starter = item.id; preset = item.preset; showRules(); });
    const progress = h("div", {});
    const show = () => fill(progress, [...S.jobs.values()].filter(job => job.key.startsWith("model") || job.key === "engine").map(jobBar));
    show();
    stops.push(on("job", show));
    fill(card, steps(1), h("h1", {}, "Your first bot"), progress, field("Your name", name, "Stays on this computer. Your bots use it to talk to you."), !S.bots.length && [ready, field("Name of the bot", who), field("What is it for?", about, "Optional"), rules, h("small", { class: "faint" }, "You can change this later in the profile of the bot.")], h("div", { class: "row" }, h("span", { class: "grow" }), button("Start", { kind: "main", click: async () => {
      if (await set({ user_name: name.value.trim(), setup_done: true }) === undefined) return;
      if (!S.bots.length) { const made = await run("bot.create", { name: who.value, bio: about.value, preset, starter }); if (!made) return; if (!S.bots.some(item => item.id === made.id)) S.bots.push(made); return go(`/new/${made.id}`); }
      go("/chat");
    } })));
    name.focus();
  }
  stops.push(on("job", event => { if (event.job.key.startsWith("model") && event.job.state === "running" && !chosen) { chosen = event.job.key; profile(); } }));
  scan().catch(error => toast(error.message, "error"));
  return () => stops.forEach(stop => stop());
}
