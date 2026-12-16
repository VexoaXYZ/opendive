/* The replay: plays a recorded event script (demo/*.json, bundled in demo/scripts.js) into the HUD, the ring
   and a simulated desktop, with its recorded timing. Nothing is run: commands the page sends (typed words,
   buttons) are shown in a toast and go nowhere.

   The desktop (Desk below) is a drawing that reacts to the SAME events the HUD gets, and to nothing else:
     step                      the app in front
     action + result "done"    the app opens / the button is pressed / the menu item's effect (Act only)
     typing                    the text appears in (and is taken back from) the front app's field (Act only)
   What an app does with an action (a new folder row, Play turning into Pause) is drawn here by hand.

   URL parameters:  s=<scenario name>   t=<seconds: jump there and hold still (screenshots)>
                    theme=light|dark    bare=1 (no toolbar: just the screen)   loop=0 (stop at the end)
                    level=0 (no synthesized voice level: the meter breathes on its own) */
(function () {
  "use strict";
  var fastcu = window.fastcu;
  var scripts = window.FASTCU_DEMO_SCRIPTS || [];
  var params = new URLSearchParams(location.search);
  var $ = function (id) { return document.getElementById(id); };
  var cur = null, idx = 0, start = 0, base = 0, playing = false, paused = false, endTask = null;
  var vt = 0;                                // the HUD's virtual clock (ms), always increasing
  var desk = null;

  // ------------------------------------------------------------------ the simulated desktop
  var SVG = {
    back: '<svg viewBox="0 0 14 14"><path d="M8.6 3 4.6 7l4 4" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    share: '<svg viewBox="0 0 14 14"><path d="M7 1.8v7M4.4 4.3 7 1.8l2.6 2.5M3.5 7v4.6h7V7" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    search: '<svg viewBox="0 0 12 12"><circle cx="5.2" cy="5.2" r="3.4" fill="none" stroke="currentColor" stroke-width="1.3"/><path d="m7.8 7.8 2.6 2.6" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/></svg>',
    play: '<svg class="play" viewBox="0 0 14 14"><path d="M4 2.2v9.6L12 7z" fill="currentColor"/></svg><svg class="pause" viewBox="0 0 14 14"><path d="M3.4 2.4h2.6v9.2H3.4zM8 2.4h2.6v9.2H8z" fill="currentColor"/></svg>',
    Finder: '<svg viewBox="0 0 24 24"><path d="M3 7.5A2.5 2.5 0 0 1 5.5 5h4l2 2.2h7A2.5 2.5 0 0 1 21 9.7v7.8a2.5 2.5 0 0 1-2.5 2.5h-13A2.5 2.5 0 0 1 3 17.5z" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/></svg>',
    TextEdit: '<svg viewBox="0 0 24 24"><path d="M6.5 3.5h8l3.5 3.6v13.4h-11.5z" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/><path d="M9 11h6M9 14h6M9 17h3.5" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg>',
    Terminal: '<svg viewBox="0 0 24 24"><rect x="3" y="5" width="18" height="14" rx="2.6" fill="none" stroke="currentColor" stroke-width="1.6"/><path d="m7 10 2.6 2.2L7 14.4M12 14.6h4.4" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    Spotify: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="8.6" fill="none" stroke="currentColor" stroke-width="1.6"/><path d="M8 10.2c2.8-.8 5.6-.5 8 .8M8.6 13c2.2-.6 4.3-.3 6.2.7M9.3 15.6c1.5-.4 3-.2 4.3.5" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg>',
    Trash: '<svg viewBox="0 0 24 24"><path class="paper" d="M9 7.2 10.2 4l2.6 1.4L14.6 3.6 16 7.2z" fill="currentColor" opacity=".55"/><path d="M5 7.5h14M7 7.5l1 12h8l1-12" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/><path d="M10.2 10.5v6M13.8 10.5v6" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/></svg>'
  };
  var FOLDERS = {
    Downloads: [["Screenshot 2026-12-14 at 08.03.21.png", "Today, 08:03", "1.2 MB", "img"],
                ["Screenshot 2026-12-12 at 17.40.55.png", "12 Dec 2026, 17:40", "842 KB", "img"],
                ["Screenshot 2026-12-11 at 09.14.02.png", "11 Dec 2026, 09:14", "2.1 MB", "img"],
                ["Holiday photos", "9 Dec 2026, 21:12", "--", "dir"],
                ["invoice-december.pdf", "8 Dec 2026, 10:30", "96 KB", ""],
                ["presentation-draft.key", "4 Dec 2026, 15:02", "14.8 MB", ""],
                ["notes.txt", "1 Dec 2026, 08:45", "2 KB", ""]],
    Home: [["Desktop", "Today, 09:20", "--", "dir"], ["Documents", "Yesterday, 18:04", "--", "dir"],
           ["Downloads", "Today, 08:03", "--", "dir"], ["Movies", "2 Nov 2026, 11:00", "--", "dir"],
           ["Music", "14 Oct 2026, 16:31", "--", "dir"], ["Pictures", "9 Dec 2026, 21:12", "--", "dir"]]
  };
  function h(tag, cls, html) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (html !== undefined) n.innerHTML = html;
    return n;
  }
  function esc(s) { return String(s).replace(/[&<>]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]; }); }

  function Desk(root, dock) {
    this.root = root;
    this.dock = dock;
    this.apps = {};
    this.z = 1;
  }

  Desk.prototype.reset = function (screen) {
    var self = this;
    this.screen = screen || { apps: {}, front: "Finder" };
    this.root.innerHTML = "";
    this.dock.innerHTML = "";
    this.apps = {};
    this.actions = {};
    this.z = 1;
    this.typing = null;
    this.focused = null;
    Object.keys(this.screen.apps).forEach(function (name) { self.build(name, self.screen.apps[name]); });
    ["Finder", "TextEdit", "Terminal", "Spotify"].forEach(function (name) {
      var t = h("div", "tile2" + (self.apps[name] && self.apps[name].open ? " running" : ""), SVG[name]);
      t.title = name + " (simulated)";
      self.dock.appendChild(t);
      if (self.apps[name]) self.apps[name].tile = t;
    });
    this.dock.appendChild(h("div", "sep"));
    this.trash = h("div", "tile2 trash", SVG.Trash);
    this.trash.title = "Trash (simulated)";
    this.dock.appendChild(this.trash);
    this.front(this.screen.front);
  };

  Desk.prototype.build = function (name, spec) {
    var f = spec.frame, w = h("div", "win " + name.toLowerCase());
    w.style.cssText = "left:" + f[0] + "px;top:" + f[1] + "px;width:" + f[2] + "px;height:" + f[3] + "px";
    var app = this.apps[name] = { name: name, el: w, open: !!spec.running, spec: spec, fields: {}, elems: [] };
    var lights = '<div class="lights"><i></i><i></i><i></i></div>';
    if (name === "Finder") {
      w.innerHTML = '<div class="side">' + lights + '<h6>Favourites</h6><p><i></i>Recents</p><p><i></i>Applications</p><p><i></i>Desktop</p>' +
        '<p><i></i>Documents</p><p class="cur"><i></i>Downloads</p></div><div class="tool"><span class="t"></span></div>' +
        '<div class="list"></div><span class="sim">simulated Finder</span>';
      app.title = w.querySelector(".tool .t");
      app.list = w.querySelector(".list");
      this.folder(app, spec.title || "Downloads");
    } else if (name === "TextEdit") {
      w.innerHTML = lights + '<div class="tbar"><span class="t">' + esc(spec.title) + '</span></div>' +
        '<div class="page"><span class="txt"></span><span class="caret"></span></div><span class="sim">simulated TextEdit</span>';
      app.fields.main = { el: w.querySelector(".txt"), text: "" };
    } else if (name === "Terminal") {
      w.innerHTML = lights + '<div class="tbar"><span class="t">you — zsh — 80×24</span></div>' +
        '<div class="body"><span class="dim">Last login: Tue Dec 15 08:41:07 on ttys001\n</span>you@mac project % <span class="txt"></span><span class="caret"></span></div>' +
        '<span class="sim">simulated Terminal</span>';
      app.fields.main = { el: w.querySelector(".txt"), text: "" };
    } else if (name === "Spotify") {
      var c = ["#5b6cff", "#e2725b", "#3bb273", "#c95fbd", "#d9a441", "#4aa3c7"];
      var tiles = ["Liked Songs", "Morning Mix", "Focus Flow", "Evening Drive", "Deep Work", "Sunday Slow"].map(function (t, i) {
        return '<div class="tile"><i style="background:' + c[i] + '"></i>' + t + '</div>'; }).join("");
      var cards = ["Daily Mix 1", "Daily Mix 2", "Release Radar", "Discover Weekly"].map(function (t, i) {
        return '<div class="card2"><i style="background:linear-gradient(135deg,' + c[i] + ',' + c[(i + 3) % 6] + ')"></i>' + t + '<small>Made for you</small></div>'; }).join("");
      w.innerHTML = lights + '<div class="side"><p class="cur">Home</p><p>Search</p><p>Your Library</p></div>' +
        '<div class="main2"><h4>Good morning</h4><div class="grid">' + tiles + '</div><div class="rowh">Made for you</div><div class="cards">' + cards + '</div></div>' +
        '<span class="sim">simulated Spotify</span>' +
        '<div class="player"><div class="now"><i></i><span>Morning Mix<small>Playlist</small></span></div>' +
        '<div class="ctl"><div class="pp">' + SVG.play + '</div><div class="track"><b></b></div></div><div class="eq"><i></i><i></i><i></i><i></i></div></div>';
    }
    (spec.elements || []).forEach(function (e) {
      var r = e.frame, field = e.label === "Search", n = h("div", "elem " + (field ? "field" : "btn"));
      n.style.cssText = "left:" + (r[0] - f[0]) + "px;top:" + (r[1] - f[1]) + "px;width:" + r[2] + "px;height:" + r[3] + "px";
      if (field) {
        n.innerHTML = SVG.search + '<span class="txt"></span><span class="ph">Search</span>';
        app.fields.search = { el: n.querySelector(".txt"), text: "", box: n, ph: n.querySelector(".ph") };
        app.fields.main = app.fields.search;     // the focused field of the fixture's Finder is its search field
      } else {
        n.innerHTML = SVG[e.label.toLowerCase()] || "";
      }
      n.title = e.label + " (simulated)";
      app.elems.push({ label: e.label, frame: r, el: n });
      w.appendChild(n);
    });
    if (app.open) w.classList.add("open");
    this.root.appendChild(w);
  };

  Desk.prototype.folder = function (app, name, rows) {
    app.folder = name;
    app.rows = (rows || FOLDERS[name] || []).map(function (r) { return { name: r[0], date: r[1], size: r[2], kind: r[3], sel: false }; });
    app.title.textContent = name;
    this.renderRows(app);
  };

  Desk.prototype.renderRows = function (app, fresh) {
    var html = '<div class="hd"><span>Name</span><span>Date Modified</span><span>Size</span></div>';
    app.rows.forEach(function (r) {
      html += '<div class="row ' + (r.kind || "") + (r.sel ? " sel" : "") + (r === fresh ? " new" : "") + '"><span class="n"><i></i>' + esc(r.name) +
        '</span><span>' + esc(r.date) + '</span><span>' + esc(r.size) + '</span></div>';
    });
    if (!app.rows.length) html += '<div class="none">No items</div>';
    app.list.innerHTML = html;
  };

  Desk.prototype.front = function (name) {
    var a = this.apps[name];
    if (!a || !a.open) return;
    for (var k in this.apps) this.apps[k].el.classList.toggle("front", k === name);
    a.el.style.zIndex = ++this.z;
    this.frontApp = name;
    $("mb-app").textContent = name;
  };

  Desk.prototype.open = function (name) {
    var a = this.apps[name];
    if (!a) return;
    a.open = true;
    a.el.classList.add("open");
    if (a.tile) {
      a.tile.classList.add("running", "launch");
      fastcu.later(560, function () { a.tile.classList.remove("launch"); });
    }
    this.front(name);
  };

  Desk.prototype.setField = function (fld, s) {
    fld.text = s;
    fld.el.textContent = s;
    if (fld.ph) fld.ph.style.display = s ? "none" : "";
  };

  Desk.prototype.handle = function (e) {
    var a;
    if (e.type === "step") { this.front(e.app); return; }
    if (e.type === "action") { this.actions[e.id] = e; return; }
    if (e.type === "result") {
      a = this.actions[e.action];
      if (a && a.mode === "act" && e.status === "done") this.effect(a);
      return;
    }
    if (e.type === "typing") this.onTyping(e);
  };

  // what a finished action changed on the simulated Mac
  Desk.prototype.effect = function (a) {
    var finder = this.apps.Finder, sp = this.apps.Spotify, m;
    if (a.kind === "app") { this.open(a.app); return; }
    if (a.candidate === "sys:play_pause") { if (sp && sp.open) sp.el.classList.toggle("playing"); return; }
    if (a.kind === "element" && finder) {
      var el = finder.elems.filter(function (x) { return a.rect && x.frame[0] === a.rect[0] && x.frame[1] === a.rect[1]; })[0];
      if (el) { el.el.classList.add("pressed"); fastcu.later(420, function () { el.el.classList.remove("pressed"); }); }
      if (el && el.label === "Back" && finder.folder !== "Home") this.folder(finder, "Home");
      return;
    }
    if (a.candidate === "menu:finder.file.new_folder" && finder) {
      var row = { name: "untitled folder", date: "Today, 08:41", size: "--", kind: "dir", sel: true };
      finder.rows.forEach(function (r) { r.sel = false; });
      finder.rows.unshift(row);
      this.renderRows(finder, row);
      return;
    }
    if (a.candidate === "menu:finder.finder.empty_trash") { this.trash.classList.add("empty"); return; }
    if (a.kind !== "agent" || !finder) return;
    // the online agent's actions arrive as labels: a click at a point, typed text, key presses
    if (a.rect && /^Click/.test(a.label)) {
      var cx = a.rect[0] + a.rect[2] / 2, cy = a.rect[1] + a.rect[3] / 2;
      var hit = finder.elems.filter(function (x) { var r = x.frame; return cx >= r[0] && cx <= r[0] + r[2] && cy >= r[1] && cy <= r[1] + r[3]; })[0];
      if (hit && hit.label === "Search") { this.focused = finder.fields.search; this.focused.box.classList.add("focus"); }
    } else if ((m = /^Type “(.*)”$/.exec(a.label)) && this.focused) {
      this.setField(this.focused, this.focused.text + m[1]);
    } else if (a.label === "Press Return" && this.focused && this.focused.text) {
      var q = this.focused.text.toLowerCase();
      finder.rows = finder.rows.filter(function (r) { return r.name.toLowerCase().indexOf(q) >= 0; });
      finder.title.textContent = "Searching “" + finder.folder + "”";
      this.renderRows(finder);
    } else if (a.label === "Press Cmd+A") {
      finder.rows.forEach(function (r) { r.sel = true; });
      this.renderRows(finder);
    } else if (a.label === "Press Cmd+Delete") {
      finder.rows = finder.rows.filter(function (r) { return !r.sel; });
      this.renderRows(finder);
      this.trash.classList.remove("empty");
    }
  };

  // live text: typed into the field of the app the action is in (Act only; in Show me nothing is typed)
  Desk.prototype.onTyping = function (e) {
    var a = this.actions[e.action];
    if (!a || a.mode !== "act" || e.live === "preview") return;
    if (e.phase === "start") {
      var app = this.apps[a.app] || this.apps[this.frontApp];
      var fld = app && app.fields.main;
      this.typing = fld ? { fld: fld, base: fld.text } : null;
      if (fld && fld.box) fld.box.classList.add("focus");
      return;
    }
    if (!this.typing) return;
    if (e.phase === "update" || e.phase === "commit") this.setField(this.typing.fld, this.typing.base + e.text);
    else if (e.phase === "cancel") this.setField(this.typing.fld, this.typing.base);
  };

  function fit() {
    var main = $("main"), st = $("stage");
    var pad = document.body.classList.contains("bare") ? 0 : 20;
    var w = main.clientWidth - 2 * pad, hh = main.clientHeight - 2 * pad;
    var k = Math.min(w / 1440, hh / 900);
    st.style.transform = "translate(" + (-720 * k) + "px," + (-450 * k) + "px) scale(" + k + ")";
  }

  // ------------------------------------------------------------------ the voice level (synthesized)
  // The recording has no audio. So that the meter can be judged with a voice level, one is made up from the
  // word times: a bump that leads each heard word (a word is emitted when it is complete). level=0 turns it off.
  var LEVEL = params.get("level") !== "0", lastLevel = -1, wordTimes = [], listenSpans = [];
  function prepareLevel(s) {
    wordTimes = s.events.filter(function (e) { return e.type === "word"; }).map(function (e) { return e.t; });
    listenSpans = [];
    var on = null;
    s.events.forEach(function (e) {
      if (e.type !== "state") return;
      if (e.state !== "idle" && e.state !== "stopped" && on === null) on = e.t;
      if ((e.state === "idle" || e.state === "stopped") && on !== null) { listenSpans.push([on, e.t]); on = null; }
    });
    lastLevel = -1;
  }
  function levelAt(t) {
    var v = 0.05;
    for (var i = 0; i < wordTimes.length; i++) {
      var d = t - (wordTimes[i] - 0.22);         // the word is spoken before it is emitted
      if (d > -0.2 && d < 0.3) v = Math.max(v, 0.25 + 0.6 * Math.exp(-(d * d) / 0.012) * (0.8 + 0.2 * Math.sin(i * 2.4)));
    }
    return Math.min(1, v + 0.04 * Math.sin(t * 37));
  }
  function feedLevel(t) {
    if (!LEVEL) return;
    var k = Math.floor(t / 0.08);
    if (k === lastLevel) return;
    lastLevel = k;
    for (var i = 0; i < listenSpans.length; i++) {
      if (t >= listenSpans[i][0] && t < listenSpans[i][1]) {
        fastcu.onEvent({ v: 1, type: "level", t: Math.round(t * 1000) / 1000, level: Math.round(levelAt(t) * 1000) / 1000 });
        return;
      }
    }
  }

  // ------------------------------------------------------------------ playing
  function find(name) {
    for (var i = 0; i < scripts.length; i++) if (scripts[i].name === name) return scripts[i];
    return scripts[0];
  }
  function select(name) {
    cur = find(name);
    idx = 0;
    base = vt + 1000;
    $("s-title").textContent = cur.title;
    $("s-blurb").textContent = cur.blurb;
    var note = $("s-note");                  // a scenario with a scripted part says so (the online model's turns)
    if (note.dataset.base === undefined) note.dataset.base = note.textContent;
    note.textContent = cur.scripted ? cur.scripted + " The desktop is simulated." : note.dataset.base;
    note.classList.toggle("scripted", !!cur.scripted);
    document.querySelectorAll("#scenarios button").forEach(function (b) {
      b.setAttribute("aria-pressed", String(b.dataset.name === cur.name));
    });
    desk.reset(cur.screen);
    prepareLevel(cur);
    fastcu.cancel(endTask);
  }
  function feedUntil(t) {                    // events with time <= t (seconds), each at its own time
    while (idx < cur.events.length && cur.events[idx].t <= t) {
      var e = cur.events[idx++];
      vt = base + e.t * 1000;
      fastcu.tick(vt);
      fastcu.onEvent(e);
    }
    vt = Math.max(vt, base + t * 1000);
    fastcu.tick(vt);
    feedLevel(t);
  }
  function play(name) {
    select(name);
    playing = true;
    paused = false;
    start = performance.now();
  }
  function frame() {
    if (playing && cur) {
      var t = (performance.now() - start) / 1000;
      feedUntil(t);
      if (idx >= cur.events.length && t > cur.duration + 0.8) {
        playing = false;
        if (params.get("loop") !== "0") {
          var next = scripts[(scripts.indexOf(cur) + 1) % scripts.length];
          endTask = fastcu.later(2200, function () { play(next.name); });
        }
      }
    }
    if (!playing && !paused) { vt += 16; fastcu.tick(vt); }
    requestAnimationFrame(frame);
  }
  function seek(name, t) {                   // jump to time t and hold still (no transitions)
    document.documentElement.classList.add("instant");
    select(name);
    feedUntil(t);
    playing = false;
    paused = true;
  }

  // ------------------------------------------------------------------ the page's commands go nowhere
  var toastTask = null;
  fastcu.bridge = function (cmd) {
    if (cmd.cmd === "layout" || cmd.cmd === "focus") return;
    var tt = $("toast");
    tt.textContent = "Sent " + JSON.stringify(cmd) + ". In this preview the engine is a recording, so nothing runs it.";
    tt.classList.add("on");
    clearTimeout(toastTask);
    toastTask = setTimeout(function () { tt.classList.remove("on"); }, 2600);
  };

  // ------------------------------------------------------------------ controls
  function theme(t) {
    var r = document.documentElement;
    r.classList.toggle("light", t === "light");
    r.classList.toggle("dark", t === "dark");
    document.querySelectorAll("#theme button").forEach(function (b) {
      b.setAttribute("aria-pressed", String(b.dataset.theme === t));
    });
  }
  function boot() {
    var seg = $("scenarios");
    desk = new Desk($("desk"), $("dock"));
    fastcu.listen(function (e) { desk.handle(e); });
    scripts.forEach(function (s) {
      var b = document.createElement("button");
      b.type = "button";
      b.dataset.name = s.name;
      b.textContent = s.short || s.title;
      b.title = s.title + ": " + s.lines.join(" / ");
      b.addEventListener("click", function () { document.documentElement.classList.remove("instant"); play(s.name); });
      seg.appendChild(b);
    });
    $("replay").addEventListener("click", function () { document.documentElement.classList.remove("instant"); play(cur.name); });
    $("theme").addEventListener("click", function (ev) {
      var b = ev.target.closest("button");
      if (b) theme(b.dataset.theme);
    });
    if (params.get("bare") === "1") document.body.classList.add("bare");
    if (params.get("theme")) theme(params.get("theme"));
    window.addEventListener("resize", fit);
    fit();
    window.fastcuDemo = { play: play, seek: seek, scripts: scripts, desk: desk };
    if (!scripts.length) { $("s-title").textContent = "No recorded scripts (run scripts/ui_record_demo.py)"; return; }
    var name = params.get("s") || scripts[0].name;
    if (params.get("t") !== null) seek(name, parseFloat(params.get("t")));
    else play(name);
    requestAnimationFrame(frame);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot); else boot();
})();
