import { S, on, api, run, h, fill, icon, button, iconButton, face, toast, dialog, menu, bot, go, rgb, bytes } from "./core.js";
import { placeLine } from "./place.js";

const VERTEX = "attribute vec2 p;varying vec2 v;void main(){v=p;gl_Position=vec4(p,0.,1.);}";
const FRAGMENT = `precision highp float;varying vec2 v;uniform float t,level,mood;uniform vec3 accent,ink;uniform vec2 shape;
float hash(vec3 p){p=fract(p*.3183099+.1);p*=17.;return fract(p.x*p.y*p.z*(p.x+p.y+p.z));}
float noise(vec3 x){vec3 i=floor(x),f=fract(x);f=f*f*(3.-2.*f);return mix(mix(mix(hash(i),hash(i+vec3(1,0,0)),f.x),mix(hash(i+vec3(0,1,0)),hash(i+vec3(1,1,0)),f.x),f.y),mix(mix(hash(i+vec3(0,0,1)),hash(i+vec3(1,0,1)),f.x),mix(hash(i+vec3(0,1,1)),hash(i+vec3(1,1,1)),f.x),f.y),f.z);}
mat3 turn(float a,float b){float c=cos(a),s=sin(a),d=cos(b),e=sin(b);return mat3(c,0,-s,0,1,0,s,0,c)*mat3(1,0,0,0,d,e,0,-e,d);}
float line(float x,float w){float d=abs(fract(x-.5)-.5);return 1.-smoothstep(w,w+fwidth(x)*1.5+.004,d);}
vec4 layer(vec2 q,float side,float radius,float speed){
 float r=length(q);float a=atan(q.y,q.x);
 float wave=(noise(vec3(cos(a)*1.6,sin(a)*1.6,t*(.5+mood*.5)))-.5)*(.05+level*.32)+(noise(vec3(cos(a)*4.,sin(a)*4.,t*1.6+3.))-.5)*level*.14;
 float R=radius*(1.+wave);if(r>R)return vec4(0.);
 float z=sqrt(max(0.,1.-r*r/(R*R)))*side;vec3 n=vec3(q/R,z);
 vec3 s=turn(t*speed,.42+.1*sin(t*.3))*n;
 float lon=atan(s.z,s.x)/6.28318,lat=asin(clamp(s.y,-1.,1.))/3.14159;
 float grid=max(line(lat*14.,.022),line(lon*24.,.022)*smoothstep(.49,.36,abs(lat)));
 float land=noise(s*2.3+vec3(0.,t*.05,0.))+.5*noise(s*5.+t*.1);
 float coast=1.-smoothstep(.0,.035,abs(land-.78));
 float cell=smoothstep(.62,.95,noise(s*26.))*step(.78,land);
 float rim=pow(1.-abs(z),2.6);
 float scan=.82+.18*sin(gl_FragCoord.y*1.7-t*5.);
 float bright=(grid*.34+coast*.75+cell*.6)*(side>0.?1.:.34)+rim*.95;
 return vec4(bright*scan,rim,land,1.);}
void main(){vec2 q=v*vec2(max(1.,shape.x/shape.y),max(1.,shape.y/shape.x))*1.28;
 float glitch=step(.985,hash(vec3(floor(q.y*26.),floor(t*9.),2.)))*.025*(.4+level*2.);q.x+=glitch;
 vec4 front=layer(q,1.,.72,.24+mood*.42),back=layer(q,-1.,.72,.24+mood*.42);
 float r=length(q);float a=atan(q.y,q.x);
 float ring=0.;for(int i=0;i<3;i++){float k=float(i);float c=cos(.5+k*1.05+t*.07),s=sin(.5+k*1.05+t*.07);vec2 e=vec2(c*q.x+s*q.y,-s*q.x+c*q.y);e.y*=3.1+k*.7;float d=abs(length(e)-(.93+k*.05+level*.07));float w=1.-smoothstep(.003,.012+fwidth(d)*1.4,d);float head=fract(atan(e.y,e.x)/6.28318-t*(.09+k*.05+mood*.1));float hide=r<.72&&e.y>0.?.12:1.;ring+=w*(.13+.87*pow(head,7.))*hide;}
 float halo=smoothstep(1.2,.72,r)*(1.-step(r,.7))*(.05+level*.22);
 float body=front.x+back.x*.7+ring+halo;
 vec3 tone=mix(accent,ink,clamp(front.x*.32+front.y*.12+ring*.2,0.,.62));
 float alpha=clamp(body,0.,1.)+front.w*.07;
 gl_FragColor=vec4(tone*alpha,alpha);}`;

function orb(canvas) {
  let level = 0, wanted = 0, mood = 0, aim = 0, frame = 0, live = true, time = 0, last = performance.now();
  const gl = canvas.getContext("webgl", { alpha: true, premultipliedAlpha: true, antialias: false });
  let paint;
  if (gl && gl.getExtension("OES_standard_derivatives")) {
    const program = gl.createProgram();
    for (const [kind, text] of [[gl.VERTEX_SHADER, VERTEX], [gl.FRAGMENT_SHADER, `#extension GL_OES_standard_derivatives : enable\n${FRAGMENT}`]]) {
      const shader = gl.createShader(kind);
      gl.shaderSource(shader, text);
      gl.compileShader(shader);
      if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) console.error(gl.getShaderInfoLog(shader));
      gl.attachShader(program, shader);
    }
    gl.linkProgram(program);
    if (gl.getProgramParameter(program, gl.LINK_STATUS)) {
      gl.useProgram(program);
      gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
      gl.enableVertexAttribArray(0);
      gl.bindAttribLocation(program, 0, "p");
      gl.vertexAttribPointer(gl.getAttribLocation(program, "p"), 2, gl.FLOAT, false, 0, 0);
      const place = name => gl.getUniformLocation(program, name);
      const spots = Object.fromEntries(["t", "level", "mood", "accent", "ink", "shape"].map(name => [name, place(name)]));
      const tone = rgb("accent").map(value => value / 255), ink = rgb("text").map(value => value / 255);
      paint = () => {
        gl.viewport(0, 0, canvas.width, canvas.height);
        gl.clearColor(0, 0, 0, 0);
        gl.clear(gl.COLOR_BUFFER_BIT);
        gl.uniform1f(spots.t, time); gl.uniform1f(spots.level, level); gl.uniform1f(spots.mood, mood);
        gl.uniform3fv(spots.accent, tone); gl.uniform3fv(spots.ink, ink); gl.uniform2f(spots.shape, canvas.width, canvas.height);
        gl.drawArrays(gl.TRIANGLES, 0, 3);
      };
    }
  }
  if (!paint) {
    const spare = gl ? h("canvas") : canvas;
    if (gl) { spare.className = canvas.className; canvas.replaceWith(spare); canvas = spare; }
    const pen = canvas.getContext("2d"), tone = rgb("accent").join(",");
    paint = () => {
      const size = Math.min(canvas.width, canvas.height), radius = size * 0.28 * (1 + level * 0.18);
      pen.setTransform(1, 0, 0, 1, canvas.width / 2, canvas.height / 2);
      pen.clearRect(-canvas.width, -canvas.height, canvas.width * 2, canvas.height * 2);
      pen.lineWidth = Math.max(1, size / 420);
      for (let line = 0; line < 12; line++) {
        const angle = time * (0.24 + mood * 0.4) + line * Math.PI / 12;
        pen.strokeStyle = `rgba(${tone},${0.25 + 0.4 * Math.abs(Math.sin(angle))})`;
        pen.beginPath(); pen.ellipse(0, 0, Math.abs(Math.cos(angle)) * radius, radius, 0.35, 0, 7); pen.stroke();
        const high = (line / 11 - 0.5) * 1.9;
        pen.beginPath(); pen.ellipse(0, high * radius, Math.sqrt(Math.max(0, 1 - high * high)) * radius, Math.sqrt(Math.max(0, 1 - high * high)) * radius * 0.3, 0.35, 0, 7); pen.stroke();
      }
      pen.strokeStyle = `rgba(${tone},.8)`;
      pen.beginPath(); pen.arc(0, 0, radius, 0, 7); pen.stroke();
      const spin = time * (0.8 + mood);
      pen.beginPath(); pen.ellipse(0, 0, radius * 1.4, radius * 0.45, 0.5, spin, spin + 2); pen.stroke();
    };
  }
  const still = document.documentElement.classList.contains("still");
  const draw = now => {
    if (!live) return;
    const past = Math.min(0.05, (now - last) / 1000);
    last = now;
    level += (wanted - level) * Math.min(1, past * 14);
    mood += (aim - mood) * Math.min(1, past * 3);
    time += past * (still ? 0.25 : 1);
    const scale = Math.min(devicePixelRatio || 1, 1.5), wide = Math.round(canvas.clientWidth * scale), high = Math.round(canvas.clientHeight * scale);
    if (wide && (canvas.width !== wide || canvas.height !== high)) { canvas.width = wide; canvas.height = high; }
    if (wide) paint();
    frame = requestAnimationFrame(draw);
  };
  frame = requestAnimationFrame(draw);
  return {
    level: value => { wanted = Math.min(1, value * 1.3); }, state: name => { aim = { thinking: 1, speaking: 0.45, listening: 0.1 }[name] ?? 0; if (name === "thinking") wanted = 0.12; },
    stop: () => { live = false; cancelAnimationFrame(frame); gl?.getExtension("WEBGL_lose_context")?.loseContext(); },
  };
}

const WORDS = { connecting: "Connecting", listening: "Listening", thinking: "Thinking", speaking: "Speaking", ended: "Call ended" };
let screen = null, rings = new Map();

function showCall(call) {
  const root = document.getElementById("call");
  if (!call || call.state === "ended") {
    if (screen) { screen.stop(); screen = null; root.classList.add("leave"); setTimeout(() => { fill(root); root.className = ""; }, 200); }
    return;
  }
  if (screen) return screen.update(call);
  const who = bot(call.bot_id);
  const canvas = h("canvas", { class: "orb" });
  const state = h("p", { class: "call-state" }), time = h("span", { class: "num small faint" }), heard = h("p", { class: "call-heard soft" }), said = h("p", { class: "call-said" });
  const mute = iconButton("mic", "Mute", () => run("call.mute", { on: !call.muted }), "round");
  const size = iconButton("side", "Make small", () => { root.classList.toggle("tiny"); size.title = root.classList.contains("tiny") ? "Make large" : "Make small"; });
  root.className = "open";
  fill(root, h("div", { class: "call-top row" }, face(who, 32), h("b", {}, who?.name), call.place !== "ATLAS" && h("span", { class: "tag" }, call.place), time, h("span", { class: "grow" }), size), canvas, h("div", { class: "call-words" }, state, heard, said),
    h("div", { class: "call-acts row" }, mute, h("button", { type: "button", class: "hang", onclick: () => run("call.end"), title: "Hang up", "aria-label": "Hang up" }, icon("phone")), iconButton("chat", "Show the chat", () => { root.classList.add("tiny"); go(`/chat/${call.chat_id}`); }, "round")));
  const sight = placeLine(call.chat_id);
  const wire = h("div", { class: "call-wire" });
  state.after(sight.node, wire);
  let wired = "";
  const connect = () => {
    const now = call.wires, key = JSON.stringify(now ?? null);
    if (key === wired) return;
    wired = key;
    if (!now) return fill(wire);
    const both = now.microphone.filter(app => now.speaker.includes(app));
    const plugs = (now.plug === false ? [] : now.free).map(app => button(`Connect ${app}`, { icon: "link", kind: "tiny", click: () => run("call.plug", { app }) }));
    if (both.length && !now.free.some(app => both.includes(app))) return fill(wire, h("p", { class: "small good row" }, icon("check"), `Connected with ${both.join(", ")}`));
    const words = now.microphone.length ? `${now.microphone[0]} hears the bot, but the bot does not hear ${now.microphone[0]} yet.` : now.speaker.length ? `The bot hears ${now.speaker[0]}, but ${now.speaker[0]} does not hear the bot yet.` : now.free.length ? now.plug === false ? `Choose ATLAS call microphone and ATLAS call speaker in the sound settings of ${now.free[0]}.` : "Which app is the call in?" : "Start or accept the call in the other app. It then appears here.";
    fill(wire, h("p", { class: "small soft" }, words), plugs.length > 0 && h("div", { class: "row wrap" }, plugs), !plugs.length && (now.microphone.length || now.speaker.length) > 0 && h("p", { class: "small faint" }, "Choose ATLAS call microphone and ATLAS call speaker in its sound settings."));
  };
  const ball = orb(canvas);
  let text = "";
  const tick = setInterval(() => { const past = Math.floor(Date.now() / 1000 - call.started); time.textContent = `${Math.floor(past / 60)}:${String(past % 60).padStart(2, "0")}`; }, 500);
  const stops = [
    on("level", event => ball.level(event.level)),
    on("heard", event => { if (event.chat_id !== call.chat_id) return; heard.textContent = event.text; text = ""; said.textContent = ""; }),
    on("delta", event => { if (event.chat_id !== call.chat_id || !event.text) return; text += event.text; said.textContent = text.slice(-240); }),
    on("message", event => { if (event.chat_id === call.chat_id && event.message.role === "assistant" && event.message.content && !text) said.textContent = event.message.content.slice(0, 240); }),
    on("run", event => { if (event.chat_id !== call.chat_id) return; if (event.state === "tool") state.textContent = event.label; if (event.state === "thinking") text = ""; }),
    ...sight.stops,
  ];
  screen = {
    update(next) {
      call = next;
      state.textContent = WORDS[call.state] || call.state;
      root.dataset.state = call.state;
      ball.state(call.state);
      fill(mute, icon(call.muted ? "micoff" : "mic"));
      mute.classList.toggle("on", call.muted);
      connect();
    },
    stop() { clearInterval(tick); stops.forEach(stop => stop()); ball.stop(); },
  };
  screen.update(call);
}

export async function needVoice() {
  const status = await api("voice.status").catch(() => null);
  if (!status || status.ready) return !!status;
  if (S.jobs.get("voice")?.state === "running") { toast("The voice pack is still being downloaded"); return false; }
  dialog("Voice pack needed", [h("p", { class: "soft" }, `Speaking and listening work completely on your computer. This needs a one-time download of ${bytes(status.size)}.`)], [{ name: "Not now", kind: "plain" }, { name: "Download", kind: "main", run: () => run("voice.install", {}, "The voice pack is being downloaded") }]);
  return false;
}

export function callMenu(anchor, go) {
  if (!S.settings.call_bridge) return go(false);
  menu(anchor, [{ name: "Call here", about: "With your microphone and speakers", icon: "phone", run: () => go(false) }, { name: "Use in another app", about: "Discord, Telegram, Zoom, a game or any other", icon: "link", run: () => go(true) }]);
}

export async function startCall(chat_id, elsewhere = false) {
  if (!S.models.length) { toast("Download a model first"); return go("/models"); }
  if (!await needVoice()) return;
  const call = await run("call.start", { chat_id, elsewhere });
  if (call) showCall(call);
}

function ring(item) {
  const who = bot(item.bot_id);
  const answer = accept => { run("call.answer", { id: item.id, accept }); rings.get(item.id)?.remove(); rings.delete(item.id); };
  const node = h("div", { class: "ring", role: "alertdialog", "aria-label": `${item.bot} is calling` }, h("span", { class: "ring-face" }, face(who, 52)), h("div", { class: "grow" }, h("b", {}, `${item.bot} is calling`), h("p", { class: "small soft" }, item.reason.slice(0, 140))), h("button", { type: "button", class: "hang small-hang", onclick: () => answer(false), title: "Decline", "aria-label": "Decline" }, icon("phone")), h("button", { type: "button", class: "take", onclick: () => answer(true), title: "Answer", "aria-label": "Answer" }, icon("phone")));
  rings.set(item.id, node);
  document.body.append(node);
}

let open = null;

function stillOpen({ app, own }) {
  open?.close();
  open = app ? dialog(`The call in ${app} is still open`, h("p", { class: "soft" }, own ? `The bot has hung up. ${app} hears nothing now, and your own microphone stays off there. Hang up in ${app}, or go on talking yourself.` : `The bot has hung up. Hang up in ${app} too.`), [own && { name: "Talk myself", kind: "plain", run: () => run("bridge.back") }, { name: "Close", kind: "main" }].filter(Boolean)) : null;
}

export function watchCalls() {
  on("held", stillOpen);
  on("call", event => showCall(event.call));
  on("ring", event => ring(event.ring));
  on("ring_end", event => { rings.get(event.id)?.remove(); rings.delete(event.id); });
  on("fresh", () => { showCall(S.call); (S.rings || []).filter(item => !rings.has(item.id)).forEach(ring); });
}
