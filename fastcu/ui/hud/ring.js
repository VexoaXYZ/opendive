/* fastcu ring: a soft ring at the on-screen target of an action (an element with a rectangle, or the point
   the online agent clicks).

     Act       one pulse: in, a short hold while the action runs, out (about 450 ms around a quick action);
               no label: the app reacting is the feedback
     Show me   the ring stays a moment longer, with a small label next to the target saying what would
               happen ("Would press Back")

   Coordinates: event rect = [x, y, w, h] in screen points, top-left origin (accessibility coordinates of the
   main display). On the Mac the ring page fills the screen the target is on at 1 CSS px = 1 point (the shell
   translates the rectangle); the replay puts the layer inside a scaled 1440 x 900 "screen".

   Mount: an element with id "fastcu-ring" (ring.html, demo.html). Events come through window.fastcu.listen
   (hud.js), or window.fastcu.onEvent on a page without the HUD. */
(function () {
  "use strict";
  var fastcu = (window.fastcu = window.fastcu || {});
  var PAD = 5, HOLD_ACT = 300, HOLD_SHOW = 2200, MAX_ACT = 4000;

  function later(ms, fn) { return fastcu.later ? fastcu.later(ms, fn) : setTimeout(fn, ms); }

  function Ring(layer) {
    this.layer = layer;
    this.rings = {};
  }

  Ring.prototype.handle = function (e) {
    if (e.type === "hello") this.clear();
    else if (e.type === "action" && e.rect) this.show(e);
    else if (e.type === "result" && e.action !== null && this.rings[e.action]) this.done(e);
    else if (e.type === "command" && e.phase === "end" && e.stopped) this.clear();
    else if (e.type === "state" && e.state === "stopped") this.clear();
  };

  Ring.prototype.show = function (e) {
    var self = this, r = e.rect, d = this.rings[e.id], show = e.mode === "show";
    if (!d) {
      d = this.rings[e.id] = { ring: document.createElement("div"), label: null, mode: e.mode };
      d.ring.className = "fc-ring";
      this.layer.appendChild(d.ring);
      if (show) {
        d.label = document.createElement("div");
        d.label.className = "fc-ring-label";
        this.layer.appendChild(d.label);
      }
    }
    var point = e.kind === "agent";          // the agent clicks a point: a circle around it
    var pad = point ? 2 : PAD;
    var x = r[0] - pad, y = r[1] - pad, w = r[2] + 2 * pad, h = r[3] + 2 * pad;
    d.ring.style.left = x + "px";
    d.ring.style.top = y + "px";
    d.ring.style.width = w + "px";
    d.ring.style.height = h + "px";
    d.ring.style.borderRadius = point ? "50%" : Math.min(11, h / 2) + "px";
    if (d.label) {
      var H = this.layer.clientHeight || window.innerHeight, W = this.layer.clientWidth || window.innerWidth;
      d.label.textContent = e.would;
      var below = y + h + 8 + 24 < H;
      d.label.style.top = (below ? y + h + 8 : y - 32) + "px";
      if (x > W * 0.6) { d.label.style.left = "auto"; d.label.style.right = Math.max(8, W - (x + w)) + "px"; }
      else { d.label.style.right = "auto"; d.label.style.left = Math.max(8, x) + "px"; }
    }
    var ring = d.ring, label = d.label;
    function on() { if (self.rings[e.id] !== d) return; ring.classList.add("on"); if (label) label.classList.add("on"); }
    requestAnimationFrame(on);               // the next frame: the transition runs from the scaled-up start
    later(16, on);                           // a virtual clock (the replay) may not run frames: set it anyway
    if (!show) later(MAX_ACT, function () { if (self.rings[e.id] === d) self.remove(e.id); });   // never left behind
  };

  Ring.prototype.done = function (e) {
    var self = this, d = this.rings[e.action];
    later(d.mode === "show" ? HOLD_SHOW : HOLD_ACT, function () { if (self.rings[e.action] === d) self.remove(e.action); });
  };

  Ring.prototype.remove = function (id) {
    var d = this.rings[id];
    if (!d) return;
    delete this.rings[id];
    d.ring.classList.remove("on");
    d.ring.classList.add("off");
    if (d.label) d.label.classList.remove("on");
    later(240, function () {
      if (d.ring.parentNode) d.ring.parentNode.removeChild(d.ring);
      if (d.label && d.label.parentNode) d.label.parentNode.removeChild(d.label);
    });
  };

  Ring.prototype.clear = function () {
    for (var id in this.rings) this.remove(id);
  };

  function boot() {
    var layer = document.getElementById("fastcu-ring");
    if (!layer) return;
    var ring = (fastcu.ring = new Ring(layer));
    if (fastcu.listen) {
      fastcu.listen(function (e) { ring.handle(e); });
    } else {                                   // ring.html: this page has no HUD
      fastcu.onEvent = function (e) {
        if (typeof e === "string") e = JSON.parse(e);
        if (e && e.v === 1) ring.handle(e);
      };
    }
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot); else boot();
})();
