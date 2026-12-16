/* OpenDive HUD v4 (Frosted): a frosted capsule (level meter + a one-line caption) and, only when one is needed, a compact
   confirmation card above it. Driven only by engine events. The computer is the stage: what an action does
   is seen in the app it acts on (and as a ring at its target, ring.js), not listed here.

     window.fastcu.onEvent(e)     the engine (or the demo player) calls this for every event (fastcu/ui/events.py)
     window.fastcu.send(cmd)      the page's only way out: one command dict, through the bridge:
                                    WKWebView: window.webkit.messageHandlers.fastcu.postMessage(cmd)
                                    otherwise: window.fastcu.bridge(cmd) if set (the demo), else dropped
     window.fastcu.listen(fn)     other parts of the page (the ring) get every event too
     window.fastcu.tick(ms)       time, for the few delayed things (lingering, clearing); real time by default,
                                  the demo drives it with a virtual clock (fastcu.useVirtualClock())
     window.fastcu.typeInput()    the Mac shell (type shortcut, menu): turn the caption into the text field

   No network requests, no external code. Nothing here confirms anything on its own: a confirmation is answered
   only by the person (button, Return, Escape) and the card has no timer. */
(function () {
  "use strict";
  var fastcu = (window.fastcu = window.fastcu || {});
  var V = 1;

  // ------------------------------------------------------------------ time
  var tasks = [];
  var nowMs = 0;
  var timer = null;
  fastcu.now = function () { return nowMs; };
  fastcu.later = function (ms, fn) { var t = { at: nowMs + ms, fn: fn }; tasks.push(t); return t; };
  fastcu.cancel = function (t) { if (t) t.fn = null; };
  fastcu.tick = function (ms) {             // each due task runs at its own time: what it schedules follows from there
    for (var guard = 0; guard < 1000; guard++) {
      var due = null, k = -1;
      for (var i = 0; i < tasks.length; i++) {
        if (tasks[i].at <= ms && (due === null || tasks[i].at < due.at)) { due = tasks[i]; k = i; }
      }
      if (!due) break;
      tasks.splice(k, 1);
      if (due.at > nowMs) nowMs = due.at;
      if (due.fn) due.fn();
    }
    if (ms > nowMs) nowMs = ms;
  };
  function realClock() {
    var t0 = performance.now() - nowMs;
    timer = setInterval(function () { fastcu.tick(performance.now() - t0); }, 30);
  }
  fastcu.useVirtualClock = function () { if (timer) clearInterval(timer); timer = null; };

  // ------------------------------------------------------------------ bridge
  var listeners = [];
  fastcu.listen = function (fn) { listeners.push(fn); };
  fastcu.send = function (cmd) {
    var c = Object.assign({ v: V }, cmd);
    try {
      if (window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.fastcu) {
        window.webkit.messageHandlers.fastcu.postMessage(c);
      } else if (typeof fastcu.bridge === "function") {
        fastcu.bridge(c);
      }
    } catch (err) { /* the bridge is gone: nothing else to do */ }
    return c;
  };
  fastcu.onEvent = function (e) {
    if (typeof e === "string") e = JSON.parse(e);
    if (!e || e.v !== V || !e.type) return;
    if (hud) hud.handle(e);
    for (var i = 0; i < listeners.length; i++) {
      try { listeners[i](e); } catch (err) { if (window.console) console.error(err); }
    }
  };

  // ------------------------------------------------------------------ helpers
  function el(tag, cls, html) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (html !== undefined) n.innerHTML = html;
    return n;
  }
  function text(tag, cls, s) { var n = el(tag, cls); n.textContent = s; return n; }
  // an address, a URL or a path keeps its case ("sam@example.com" is not "Sam@example.com")
  function cap(s) { return s && !/[@/]|^[a-z0-9-]+\.[a-z]{2,}\b/.test(s) ? s.charAt(0).toUpperCase() + s.slice(1) : s; }
  function lower(s) { return s && /^[A-Z][a-z]/.test(s) ? s.charAt(0).toLowerCase() + s.slice(1) : s; }
  function brief(s) { var i = s.lastIndexOf(" › "); return i >= 0 ? s.slice(i + 3) : lower(s); }   // "Choose Finder › Empty Trash…"
  function clip(s, n) { s = String(s || ""); return s.length <= n ? s : s.slice(0, n - 1).replace(/\s+$/, "") + "…"; }
  var MSG_MS = 3000, MSG_MIN_MS = 1400, MSG_BEAT_MS = 1400, HIDE_MS = 260, CAPTION_HOLD_MS = 1600;
  var LOCAL_NOTE = "Needs the online agent. Local only is on.";
  var AGENT_END = { done: "Done", shown: "Shown, nothing done", stopped: "Stopped", declined: "Cancelled",
                    limit: "Stopped at the limit", refused: "The model declined", max_tokens: "Answer cut off",
                    failed: "Couldn’t finish" };

  // ------------------------------------------------------------------ the HUD
  function HUD(mount) {
    this.mount = mount;
    this.mode = "act";
    this.voice = true;                     // hello.voice === false: typed input only
    this.state = "idle";
    this.shownState = "idle";
    this.words = [];
    this.actions = {};
    this.card = null;
    this.inCommand = false;
    this.lastEsc = -1e9;
    this.msg = null;                       // the one-line message that has the caption's place now
    this.queue = [];                       // messages waiting for it
    this.sticky = null;                    // the online agent's current step (stays until the agent is done)
    this.agent = null;
    this.typeMode = false;
    this.shown = false;                    // on screen (the shell hides its panel when false)
    this.seen = {};                        // error messages already shown (the shell repeats its notices)
    this.build();
  }

  HUD.prototype.build = function () {
    var root = el("div", "fc-hud");
    root.setAttribute("role", "group");
    root.setAttribute("aria-label", "OpenDive");
    root.setAttribute("data-visible", "false");
    root.innerHTML =
      '<div class="fc-card-wrap"><div class="fc-card fc-surface" role="alertdialog" aria-modal="false"></div></div>' +
      '<div class="fc-cap fc-surface" data-state="idle" data-line="caption">' +
      '  <div class="fc-orb" aria-hidden="true"><i></i><i></i><i></i><i></i></div>' +
      '  <div class="fc-line"><div class="fc-words"></div><div class="fc-ph"></div><div class="fc-msg"></div>' +
      '    <input class="fc-input" type="text" spellcheck="false" autocomplete="off" autocapitalize="off" ' +
      '       aria-label="Type a command" placeholder="Type a command" tabindex="-1"></div>' +
      '  <span class="fc-tag" hidden></span>' +
      '  <button class="fc-stop" type="button" title="Stop" aria-label="Stop"><i></i></button>' +
      '  <div class="fc-sr" aria-live="polite"></div>' +
      '</div>';
    this.mount.appendChild(root);
    var q = function (s) { return root.querySelector(s); };
    this.root = root;
    this.cap = q(".fc-cap");
    this.orb = q(".fc-orb");
    this.line = q(".fc-line");
    this.wordsEl = q(".fc-words");
    this.phEl = q(".fc-ph");
    this.msgEl = q(".fc-msg");
    this.input = q(".fc-input");
    this.tagEl = q(".fc-tag");
    this.stopBtn = q(".fc-stop");
    this.live = q(".fc-sr");
    this.cardWrap = q(".fc-card-wrap");
    this.cardEl = q(".fc-card");
    var self = this;
    this.stopBtn.addEventListener("click", function (ev) { ev.stopPropagation(); fastcu.send({ cmd: "stop" }); });
    this.cap.addEventListener("click", function (ev) {
      if (ev.target.closest(".fc-stop")) return;
      self.enterType();
    });
    this.input.addEventListener("keydown", function (ev) { self.onInputKey(ev); });
    // the Mac shell lets its panel be the key window only while it needs the keyboard (this field, the card)
    this.input.addEventListener("focus", function () { self.reportFocus(true); });
    this.input.addEventListener("blur", function () { self.reportFocus(false); if (self.voice) self.leaveType(); });
    document.addEventListener("keydown", function (ev) { self.onKey(ev); });
    this.sync();
    if (window.ResizeObserver) {
      new ResizeObserver(function () { self.reportLayout(); }).observe(root);
    }
  };

  // -- for the Mac shell: the size and rounded shapes of what is drawn, and whether anything is on screen
  HUD.prototype.reportLayout = function () {
    if (!document.documentElement.classList.contains("fc-native")) return;
    var root = this.root, surfaces = [];
    var parts = [this.cap, this.cardWrap.classList.contains("open") ? this.cardEl : null];
    parts.forEach(function (n) {             // layout boxes (offset*), not the boxes of a transition in flight
      if (!n || n.offsetHeight <= 1) return;
      var rad = Math.min(parseFloat(getComputedStyle(n).borderTopLeftRadius) || 0, n.offsetHeight / 2);   // the glass piece's corner radius
      surfaces.push([n.offsetLeft - root.offsetLeft, n.offsetTop - root.offsetTop, n.offsetWidth, n.offsetHeight, rad]);
    });
    var r = { width: root.offsetWidth, height: root.offsetHeight };
    fastcu.send({ cmd: "layout", width: Math.ceil(r.width), height: Math.ceil(r.height), surfaces: this.shown ? surfaces : [],
                  visible: this.shown });
  };

  HUD.prototype.reportFocus = function (on) {
    if (document.documentElement.classList.contains("fc-native")) fastcu.send({ cmd: "focus", on: on });
  };

  // ------------------------------------------------------------------ typed input (Spotlight-like)
  // The caption becomes a text field; Return sends the whole command (its words, then the end); Escape
  // leaves the field. The words are sent together on purpose: once fastcu starts acting the keyboard goes
  // back to the front app, so a command sent word by word could lose its tail to that app.
  HUD.prototype.enterType = function () {
    if (this.card) return;
    if (!this.typeMode) { this.typeMode = true; this.sync(); }
    if (document.activeElement !== this.input) { try { this.input.focus({ preventScroll: true }); } catch (err) { this.input.focus(); } }
  };

  HUD.prototype.leaveType = function () {
    if (!this.typeMode) return;
    this.typeMode = false;
    this.input.value = "";
    if (document.activeElement === this.input) this.input.blur();
    this.sync();
  };

  HUD.prototype.onInputKey = function (ev) {
    if (ev.key !== "Enter" || ev.isComposing) return;
    ev.preventDefault();
    if (this.card) return;                 // Return answers the card (onKey), never sends a command under it
    var v = this.input.value.trim();
    ev.stopPropagation();
    if (!v) return;
    fastcu.send({ cmd: "word", text: v });
    fastcu.send({ cmd: "end" });
    this.input.value = "";
    if (this.voice) this.leaveType(); else this.input.blur();
  };

  HUD.prototype.onKey = function (ev) {
    if (ev.repeat) return;
    if (ev.key === "Escape") {
      var t = fastcu.now();
      if (this.card) this.answer("no");
      else if (this.typeMode || document.activeElement === this.input) {
        var quiet = !this.voice && !this.inCommand && (this.state === "listening" || this.state === "idle");
        if (this.voice) this.leaveType(); else { this.input.value = ""; this.input.blur(); }
        if (quiet) fastcu.send({ cmd: "listen", on: false });   // typed input only: Escape puts the capsule away
      }
      if (t - this.lastEsc < 500) { fastcu.send({ cmd: "stop" }); this.lastEsc = -1e9; } else this.lastEsc = t;
      ev.preventDefault();
    } else if (ev.key === "Enter" && this.card && this.card.armed) {
      ev.preventDefault();
      this.answer("yes");
    }
  };

  // ------------------------------------------------------------------ events
  HUD.prototype.handle = function (e) {
    var f = this["on_" + e.type];
    if (f) { f.call(this, e); this.sync(); }
  };

  HUD.prototype.on_hello = function (e) {
    this.clearWords();
    this.closeCard();
    this.actions = {};
    this.queue = [];
    this.endMsg(true);
    this.sticky = this.agent = null;
    this.inCommand = false;
    this.mode = e.mode;
    this.voice = e.voice !== false;
    this.seen = {};
    this.helloAt = fastcu.now();
    if (this.typeMode && this.voice) this.leaveType();
  };

  HUD.prototype.on_mode = function (e) {
    if (!e.pending) this.mode = e.mode;
  };

  HUD.prototype.on_state = function (e) {
    var self = this, prev = this.state;
    this.state = e.state;
    fastcu.cancel(this.stateTask);
    if (e.state === "stopped") {
      var busy = this.inCommand || this.card || this.agent || this.msg || /acting|typing|thinking|confirming/.test(prev);
      var typed = this.typingLive;
      this.queue = [];
      this.endMsg(true);
      this.sticky = this.agent = null;
      this.closeCard();
      this.clearWords();
      if (busy) this.message("Stopped", { ms: MSG_MIN_MS, sub: typed ? "what was typed stays" : "" });
      this.showState("stopped");
    } else if (e.state === "thinking") {   // shown only if it lasts: no flicker for quick calls
      this.stateTask = fastcu.later(120, function () { self.thinkingSince = fastcu.now(); self.showState("thinking"); self.sync(); });
    } else if (this.shownState === "thinking" && fastcu.now() - (this.thinkingSince || 0) < 300) {
      this.stateTask = fastcu.later(300 - (fastcu.now() - this.thinkingSince), function () { self.showState(self.state); self.sync(); });
    } else if (e.state === "idle" && this.findMsg("stopped")) {
      /* the stop square stays while the line says "Stopped" */
    } else {
      this.showState(e.state);
    }
    if (e.state === "listening" && !this.voice && !this.typeMode) this.typeMode = true;   // nothing to listen with: the field
    if (e.state === "idle" && this.typeMode && !this.voice) { this.typeMode = false; this.input.value = ""; this.input.blur(); }
  };

  HUD.prototype.showState = function (s) {
    this.shownState = s;
    this.cap.setAttribute("data-state", s);
  };

  HUD.prototype.on_level = function (e) {
    var self = this;
    this.lvl = (this.lvl || 0) * 0.35 + Math.max(0, Math.min(1, e.level)) * 0.65;
    this.orb.style.setProperty("--lvl", this.lvl.toFixed(3));
    this.cap.classList.add("has-level");
    fastcu.cancel(this.levelTask);
    this.levelTask = fastcu.later(700, function () { self.cap.classList.remove("has-level"); self.lvl = 0; });
  };

  HUD.prototype.on_command = function (e) {
    var self = this;
    fastcu.cancel(this.clearTask);
    if (e.phase === "start") {
      this.clearWords();
      this.inCommand = true;
      this.typingLive = false;
    } else {
      this.inCommand = false;
      this.typingLive = false;
      if (e.stopped) { this.clearWords(); return; }
      this.clearTask = fastcu.later(CAPTION_HOLD_MS, function () {
        self.wordsEl.classList.add("fading");
        self.clearTask = fastcu.later(330, function () { self.clearWords(); self.sync(); });
      });
    }
  };

  HUD.prototype.on_word = function (e) {
    // the person is speaking again: the line is theirs. A message that is still up gives way once it has had
    // its minimum time (its second beat, the detail, is dropped; the tooltip keeps it)
    if (this.msg && e.i === 0 && !this.msg.hurried) { this.msg.hurried = true; this.hurryMsg(MSG_MIN_MS); }
    var w = this.words[e.i];
    if (e.revised && w) { w.el.textContent = e.text; w.text = e.text; this.fitLine(); return; }
    w = { i: e.i, text: e.text, el: text("span", "fc-w new", e.text) };
    this.words[e.i] = w;
    this.wordsEl.appendChild(w.el);
    fastcu.later(700, function () { w.el.classList.remove("new"); });
    this.fitLine();
  };

  // the caption is one line: when it is full the row slides left (the left edge fades out)
  HUD.prototype.fitLine = function () {
    var over = Math.max(0, Math.ceil(this.wordsEl.offsetWidth + 8 - this.line.clientWidth));
    this.wordsEl.style.transform = over ? "translateX(" + (-over) + "px)" : "";
    this.line.classList.toggle("overflow", over > 0 && !this.msg && !this.sticky && !this.typeMode);
  };

  HUD.prototype.clearWords = function () {
    fastcu.cancel(this.clearTask);
    this.wordsEl.innerHTML = "";
    this.wordsEl.classList.remove("fading");
    this.wordsEl.style.transform = "";
    this.words = [];
    this.line.classList.remove("overflow");
  };

  HUD.prototype.on_step = function () { };

  HUD.prototype.on_action = function (e) {
    var a = this.actions[e.id], self = this;
    if (a) { a.data = e; return; }
    this.actions[e.id] = { data: e, result: null, typing: false, wouldAsk: false, text: "" };
    var w = e.trigger !== null && e.trigger !== undefined ? this.words[e.trigger] : null;
    if (w) {                               // the word that set it off: a brief accent flash, and that is all
      w.el.classList.add("hit");
      fastcu.later(900, function () { w.el.classList.remove("hit"); });
    }
    this.orb.classList.remove("fire");
    void this.orb.offsetWidth;             // restart the pulse
    this.orb.classList.add("fire");
    fastcu.cancel(this.fireTask);
    this.fireTask = fastcu.later(540, function () { self.orb.classList.remove("fire"); });
    if (this.agent) this.step(e.mode === "show" ? e.would : e.label);
  };

  HUD.prototype.on_timing = function () { };

  HUD.prototype.on_result = function (e) {
    var a = e.action !== null && e.action !== undefined ? this.actions[e.action] : null;
    var d = (a && a.data) || {}, st = e.status;
    if (a) a.result = e;
    if (st === "done" || st === "ignored" || st === "stale") return;   // done: the computer shows it
    if (st === "dry_run") {                // Show me: the ring's label says it when there is a target on screen
      if (this.agent) return;
      var would = a && a.typing && a.text ? "Would type “" + clip(a.text, 60) + "”" : e.label;
      if (a && a.wouldAsk) this.message("Would ask first", { sub: brief(d.label || ""), title: would + " (it would ask first)" });
      else if (!d.rect) this.message(would);
      return;
    }
    if (st === "declined") { this.message("Cancelled", { key: "declined:" + e.action }); return; }
    if (st === "none") { this.message(e.label); return; }
    if (/^Stopped: /.test(e.reason || "")) return;                    // the "Stopped" line says it
    this.message(e.label, { tone: "warn", sub: e.why, title: e.label + (e.reason ? ": " + e.reason : "") });
  };

  HUD.prototype.on_typing = function (e) {
    var a = this.actions[e.action];
    var act = !a || !a.data || a.data.mode === "act";
    if (e.phase === "start") { if (a) a.typing = true; this.typingLive = act && e.live !== "preview"; return; }
    if (e.phase === "update" || e.phase === "commit") { if (a) a.text = e.text; return; }
    if (e.phase === "cancel") {
      this.typingLive = false;
      if (!e.removed || !act) return;
      var m = a && a.result && a.result.status === "declined" ? this.findMsg("declined:" + e.action) : null;
      if (m) { m.sub = "the typed text was removed"; if (m === this.msg) this.renderMsg(); }
      else this.message("Took back the typed text");
    }
  };

  HUD.prototype.on_confirm = function (e) {
    var a = this.actions[e.action];
    if (!e.asked) { if (a) a.wouldAsk = true; return; }   // Show me: it would ask; nothing waits
    this.openCard(e);
  };

  HUD.prototype.on_confirm_result = function (e) {
    if (!this.card || this.card.id !== e.id) return;
    var self = this, b = this.cardEl.querySelector(e.answer === "yes" ? "button.primary" : "button.cancel");
    if (b && !this.card.answered) b.classList.add("pressed");      // answered elsewhere (voice, a replay)
    this.card.answered = true;
    fastcu.later(160, function () { self.closeCard(); self.sync(); });
  };

  HUD.prototype.on_handoff = function (e) {
    if (e.route === "online" || (e.route === undefined && e.connected)) return;   // the agent's events follow
    this.message(e.note || LOCAL_NOTE, { title: (e.note || LOCAL_NOTE) + " “" + e.text + "”" });
  };

  // -- the online agent: the "Online" tag, its current step in the caption's place, one last line
  HUD.prototype.on_agent = function (e) {
    if (e.phase === "start" || !this.agent) {
      this.agent = { mode: e.mode, label: e.label };
      this.step("Looking at the screen");
      this.say("Online: " + (e.label || "online model"));
    }
    if (e.phase === "plan" && e.text) { this.step(e.text); this.say("Plan: " + e.text); }
    if (e.phase === "end") {
      var st = e.status || "failed", ok = st === "done" || st === "shown", halt = st === "stopped" || st === "declined";
      this.agent = this.sticky = null;
      if (st === "stopped" && (this.state === "stopped" || this.findMsg("stopped"))) return;
      this.message(AGENT_END[st] || cap(st), { sub: e.text, tone: ok || halt ? "" : "warn", tag: "online", ms: MSG_MS + 600,
        title: (AGENT_END[st] || st) + (e.text ? ": " + e.text : "") + " (" + e.steps + " steps, " + e.calls +
          " model calls, " + e.input_tokens + " tokens in, " + e.output_tokens + " out)" });
    }
  };

  HUD.prototype.step = function (s) {
    this.sticky = { text: s };
    if (!this.msg) this.renderMsg();
  };

  // Local only / Online hand-off is a menu-bar item. The page only says why a request for online stayed local
  // (the status the engine sends right after hello is not an answer to anything: silent).
  HUD.prototype.on_handoff_mode = function (e) {
    this.route = e;
    if (fastcu.now() - (this.helloAt === undefined ? -1e9 : this.helloAt) < 250) return;
    if (e.mode === "local" && !e.available && e.why) this.message("Staying local", { sub: e.why, key: "route" });
  };

  // one line from the engine that nothing on the computer shows ("I’ll remember Sam’s email")
  HUD.prototype.on_note = function (e) {
    this.message(e.text, { sub: e.sub || "", tone: e.tone === "warn" ? "warn" : "", title: e.text + (e.sub ? ": " + e.sub : "") });
  };

  HUD.prototype.on_error = function (e) {
    var k = e.where + "|" + e.message;
    if (this.seen[k]) return;
    this.seen[k] = true;
    var shell = /^ui:/.test(e.where || "");
    this.message(shell ? e.message : "Something went wrong", { tone: "warn", sub: shell ? "" : e.message, title: e.message, ms: shell ? 5000 : MSG_MS });
  };

  // ------------------------------------------------------------------ the one-line message
  HUD.prototype.message = function (s, opt) {
    opt = opt || {};
    var m = { text: s, sub: opt.sub || "", tone: opt.tone || "", ms: opt.ms || MSG_MS, key: opt.key || (s === "Stopped" ? "stopped" : ""),
              tag: opt.tag || "", title: opt.title || "" };
    this.queue.push(m);
    this.say(s + (m.sub ? ": " + m.sub : ""));
    if (!this.msg) { this.nextMsg(); return; }
    this.hurryMsg(MSG_MIN_MS + (this.msg.split ? MSG_BEAT_MS : 0));                       // someone is waiting: make room
  };

  // The message on the line ends as soon as it has been there for `least` ms (at once if it already has).
  HUD.prototype.hurryMsg = function (least) {
    var self = this, left = Math.max(0, least - (fastcu.now() - this.msg.since));
    fastcu.cancel(this.msgTask);
    this.msgTask = fastcu.later(left, function () { self.nextMsg(); self.sync(); });
  };

  HUD.prototype.findMsg = function (key) {
    if (this.msg && this.msg.key === key) return this.msg;
    for (var i = 0; i < this.queue.length; i++) if (this.queue[i].key === key) return this.queue[i];
    return null;
  };

  HUD.prototype.nextMsg = function () {
    var self = this;
    fastcu.cancel(this.msgTask);
    fastcu.cancel(this.beatTask);
    var m = this.msg = this.queue.shift() || null;
    if (m) m.since = fastcu.now();
    this.renderMsg();
    if (!m) return;
    // a detail that does not fit beside the line gets the line's second beat to itself
    if (m.split) this.beatTask = fastcu.later(MSG_BEAT_MS, function () { if (self.msg === m) { m.beat = 2; self.renderMsg(); } });
    this.msgTask = fastcu.later(m.ms + (m.split ? MSG_BEAT_MS - 400 : 0), function () { self.nextMsg(); self.sync(); });
  };

  HUD.prototype.endMsg = function (silent) {
    fastcu.cancel(this.msgTask);
    fastcu.cancel(this.beatTask);
    this.msg = null;
    if (!silent) this.renderMsg();
  };

  HUD.prototype.renderMsg = function () {
    var m = this.msg || this.sticky, n = this.msgEl;
    if (!m) return;                        // keeps its last text while it fades out
    var second = m.beat === 2 && !!m.sub;     // the second beat: the detail alone
    n.textContent = "";
    n.appendChild(text("span", "main" + (second ? " more" : ""), second ? cap(m.sub) : m.text));
    if (m.sub && !second) n.appendChild(text("span", "sub", m.sub));
    n.classList.toggle("step", !this.msg);
    n.title = m.title || (m.text + (m.sub ? ": " + m.sub : ""));
    if (m.sub && !second) {                  // beside the line only when all of it fits; else it follows (nextMsg)
      m.split = n.scrollWidth > n.clientWidth + 1;
      if (m.split) n.removeChild(n.lastChild);
    }
    n.classList.remove("swap");
    void n.offsetWidth;
    n.classList.add("swap");
  };

  // ------------------------------------------------------------------ what is on screen now
  HUD.prototype.wanted = function () {
    return this.state !== "idle" || !!this.msg || this.queue.length > 0 || !!this.card || this.typeMode ||
      !!this.sticky || this.inCommand;
  };

  HUD.prototype.sync = function () {
    var self = this, c = this.cap;
    // the line
    var line = this.typeMode ? "input" : (this.msg || this.sticky) ? "message" : this.words.length ? "caption" :
      (this.shownState === "listening" ? "placeholder" : "caption");
    if (c.getAttribute("data-line") !== line) c.setAttribute("data-line", line);
    this.phEl.textContent = "Listening";
    c.setAttribute("data-tone", this.msg ? this.msg.tone : "");
    this.input.tabIndex = this.typeMode ? 0 : -1;
    // the tag
    var tag = this.agent || (this.msg && this.msg.tag === "online") ? "Online" : this.mode === "show" ? "Show me" : "";
    if (tag) { this.tagEl.textContent = tag; this.tagEl.className = "fc-tag" + (tag === "Online" ? " online" : ""); }
    if (this.tagEl.hidden !== !tag) this.tagEl.hidden = !tag;
    this.fitLine();
    // on screen or not
    var want = this.wanted();
    if (want) {
      fastcu.cancel(this.hideTask);
      this.hideTask = null;
      this.root.setAttribute("data-visible", "true");
      if (!this.shown) { this.shown = true; this.reportLayout(); }
    } else if (this.shown && !this.hideTask) {
      this.root.setAttribute("data-visible", "false");
      this.hideTask = fastcu.later(HIDE_MS, function () {
        self.hideTask = null;
        if (self.wanted()) return;
        self.shown = false;
        self.clearWords();
        self.reportLayout();
      });
    }
  };

  // ------------------------------------------------------------------ the confirmation card
  HUD.prototype.openCard = function (e) {
    var self = this, c = this.cardEl;
    if (this.typeMode && this.voice) this.leaveType();
    c.innerHTML = "";
    c.appendChild(text("div", "what", e.what));
    if (e.reason) c.appendChild(text("div", "why", e.reason));
    if (e.text !== null && e.text !== undefined && e.text !== "") c.appendChild(text("div", "full", e.text));
    var row = el("div", "actions");
    var no = el("button", "cancel"), yes = el("button", "primary");
    no.appendChild(document.createTextNode("Cancel"));
    no.appendChild(text("kbd", "", "esc"));
    yes.appendChild(document.createTextNode("Confirm"));
    yes.appendChild(text("kbd", "", "return"));
    no.type = yes.type = "button";
    no.setAttribute("aria-label", "Cancel (Esc)");
    yes.setAttribute("aria-label", "Confirm (Return)");
    no.disabled = yes.disabled = true;      // armed after a moment: a key already on its way never answers it
    row.appendChild(no);
    row.appendChild(yes);
    c.appendChild(row);
    c.setAttribute("aria-label", "Confirm: " + e.what);
    no.addEventListener("click", function () { self.answer("no"); });
    yes.addEventListener("click", function () { self.answer("yes"); });
    this.card = { id: e.id, armed: false, answered: false };
    var card = this.card;
    fastcu.later(300, function () { if (self.card === card) { card.armed = true; no.disabled = yes.disabled = false; } });
    this.cardWrap.classList.remove("closing");
    this.cardWrap.classList.add("open");
    this.say("Confirm: " + e.what + ". " + e.reason);
    this.reportLayout();
  };

  HUD.prototype.answer = function (a) {
    var card = this.card;
    if (!card || card.answered || (a === "yes" && !card.armed)) return;
    card.answered = true;
    var b = this.cardEl.querySelector(a === "yes" ? "button.primary" : "button.cancel");
    if (b) b.classList.add("pressed");
    fastcu.send({ cmd: "confirm", id: card.id, answer: a });
  };

  HUD.prototype.closeCard = function () {
    var w = this.cardWrap, self = this;
    this.card = null;
    if (!w.classList.contains("open")) return;
    w.classList.remove("open");
    w.classList.add("closing");
    fastcu.later(150, function () { if (!w.classList.contains("open")) { w.classList.remove("closing"); self.reportLayout(); } });
  };

  HUD.prototype.say = function (s) { this.live.textContent = s; };

  // ------------------------------------------------------------------ start
  var hud = null;
  fastcu.mountHUD = function (mount) {
    hud = new HUD(mount);
    fastcu.hud = hud;
    return hud;
  };
  fastcu.typeInput = function () { if (hud) hud.enterType(); };
  // no transparent web view on this Mac (the shell says so, or ?opaque=1): the page draws its own solid material
  fastcu.opaqueRequested = function () {
    return !!fastcu.opaque || /[?&]opaque=1(&|$)/.test(window.location.search || "");
  };
  function boot() {
    if (fastcu.opaqueRequested()) document.documentElement.classList.add("fc-opaque");
    var m = document.getElementById("fastcu-hud");
    if (m && !hud) fastcu.mountHUD(m);
    if (!fastcu.noAutoClock) realClock();
    if (!fastcu.noReady) fastcu.send({ cmd: "ready" });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot); else boot();
})();
