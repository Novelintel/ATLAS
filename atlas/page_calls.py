import json
import re
import time

from . import sound
from .browser import BrowserError
from .engine import engine
from .log import background, log
from .sound import Bridge, VoiceError
from .voice import voice

ACCEPT = r"^(incoming )?(accept|answer|pick up|take call|annehmen|anruf annehmen|entgegennehmen|beantworten|aceptar|contestar|responder|accepter|répondre|décrocher|accetta|rispondi|aceitar|atender|aannemen|beantwoorden|opnemen|odbierz|akceptuj|kabul et|yanıtla|svara|acceptera|besvar|принять|ответить|接听|接受|応答|수락|응답)\b|\b(accept|answer)[ _-]?(call|audio|voice|button|btn)?$"
DECLINE = r"^(decline|reject|deny|ignore|dismiss|refuse|ablehnen|anruf ablehnen|ignorieren|rechazar|ignorar|refuser|ignorer|rifiuta|ignora|recusar|rejeitar|weigeren|afwijzen|negeren|odrzuć|reddet|avvisa|afvis|отклонить|拒绝|拒绝接听|拒否|거절)\b|\b(decline|reject|deny)[ _-]?(call|audio|voice|button|btn)?$"
CALL = r"\b(voice|audio|phone|start|make)\b.*\bcall\b|^call\b(?!s)|^(anrufen|sprachanruf|audioanruf|anruf starten|llamar|llamada de voz|llamada|appeler|appel vocal|appel audio|chiama|chiamata vocale|ligar|chamada de voz|bellen|spraakoproep|zadzwoń|sesli arama|ring upp|позвонить|语音通话|音声通話|음성 통화)\b|\b(audio|voice)[_-]?call\b"
JOIN = r"^(join|join now|join call|jetzt teilnehmen|teilnehmen|beitreten|unirse|unirse ahora|rejoindre|participer|partecipa|entrar|deelnemen|continue|weiter|voice|audio|voice call|audio call|sprachanruf)$"
HANG = r"\b(hang ?up|end call|leave( call)?|disconnect|call_end|end-call)\b|^(end|auflegen|anruf beenden|beenden|verlassen|colgar|finalizar llamada|salir|raccrocher|terminer|quitter|riattacca|termina|chiudi chiamata|desligar|encerrar|ophangen|beëindigen|rozłącz|zakończ|kapat|lägg på|завершить|挂断|通話終了|종료)\b"
AVOID = r"video|camera|kamera|vídeo|vidéo|missed|verpasst|perdida|manqué|persa|ended|beendet|history|verlauf|link"

PATIENCE = 55

FINDER = r"""
  const shown = e => { const b = e.getBoundingClientRect(); return b.width > 5 && b.height > 5 && b.bottom > 0 && b.right > 0 && b.top < innerHeight && b.left < innerWidth && getComputedStyle(e).visibility !== 'hidden'; };
  const press = e => e.closest('button,a,[role=button],[role=menuitem]') || (e.parentElement?.querySelectorAll('button,[role=button]').length === 1 ? e.parentElement.querySelector('button,[role=button]') : e);
  const names = e => { const own = e.childElementCount && !e.matches('button,[role=button],[role=menuitem]') ? '' : e.textContent; return [e.ariaLabel, e.title, e.dataset?.icon, e.dataset?.testid, own, e.matches('button,[role=button]') ? [...e.classList].find(name => /accept|answer|decline|reject|hang/i.test(name)) : ''].filter(text => text && text.length < 60).map(text => text.trim()); };
  const every = [...document.querySelectorAll('*')].filter(e => !['SCRIPT', 'STYLE', 'HEAD', 'TITLE', 'META', 'LINK'].includes(e.tagName)).map(e => [e, names(e)]).filter(pair => pair[1].length);
  const match = (words, avoid) => every.filter(([e, texts]) => texts.some(text => words.test(text)) && !(avoid && texts.some(text => avoid.test(text))) && shown(e));
  const spot = e => { const b = press(e).getBoundingClientRect(); return {x: Math.round(b.left + b.width / 2), y: Math.round(b.top + b.height / 2)}; };
"""
RING = "(() => {" + FINDER + r"""
  const no = match(DECLINE), yes = match(ACCEPT, AVOID);
  for (const [good, texts] of yes) for (const [bad] of no) {
    if (press(good) === press(bad)) continue;
    let box = good;
    while (box && !box.contains(bad)) box = box.parentElement;
    if (!box || box.querySelector('textarea,[contenteditable=true]')) continue;
    for (let step = 0; step < 5 && box.parentElement && box.parentElement !== document.body && !box.parentElement.querySelector('textarea,[contenteditable=true]') && box.innerText.length < 200; step++) box = box.parentElement;
    return JSON.stringify({...spot(good), who: box.innerText.slice(0, 600), title: document.title.slice(0, 120)});
  }
  return null;
})()"""
PRESS = "(() => {" + FINDER + r"""
  const rate = ([e, texts]) => (texts.some(text => /voice|audio|sprach|voz|vocal|spraak/i.test(text)) ? 2 : 0) + (press(e).matches('button,[role=button],[role=menuitem]') ? 2 : 0) + (e.getBoundingClientRect().top < innerHeight * 0.4 ? 1 : 0);
  const found = match(WORDS, AVOID).filter(([e, texts]) => !DONE.includes(texts[0])).sort((a, b) => rate(b) - rate(a))[0];
  return found ? JSON.stringify({...spot(found[0]), name: found[1][0]}) : null;
})()"""
CLOCK = r"""JSON.stringify([...document.querySelectorAll('*')].filter(e => !e.childElementCount && /^\d{1,2}:\d\d(:\d\d)?$/.test(e.textContent.trim()) && e.getBoundingClientRect().width).map(e => e.textContent.trim()).slice(0, 40))"""
TALK = "(() => {" + FINDER + r"""
  const name = NAME.toLowerCase();
  const found = every.filter(([e, texts]) => texts.some(text => text.toLowerCase() === name) && shown(e)).map(pair => pair[0]).at(-1);
  if (!found) return null;
  const b = found.getBoundingClientRect();
  return JSON.stringify({x: Math.round(b.left + b.width / 2), y: Math.round(b.top + b.height / 2)});
})()"""


def fit(code, **values):
    words = {"ACCEPT": ACCEPT, "DECLINE": DECLINE, "AVOID": AVOID, **{key: value for key, value in values.items() if key == "WORDS"}}
    parts = {key: f"new RegExp({json.dumps(value)}, 'i')" for key, value in words.items()} | {key: json.dumps(value) for key, value in values.items() if key != "WORDS"}
    return re.sub(r"\b(?:" + "|".join(parts) + r")\b", lambda found: parts[found[0]], code)


def same(name, text):
    name, text = (re.sub(r"\s+", " ", value).strip().lower() for value in (name, text))
    return bool(name) and bool(re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", text))


class PageCalls:
    def __init__(self, channel):
        self.channel = channel
        self.busy = False
        self.told = self.rest = 0

    def see(self, page, code, **values):
        found = page.driver.run(fit(code, **values))
        return json.loads(found) if found else None

    def tap(self, page, spot):
        page.driver.click(spot["x"], spot["y"])

    def watch(self):
        from .browser import browsers
        from .call import calls
        from .channels import page_lock
        bot = self.channel.bot_id
        if self.busy or calls.current and calls.current.live or not browsers.running(bot) or browsers.audio.get(bot) != Bridge.ENV:
            return
        lock = page_lock(bot)
        if not lock.acquire(blocking=False):
            return
        try:
            page = browsers.get(bot)
            if not self.channel.here(page):
                return
            found = self.see(page, RING)
        except (BrowserError, OSError, ValueError):
            return
        finally:
            lock.release()
        if not found:
            return
        if not same(self.channel.owner().get("caller") or "", f"{found['who']}\n{found['title']}"):
            if time.time() - self.told > 60:
                self.told = time.time()
                log("calls", "a call from somebody else was not answered")
            return
        self.busy = True
        background(self.guard, self.pick, page, name="page-call")

    def guard(self, work, *values):
        try:
            return work(*values)
        except (BrowserError, VoiceError, OSError, ValueError) as error:
            log("calls", f"{self.channel.item['name']}: {error}")
        finally:
            self.rest = time.time() + 40
            self.busy = False

    def warm(self):
        from .agent import model_for
        from .store import settings, store
        bot = store.get("bots", self.channel.bot_id)
        engine.warm(model_for(bot, self.channel.chat()))
        voice.warm(bot.get("voice") or settings.get("voice"), float(settings.get("call_wait") or 0.55))

    def pick(self, page):
        from .call import calls, lines
        from .channels import page_lock
        voice.check()
        device = lines.device()
        background(self.warm, name="call-warm")
        with page_lock(self.channel.bot_id):
            self.home = self.room = page.driver.tab
            page.driver.allow(self.channel.item["url"])
            found = self.see(page, RING)
            if not found:
                return
            self.tap(page, found)
            if not self.connected(page):
                self.settle(page)
                page.keep = None
                self.back(page)
                raise VoiceError("the call was accepted but no sound arrived")
            self.settle(page)
        calls.start(self.channel.chat()["id"], "Hello!", device, lambda: self.leave(page), self.channel.item["name"], quiet=240)
        self.follow(page, calls.current)

    def connected(self, page, seconds=20):
        limit, tried, done = time.time() + seconds, time.time() + 3, []
        while time.time() < limit:
            time.sleep(0.5)
            if sound.used("atlas_mic"):
                return True
            if time.time() > tried and len(done) < 3:
                tried = time.time() + 3
                page.driver.newest()
                step = self.see(page, PRESS, WORDS=JOIN, DONE=done)
                if step:
                    done.append(step["name"])
                    self.tap(page, step)
        return False

    def follow(self, page, call):
        gone, limit, before, moves = 0, time.time() + PATIENCE, None, 0
        while call.live:
            time.sleep(1.2)
            gone = 0 if sound.used("atlas_mic") else gone + 1
            if gone > 2:
                call.finish()
            elif call.hold and call.live:
                try:
                    now = self.see(page, CLOCK)
                except (BrowserError, OSError, ValueError):
                    now = before
                moves = moves + 1 if before is not None and now != before and len(now) == len(before) else 0
                before = now
                if moves > 1:
                    call.greet()
                elif time.time() > limit:
                    call.finish()
        return call.hold

    def settle(self, page):
        page.driver.newest()
        self.room = page.keep = page.driver.tab

    def leave(self, page):
        from .channels import page_lock
        with page_lock(self.channel.bot_id):
            page.keep = None
            try:
                if sound.used("atlas_mic") and page.driver.turn(self.room):
                    found = self.see(page, PRESS, WORDS=HANG, DONE=[])
                    if found:
                        self.tap(page, found)
                        time.sleep(2)
                    if sound.used("atlas_mic"):
                        page.driver.run("void setTimeout(() => location.reload(), 50)")
                        time.sleep(3)
                self.back(page)
            except (BrowserError, OSError, ValueError) as error:
                log("calls", f"hang up: {error}")

    def back(self, page):
        if self.room != self.home and page.driver.turn(self.room):
            page.driver.run("void setTimeout(() => window.close(), 50)")
            time.sleep(1)
        page.driver.turn(self.home)

    def open_talk(self, page):
        name = self.channel.owner().get("caller")
        found = name and self.see(page, TALK, NAME=name)
        if found:
            self.tap(page, found)
            time.sleep(2)
        return bool(found)

    def dial(self, chat_id, reason, cancel):
        from .call import calls, lines
        from .channels import page_lock
        if calls.current and calls.current.live:
            return "Your user is on another call"
        if self.busy:
            return "A call is just starting"
        if lines.held:
            return lines.taken()
        self.busy, bridge, started = True, None, False
        try:
            bridge = lines.take()
            page = self.channel.page(Bridge.ENV)
            with page_lock(self.channel.bot_id):
                self.home = self.room = page.driver.tab
                page.driver.allow(self.channel.item["url"])
                found = self.see(page, PRESS, WORDS=CALL, DONE=[]) or self.open_talk(page) and self.see(page, PRESS, WORDS=CALL, DONE=[])
                if found:
                    cancel.check()
                    self.tap(page, found)
                if not found or not self.connected(page):
                    self.settle(page)
                    page.keep = None
                    self.back(page)
                    self.channel.deliver(reason)
                    return "The call did not start, because " + ("the page did not open a microphone" if found else "no call button was found on the page") + ". You sent the text as a message instead"
                self.settle(page)
            calls.start(chat_id, reason, bridge, lambda: self.leave(page), self.channel.item["name"], quiet=240, hold=True)
            started = True
            background(self.guard, self.await_answer, page, calls.current, reason, name="page-call")
            return "It is ringing. When your user picks up, the conversation runs by itself and starts with your reason. If they do not pick up, they get it as a message"
        finally:
            if not started:
                if bridge:
                    bridge.close()
                self.rest = time.time() + 40
                self.busy = False

    def await_answer(self, page, call, reason):
        if self.follow(page, call):
            self.channel.deliver(f"I tried to call you. {reason}")
