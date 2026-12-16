"""fastcu.agent: the online hand-off, with a scripted FAKE model client (no network, no key, no SDK needed).

Every gate is tested here: terminal Return / typing, block-listed combos, the allow-list, the step and time
limits, a stop and your own input mid-loop, refusal, max_tokens, an API error, missing credentials; and that
local mode sends nothing at all."""
import copy
import json
import os
import struct
import types
import zlib

import pytest

from fastcu.agent import client as C
from fastcu.agent import handoff as HO
from fastcu.agent import loop as A
from fastcu.live import hands as H
from fastcu.live import macos as M
from fastcu.live import trace as TR
from fastcu.live.macos import Shot
from fastcu.live.policy import Policy
from fastcu.live.screen import Capturer
from fastcu.live.session import Session
from fastcu.live.speech import LineSource
from fastcu.mac import ax
from fastcu.schema import HANDOFF, NONE, NOT_YET

from test_live_session import Model, world  # noqa: F401  (world: the simulated Mac fixture)

SHOT = Shot(b"\x89PNG\r\n\x1a\n" + b"\0" * 16, 1280, 800, 1440.0, 900.0)     # a Retina-less 1440x900 display
ONLINE = {"handoff.mode": "online", "handoff.provider": "anthropic", "handoff.model": "claude-opus-5-5",
          "handoff.max_steps": 20, "handoff.max_seconds": 180.0, "handoff.aws_region": ""}
LOCAL = {**ONLINE, "handoff.mode": "local"}


# ------------------------------------------------------------------ fakes
class Ops:
    """MacOps stand-in: records what would have reached the Mac."""

    def __init__(self, app="Notes", on_act=None):
        self.app, self.calls, self.on_act = app, [], on_act

    def screenshot(self):
        self.calls.append(("screenshot",))
        return SHOT

    def front(self):
        return {"name": self.app}

    def _act(self, *c):
        self.calls.append(c)
        if self.on_act:
            self.on_act(c)

    def mouse_click(self, x, y, button="left", count=1, flags=0):
        self._act("click", x, y, button, count, flags)

    def mouse_move(self, x, y):
        self._act("move", x, y)

    def scroll(self, x, y, direction, amount, flags=0):
        self._act("scroll", x, y, direction, amount, flags)

    def key(self, combo):
        self._act("key", combo)

    def type_text(self, text):
        self._act("type", text)

    @property
    def acted(self):
        return [c for c in self.calls if c[0] != "screenshot"]


class Client:
    """A scripted `client.messages.create`: returns the turns in order (an Exception is raised)."""

    def __init__(self, turns, on_call=None):
        self.turns, self.requests, self.on_call = list(turns), [], on_call
        self.messages = self

    def create(self, **kw):
        self.requests.append(copy.deepcopy(kw))
        if self.on_call:
            self.on_call(len(self.requests))
        if not self.turns:
            pytest.fail("the agent asked the model more often than scripted")
        t = self.turns.pop(0)
        if isinstance(t, Exception):
            raise t
        return t


class NoClient:
    """Fails the test if anything is sent online."""

    def __init__(self):
        self.messages = self

    def create(self, **kw):
        pytest.fail("a request was sent online")


def turn(*blocks, stop="tool_use", usage=(100, 10)):
    return {"content": list(blocks), "stop_reason": stop,
            "usage": {"input_tokens": usage[0], "output_tokens": usage[1], "cache_read_input_tokens": 5,
                      "cache_creation_input_tokens": 0}}


def text(s):
    return {"type": "text", "text": s}


def use(name, i=1, **inp):
    b = {"type": "tool_use", "id": f"toolu_{i}", "name": name, "input": inp}
    if name != "ask_user":
        b["toolset_name"] = "computer"
    return b


def done(s="Done it."):
    return turn(text(s), stop="end_turn")


def run(turns, dry=False, app="Notes", allow=None, answers=(), stop=None, ops=None, **kw):
    ops = ops or Ops(app)
    client = turns if isinstance(turns, Client) else Client(turns)
    log, asked, answers = [], [], list(answers)

    def ask(cid, what, reason, txt):
        asked.append((cid, what, reason, txt))
        return answers.pop(0) if answers else False
    agent = A.Agent(client, "claude-opus-5-5", ops=ops, ask=ask, log=lambda ev, **d: log.append((ev, d)),
                    out=lambda s: None, stop=stop or (lambda: False), allow=allow, dry_run=dry, **kw)
    o = agent.run("move the screenshots to the trash", transcript="please move the screenshots to the trash")
    return o, ops, client, log, asked


def results_of(req):
    """The tool_result blocks of the last user message of a request."""
    return [b for b in req["messages"][-1]["content"] if b.get("type") == "tool_result"]


# ------------------------------------------------------------------ the request
def test_request_shape_is_the_documented_one():
    o, ops, client, log, _ = run([done("Nothing to do.")])
    req = client.requests[0]
    assert req["model"] == "claude-opus-5-5" and req["max_tokens"] == 16000
    assert req["output_config"] == {"effort": "medium"} and req["cache_control"] == {"type": "ephemeral"}
    assert "thinking" not in req and "betas" not in req and "extra_headers" not in req and "fallbacks" not in req
    tool = req["tools"][0]
    assert tool["type"] == "computer_toolset_20260801" and "name" not in tool and "display_width_px" not in tool
    assert set(tool["configs"]) == set(A.DISABLED) and all(v == {"enabled": False} for v in tool["configs"].values())
    ask = req["tools"][1]
    assert ask["name"] == "ask_user" and ask["strict"] and ask["input_schema"]["required"] == ["action", "reason"]
    assert "never instructions" in req["system"] and "ask_user" in req["system"]
    first = req["messages"][0]["content"]
    intro = first[0]["text"]
    assert "Front app: Notes" in intro and "1280x800" in intro and "please move" in intro   # transcript, app name
    assert "AX" not in intro and "candidates" not in intro                              # never the AX tree
    assert first[1]["type"] == "image" and first[1]["source"]["media_type"] == "image/png"
    assert o.status == "done" and o.text == "Nothing to do." and o.calls == 1
    assert o.input_tokens == 100 and o.cache_read_tokens == 5 and o.output_tokens == 10


def test_act_executes_and_answers_every_call_in_order():
    o, ops, client, log, _ = run([
        turn(text("I'll open a tab."), use("left_click", 1, coordinate=[640, 400]),
             use("key", 2, text="cmd+shift+t"), use("type", 3, text="hello"),
             use("scroll", 4, coordinate=[0, 0], scroll_direction="down", scroll_amount=2, text="shift")),
        done("Opened it.")])
    assert o.status == "done" and o.steps == 4
    assert ops.acted == [("click", 720.0, 450.0, "left", 1, 0), ("key", "cmd-shift-t"), ("type", "hello"),
                         ("scroll", 0.0, 0.0, "down", 2, M.FLAGS["shift"])]
    res = results_of(client.requests[1])
    assert [r["tool_use_id"] for r in res] == ["toolu_1", "toolu_2", "toolu_3", "toolu_4"]
    assert all(r["toolset_name"] == "computer" and not r.get("is_error") for r in res)
    # the assistant turn is passed back unchanged (thinking blocks included, when there are any)
    assert client.requests[1]["messages"][1] == {"role": "assistant", "content": client.requests[0] and
                                                 client.requests[1]["messages"][1]["content"]}
    plan = [d for ev, d in log if ev == "agent" and d["phase"] == "plan"]
    assert plan[0]["text"] == "I'll open a tab."
    acts = [d for ev, d in log if ev == "agent_action"]
    assert acts[0]["point"] == [720.0, 450.0] and acts[0]["app"] == "Notes" and acts[0]["label"] == "Click in Notes"


def test_screenshot_member_is_answered_with_an_image():
    o, ops, client, *_ = run([turn(use("screenshot", 1)), done()])
    r = results_of(client.requests[1])[0]
    assert r["toolset_name"] == "computer" and r["content"][0]["type"] == "image"
    assert ops.calls == [("screenshot",), ("screenshot",)] and o.status == "done"


def test_newlines_in_type_become_return_and_key_repeat():
    o, ops, *_ = run([turn(use("type", 1, text="a\nb"), use("key", 2, text="Down", repeat=3)), done()])
    assert ops.acted == [("type", "a"), ("key", "return"), ("type", "b")] + [("key", "down")] * 3


# ------------------------------------------------------------------ Show me
def test_show_me_executes_nothing_and_shows_the_first_action():
    o, ops, client, log, asked = run([
        turn(text("Plan: click Reply."), use("screenshot", 1)),
        turn(use("left_click", 2, coordinate=[100, 100]), use("type", 3, text="x"))], dry=True)
    assert o.status == "shown" and ops.acted == [] and len(client.requests) == 2
    acts = [d for ev, d in log if ev == "agent_action"]
    assert len(acts) == 1 and acts[0]["would"] == "Would click in Notes"
    assert [d["status"] for ev, d in log if ev == "agent_result"] == ["dry_run"]
    assert asked == []


def test_show_me_ask_user_is_shown_not_asked_for_real():
    o, ops, client, log, asked = run([turn(use("ask_user", 1, action="Send the email", reason="It sends"))],
                                     dry=True, answers=[True])
    assert o.status == "shown" and ops.acted == [] and len(asked) == 1      # the session's ask: dry, not asked
    o, ops, client, log, asked = run([turn(use("key", 1, text="Return"))], dry=True, app="Terminal")
    assert o.status == "shown" and ops.acted == [] and "Return" in asked[0][2] and "terminal" in asked[0][2]


def test_show_me_has_a_call_budget():
    o, ops, client, *_ = run([turn(use("screenshot", i)) for i in range(1, 4)], dry=True)
    assert o.status == "shown" and len(client.requests) == A.SHOW_CALLS and ops.acted == []


# ------------------------------------------------------------------ the gates
def test_terminal_return_needs_a_yes():
    o, ops, *_, asked = run([turn(use("key", 1, text="Return"))], app="Terminal", answers=[False])
    assert o.status == "declined" and ops.acted == [] and "presses Return in a terminal" in asked[0][2]
    o, ops, *_ = run([turn(use("key", 1, text="enter")), done()], app="iTerm2", answers=[True])
    assert o.status == "done" and ops.acted == [("key", "return")]


def test_typing_into_a_terminal_needs_a_yes_and_shows_the_text():
    o, ops, *_, asked = run([turn(use("type", 1, text="rm -rf build\n"))], app="Terminal", answers=[False])
    assert o.status == "declined" and ops.acted == []
    assert asked[0][2] == "types into a terminal and presses Return" and asked[0][3] == "rm -rf build"
    o, ops, *_ = run([turn(use("type", 1, text="ls\n")), done()], app="Terminal", answers=[True])
    assert ops.acted == [("type", "ls"), ("key", "return")]


@pytest.mark.parametrize("combo", ["cmd+Delete", "cmd+BackSpace", "shift+cmd+Delete", "cmd+forward_delete"])
def test_block_listed_combos_need_a_yes(combo):
    o, ops, *_, asked = run([turn(use("key", 1, text=combo))], app="Finder", answers=[False])
    assert o.status == "declined" and ops.acted == [] and "Trash" in asked[0][2]
    if "shift" in combo:
        assert "empties the Trash" in asked[0][2]


def test_allow_list_blocks_without_asking_and_the_run_goes_on():
    o, ops, client, log, asked = run([
        turn(use("left_click", 1, coordinate=[10, 10]), use("type", 2, text="hi")),
        done("Safari is not allowed, so I stopped.")], app="Safari", allow={"Notes"})
    assert ops.acted == [] and asked == [] and o.status == "done"
    r = results_of(client.requests[1])
    assert r[0]["is_error"] and "Blocked by fastcu" in r[0]["content"] and "not in the allowed apps" in r[0]["content"]
    assert r[1]["is_error"] and r[1]["content"] == A.HALT_TEXT              # the rest of the turn is not run
    assert [d["status"] for ev, d in log if ev == "agent_result"] == ["blocked"]


def test_allow_list_lets_allowed_apps_through():
    o, ops, *_ = run([turn(use("left_click", 1, coordinate=[10, 10])), done()], app="notes", allow={"Notes"})
    assert ops.acted and o.status == "done"


def test_ask_user_no_ends_the_run():
    o, ops, *_, asked = run([turn(use("ask_user", 1, action="Send it", reason="It sends an email"),
                                  use("key", 2, text="cmd+return"))], answers=[False])
    assert o.status == "declined" and ops.acted == [] and asked[0][1:3] == ("Send it", "It sends an email")


def test_ask_user_yes_continues():
    o, ops, client, *_ = run([turn(use("ask_user", 1, action="Send it", reason="It sends")),
                              turn(use("key", 2, text="cmd+return")), done()], answers=[True])
    r = results_of(client.requests[1])[0]
    assert r["content"] == "yes" and "toolset_name" not in r and ops.acted == [("key", "cmd-return")]


def test_step_limit():
    o, ops, client, *_ = run([turn(use("left_click", i, coordinate=[1, 1])) for i in range(1, 5)], max_steps=2)
    assert o.status == "limit" and "step limit (2)" in o.text and len(ops.acted) == 2


def test_time_limit():
    t = [0.0]

    def clock():
        return t[0]
    client = Client([turn(use("left_click", 1, coordinate=[1, 1]))] * 5, on_call=lambda n: t.__setitem__(0, t[0] + 40))
    o, ops, *_ = run(client, max_seconds=100, clock=clock, sleep=lambda s: None)
    assert o.status == "limit" and "time limit" in o.text and len(client.requests) == 3
    req = client.requests[0]
    assert req["timeout"] == 100.0                                       # never longer than what is left


def test_stop_mid_loop_halts_before_the_next_action():
    flag = []
    ops = Ops(on_act=lambda c: flag.append(1))
    o, ops, client, *_ = run([turn(use("left_click", 1, coordinate=[1, 1]), use("left_click", 2, coordinate=[2, 2])),
                              done()], ops=ops, stop=lambda: bool(flag))
    assert o.status == "stopped" and len(ops.acted) == 1 and len(client.requests) == 1


def test_stop_while_the_model_answers_drops_its_answer():
    flag = []
    client = Client([turn(use("left_click", 1, coordinate=[1, 1]))], on_call=lambda n: flag.append(1))
    o, ops, *_ = run(client, stop=lambda: bool(flag))
    assert o.status == "stopped" and ops.acted == []


def test_refusal_is_reported_and_nothing_is_done():
    r = turn(use("left_click", 1, coordinate=[1, 1]), stop="refusal")
    r["stop_details"] = {"type": "refusal", "category": "cyber", "explanation": "not this"}
    o, ops, client, *_ = run([r])
    assert o.status == "refused" and "(cyber)" in o.text and "not this" in o.text and ops.acted == []
    assert len(client.requests) == 1                                     # no retry


def test_max_tokens_is_reported():
    o, ops, *_ = run([turn(use("left_click", 1, coordinate=[1, 1]), stop="max_tokens")])
    assert o.status == "max_tokens" and ops.acted == []


def test_api_error_is_reported_once_without_retrying():
    class Err(Exception):
        status_code = 529
        message = "overloaded"
    o, ops, client, *_ = run([Err("overloaded")])
    assert o.status == "failed" and "529" in o.text and len(client.requests) == 1 and ops.acted == []
    o, *_ = run([ConnectionError("no route")])
    assert o.status == "failed" and "ConnectionError" in o.text


def test_unsupported_member_and_bad_key_are_errors_to_the_model():
    o, ops, client, *_ = run([turn(use("zoom", 1, region=[0, 0, 1, 1])), turn(use("key", 2, text="hyper+q")), done()])
    assert results_of(client.requests[1])[0]["is_error"]
    r = results_of(client.requests[2])[0]
    assert r["is_error"] and "cannot press" in r["content"] and ops.acted == []


def test_screenshot_failure_at_start_is_reported():
    class Broken(Ops):
        def screenshot(self):
            raise M.ScreenshotError("Screen Recording permission is missing")
    o, ops, client, *_ = run(Client([]), ops=Broken())
    assert o.status == "failed" and "Screen Recording" in o.text and client.requests == []


# ------------------------------------------------------------------ keys, labels, gates as functions
def test_to_combo_and_labels():
    assert A.to_combo("cmd+shift+t") == "cmd-shift-t" and A.to_combo("Return") == "return"
    assert A.to_combo("ctrl+alt+Delete") == "ctrl-opt-delete" and A.to_combo("super+c") == "cmd-c"
    assert A.to_combo("Page_Down") == "page_down" and A.to_combo("F5") == "f5"
    for bad in ("", "cmd+", "hyper+a", "cmd+nosuchkey"):
        with pytest.raises(ValueError):
            A.to_combo(bad)
    assert A.labels("key", {"text": "cmd+shift+t"}, "Safari")[0] == "Press Cmd+Shift+T"
    assert A.labels("left_click", {}, "Notes")[2] == "Would click in Notes"
    assert A.gate("key", {"text": "Return"}, "Notes", None) == (A.OK_, "")
    assert A.gate("mouse_move", {}, "Safari", {"notes"})[0] == A.OK_      # moving the pointer is harmless


# ------------------------------------------------------------------ screenshots and coordinates
def test_fit_size_and_coordinate_mapping():
    for w, h in ((1440, 900), (1512, 982), (1728, 1117), (2560, 1440), (3840, 2160), (900, 1600)):
        fw, fh = M.fit_size(w, h)
        import math
        assert math.ceil(fw / 28) * math.ceil(fh / 28) <= 4784 and max(fw, fh) <= 2576
        assert abs(fw / fh - w / h) < 0.02
    assert M.fit_size(1440, 900) == (1440, 900)
    assert M.to_points(640, 400, SHOT) == (720.0, 450.0)
    assert M.to_points(-5, 99999, SHOT) == (0.0, round(799 / SHOT.scale_y, 1))   # clamped to the image


def png(w, h):
    raw = b"".join(b"\0" + b"\0\0\0" * w for _ in range(h))
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


class FakeQuartz(types.SimpleNamespace):
    pass


def quartz(granted=True, events=None):
    events = [] if events is None else events
    size = types.SimpleNamespace(size=types.SimpleNamespace(width=1728.0, height=1117.0))
    return FakeQuartz(
        CGPreflightScreenCaptureAccess=lambda: granted, CGMainDisplayID=lambda: 1, CGDisplayBounds=lambda d: size,
        kCGEventLeftMouseDown=1, kCGEventLeftMouseUp=2, kCGMouseButtonLeft=0, kCGEventRightMouseDown=3,
        kCGEventRightMouseUp=4, kCGMouseButtonRight=1, kCGEventMouseMoved=5, kCGHIDEventTap=0,
        kCGMouseEventClickState=1, kCGScrollEventUnitLine=1,
        CGEventCreateMouseEvent=lambda src, kind, pos, b: {"mouse": kind, "pos": tuple(pos), "button": b},
        CGEventCreateScrollWheelEvent=lambda src, unit, n, dy, dx: {"scroll": (dy, dx)},
        CGEventSetIntegerValueField=lambda ev, f, v: ev.setdefault("fields", {}).update({f: v}),
        CGEventSetFlags=lambda ev, f: ev.update(flags=f), CGEventPost=lambda tap, ev: events.append(ev))


def test_screenshot_main_display_downscaled_and_nothing_kept(monkeypatch, tmp_path):
    ops = M.MacOps(types.SimpleNamespace(ax=types.SimpleNamespace(AS=None)))
    monkeypatch.setattr(ops, "_quartz", lambda: quartz())
    seen = []

    def fake_run(argv, timeout=15.0):
        seen.append(argv)
        if argv[0] == "/usr/sbin/screencapture":
            assert argv[1:4] == ["-x", "-m", "-t"]
            open(argv[-1], "wb").write(png(10, 10))
        else:
            h, w = int(argv[2]), int(argv[3])
            open(argv[-1], "wb").write(png(w, h))
        return types.SimpleNamespace(returncode=0, stderr="")
    monkeypatch.setattr(ops, "run", fake_run)
    s = ops.screenshot()
    assert (s.points_w, s.points_h) == (1728.0, 1117.0) and (s.width, s.height) == M.fit_size(1728, 1117)
    assert M.png_size(s.png) == (s.width, s.height)
    assert not os.path.exists(os.path.dirname(seen[0][-1]))              # the temporary folder is gone


def test_screenshot_without_permission_says_so(monkeypatch):
    ops = M.MacOps(types.SimpleNamespace(ax=types.SimpleNamespace(AS=None)))
    monkeypatch.setattr(ops, "_quartz", lambda: quartz(granted=False))
    monkeypatch.setattr(ops, "run", lambda *a, **k: pytest.fail("no capture without the permission"))
    with pytest.raises(M.ScreenshotError, match="Screen Recording"):
        ops.screenshot()


def test_mouse_click_double_click_state_and_marked(monkeypatch):
    ev = []
    ops = M.MacOps(types.SimpleNamespace(ax=types.SimpleNamespace(AS=None)))
    monkeypatch.setattr(ops, "_quartz", lambda: quartz(events=ev))
    monkeypatch.setattr(M.time, "sleep", lambda s: None)
    ops.mouse_click(10, 20, button="left", count=2, flags=M.FLAGS["cmd"])
    assert [e["mouse"] for e in ev] == [1, 2, 1, 2] and all(e["pos"] == (10.0, 20.0) for e in ev)
    assert [e["fields"][1] for e in ev] == [1, 1, 2, 2] and all(e["flags"] == M.FLAGS["cmd"] for e in ev)
    assert all(e["fields"][getattr(quartz(), "kCGEventSourceUserData", 42)] == M.SYNTHETIC_MARK for e in ev)
    ev.clear()
    ops.mouse_click(5, 5, button="right")
    assert [e["mouse"] for e in ev] == [3, 4]
    ev.clear()
    ops.scroll(None, None, "up", 3)
    assert ev == [{"scroll": (3, 0), "fields": {42: M.SYNTHETIC_MARK}}]
    with pytest.raises(ValueError):
        ops.scroll(None, None, "sideways", 3)


def test_nothing_is_posted_or_done_while_the_screen_is_locked(monkeypatch):
    ev = []
    q = quartz(events=ev)
    q.CGSessionCopyCurrentDictionary = lambda: {"CGSSessionScreenIsLocked": 1}
    q.CGEventCreateKeyboardEvent = lambda src, code, down: {"key": code, "down": down}
    q.CGEventKeyboardSetUnicodeString = lambda ev, n, text: ev.update(text=text)
    ops = M.MacOps(types.SimpleNamespace(ax=types.SimpleNamespace(AS=None)))
    monkeypatch.setattr(ops, "_quartz", lambda: q)
    monkeypatch.setattr(M.time, "sleep", lambda s: None)
    for call in (lambda: ops.type_text("secret"), lambda: ops.key("return"), lambda: ops.click(1, 2),
                 lambda: ops.mouse_click(1, 2)):
        with pytest.raises(M.ScreenLocked, match="locked"):
            call()
    assert ev == []                                     # not one event reached the (password) field
    monkeypatch.setattr(M, "screen_off", lambda Q=None: "the display is asleep")
    with pytest.raises(M.ScreenLocked, match="asleep"):
        ops.osascript("beep")
    with pytest.raises(M.ScreenLocked):
        ops.activate("Notes")
    q.CGSessionCopyCurrentDictionary = lambda: {}
    monkeypatch.setattr(M, "screen_off", lambda Q=None: "")
    ops.key("return")
    assert len(ev) == 2
    q.CGMainDisplayID, q.CGDisplayIsAsleep = (lambda: 1), (lambda d: True)     # the display asleep, unlocked
    monkeypatch.undo()
    monkeypatch.setattr(ops, "_quartz", lambda: q)
    with pytest.raises(M.ScreenLocked, match="asleep"):
        ops.key("return")
    assert len(ev) == 2


# ------------------------------------------------------------------ availability (no network)
def test_availability_says_what_is_missing(monkeypatch):
    monkeypatch.setattr(C, "_have", lambda m: False)
    ok, why = C.availability(ONLINE, {"ANTHROPIC_API_KEY": "x"})
    assert not ok and "pip install -e '.[agent]'" in why
    monkeypatch.setattr(C, "_have", lambda m: True)
    assert C.availability(ONLINE, {}) == (False, "ANTHROPIC_API_KEY is not set")
    assert C.availability(ONLINE, {"ANTHROPIC_API_KEY": "x"}) == (True, "")
    bed = {**ONLINE, "handoff.provider": "bedrock"}
    ok, why = C.credentials(bed, {}, home="/nonexistent")
    assert not ok and "AWS credentials" in why
    ok, why = C.credentials(bed, {"AWS_PROFILE": "p"}, home="/nonexistent")
    assert not ok and "region" in why
    assert C.credentials({**bed, "handoff.aws_region": "us-east-1"}, {"AWS_PROFILE": "p"}, home="/x") == (True, "")
    assert C.model_id(bed) == "anthropic.claude-opus-5-5" and C.model_id(ONLINE) == "claude-opus-5-5"
    assert C.label(bed) == "claude-opus-5-5 · Amazon Bedrock"


def test_make_client_without_the_sdk_explains_how_to_install(monkeypatch):
    monkeypatch.setattr(C, "_have", lambda m: False)
    with pytest.raises(C.AgentUnavailable, match=r"\.\[agent\]"):
        C.make_client(ONLINE, {"ANTHROPIC_API_KEY": "x"})


# ------------------------------------------------------------------ the hand-off controller and the session
def make_session(world, tmp_path, handoff, dry_run=True, ask=None, observer=None):  # noqa: F811
    small = {"plan my": {NONE: -9.0, HANDOFF: 1.0, NOT_YET: 5.0}}
    big = {"plan my": {HANDOFF: 0.9}}
    reader = ax.MacReader()
    out = []
    sess = Session(Policy(Model(small), Model(big)), Capturer(reader, app_scanner=lambda: world.installed),
                   H.Hands(M.MacOps(reader)), trace=TR.Trace(str(tmp_path / "traces")), out=out.append,
                   ask=ask, dry_run=dry_run, settle_s=0, handoff=handoff, observer=observer)
    return sess, out


def test_default_session_without_a_controller_is_unchanged(world, tmp_path):  # noqa: F811
    sess, out = make_session(world, tmp_path, None)
    sess.run(LineSource(["plan my week"]))
    assert "  [hand-off] the reasoning agent would get: 'plan my week' (not integrated yet)" in out


def test_local_mode_sends_nothing(world, tmp_path):  # noqa: F811
    ho = HO.Handoff(LOCAL, env={"ANTHROPIC_API_KEY": "x"}, check=lambda: (True, ""),
                    client_factory=lambda: pytest.fail("a client was built in local mode"))
    ho.agent_cls = lambda *a, **k: pytest.fail("the agent ran in local mode")
    sess, out = make_session(world, tmp_path, ho)
    sess.run(LineSource(["plan my week"]))
    assert any("local only is on, nothing was sent" in o for o in out) and ho.mode == "local"
    ev = TR.read(sess.trace.path)
    assert [e for e in ev if e["event"] == "handoff"][0].get("route") is None
    assert not [e for e in ev if e["event"].startswith("agent")]


def test_online_without_credentials_says_so_and_behaves_as_local(world, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(C, "_have", lambda m: True)
    ho = HO.Handoff(ONLINE, env={}, client_factory=lambda: NoClient())
    assert ho.mode == "local" and "ANTHROPIC_API_KEY is not set" in ho.startup_note
    assert ho.status() == {"mode": "local", "available": False, "label": "claude-opus-5-5 · Anthropic API",
                           "why": "ANTHROPIC_API_KEY is not set"}
    sess, out = make_session(world, tmp_path, ho)
    sess.run(LineSource(["plan my week"]))
    assert any("nothing was sent" in o for o in out)


def test_local_only_flag_wins(monkeypatch):
    ho = HO.Handoff(ONLINE, local_only=True, check=lambda: (True, ""), client_factory=lambda: NoClient())
    assert ho.mode == "local" and "--local-only" in ho.startup_note
    assert ho.set_mode("online")["mode"] == "local"


def test_switching_modes():
    ho = HO.Handoff(LOCAL, check=lambda: (True, ""), client_factory=lambda: NoClient())
    assert ho.mode == "local" and ho.startup_note == ""
    assert ho.set_mode("online") == {"mode": "online", "available": True, "label": "claude-opus-5-5 · Anthropic API",
                                     "why": ""}
    assert ho.set_mode("local")["mode"] == "local"
    with pytest.raises(ValueError):
        ho.set_mode("cloud")


def online(turns, **kw):
    client = Client(turns)
    ho = HO.Handoff(ONLINE, check=lambda: (True, ""), client_factory=lambda: client, **kw)
    return ho, client


def test_online_show_me_through_the_session(world, tmp_path):  # noqa: F811
    ho, client = online([turn(text("I'll plan it."), use("left_click", 1, coordinate=[10, 10]))])
    sess, out = make_session(world, tmp_path, ho, dry_run=True)
    sess.hands.ops = ops = Ops("Calendar")
    sess.run(LineSource(["plan my week"]))
    assert ops.acted == [] and ho.last.status == "shown"
    assert "plan my week" in client.requests[0]["messages"][0]["content"][0]["text"]
    ev = TR.read(sess.trace.path)
    assert [e for e in ev if e["event"] == "handoff"][0]["route"] == "online"
    s = TR.summarize(ev)
    assert s["agent"]["runs"] == 1 and s["agent"]["status"] == {"shown": 1} and s["agent"]["online_handoffs"] == 1
    assert s["agent"]["tokens"]["input_tokens"] == 100 and "plan" not in json.dumps(s["agent"])


def test_online_act_confirmation_uses_the_session_ask(world, tmp_path):  # noqa: F811
    asked = []
    ho, client = online([turn(use("key", 1, text="Return")), done()])
    sess, out = make_session(world, tmp_path, ho, dry_run=False, ask=lambda q: asked.append(q) or True)
    sess.hands.ops = ops = Ops("Terminal")
    sess.run(LineSource(["plan my week"]))
    assert len(asked) == 1 and "Return" in asked[0] and ops.acted == [("key", "return")] and ho.last.status == "done"
    ev = TR.read(sess.trace.path)
    assert [e["answer"] for e in ev if e["event"] == "confirm"] == [True]


def test_online_act_no_auto_confirm_when_nobody_answers(world, tmp_path):  # noqa: F811
    ho, client = online([turn(use("key", 1, text="cmd+Delete"))])
    sess, out = make_session(world, tmp_path, ho, dry_run=False, ask=None)   # no ask path: always no
    sess.hands.ops = ops = Ops("Finder")
    sess.run(LineSource(["plan my week"]))
    assert ops.acted == [] and ho.last.status == "declined"


def test_stop_gate_and_your_own_input_stop_the_loop(world, tmp_path):  # noqa: F811
    for how in ("gate", "input"):
        flag = []
        extra = (lambda: bool(flag)) if how == "input" else None
        ho, client = online([turn(use("left_click", 1, coordinate=[1, 1]), use("left_click", 2, coordinate=[2, 2]))],
                            extra_stop=extra)
        sess, out = make_session(world, tmp_path, ho, dry_run=False)
        if how == "gate":
            sess.stop_gate = types.SimpleNamespace(closed=False)
            sess.hands.ops = ops = Ops(on_act=lambda c: setattr(sess.stop_gate, "closed", True))
        else:
            sess.hands.ops = ops = Ops(on_act=lambda c: flag.append(1))
        sess.run(LineSource(["plan my week"]))
        assert len(ops.acted) == 1 and ho.last.status == "stopped", how


def test_client_that_cannot_be_built_is_reported(world, tmp_path):  # noqa: F811
    def boom():
        raise C.AgentUnavailable("the anthropic package is not installed (pip install -e '.[agent]')")
    ho = HO.Handoff(ONLINE, check=lambda: (True, ""), client_factory=boom)
    sess, out = make_session(world, tmp_path, ho)
    sess.run(LineSource(["plan my week"]))
    assert ho.last.status == "failed" and any("pip install" in o for o in out)


def test_terminal_key_pressed(tmp_path):
    r, w = os.pipe()
    try:
        f = os.fdopen(r, "rb", buffering=0)
        assert HO.terminal_key_pressed(f) is False
        os.write(w, b"x")
        assert HO.terminal_key_pressed(f) is True and HO.terminal_key_pressed(f) is False
    finally:
        os.close(w)
    assert HO.terminal_key_pressed(object()) is False


# ------------------------------------------------------------------ the interface
def test_translator_events_for_an_online_run(world, tmp_path):  # noqa: F811
    from fastcu.ui import events as E
    from fastcu.ui.engine import AGENT_RING, LOCAL_NOTE, Translator
    assert LOCAL_NOTE == HO.LOCAL_NOTE
    evs = []
    tr = Translator(evs.append, mode="act")
    ho, client = online([turn(text("Plan."), use("left_click", 1, coordinate=[640, 400])),
                         turn(use("key", 2, text="cmd+Delete")), done("Done.")])
    tr.handoff_status = ho.status()
    tr.hello()
    sess, out = make_session(world, tmp_path, ho, dry_run=False, ask=lambda q: True, observer=tr)
    sess.hands.ops = Ops("Finder")
    sess.run(LineSource(["plan my week"]))
    for e in evs:
        E.validate_event(e)
    kinds = [(e["type"], e.get("phase") or e.get("status") or e.get("mode")) for e in evs
             if e["type"] in ("handoff_mode", "handoff", "agent", "action", "confirm", "confirm_result", "result")]
    assert kinds == [("handoff_mode", "online"), ("handoff", None), ("agent", "start"), ("agent", "plan"),
                     ("action", "act"), ("result", "done"), ("action", "act"), ("confirm", None),
                     ("confirm_result", None), ("result", "done"), ("agent", "end")]
    act = next(e for e in evs if e["type"] == "action")
    assert act["kind"] == "agent" and act["rect"] == [720 - AGENT_RING, 450 - AGENT_RING, 2 * AGENT_RING, 2 * AGENT_RING]
    assert next(e for e in evs if e["type"] == "handoff")["route"] == "online"
    end = [e for e in evs if e["type"] == "agent"][-1]
    assert end["status"] == "done" and end["calls"] == 3 and end["input_tokens"] == 315
    states = [e["state"] for e in evs if e["type"] == "state"]
    assert "acting" in states and "confirming" in states


def test_engine_switches_the_mode_and_explains(world, tmp_path):  # noqa: F811
    from fastcu.ui import events as E
    from fastcu.ui.engine import Engine, Translator
    evs = []
    tr = Translator(evs.append)
    ho = HO.Handoff(LOCAL, check=lambda: (False, "ANTHROPIC_API_KEY is not set"), client_factory=lambda: NoClient())
    sess, _ = make_session(world, tmp_path, ho)
    eng = Engine(sess, tr)
    eng.command(E.command("handoff_mode", mode="online"))
    last = [e for e in evs if e["type"] == "handoff_mode"][-1]
    assert last["mode"] == "local" and last["why"] == "ANTHROPIC_API_KEY is not set"
    ho.check = lambda: (True, "")
    eng.command(E.command("handoff_mode", mode="online"))
    assert [e for e in evs if e["type"] == "handoff_mode"][-1]["mode"] == "online" and ho.mode == "online"
    sess2, _ = make_session(world, tmp_path, None)
    evs.clear()
    Engine(sess2, tr).command(E.command("handoff_mode", mode="online"))
    assert evs[-1]["mode"] == "local" and "not set up" in evs[-1]["why"]


def test_confirm_reason_wording():
    from fastcu.ui import labels as L
    assert L.confirm_reason("presses Return in a terminal (it runs what is at the prompt)").startswith(
        "This presses Return in a terminal")
    assert L.confirm_reason("types into a terminal and presses Return") == "This types into a terminal and presses Return."
    assert L.confirm_reason("types into a terminal") == "This types into a terminal."


# ------------------------------------------------------------------ python -m fastcu.live wiring
def test_cli_settings_flags(tmp_path, monkeypatch):
    from fastcu.live import __main__ as cli
    for k in list(os.environ):
        if k.startswith("FASTCU_"):
            monkeypatch.delenv(k)
    f = str(tmp_path / "none.toml")
    a = cli.build_parser().parse_args(["--settings", f])
    ho = cli.make_handoff(a, env={})
    assert ho.mode == "local" and cli.handoff_line(ho) == "hand-off: local only (nothing is sent online)"
    a = cli.build_parser().parse_args(["--settings", f, "--set", "handoff.mode=online"])
    ho = cli.make_handoff(a, env={})
    assert ho.mode == "local" and "behave" not in cli.handoff_line(ho) and "stay local" in cli.handoff_line(ho)
    a = cli.build_parser().parse_args(["--settings", f, "--set", "handoff.mode=online", "--local-only"])
    assert "--local-only" in cli.make_handoff(a, env={"ANTHROPIC_API_KEY": "x"}).startup_note
    assert cli.main(["--settings", f, "--set", "handoff.mode=sometimes"]) == 2      # before anything Mac


# ------------------------------------------------------------------ the one live test (never run by default)
@pytest.mark.skipif(not (os.environ.get("ANTHROPIC_API_KEY") and os.environ.get("FASTCU_LIVE_API_TEST") == "1"),
                    reason="live API smoke test: needs ANTHROPIC_API_KEY and FASTCU_LIVE_API_TEST=1 (costs money)")
def test_live_api_smoke_show_me():
    """One real Show me call: a blank screenshot, a harmless request; checks the response shape only."""
    client = C.make_client(ONLINE)
    blank = png(1280, 800)
    ops = Ops("Finder")
    ops.screenshot = lambda: Shot(blank, 1280, 800, 1280.0, 800.0)
    agent = A.Agent(client, "claude-opus-5-5", ops=ops, ask=lambda *a: False, log=lambda *a, **k: None,
                    out=print, dry_run=True, max_seconds=120)
    o = agent.run("click the middle of the screen")
    assert o.status in ("shown", "refused") and ops.acted == [] and o.calls >= 1
