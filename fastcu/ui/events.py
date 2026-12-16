"""The interface's wire format: engine -> interface EVENTS and interface -> engine COMMANDS.

Every message is a plain JSON-able dict with a version field. The HUD (fastcu/ui/hud/) is driven only
by events (`window.fastcu.onEvent(e)`) and answers only with commands (one bridge function); the Mac
shell (fastcu/ui/mac.py) carries them across, the demo player replays recorded lists of them.

    {"v": 1, "type": "word", "t": 1.2, "i": 1, "text": "spotify"}          an event
    {"v": 1, "cmd": "confirm", "id": 3, "answer": "no"}                   a command

EVENTS (field "type"; every event also has "v" and "t" = seconds since the engine started):

  hello          mode, engine ("fastcu"), source ("live" | "demo")          first event; the HUD resets
                 optional: voice (bool: a microphone is attached; false: typed input only)
  mode           mode ("show" | "act"), pending (bool: applies when the current command is over)
  state          state (STATES), prev
  command        phase ("start" | "end"), utterance (end), stopped (end, bool)
  word           i (index in the command), text, revised (bool: replaces word i; not emitted yet)
  step           step, app (front app at the capture), candidates (count), capture_ms, rescreen (bool)
  action         id, candidate, kind, tier, label ("Open Spotify"), past ("Opened Spotify"),
                 would ("Would open Spotify"), app, rect ([x, y, w, h] screen points, top-left origin, or
                 null), words (indices of the heard words of the step), trigger (index of the deciding
                 word), own (acted on its own, mid-sentence), end_signal (null | "connective" |
                 "end_of_speech"), who, mode ("show" | "act")
  typing         action, phase (start | update | commit | cancel | stop), text, target ("Finder: search"),
                 enter (bool: the commit presses Enter), live ("type" | "reissue" | "preview"), removed
                 (characters taken back, cancel), reason
  confirm        id, action, what, text (the full free text, or null), reason, asked (false in Show me:
                 the question would be asked; the engine does not wait)
  confirm_result id, answer ("yes" | "no")
  result         action (or null), status (RESULTS), label, why (a few words), reason (full), ms
  handoff        text, connected (true: the online agent takes it; false: nothing is sent), and optionally
                 route ("local" | "online") and note (local: "Needs the online agent. Local only is on.")
  handoff_mode   mode ("local" | "online"), available (bool: online could be switched on now), label (the
                 online model, "claude-opus-5-5 · Anthropic API"), why (what is missing when not available)
  agent          the online agent of a hand-off: phase ("start" | "plan" | "end"), label, mode ("show" | "act"),
                 text (plan: the model's plan line; end: what happened), status (end: AGENT_STATUSES, else null),
                 steps, calls, input_tokens, output_tokens (numbers so far). Each of its actions is an `action`
                 (kind "agent", rect around the click point when it has one) with its `result`, and a risky one
                 a `confirm`
  timing         action, word_to_action_ms, own
  level          level (0..1: the microphone's level, about 12 per second while listening; optional: the
                 HUD's orb follows it when it arrives and breathes on its own when it does not)
  error          where, message
  note           text, sub (may be ""), tone ("" | "warn"): one line from the engine that no action on the
                 computer shows ("I’ll remember Sam’s email")

COMMANDS (field "cmd"; every command also has "v"):

  ready                          the page has loaded (the engine answers with hello + the current state)
  listen         on (bool)       start / stop listening (microphone)
  stop                           stop everything now (the stop button, Esc Esc, the shortcut while active)
  confirm        id, answer      "yes" | "no" for the pending confirmation (never sent by a timer)
  word           text            typed text: a word, or (HUD v2) the whole typed command; split at spaces
  end                            end of the typed command (Return in the text field)
  mode           mode            "show" | "act"
  handoff_mode   mode            "local" | "online" (the engine answers with a handoff_mode event: online only when
                                 credentials are there; otherwise it stays local and says why)
  layout         width, height,  the HUD's size in points and its rounded shapes [x, y, w, h, radius] from the
                 surfaces,       top left (for the Mac shell: it fits its panel and masks the material to the
                 visible         shapes; the engine ignores it). visible (bool, optional): false = the HUD shows
                                 nothing now (not listening): the shell takes its panel off the screen
  focus          on (bool)       the HUD's text field got / lost the keyboard focus (for the Mac shell: its
                                 panel may be the key window only while the field or a card needs it; the
                                 engine ignores it)

Nothing here talks to a network; the engine and the page run on the same Mac. (In online mode the engine's
agent talks to the model provider, docs/handoff.md; the page never does.)

Version: still 1. The hand-off additions (events handoff_mode and agent, the optional handoff fields route and
note, the command handoff_mode) only add: a v1 consumer that does not know them ignores them (the HUD skips
unknown event types), and no existing field changed meaning. HUD v2 (2026-12-15) again only adds: the event
`level`, the optional `voice` of hello and the optional `visible` of the layout command.
"""
from __future__ import annotations

VERSION = 1

STATES = ("idle", "listening", "thinking", "acting", "typing", "confirming", "handed_off", "stopped")
MODES = ("show", "act")                       # Show me = dry run, Act = really do it (the --ui default)
RESULTS = ("done", "failed", "unsupported", "blocked", "dry_run", "declined", "stale", "none", "ignored")
HANDOFF_MODES = ("local", "online")
AGENT_PHASES = ("start", "plan", "end")
AGENT_STATUSES = (None, "done", "shown", "stopped", "declined", "limit", "refused", "max_tokens", "failed")
TYPING_PHASES = ("start", "update", "commit", "cancel", "stop")

_NUM = (int, float)
_OPT_STR = (str, type(None))
_OPT_NUM = (int, float, type(None))
_RECT = (list, type(None))

# type -> {field: allowed python types}; "v", "type", "t" are checked for every event
EVENTS: dict[str, dict[str, tuple]] = {
    "hello": {"mode": (str,), "engine": (str,), "source": (str,)},
    "mode": {"mode": (str,), "pending": (bool,)},
    "state": {"state": (str,), "prev": _OPT_STR},
    "command": {"phase": (str,)},
    "word": {"i": (int,), "text": (str,), "revised": (bool,)},
    "step": {"step": (int,), "app": _OPT_STR, "candidates": (int,), "capture_ms": _OPT_NUM, "rescreen": (bool,)},
    "action": {"id": (int,), "candidate": (str,), "kind": (str,), "tier": _OPT_STR, "label": (str,), "past": (str,),
               "would": (str,), "app": _OPT_STR, "rect": _RECT, "words": (list,), "trigger": (int, type(None)),
               "own": (bool,), "end_signal": _OPT_STR, "who": _OPT_STR, "mode": (str,)},
    "typing": {"action": (int, type(None)), "phase": (str,), "text": (str,), "target": (str,), "enter": (bool,),
               "live": (str,), "removed": (int,), "reason": (str,)},
    "confirm": {"id": (int,), "action": (int, type(None)), "what": (str,), "text": _OPT_STR, "reason": (str,),
                "asked": (bool,)},
    "confirm_result": {"id": (int,), "answer": (str,)},
    "result": {"action": (int, type(None)), "status": (str,), "label": (str,), "why": (str,), "reason": (str,),
               "ms": _NUM},
    "handoff": {"text": (str,), "connected": (bool,)},
    "handoff_mode": {"mode": (str,), "available": (bool,), "label": (str,), "why": (str,)},
    "agent": {"phase": (str,), "label": (str,), "mode": (str,), "text": (str,), "status": _OPT_STR, "steps": (int,),
              "calls": (int,), "input_tokens": (int,), "output_tokens": (int,)},
    "timing": {"action": (int, type(None)), "word_to_action_ms": _OPT_NUM, "own": (bool,)},
    "error": {"where": (str,), "message": (str,)},
    "level": {"level": _NUM},
    "note": {"text": (str,), "sub": (str,), "tone": (str,)},
}
# optional fields per type (checked when present)
OPTIONAL: dict[str, dict[str, tuple]] = {
    "hello": {"voice": (bool,)},
    "command": {"utterance": (str,), "stopped": (bool,)},
    "handoff": {"route": (str,), "note": (str,)},
}

COMMANDS: dict[str, dict[str, tuple]] = {
    "ready": {},
    "listen": {"on": (bool,)},
    "stop": {},
    "confirm": {"id": (int,), "answer": (str,)},
    "word": {"text": (str,)},
    "end": {},
    "mode": {"mode": (str,)},
    "layout": {"width": _NUM, "height": _NUM},
    "focus": {"on": (bool,)},
    "handoff_mode": {"mode": (str,)},
}

CMD_OPTIONAL: dict[str, dict[str, tuple]] = {"layout": {"surfaces": (list,), "visible": (bool,)}}

_ENUMS = {("state", "state"): STATES, ("mode", "mode"): MODES, ("hello", "mode"): MODES,
          ("action", "mode"): MODES, ("result", "status"): RESULTS, ("typing", "phase"): TYPING_PHASES,
          ("command", "phase"): ("start", "end"), ("confirm_result", "answer"): ("yes", "no"),
          ("hello", "source"): ("live", "demo"), ("handoff", "route"): HANDOFF_MODES,
          ("handoff_mode", "mode"): HANDOFF_MODES, ("agent", "phase"): AGENT_PHASES, ("agent", "mode"): MODES,
          ("agent", "status"): AGENT_STATUSES}
_CMD_ENUMS = {("confirm", "answer"): ("yes", "no"), ("mode", "mode"): MODES, ("handoff_mode", "mode"): HANDOFF_MODES}


def event(type_: str, t: float, **fields) -> dict:
    """One engine event (validated)."""
    e = {"v": VERSION, "type": type_, "t": round(float(t), 3), **fields}
    validate_event(e)
    return e


def command(cmd: str, **fields) -> dict:
    c = {"v": VERSION, "cmd": cmd, **fields}
    validate_command(c)
    return c


def _check(kind: str, name: str, d: dict, spec: dict, optional: dict, enums: dict) -> None:
    for f, types in spec.items():
        if f not in d:
            raise ValueError(f"{kind} {name!r}: missing field {f!r}")
        if not isinstance(d[f], types) or (isinstance(d[f], bool) and bool not in types and int in types):
            raise ValueError(f"{kind} {name!r}: field {f!r} has type {type(d[f]).__name__}")
    for f, types in optional.items():
        if f in d and not isinstance(d[f], types):
            raise ValueError(f"{kind} {name!r}: field {f!r} has type {type(d[f]).__name__}")
    for (n, f), allowed in enums.items():
        if n == name and f in d and d[f] not in allowed:
            raise ValueError(f"{kind} {name!r}: {f}={d[f]!r} is not one of {allowed}")


def validate_event(e: dict) -> None:
    if not isinstance(e, dict) or e.get("v") != VERSION:
        raise ValueError(f"not a v{VERSION} event: {e!r}")
    name = e.get("type")
    if name not in EVENTS:
        raise ValueError(f"unknown event type {name!r}")
    if not isinstance(e.get("t"), _NUM) or isinstance(e.get("t"), bool):
        raise ValueError(f"event {name!r}: field 't' must be a number")
    _check("event", name, e, EVENTS[name], OPTIONAL.get(name, {}), _ENUMS)
    if name == "action" and e["rect"] is not None and (len(e["rect"]) != 4 or
                                                       not all(isinstance(x, _NUM) for x in e["rect"])):
        raise ValueError(f"event 'action': rect must be [x, y, w, h], got {e['rect']!r}")
    if name == "level" and (isinstance(e["level"], bool) or not 0.0 <= e["level"] <= 1.0):
        raise ValueError(f"event 'level': level must be a number in 0..1, got {e['level']!r}")


def validate_command(c: dict) -> None:
    if not isinstance(c, dict) or c.get("v") != VERSION:
        raise ValueError(f"not a v{VERSION} command: {c!r}")
    name = c.get("cmd")
    if name not in COMMANDS:
        raise ValueError(f"unknown command {name!r}")
    _check("command", name, c, COMMANDS[name], CMD_OPTIONAL.get(name, {}), _CMD_ENUMS)
