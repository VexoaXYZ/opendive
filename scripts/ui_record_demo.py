"""Record the HUD demo scripts: what the REAL engine emits for a few spoken commands.

    python scripts/ui_record_demo.py            # writes fastcu/ui/hud/demo/*.json, demo/scripts.js, preview.html
    python scripts/ui_record_demo.py --check    # exit 1 if any written file is out of date

What is real and what is not:
  real       fastcu.live.policy_whenbig.WhenbigPolicy (pair v2 settings, balanced, gate 95, the app-name fast
             path, live text with the hold-point start), fastcu.live.session.Session, fastcu.live.hands.Hands and
             fastcu.live.macos.MacOps, fastcu.ui.engine.Translator: every event in a script is what they emit;
  simulated  the Mac (tests/fake_macos.World: a Finder window with Back / Share / Search, a TextEdit document,
             Terminal, Spotify to launch; their frames are DESK below), and the two models: scripted score
             tables per heard prefix, the same kind of fakes as tests/test_live_session.py (the real models
             need the weights and a Mac). The replay page draws that desktop and lets it react to the
             recorded events (demo.js: an app "opens" on the result of its action, typed text appears in the
             document on the typing events): a drawing, not a Mac;
  scripted   the online hand-off scenarios (handoff-show, handoff-act): the online model is a FAKE client
             (FakeModel below) that answers with a fixed list of turns written here; no request is made, no
             model chose those actions. The agent loop (fastcu.agent.loop), its gates and the Translator are
             real; the screenshot is a placeholder image of the simulated screen's size; a model call takes 2.4 s
             (modelled, not measured);
  modelled   time: words at 2.5 per second, end of speech 0.5 s after the last word, and the Mac medians of
             docs/live.md for the parts that take time (2B call 266 ms at 16 options, small model 3 ms, capture
             170 ms + screen encode 190 ms, open -a 480 ms, osascript 250 ms, menu press 5 ms, settle 0.3 s);
             the person answering a confirmation takes 1.4 s. A virtual clock replaces time.monotonic and
             time.perf_counter while a script is recorded, so every number in it is deterministic.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from dataclasses import dataclass, field

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, "tests")):
    if p not in sys.path:
        sys.path.insert(0, p)

HUD = os.path.join(ROOT, "fastcu", "ui", "hud")
DEMO = os.path.join(HUD, "demo")
WPS = 2.5
EOS_S = 0.5
GAP_S = 1.6                     # between two commands of a script
ANSWER_S = 1.4                  # the person reads the confirmation card
FAKE_APPS = "/Applications"     # shown instead of the temporary folder the fake app scan uses

# modelled latencies (docs/live.md, the Mac measurements of 2026-12-08)
SMALL_S, BIG_S, CAPTURE_S, ENCODE_S = 0.003, 0.266, 0.170, 0.190
ACT_S = {"app": 0.480, "menu": 0.005, "element": 0.010, "system": 0.250, "route": 0.066, "tab": 0.250}

NOT_YET, HANDOFF, NONE = "@not_yet", "@handoff", "@none"
TY, TR_RUN = "route:type", "route:terminal.run"
TRASH, NEW_FOLDER = "menu:finder.finder.empty_trash", "menu:finder.file.new_folder"
BACK, SHARE = "el:back-1", "el:share-1"
PLAY, DND = "sys:play_pause", "sys:do_not_disturb"
GO, DND = "route:finder.go_to_folder", "sys:do_not_disturb"
ACT = 0.9                       # a 2B row that acts on its own: {cand: ACT, NOT_YET: 0.01}

# The simulated desktop (1440 x 900 points, top-left origin): each app's window and the elements the engine
# can see in it. The fake Mac is built from these, the replay page draws them, so a ring lands on the drawing.
DESK = {
    "Finder": {"pid": 400, "bundle": "com.apple.finder", "frame": [150, 66, 880, 540], "title": "Downloads",
               "elements": [("Back", "AXButton", [330, 79, 30, 28]), ("Share", "AXButton", [766, 79, 30, 28]),
                            ("Search", "AXTextField", [808, 81, 206, 24])]},
    "TextEdit": {"pid": 600, "bundle": "com.apple.TextEdit", "frame": [300, 84, 760, 520], "title": "Untitled",
                 "elements": []},
    "Terminal": {"pid": 500, "bundle": "com.apple.Terminal", "frame": [280, 110, 720, 420], "title": "Terminal",
                 "elements": []},
    "Spotify": {"pid": 700, "bundle": "com.spotify.client", "frame": [230, 60, 960, 590], "title": "Spotify",
                "elements": []},
}


def prefixes(words: str, value, start: int = 1) -> dict:
    ws = words.split()
    return {" ".join(ws[:k]): value for k in range(start, len(ws) + 1)}


@dataclass
class Line:
    text: str
    front: str = "Finder"           # the app in front when the command starts
    answer: bool | None = None      # the person's answer to a confirmation question


@dataclass
class Scenario:
    name: str
    short: str
    title: str
    blurb: str
    mode: str                       # "show" (dry run) | "act" (execute, on the simulated Mac)
    lines: list[Line]
    small: dict = field(default_factory=dict)
    big: dict = field(default_factory=dict)
    handoff: str | None = None      # None: no hand-off controller; "local" | "online" (fastcu.agent.Handoff)
    agent: list = field(default_factory=list)   # online: the FAKE model's turns (scripted, see FakeModel)
    scripted: str = ""              # shown by the preview: what in this scenario is scripted rather than real


# the online agent's scripted turns: (blocks, stop_reason). Coordinates are pixels of the 1440x900 placeholder
# screenshot (= points here): the middle of the simulated Finder window's Search field.
_SF = DESK["Finder"]["elements"][2][2]
SEARCH_XY = [_SF[0] + _SF[2] // 2, _SF[1] + _SF[3] // 2]
CLEAN = "clean up the screenshots in this folder"


def _use(i, name, **inp):
    return {"type": "tool_use", "id": f"toolu_demo_{i}", "name": name, "input": inp,
            **({} if name == "ask_user" else {"toolset_name": "computer"})}


PLAN = "I'll search this folder for screenshots, select them all and move them to the Trash."
SHOW_TURNS = [
    ([{"type": "text", "text": PLAN}, _use(1, "left_click", coordinate=SEARCH_XY)], "tool_use"),
]
ACT_TURNS = [
    ([{"type": "text", "text": PLAN}, _use(1, "left_click", coordinate=SEARCH_XY)], "tool_use"),
    ([_use(2, "type", text="Screenshot"), _use(3, "key", text="Return")], "tool_use"),
    ([_use(4, "key", text="cmd+a")], "tool_use"),
    ([_use(5, "key", text="cmd+Delete")], "tool_use"),
    ([{"type": "text", "text": "Moved the screenshots in Downloads to the Trash."}], "end_turn"),
]
SCRIPTED = ("Scripted: the online model here is a fake client answering with fixed turns (no request is made); "
            "the agent loop, its gates and the HUD are real.")

SNACKS = "type i will be there at five and bring the snacks"
REPLY = "type out a reply to the last email"

SCENARIOS = [
    Scenario("spotify", "Mid-sentence", "Acts mid-sentence, on the computer",
             "“open spotify and play some music”: Spotify opens at the word “spotify”, while the rest is "
             "still being said; the music starts at the end. The capsule only shows the words.", "act",
             [Line("open spotify and play some music")],
             small={"and play some music": {PLAY: 9.0}},
             big={"and play some music": {PLAY: ACT, NOT_YET: 0.01}}),
    Scenario("typing", "Live typing", "Types where you are, as you speak",
             "The text appears in the document itself, about a word behind speech. Nothing is mirrored in the "
             "capsule: its orb becomes a caret while it types.", "act",
             [Line(SNACKS, front="TextEdit")],
             small=prefixes(SNACKS, {TY: 9.0}, 2), big=prefixes(SNACKS, {TY: 0.99, NOT_YET: 0.001}, 2)),
    Scenario("ring", "On an element", "A ring where it presses",
             "“go back”: one soft ring pulses on the Back button as it is pressed. “make a new folder” is a "
             "menu item: no ring, the folder just appears.", "act",
             [Line("go back"), Line("make a new folder")],
             small={"go back": {BACK: 9.0}, "make a new folder": {NEW_FOLDER: 9.0}},
             big={"go back": {BACK: ACT, NOT_YET: 0.01}, "make a new folder": {NEW_FOLDER: 0.9, NOT_YET: 0.5}}),
    Scenario("confirm", "Confirm", "Asks before risky actions",
             "Final-tier actions and anything typed into a terminal ask first, in a small card with the full "
             "text. The first is confirmed, the second cancelled: the typed command is removed and Return is "
             "never pressed.", "act",
             [Line("empty the trash", answer=True),
              Line("run git push origin main", front="Terminal", answer=False)],
             small={"empty the trash": {TRASH: 9.0}, **prefixes("run git push origin main", {TR_RUN: 9.0}, 2)},
             big={"empty the trash": {TRASH: 0.9, NOT_YET: 0.5},
                  **prefixes("run git push origin main", {TR_RUN: 0.99, NOT_YET: 0.001}, 2)}),
    Scenario("failure", "Failure", "Says why in one line when it cannot",
             "Spotify opens, but Do Not Disturb has no public switch; there is no folder called taxes. One "
             "line takes the caption's place for a few seconds and goes.", "act",
             [Line("open spotify and turn on do not disturb"), Line("go to the taxes folder")],
             small={"and turn on do not disturb": {DND: 9.0}, "go to the taxes folder": {GO: 9.0}},
             big={"and turn on do not disturb": {DND: 0.9, NOT_YET: 0.5},
                  "go to the taxes folder": {GO: 0.9, NOT_YET: 0.5}}),
    Scenario("wrong-start", "Taken back", "A wrong start, taken back",
             "Typing starts at “type out a”; by the end it is clear this needs reasoning, so the typed "
             "text is removed from the document and the request is handed off (Local only: nothing is sent).",
             "act", [Line(REPLY, front="TextEdit")],
             small=prefixes(REPLY, {TY: 9.0}, 2),
             big={**prefixes("type out a reply to the last", {TY: 0.99, NOT_YET: 0.001}, 2),
                  REPLY: {HANDOFF: 0.9, NOT_YET: 0.01}}),
    Scenario("show-me", "Show me", "Show me: points, does nothing",
             "The dry-run mode (a tag in the capsule): the ring stays on what it would press, with a label; "
             "actions with nothing to point at are said in one line. A risky one says it would ask first.", "show",
             [Line("go back"), Line("open spotify"), Line("empty the trash")],
             small={"go back": {BACK: 9.0}, "empty the trash": {TRASH: 9.0}},
             big={"go back": {BACK: ACT, NOT_YET: 0.01}, "empty the trash": {TRASH: 0.9, NOT_YET: 0.5}}),
    Scenario("handoff", "Hand-off", "Hands off what needs reasoning",
             "“plan my week” is not one step on the screen: it needs the online agent. Local only is on "
             "(the default), so nothing is sent anywhere and one line says so.", "act",
             [Line("plan my week and book dinner on friday")],
             small={"plan my": {NONE: -9.0, HANDOFF: 1.0, NOT_YET: 5.0}},
             big={"plan my week": {HANDOFF: 0.9, NOT_YET: 0.01}}, handoff="local"),
    Scenario("handoff-act", "Online", "Online hand-off (scripted model)",
             "With the online hand-off on, the request goes to the online model with a screenshot. The capsule "
             "shows “Online” and the current step; the work is seen in Finder. Cmd-Delete always asks first, "
             "whatever the model does. Here it is confirmed.", "act",
             [Line(CLEAN, answer=True)],
             small=prefixes(CLEAN, {NONE: -9.0, HANDOFF: 1.0, NOT_YET: 5.0}),
             big={CLEAN: {HANDOFF: 0.9, NOT_YET: 0.01}}, handoff="online", agent=ACT_TURNS,
             scripted=SCRIPTED),
    Scenario("handoff-show", "Online: Show me", "Online hand-off in Show me (scripted model)",
             "In Show me the online model's first action is pointed at and nothing is done.", "show",
             [Line(CLEAN)],
             small=prefixes(CLEAN, {NONE: -9.0, HANDOFF: 1.0, NOT_YET: 5.0}),
             big={CLEAN: {HANDOFF: 0.9, NOT_YET: 0.01}}, handoff="online", agent=SHOW_TURNS,
             scripted=SCRIPTED),
]


MODEL_S = 2.4                   # one online model call (modelled, not measured)


class FakeModel:
    """The online model of the hand-off scenarios: a FAKE `client.messages.create` that returns the scripted
    turns in order (no request is made; nothing here was chosen by a model)."""

    def __init__(self, turns, clock):
        self.turns, self.clock, self.calls = list(turns), clock, 0
        self.messages = self

    def create(self, **kw):
        self.clock.advance(MODEL_S)
        self.calls += 1
        if not self.turns:
            return {"content": [{"type": "text", "text": "Done."}], "stop_reason": "end_turn",
                    "usage": {"input_tokens": 0, "output_tokens": 0}}
        blocks, stop = self.turns.pop(0)
        return {"content": blocks, "stop_reason": stop,
                "usage": {"input_tokens": 1800 + 600 * self.calls, "output_tokens": 90}}


def placeholder_shot():
    """The screenshot the scripted agent 'sees': a placeholder of the simulated screen's size (no capture)."""
    from fastcu.live.macos import Shot
    return Shot(b"\x89PNG\r\n\x1a\n" + b"\0" * 16, 1440, 900, 1440.0, 900.0)


class Clock:
    def __init__(self, t: float = 1000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t

    def advance(self, s: float) -> None:
        self.t += max(0.0, float(s))


class Model:
    """pending -> {candidate id or special: score}; unknown prefixes wait (tests/test_live_session.py)."""

    def __init__(self, table, clock: Clock, seconds: float):
        self.table, self.clock, self.seconds = table, clock, seconds

    def score(self, context, pending, shortlist=None):
        from fastcu.live.policy import row_from_scores
        self.clock.advance(self.seconds)
        ids = [c.id for c in context.candidates]
        s = {**{i: -10.0 for i in ids}, NOT_YET: 0.0, HANDOFF: -9.0, NONE: -9.0}
        s.update({k: v for k, v in self.table.get(pending, {NOT_YET: 5.0}).items() if k in s})
        row = row_from_scores(s, ids)
        row["shortlist"] = ids[:16]
        return row

    def warm(self, context) -> float:          # the screen encode at a step's start
        self.clock.advance(ENCODE_S)
        return ENCODE_S * 1000


def _window(app: str) -> dict:
    from mac_fixtures import el
    d = DESK[app]
    kids = []
    for label, role, frame in d["elements"]:
        if role == "AXTextField":
            kids.append(el(role, frame, subrole="AXSearchField", placeholder=label, actions=()))
        elif label == "Share":
            kids.append(el(role, frame, description=label, actions=()))      # no AXPress: by coordinates
        else:
            kids.append(el(role, frame, description=label))
    return el("AXWindow", d["frame"], title=d["title"], children=kids)


def _world(mp, tmp):
    from fake_macos import World
    from test_live_hands import finder_menubar
    w = World()
    D = DESK
    w.add_app("Finder", D["Finder"]["bundle"], D["Finder"]["pid"], finder_menubar(), _window("Finder"), front=True,
              focused={"role": "AXTextField", "description": "Search", "value": ""})
    w.add_app("Terminal", D["Terminal"]["bundle"], D["Terminal"]["pid"], {"role": "AXMenuBar", "children": []},
              _window("Terminal"), focused={"role": "AXTextArea", "description": "shell", "value": ""})
    w.add_app("TextEdit", D["TextEdit"]["bundle"], D["TextEdit"]["pid"], {"role": "AXMenuBar", "children": []},
              _window("TextEdit"), focused={"role": "AXTextArea", "description": "document", "value": ""})
    w.front_pid = D["Finder"]["pid"]
    w.launchable["Spotify"] = (D["Spotify"]["bundle"], D["Spotify"]["pid"], None, None)
    w.tool_result["osascript"] = (0, "false\n", "")          # Terminal: the selected tab is idle
    d = os.path.join(tmp, "Spotify.app")
    os.makedirs(d, exist_ok=True)
    w.installed = [{"name": "Spotify", "path": d, "root": tmp, "bundle_id": D["Spotify"]["bundle"]}]
    w.install(mp)
    return w


def simulated_screen(sc: Scenario) -> dict:
    """The simulated desktop for the replay's drawing: every app's window and elements (DESK), which apps are
    running when the scenario starts and which one is in front."""
    shown = {"Finder"} | {ln.front for ln in sc.lines}        # the other apps run without a window in the drawing
    apps = {name: {"frame": d["frame"], "title": d["title"], "running": name in shown,
                   "elements": [{"label": lb, "frame": fr} for lb, _, fr in d["elements"]]}
            for name, d in DESK.items()}
    return {"size": [1440, 900], "note": "simulated desktop (a drawing of the test fixture), not a capture of a real Mac",
            "front": sc.lines[0].front, "apps": apps}


def record(sc: Scenario) -> dict:
    import tempfile

    import pytest

    from fastcu.live import hands as H
    from fastcu.live.macos import MacOps
    from fastcu.live.policy_whenbig import WhenbigPolicy, load_settings
    from fastcu.live.screen import Capturer
    from fastcu.live.session import Session
    from fastcu.live.speech import END, WORD, WordEvent
    from fastcu.live.trace import Trace
    from fastcu.mac import ax
    from fastcu.ui.engine import ObservedBig, Translator

    with tempfile.TemporaryDirectory() as tmp, pytest.MonkeyPatch.context() as mp:
        world = _world(mp, tmp)
        mp.setenv("HOME", tmp)                  # folder lookups see an empty home folder
        clock = Clock()
        mp.setattr(time, "monotonic", clock)
        mp.setattr(time, "perf_counter", clock)
        mp.setattr(time, "sleep", clock.advance)
        events: list[dict] = []
        tr = Translator(events.append, clock=clock, mode=sc.mode, source="demo")
        small = Model(sc.small, clock, SMALL_S)
        big = ObservedBig(Model(sc.big, clock, BIG_S), tr)
        settings = load_settings("balanced", "95", fast_path=True, pair="v2", live_text=True, text_start="hold")
        policy = WhenbigPolicy(small, big, settings)
        reader = ax.MacReader()
        capturer = Capturer(reader, app_scanner=lambda: world.installed)
        real_capture = capturer.capture

        def capture():
            scr = real_capture()
            clock.advance(CAPTURE_S)
            scr.timings_ms["capture_total"] = CAPTURE_S * 1000
            return scr
        capturer.capture = capture
        hands = H.Hands(MacOps(reader))
        real_execute = hands.execute

        def execute(plan, dry_run=True):
            r = real_execute(plan, dry_run=dry_run)
            s = 0.0 if dry_run or plan.problem or r.status not in (H.DONE, H.FAILED) else ACT_S.get(plan.kind, 0.05)
            clock.advance(s)
            r.ms = round(s * 1000, 1)
            return r
        hands.execute = execute
        answers: list[bool] = []

        def ask(q):
            clock.advance(ANSWER_S)
            return answers.pop(0) if answers else False
        out: list[str] = []
        ho = None
        if sc.handoff is not None:
            from fastcu.agent import Handoff
            mp.setattr(MacOps, "screenshot", lambda self: placeholder_shot())
            ho = Handoff({"handoff.mode": sc.handoff, "handoff.provider": "anthropic",
                          "handoff.model": "claude-opus-5-5", "handoff.max_steps": 20, "handoff.max_seconds": 180.0,
                          "handoff.aws_region": ""}, env={}, check=lambda: (True, ""),
                         client_factory=lambda: FakeModel(sc.agent, clock))
            tr.handoff_status = ho.status()
        sess = Session(policy, capturer, hands, trace=Trace(None), out=out.append, ask=ask,
                       dry_run=sc.mode != "act", settle_s=0.3, small=small, observer=tr, handoff=ho)
        tr.hello()
        clock.advance(0.6)
        tr.set_listening(True)                  # the shortcut was pressed
        clock.advance(0.5)
        for line in sc.lines:
            world.front_pid = DESK[line.front]["pid"]
            if line.answer is not None:
                answers.append(line.answer)
            start = clock()
            ws = line.text.split()
            for i, w in enumerate(ws):
                clock.t = max(clock(), start + i / WPS)
                sess.on_event(WordEvent(WORD, w, t=clock()))
            clock.t = max(clock(), start + (len(ws) - 1) / WPS + EOS_S)
            sess.on_event(WordEvent(END, t=clock()))
            clock.advance(GAP_S)
        tr.set_listening(False)
        clock.advance(1.0)
        log = [o.replace(tmp, FAKE_APPS).replace(FAKE_APPS + "\\", FAKE_APPS + "/") for o in out]
        events = json.loads(json.dumps(events).replace(json.dumps(tmp)[1:-1], FAKE_APPS).replace(FAKE_APPS + "\\\\", FAKE_APPS + "/"))
    return {"v": 1, "name": sc.name, "short": sc.short, "title": sc.title, "blurb": sc.blurb, "mode": sc.mode, "wps": WPS,
            "lines": [ln.text for ln in sc.lines], "duration": round(clock() - tr.t0, 3),
            "recorded": "fastcu.live.session + WhenbigPolicy + Hands on the simulated Mac, scripted model "
                        "scores, modelled timing (scripts/ui_record_demo.py)",
            "screen": simulated_screen(sc), "scripted": sc.scripted, "events": events, "log": log}


def dumps(script: dict) -> str:
    """One event per line: readable diffs, stable bytes."""
    head = {k: v for k, v in script.items() if k not in ("events", "log")}
    s = json.dumps(head, ensure_ascii=False, indent=1)[:-2]
    ev = ",\n  ".join(json.dumps(e, ensure_ascii=False, sort_keys=False) for e in script["events"])
    lg = ",\n  ".join(json.dumps(x, ensure_ascii=False) for x in script["log"])
    return s + f',\n "events": [\n  {ev}\n ],\n "log": [\n  {lg}\n ]\n}}\n'


def outputs() -> dict[str, str]:
    """Every file this script writes: path -> content."""
    files, scripts = {}, []
    for sc in SCENARIOS:
        script = record(sc)
        scripts.append(script)
        files[os.path.join(DEMO, sc.name + ".json")] = dumps(script)
    files[os.path.join(DEMO, "scripts.js")] = (
        "// written by scripts/ui_record_demo.py from demo/*.json: do not edit (file:// pages cannot fetch JSON)\n"
        "window.FASTCU_DEMO_SCRIPTS = [\n" + ",\n".join(dumps(s).rstrip("\n") for s in scripts) + "\n];\n")
    files[os.path.join(HUD, "preview.html")] = build_preview(files[os.path.join(DEMO, "scripts.js")])
    return files


def build_preview(scripts_js: str) -> str:
    """demo.html with every stylesheet and script inlined: one self-contained page."""
    import re
    with open(os.path.join(HUD, "demo.html"), encoding="utf-8") as f:
        page = f.read()

    def css(m):
        with open(os.path.join(HUD, m.group(1)), encoding="utf-8") as f:
            return "<style>\n" + f.read() + "</style>"

    def js(m):
        if m.group(1) == "demo/scripts.js":
            body = scripts_js
        else:
            with open(os.path.join(HUD, m.group(1)), encoding="utf-8") as f:
                body = f.read()
        return "<script>\n" + body.replace("</script", "<\\/script") + "</script>"
    page = re.sub(r'<link rel="stylesheet" href="([^"]+)">', css, page)
    page = re.sub(r'<script src="([^"]+)"></script>', js, page)
    return page.replace("<!-- preview:build -->", "<!-- single-file build of fastcu/ui/hud/demo.html, written by "
                        "scripts/ui_record_demo.py: do not edit -->")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="only check that the written files are up to date")
    a = ap.parse_args(argv)
    files = outputs()
    stale = []
    for path, content in files.items():
        old = open(path, encoding="utf-8").read() if os.path.exists(path) else None
        if old != content:
            stale.append(os.path.relpath(path, ROOT))
            if not a.check:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8") as f:
                    f.write(content)
    if a.check:
        print("out of date: " + ", ".join(stale) if stale else "up to date")
        return 1 if stale else 0
    print(f"wrote {len(stale)} of {len(files)} files" + (": " + ", ".join(stale) if stale else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
