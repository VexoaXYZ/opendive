"""Free-text routes, live: START typing as soon as it is clear which route this is, COMMIT (Enter) later
(results/live-text-v1).

The owner (2026-12-14): "for free text can we type text in real time but for hitting enter we can wait
until we are confident?" A free-text route is a candidate with non-empty `slots` (Type text, Search the
web, Spotify play / search, Run shell command, New note with text, ...). Its step is split in two:

  START   which free-text route this is, decided mid-sentence (`start`); the session opens the field and
          types the slot filler's running text word by word (`typed_text`).
  COMMIT  Enter, at the end of the step: end of speech, or a connective that `connective_splits` says
          really starts a new command (inside typing mode a connective is text by default).
          `commit_early` exists for completeness; the dev-fitted answer is "never before the pause".

Pure functions on one moment's rows; no macOS, no session, no model. Thresholds come from a JSON written
by scripts/live_text_settings.py (fitted on the pilot-v3 dev split only; `load_settings`).

Rows: the small model's row (logits; best_cand, best_cand_score, second_cand_score, fixed) and the 2B's
row (probabilities, same fields) as fastcu.whenbig reads them. `candidates_by_id`: Context.by_id().
"""
from __future__ import annotations

import json
import math
import os
from typing import Iterable, Mapping

from .eos import no_wait_choice
from .live.pairs import live_text_settings_path
from .schema import HANDOFF, NONE, NOT_YET, SPECIALS

EPS = 1e-12
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SETTINGS = live_text_settings_path()      # the live pair's file (fastcu/live/pairs.py "live_text"), or None
SIGNALS = ("small", "big", "big+lean", "own", "off")


def takes_text(cid: str | None, candidates_by_id: Mapping) -> bool:
    """The candidate is a route with free-text slots on this screen."""
    c = candidates_by_id.get(cid) if cid else None
    return c is not None and bool(getattr(c, "slots", None))


def streamable(cid: str | None, candidates_by_id: Mapping) -> bool:
    """A free-text route whose text can be typed as it is spoken: exactly one slot (Send message has
    recipient + text in two fields: it is not typed live, it waits for the end as today)."""
    c = candidates_by_id.get(cid) if cid else None
    return c is not None and len(getattr(c, "slots", None) or ()) == 1


# ---------------------------------------------------------------- features of one moment

def small_margins(small: Mapping) -> dict:
    """Small model (logits): best candidate over the runner-up candidate (m12), over the best abstain
    (hand off / none: mab) and over wait (mw = -fastcu.whenbig.gate_margin)."""
    b = small.get("best_cand_score")
    if b is None:
        return {"m12": -math.inf, "mab": -math.inf, "mw": -math.inf}
    fx = small["fixed"]
    s2 = small.get("second_cand_score")
    return {"m12": b - s2 if s2 is not None else math.inf, "mab": b - max(fx[HANDOFF], fx[NONE]),
            "mw": b - fx[NOT_YET]}


def _lg(p) -> float:
    return math.log(max(float(p), EPS))


def big_answer(big: Mapping) -> str:
    """The 2B's best answer other than wait (fastcu.eos.no_wait_choice, same tie order)."""
    try:
        return no_wait_choice(dict(big))
    except ValueError:
        return NONE


def big_margins(big: Mapping) -> dict:
    """2B (probabilities, log space): its best candidate over its other non-wait answers (runner-up
    candidate, hand off, none: mo) and over wait (mw = fastcu.whenbig.act_margin)."""
    pb = big.get("best_cand_score")
    fx = big.get("fixed") or {}
    if pb is None or NOT_YET not in fx:
        return {"mo": -math.inf, "mw": -math.inf}
    other = max(big.get("second_cand_score") or 0.0, fx.get(HANDOFF, 0.0), fx.get(NONE, 0.0))
    return {"mo": _lg(pb) - _lg(other), "mw": _lg(pb) - _lg(fx[NOT_YET])}


# ---------------------------------------------------------------- START

def small_start(small: Mapping, candidates_by_id: Mapping, st: Mapping) -> str | None:
    """Signal (a): the small model's best candidate is a free-text route with margins over the
    runner-up / abstain / wait at or above st["small"] {m12, mab, mw}."""
    cid = small.get("best_cand")
    if not streamable(cid, candidates_by_id):
        return None
    m, t = small_margins(small), st["small"]
    return cid if all(m[k] >= t[k] for k in ("m12", "mab", "mw")) else None


def big_start(big: Mapping | None, candidates_by_id: Mapping, st: Mapping) -> str | None:
    """Signal (b): the 2B's best non-wait answer is a free-text route with a margin over its other
    non-wait answers >= st["big"]["mo"] and over wait >= st["big"]["mw"] (may be -inf: the 2B may say
    "not yet" about the END of the text while knowing the route)."""
    if not big:
        return None
    cid = big_answer(big)
    if cid in SPECIALS or not streamable(cid, candidates_by_id):
        return None
    m, t = big_margins(big), st["big"]
    return cid if m["mo"] >= t["mo"] and m["mw"] >= t["mw"] else None


def lean(small: Mapping, candidates_by_id: Mapping, st: Mapping) -> bool:
    """Signal (c)'s trigger for an extra 2B call when the gate is closed: the small model's best
    candidate is a free-text route with mw >= st["lean"]["mw"]."""
    return (streamable(small.get("best_cand"), candidates_by_id)
            and small_margins(small)["mw"] >= st["lean"]["mw"])


def wants_big(small: Mapping, candidates_by_id: Mapping, st: Mapping, gate_open: bool) -> bool:
    """Does `start` read the 2B's row at this moment? The gate's own call (gate open) always; with
    signal "big+lean" also an EXTRA call when the small model leans to a free-text route."""
    sig = st["signal"]
    if sig in ("big", "own", "small"):
        return gate_open                    # the gate's own call (the 2B's own act on a route is a start too)
    if sig == "big+lean":
        return gate_open or lean(small, candidates_by_id, st)
    return False


# No START on a one-slot route while a route with two or more slots (Send message: recipient + text) is close in the
# 2B's row: "text bobby i missed ..." started Type text at "text bobby" and the message was never sent. g = log p(route)
# - log p(two-slot route) below which the start waits; fitted on the pilot-v3t DEV part (results/typing-data-v1,
# step 5: just above the largest margin of a Type-text start on a dev Send-message step), v3a pair. Needs the
# row's "slot_p" (fastcu.live.brain.D1Which rows); rows without it never block. settings["send_guard"] = None: off.
SEND_GUARD = 6.709


def send_guard_blocks(big: Mapping | None, cid: str | None, candidates_by_id: Mapping, g: float | None) -> bool:
    """A start on one-slot route `cid` waits: a route with two or more slots has log p(cid) - log p(it) < g."""
    if g is None or not big or not cid:
        return False
    sp = big.get("slot_p") or {}
    two = [p for c, p in sp.items() if c != cid and len(getattr(candidates_by_id.get(c), "slots", None) or ()) >= 2]
    if not two:
        return False
    pr = sp.get(cid, big.get("best_cand_score") if big.get("best_cand") == cid else 0.0)
    return _lg(pr) - _lg(max(two)) < g


def start(small_row: Mapping, big_row_or_none: Mapping | None, candidates_by_id: Mapping,
          settings: Mapping, gate_open: bool | None = None) -> str | None:
    """The free-text route to START typing for at this moment, or None.

    `big_row_or_none`: the 2B's row when it was asked at this moment (gate open, or an extra call per
    `wants_big`), else None. `gate_open`: fastcu.whenbig.gate_pass at this moment (computed from
    settings["theta"] when None). Signal per settings["signal"]:
      small     the small model alone (a)
      big       the 2B at gate-open moments (b)
      big+lean  (b) plus extra 2B calls when the small model leans to a free-text route (c)
      own       the 2B's own act today (d): act margin > settings["tau"] on a free-text route
      off       never (today's behaviour)
    Every signal also starts where the 2B acts on its own on a free-text route (d): with
    fastcu.whenbig.decide(hold=...) that act is held, so it becomes a start. No signal starts while
    `send_guard_blocks` (settings["send_guard"], default SEND_GUARD)."""
    r = _start(small_row, big_row_or_none, candidates_by_id, settings, gate_open)
    if r is not None and send_guard_blocks(big_row_or_none, r, candidates_by_id, settings.get("send_guard", SEND_GUARD)):
        return None
    return r


def _start(small_row, big_row_or_none, candidates_by_id, settings, gate_open):
    sig = settings["signal"]
    if sig == "off":
        return None
    if gate_open is None:
        from .whenbig import gate_pass
        gate_open = gate_pass(small_row, settings["theta"])
    big = big_row_or_none if (big_row_or_none and wants_big(small_row, candidates_by_id, settings, gate_open)) else None
    own = None
    if big is not None and gate_open:
        cid = big_answer(big)
        if cid not in SPECIALS and streamable(cid, candidates_by_id) and big_margins(big)["mw"] > settings["tau"]:
            own = cid
    if sig == "own":
        return own
    if sig == "small":
        return small_start(small_row, candidates_by_id, settings) or own
    return big_start(big, candidates_by_id, settings) or own


# ---------------------------------------------------------------- TEXT so far

TYPING_MODES = ("raw", "hold", "agree", "lag1", "agree+hold", "pointer")
DEFAULT_TYPING_MODE = "agree"                # the dev-fitted mode (results/live-text-v1, Q2)
LEADING = ("the", "a", "an", "my")          # a leading article: the filler drops it once the noun is complete
TAIL_STARTS = ("on", "in", "for", "via", "please")


def typed_text(value: str, prev_value: str | None = None, mode: str = "raw",
               hold_back: Iterable[str] = TAIL_STARTS) -> str:
    """What to show in the field now (not at the end of the step: there the whole value is typed).
    `value`: the slot filler's value for the words heard so far; `prev_value`: its value one word ago.
      raw        the value as it is
      hold       minus trailing words that may begin a tail ("on" of "on spotify"), and minus a leading
                 article while it is the only word ("the" of "the wifi password")
      agree      only the words on which this value and the previous one agree (longest common prefix):
                 a word is typed once two successive fills keep it
      lag1       the value minus its last word
      agree+hold both"""
    ws = value.split()
    if mode in ("agree", "agree+hold"):
        pv = (prev_value or "").split()
        k = 0
        while k < min(len(ws), len(pv)) and ws[k] == pv[k]:
            k += 1
        ws = ws[:k]
    elif mode == "lag1":
        ws = ws[:-1]
    if mode in ("hold", "agree+hold"):
        hb = set(hold_back)
        while ws and ws[-1].lower() in hb:
            ws = ws[:-1]
        if ws and ws[0].lower() in LEADING:
            ws = ws[1:]
    return " ".join(ws)


def pointer_text(words: list[str], start_of, typing_at: int) -> str:
    """Typing mode "pointer" (results/typing-data-v1, the start-pointer view): the text's first word is chosen once
    and kept -- the first time the slot filler's best start word (`start_of(k)`: 0-based, on the step's first k
    words) is the same on two successive prefixes from the typing start on -- and the field shows the words from it
    to the word before the latest one. Nothing is shown until the start is chosen. The committed value is still
    the filler's span (`committed_text`). A start beyond the words heard shows nothing."""
    prev = None
    for k in range(max(typing_at, 1), len(words) + 1):
        s = start_of(k)
        if prev is not None and s == prev:
            return " ".join(words[s:len(words) - 1])
        prev = s
    return ""


def edit(typed: str, new: str) -> tuple[int, str]:
    """(words to delete from the end of `typed`, words to append) to turn the field into `new`."""
    a, b = typed.split(), new.split()
    k = 0
    while k < min(len(a), len(b)) and a[k] == b[k]:
        k += 1
    return len(a) - k, " ".join(b[k:])


def committed_text(fill, words: list[str], kept_at: Iterable[int] = ()) -> str:
    """The slot value to type / commit. `fill(words) -> value` is the slot filler; `kept_at`: word counts of
    the step at which a connective was KEPT as text (connective_splits said no). The filler was trained on
    commands where "and" ends the value, so on its own it cuts "i will be there at five and bring the snacks"
    at "and" even when the connective was judged to be text: from the first kept connective on, every word
    is text."""
    ks = sorted(k for k in kept_at if 0 < k < len(words))
    if not ks:
        return fill(words)
    head = fill(words[:ks[0]])
    return " ".join(w for w in [head] + list(words[ks[0]:]) if w)


# ---------------------------------------------------------------- END of text: a connective in typing mode

def connective_splits(started: str | None, *, fast_hit: str | None, big_act: str | None,
                      candidates_by_id: Mapping | None = None, settings: Mapping | None = None) -> bool:
    """In typing mode (a free-text route `started`), a connective ("and", "then", "after that") was heard.
    Does it start a new command (True: the text ends before the connective, the words from it on are the
    next step) or is it part of the text (False: keep typing)?

    Evidence about the words AFTER the connective, scored as a new step on the current screen, any time
    before the end of speech:
      fast_hit   the app-name fast path fires on them ("and open spotify"): split.
      big_act    the 2B acts on its own on them (fastcu.whenbig.decide, "2b:act", the policy's tau) on a
                 candidate: split, unless it is the started route itself (the text goes on) or
                 settings["split_on_route"] is False and it is another free-text route.
    Nothing clear -> False: extra typed words are easy to delete, a wrong action is not."""
    if fast_hit:
        return True
    if big_act is None or big_act in SPECIALS or big_act == started:
        return False
    if settings is not None and not settings.get("split_on_route", True) and candidates_by_id is not None \
            and takes_text(big_act, candidates_by_id):
        return False
    return True


# ---------------------------------------------------------------- COMMIT

def commit_early(big_row: Mapping | None, started: str, settings: Mapping) -> bool:
    """Press Enter before the pause? Only if settings["commit_bar"] is a number and the 2B's act margin
    on the started route is above it. The dev-fitted value is None (wait for the end of speech)."""
    bar = settings.get("commit_bar")
    if bar is None or not big_row or big_answer(big_row) != started:
        return False
    return big_margins(big_row)["mw"] > bar


# ---------------------------------------------------------------- settings

def load_settings(path: str | None = None, fit: str | None = None) -> dict:
    """The dev-fitted values (fastcu/live/livetext_settings-v3a.json, the v3a pair's): the recommended ones,
    or another fitted signal by its key ("small@1%", "big@0.25%", "big+lean@1%", "own", ...) with the same
    rules."""
    path = path or SETTINGS
    if path is None:
        raise FileNotFoundError("the live pair has no live-text settings file (fastcu/live/pairs.py \"live_text\")")
    with open(path) as f:
        d = json.load(f)
    st = dict(d["recommended"])
    if fit is not None:
        if fit not in d["signals"]:
            raise ValueError(f"unknown fit {fit!r}; known: {sorted(d['signals'])}")
        st = {k: v for k, v in st.items() if k not in ("small", "big", "lean")}
        st.update(d["signals"][fit])
    if st["signal"] not in SIGNALS:
        raise ValueError(f"signal must be one of {SIGNALS}")
    for k in ("small", "big", "lean"):
        if k in st:
            st[k] = {a: (-math.inf if v is None else math.inf if v == "inf" else float(v)) for a, v in st[k].items()}
    return st
