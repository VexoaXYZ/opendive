"""The whenbig policy, live: act mid-sentence as soon as the action is clear (results/whenbig-v1).

    p = WhenbigPolicy(small, big, load_settings("balanced"))      # synchronous 2B calls
    p.begin(context)
    for d in p.hear("open"): ...
    for d in p.end_of_speech(): ...

Per word (one definition: every rule is fastcu.whenbig, called on one moment):

  1. the small model (rc-v2-bienc-s13) scores the pending words; GATE = fastcu.whenbig.gate_pass:
     its wait logit minus its best candidate's logit <= theta (dev-fitted, 95% or 98% recall);
  2. gate open -> the 2B (d1-2b + the whenbig adapter, trained to answer @not_yet) is asked;
     fastcu.whenbig.decide: its best answer other than wait is a candidate with
     log p(candidate) - log p(@not_yet) > tau (dev-fitted per eagerness) -> ACT NOW, on its own;
     otherwise keep listening (an abstain is honoured only at a known end of step);
  3. END SIGNALS stay the fallback, as in fastcu.live.policy: a connective ("and", "then", ...) or
     end of speech makes the end of the step known one word late; the 2B is then always asked and its
     best answer other than wait decides (candidate, hand off or none);
  4. final-tier candidates are flagged `confirm` (fastcu.gate.gated); the session asks first.
  0. Before all of that, the APP-NAME FAST PATH (fastcu.fastpath, on unless settings.fast_path is
     False): the step's words are exactly "[and] open <an app on the list>" -> that app is the answer
     at once, no model call (who = "rule:app", an own fire).

Word handling (connectives, "after that", carried words, live / labelled segmentation) is the
existing live Policy's; only the moment's decision differs.

Settings (`load_settings`): eagerness careful | balanced | eager = the act threshold tau fitted on
dev for a wrong-own-fire budget of 1 / 2 / 3% of steps; gate "95" (default: ~2.1 2B calls per
command) or "98" (~3.0). Values come from fastcu/live/whenbig_settings.json, written by
scripts/whenbig_live_settings.py from results/whenbig-v1 (all fitted on the pilot-v2 dev split).

THE 2B CALL DOES NOT BLOCK LISTENING (async mode, `launch` given). A 2B call takes ~0.4 s on the Mac
and speech arrives at ~2.5 words/s, so:

  * the call starts the moment the gate opens for word k, on the words w1..wk heard so far;
    words keep being accepted (small model, gate) while it runs;
  * the answer is the policy's decision AT WORD k. Acting at k is right by the labels even if more
    words have been spoken since ("open spotify" answered while "and" is being said still fires),
    so the answer is applied whenever it comes back, and the words heard after k start the next
    step (Decision.carry), exactly as if it had fired at k;
  * an answer is DROPPED (stale) only if, by the time it is back, the step was already committed
    (an action fired), the screen changed (a new capture / rescreen: different context), or the
    pending step was reset (stop word, Ctrl-C, end of the command);
  * at most one call runs; a newer gated word while one is in flight goes into ONE waiting slot,
    replacing an older waiting word (that one is dropped before it ever runs). The in-flight call is
    never abandoned: its answer can be a right early fire, and a newer word cannot make it wrong.
    The waiting slot holds the newest words because they carry the most information and their
    answer lands at the same time the dropped one's would have; the queue never grows past one,
    so the 2B never falls further behind than one call;
  * when the end of the step becomes known (connective, end of speech) for a moment whose 2B answer
    is not back, the step "closes": later words are held for the next step, and the end decision is
    taken as soon as the answer arrives (first as an own decision: if it acts on its own it counts as
    an own fire, else the end rule decides).

Synchronous mode (`launch=None`): the 2B is called inline when decide needs it (deterministic: the
typed REPL, the parity test, unit tests).

LIVE TEXT (`settings.live_text`, off by default; docs/live.md "Live text"): free text is typed as it is
spoken, Enter waits for the end decision. Only in live segmentation (labelled segmentation ignores it).
One definition: the decisions are fastcu.livetext's, with the dev-fitted values of the pair's live-text
settings file (fastcu/live/pairs.py "live_text").

  * candidates that take free text (non-empty `slots`) never fire on their own (as with hold_text);
  * START (`fastcu.livetext.start`, asked at every non-terminal decision before the end of the step is
    known): settings.text_start "fitted" (default) = the fitted signal (v3a: "big+lean": the 2B's best
    non-wait answer is a one-slot route with a margin over its other non-wait answers, at gate-open
    moments, plus an EXTRA 2B call when the small model leans to such a route, `livetext.wants_big`);
    "hold" = the hold point (the 2B would act on its own on a one-slot route; no extra call). A started
    candidate gives Decision.typing = "start", typing_for = the candidate. Send message (two slots) is
    never typed live (`livetext.streamable`): it waits for the end as with hold_text. The extra call goes
    through the same async queue as every 2B call, with the same stale rules; it never takes the waiting
    slot from a gated or end-of-step call (a newer gated word does take it from the extra call);
  * every later decision of the step carries typing = "update" (non-terminal) or, on the terminal
    decision that ends the step, "commit" (it answers the typed candidate) or "cancel" (anything else:
    another candidate, @none, @handoff, an own fire elsewhere). Nothing else changes: the step's end
    decision is the usual one (end of speech, a connective per the rule below), synchronous or async.
    Decision.kept: the word counts of the step where a connective was kept as text (the session types
    `livetext.committed_text` of the words, so the slot filler does not cut the text at that "and");
  * connectives while typing (`settings.text_connective`):
      "own"     a connective is text, but the words from the latest connective on are also heard
                as a tentative next step on the same screen; if that step acts on its own (app-name fast
                path, or the 2B over tau on a candidate that is not free text) and `new_command(before,
                after, answer)` agrees (default: always), the end decision is taken at the connective and
                the connective and the words after it are carried to the next step (the session removes
                them from the typed text, commits, and the next step acts on them as usual);
      "own+end" as "own", but another free-text route acting on its own splits too, and at the end of
                speech the tentative step's end decision (the usual end rule, end floor included) splits
                when it is a candidate other than the typed one (it can cut dictation: "simon | and
                garfunkel" opened an app on the probe set; the owner prefers extra words to a wrong action);
      "own+end@m" (the default since 2026-12-14) as "own" (free-text routes acting are held), and at the end
                of speech the tentative step's end decision splits only when it is a candidate that takes NO
                free text and the 2B is sure of it: log p(it) - log max(p(none), p(hand off)) >= END_SPLIT_BAR
                (fitted on the pilot-v3t dev part,
                results/typing-data-v1: next commands run 32 -> 50 of 59 on dev, 35 -> 52 of 59 on 150 held-out
                pilot-v3t train commands; dictations cut 1 -> 1 on dev, 3 -> 4 of 138 held out);
      "text"    a connective is part of the text, the step ends at end of speech;
      "step"    a connective ends the step as it does today (the end decision is taken at it).
"""
from __future__ import annotations

import json
import math
import os
import time
from dataclasses import dataclass, field
from typing import Callable

from .. import livetext as T
from .. import whenbig as W
from ..fastpath import WHO as FAST_WHO, WHO_HEARD, app_heard, app_hit
from .. import skills as SK
from ..boundary import LIVE_CONNECTIVES as CONNECTIVES, connective_lag
from ..gate import gated
from ..schema import HANDOFF, NONE, NOT_YET, SPECIALS, Context
from .pairs import DEFAULT_PAIR, live_text_settings_path, settings_path
from .policy import Decision, Policy

SETTINGS = settings_path()             # the live pair's file (fastcu/live/pairs.py DEFAULT_PAIR)
EAGERNESS = ("careful", "balanced", "eager")
GATES = ("95", "98")
DEFAULT_EAGERNESS = "eager"            # the owner's choice with the v3a pair (2026-12-14); --eagerness changes it
DEFAULT_GATE = "95"
DEFAULT_FAST_PATH = True               # "open spotify" opens Spotify at "spotify" without a model call
OPTIONS = (16, 32)                     # candidates shown to the 2B (the small model's top k)
DEFAULT_END_FLOOR = True                # at an end signal, words the 2B is all but sure are no command do nothing
DEFAULT_HOLD_TEXT = False               # candidates that take free text act only at an end signal (owner asked 2026-12-14)
DEFAULT_OPTIONS = 16                   # as accurate as 32 offline; 266 vs 438 ms per call on the Mac (2026-12-08)
DEFAULT_LIVE_TEXT = False               # free text typed as it is spoken, Enter at the end decision (docs/live.md "Live text")
TEXT_CONNECTIVES = ("own", "own+end", "own+end@m", "text", "step")   # what a connective does while typing (docstring)
DEFAULT_TEXT_CONNECTIVE = "own+end@m"   # since 2026-12-14 (was "own"): held out, next commands run 52 vs 35 of 59, cut 4 vs 3 of 138
TEXT_TYPINGS = T.TYPING_MODES          # live text: how the running text is shown (fastcu.livetext)
DEFAULT_TEXT_TYPING = "pointer"         # since 2026-12-14 (was the fitted "agree"): fewer deletions with slots-v2 (results/typing-data-v1)
TEXT_STARTS = ("fitted", "hold")       # live text START: the pair's fitted signal, or the hold point
DEFAULT_TEXT_START = "fitted"
PROBES = ("own", "own+end", "own+end@m")   # the rules that hear the words after a connective as a tentative step
END_RULES = ("own+end", "own+end@m")   # ... and also take its end decision at the end of speech
END_SPLIT_BAR = 6.406                  # "own+end@m": log p(answer) - log max(p(none), p(hand off)), v3a pair, pilot-v3t dev
                                       # (a pair's live-text settings may carry its own "end_split_bar": WhenbigSettings.end_split_bar)


@dataclass(frozen=True)
class WhenbigSettings:
    eagerness: str
    gate: str
    theta: float                       # gate: wait logit - best candidate logit <= theta
    tau: float                         # act: log p(candidate) - log p(@not_yet) > tau
    fast_path: bool = DEFAULT_FAST_PATH
    options: int = DEFAULT_OPTIONS     # the 2B sees the small model's top `options` candidates (tau is fitted for it)
    floor: float | None = None         # end signal: forced choice with log p(choice) - log p(@not_yet) <= floor -> @none
    hold_text: bool = DEFAULT_HOLD_TEXT  # "play X", "search for X": never act on their own, only at an end signal
    live_text: bool = DEFAULT_LIVE_TEXT  # type free text live; commit at the end decision (implies hold_text's rule)
    text_connective: str = DEFAULT_TEXT_CONNECTIVE   # live text: TEXT_CONNECTIVES
    text_start: str = DEFAULT_TEXT_START             # live text: "fitted" | "hold"
    text_fit: dict | None = field(default=None, compare=False, hash=False, repr=False)  # fastcu.livetext settings
    text_typing: str | None = DEFAULT_TEXT_TYPING   # live text: running-text mode (fastcu.livetext.TYPING_MODES); None = fitted

    def text_signal(self) -> dict:
        """The fastcu.livetext settings the START reads: the fitted ones (text_start "fitted") or the hold
        point (signal "own"), with this policy's gate and act thresholds."""
        base = dict(self.text_fit) if self.text_start == "fitted" and self.text_fit else {"signal": "own"}
        return {**base, "theta": self.theta, "tau": self.tau}

    def end_split_bar(self) -> float:
        """"own+end@m": the pair's fitted bar (its live-text settings' "end_split_bar"), else END_SPLIT_BAR (v3a's)."""
        bar = (self.text_fit or {}).get("end_split_bar")
        return END_SPLIT_BAR if bar is None else float(bar)

    def text_mode(self) -> str:
        """How the running text is shown (fastcu.livetext.typed_text / pointer_text): `text_typing` when set, else
        the fitted mode, else "agree"."""
        return self.text_typing or (self.text_fit or {}).get("typing_mode", T.DEFAULT_TYPING_MODE)

    def describe(self) -> str:
        return (f"eagerness {self.eagerness} (tau {self.tau:.3f}), gate {self.gate}% recall (theta {self.theta:.3f}), "
                f"{self.options} options" + ("" if self.fast_path else ", app-name fast path off")
                + (", end floor off" if self.floor is None else f", end floor {self.floor:.2f}")
                + (", free text waits for the pause" if self.hold_text else "")
                + (f", live text (start: {self._start_name()}, connectives while typing: {self.text_connective})"
                   if self.live_text else ""))

    def _start_name(self) -> str:
        if self.text_start == "hold" or not self.text_fit:
            return "hold point"
        return f"fitted {self.text_fit.get('signal')}"


def load_settings(eagerness: str = DEFAULT_EAGERNESS, gate: str = DEFAULT_GATE, path: str | None = None,
                  fast_path: bool = DEFAULT_FAST_PATH, options: int = DEFAULT_OPTIONS,
                  end_floor: bool = DEFAULT_END_FLOOR, pair: str = DEFAULT_PAIR,
                  hold_text: bool = DEFAULT_HOLD_TEXT, live_text: bool = DEFAULT_LIVE_TEXT,
                  text_connective: str = DEFAULT_TEXT_CONNECTIVE, text_start: str = DEFAULT_TEXT_START,
                  text_path: str | None = None, text_typing: str | None = DEFAULT_TEXT_TYPING) -> WhenbigSettings:
    """The dev-fitted thresholds of a model pair (`pair`, or an explicit settings file `path`). Live text with
    the fitted START also reads the pair's live-text settings file (or `text_path`); a pair without one
    raises ValueError (use text_start "hold")."""
    path = path or settings_path(pair)
    if eagerness not in EAGERNESS:
        raise ValueError(f"eagerness must be one of {EAGERNESS}, got {eagerness!r}")
    gate = str(gate).rstrip("%")
    if gate not in GATES:
        raise ValueError(f"gate must be one of {GATES} (recall %), got {gate!r}")
    if options not in OPTIONS:
        raise ValueError(f"options must be one of {OPTIONS} (the act threshold is fitted per value), got {options!r}")
    if text_connective not in TEXT_CONNECTIVES:
        raise ValueError(f"text_connective must be one of {TEXT_CONNECTIVES}, got {text_connective!r}")
    if text_start not in TEXT_STARTS:
        raise ValueError(f"text_start must be one of {TEXT_STARTS}, got {text_start!r}")
    if text_typing is not None and text_typing not in T.TYPING_MODES:
        raise ValueError(f"text_typing must be one of {T.TYPING_MODES}, got {text_typing!r}")
    text_fit = None
    if live_text and text_start == "fitted":
        text_path = text_path or live_text_settings_path(pair)
        if text_path is None or not os.path.exists(text_path):
            raise ValueError(f"model pair {pair!r} has no live-text settings file (fastcu/live/pairs.py \"live_text\"): "
                             f"--live-text with the fitted start is not available for it; use --text-start hold "
                             f"(the hold point) or fit one with scripts/live_text_settings.py")
        text_fit = T.load_settings(text_path)
    with open(path) as f:
        d = json.load(f)
    g = d["gates" if options == 32 else f"gates_k{options}"][gate]
    floor = float(d["end_floor"][str(options)]["floor"]) if end_floor else None
    return WhenbigSettings(eagerness, gate, float(g["theta"]), float(g["tau"][eagerness]), fast_path, options, floor,
                           hold_text, live_text, text_connective, text_start, text_fit, text_typing)


def end_split_sure(row: dict, answer: str, candidates_by_id, bar: float = END_SPLIT_BAR) -> bool:
    """"own+end@m": the end decision `answer` on the words after a connective takes no free text and the 2B's
    log p(answer) - log max(p(none), p(hand off)) >= bar."""
    if T.takes_text(answer, candidates_by_id) or row.get("best_cand") != answer:
        return False
    fx = row.get("fixed") or {}
    other = max(fx.get(NONE, 0.0), fx.get(HANDOFF, 0.0))
    return math.log(max(row.get("best_cand_score") or 0.0, 1e-12)) - math.log(max(other, 1e-12)) >= bar


def any_own_fire(before: list, after: list, answer: str) -> bool:
    """The default "is it a new command" test of the probe rule: the tentative next step acted on its own."""
    return True


class Word(str):
    """A heard word with its arrival time (monotonic s). Behaves as the plain word everywhere."""
    t: float

    def __new__(cls, text: str, t: float | None = None):
        o = super().__new__(cls, text)
        o.t = time.monotonic() if t is None else t
        return o


def arrival(w) -> float | None:
    return getattr(w, "t", None)


@dataclass(eq=False)
class _WMoment:
    context: Context
    words: list
    step: int
    epoch: int
    small: dict
    small_ms: float
    row: dict | None = None            # the 2B's row, once asked and back
    big_ms: float | None = None
    gated: bool = False                # asked because the gate opened (own decision pending)
    end_why: str | None = None         # asked (also) because the end of the step is known
    fast: str | None = None            # the app-name fast path's answer for these words, if it fires
    fast_who: str = FAST_WHO           # ... or a memory rule's (fastcu.skills): a known site, a mail draft
    fast_end: str | None = None        # a memory rule's answer that counts only once the step's end is known
    hold: bool = False                 # the words could still become a memory rule's command: no own action
    fast_late: str | None = None       # an app named by sound (fastpath.app_heard): the answer at the step's end
    decision: Decision | None = None
    probe: int | None = None           # live text: a tentative next step from the connective at this word index
    home: str | None = None            # the step's screen id when `context` is a stand-in (probe in the replay)
    extra: bool = False                # live text: an EXTRA 2B call for the START (the gate was closed)
    end_done: bool = False             # live text "own+end": this probe's end decision was taken

    @property
    def pending(self) -> str:
        return " ".join(self.words)


class BigQueue:
    """At most one 2B call in flight and one waiting (the newest). Survives Policy.reset (the 2B is
    still busy with a dropped step's call)."""

    def __init__(self, launch: Callable[[_WMoment], None] | None):
        self.launch = launch
        self.inflight: _WMoment | None = None
        self.waiting: _WMoment | None = None
        self.launched = 0
        self.superseded = 0            # waiting words replaced by newer ones (never ran)
        self.dropped_waiting = 0       # waiting words no longer valid when the 2B became free
        self.stale = 0                 # answers back too late (step committed / screen changed / reset)
        self.extra = 0                 # live text: extra 2B calls made for the START (sync: made, async: launched)
        self.extra_skipped = 0         # ... not made: the waiting slot held a call the policy needs more

    def request(self, m: _WMoment) -> None:
        if m is self.inflight or m is self.waiting:
            return
        if self.inflight is None:
            self._start(m)
            return
        if m.extra and self.waiting is not None and not self.waiting.extra:
            self.extra_skipped += 1    # an extra call never displaces a gated / end-of-step / probe call
            return
        if self.waiting is not None:
            self.superseded += 1
        self.waiting = m

    def done(self, m: _WMoment, valid: Callable[[_WMoment], bool]) -> None:
        if self.inflight is m:
            self.inflight = None
        while self.inflight is None and self.waiting is not None:
            nxt, self.waiting = self.waiting, None
            if valid(nxt):
                self._start(nxt)
            else:
                self.dropped_waiting += 1

    def _start(self, m: _WMoment) -> None:
        self.inflight = m
        self.launched += 1
        self.extra += m.extra
        self.launch(m)

    def busy_with(self, valid: Callable[[_WMoment], bool]) -> bool:
        return any(m is not None and valid(m) for m in (self.inflight, self.waiting))


class WhenbigPolicy(Policy):
    def __init__(self, small, big, settings: WhenbigSettings | None = None, segmentation: str = "live",
                 connectives=CONNECTIVES, launch: Callable[[_WMoment], None] | None = None,
                 queue: BigQueue | None = None, start: Callable | None = None, new_command: Callable | None = None,
                 probe_context: Callable[[Context], Context] | None = None):
        """`start(small, big_or_None, candidates_by_id, text_signal, gate_open)`, `new_command`: the two
        live-text decisions (module docstring; defaults `fastcu.livetext.start` with settings.text_signal(),
        `any_own_fire`). `probe_context`: the screen a probe is scored on (default: the step's own; the
        replay gives it another id so that its rows are told apart)."""
        super().__init__(small, big, 0.0, segmentation, connectives)
        self.settings = settings or load_settings()
        self.launch = launch
        self.queue = queue or BigQueue(launch)
        self.epoch = 0
        self.closing: _WMoment | None = None   # async: the end of the step is known, its answer is not back
        self.after: list = []                  # words heard while closing (they belong to the next step)
        self.acted: _WMoment | None = None
        self.step_connectives = connectives    # the list outside typing mode (typing, except "step": none)
        self.start_fn = start or T.start
        self.text_signal = self.settings.text_signal() if self.settings.live_text else None
        self.new_command = new_command or any_own_fire
        self.probe_context = probe_context
        self.typing: str | None = None         # live text: the candidate whose text is being typed
        self.typing_at = 0                     # words of the step heard when typing started
        self.moments: dict[int, _WMoment] = {} # live text: the step's moments by word count
        self.probing: _WMoment | None = None   # the latest probe (async: its answer may be pending)
        self._cands: tuple[str, dict] | None = None

    @property
    def asynchronous(self) -> bool:
        return self.launch is not None

    @property
    def live_text(self) -> bool:
        return self.settings.live_text and self.segmentation == "live"

    # -- steps
    def begin(self, context: Context) -> list[Decision]:
        out = super().begin(context)
        self.closing, self.after, self.acted = None, [], None
        self.typing, self.typing_at, self.moments, self.probing = None, 0, {}, None
        self.connectives = self.step_connectives
        return out

    def reset(self) -> None:
        epoch, queue = self.epoch + 1, self.queue
        self.__init__(self.small, self.big, self.settings, self.segmentation, self.step_connectives, self.launch, queue,
                      self.start_fn, self.new_command, self.probe_context)
        self.epoch = epoch

    @property
    def pending(self) -> str:
        return " ".join(self.words + self.held + self.after)

    def waiting(self) -> bool:
        """An answer this step still needs is not back (async)."""
        return self.queue.busy_with(self._valid)

    # -- words
    def hear(self, word) -> list[Decision]:
        if self.closing is not None:
            self.after.append(word)
            return []
        out = super().hear(word)
        self._take_carry_while_closing()
        if self.typing is not None and self.settings.text_connective in PROBES and not self._ended():
            out += self._probe()
        return out

    def end_of_speech(self) -> list[Decision]:
        if self.closing is not None:
            return []                  # the step's end is already pending; the caller asks again later
        if self.typing is not None and self.settings.text_connective in END_RULES and not self.held:
            split = self._probe_end()
            if split is not None:
                return split           # the split at the connective, or [] while the probe's answer is pending
        out = super().end_of_speech()
        self._take_carry_while_closing()
        return out

    def _take_carry_while_closing(self) -> None:
        c = self.closing
        if c is not None and c.decision is not None and c.decision.carry:
            self.after = list(c.decision.carry) + self.after
            c.decision.carry = []

    def rescreen(self, context: Context) -> Decision | None:
        """The screen changed under the decided action: decide that moment again on the new screen
        (2B asked synchronously: rare). In-flight answers for the old screen become stale."""
        m = self.acted or self.last
        self.context = context
        if m is None or m.decision is None:
            return None
        self.committed = False
        n = self._moment(context, m.words)
        self._fetch(n)
        return self._apply(n, m.decision.end_known, m.decision.late)

    # -- async answers
    def on_big(self, m: _WMoment, row: dict, ms: float | None = None) -> list[Decision]:
        """The 2B's answer for moment `m` is back. Returns the decisions it causes (possibly a stale
        marker). Call on the policy's thread (the session's event loop)."""
        out: list[Decision] = []
        if not self._valid(m):
            self.queue.stale += 1
            out.append(self._marker(m, stale=True))
        elif m.probe is not None:
            m.row, m.big_ms = row, ms
            out += self._probe_answer(m)
            if not out and m.end_why is not None and not m.end_done:
                out += self._probe_end_answer(m) or []
        else:
            m.row, m.big_ms = row, ms
            if m.gated:
                d = self._apply(m, False, None)
                out.append(d)
            elif m.extra and m.end_why is None:
                d = self._apply(m, False, None)      # the extra call for the START: only a start is news
                if d.typing == "start":
                    out.append(d)
            if not self.committed and m.end_why == "connective" and self.closing is m \
                    and self._may_type_at_connective(m) and (d := self._text_at_connective(m)) is not None:
                out.append(d)                         # typing begins at the connective: the step goes on
                words, self.after, self.closing, m.end_why = self.after, [], None, None
                for w in words:
                    out += self.hear(w)
            elif not self.committed and m.end_why is not None:
                out.append(self._apply(m, True, m.end_why))
            if self.committed:
                out[-1].carry = self._words_after(m)
        self.queue.done(m, self._valid)
        return out

    def _valid(self, m: _WMoment) -> bool:
        return (m.epoch == self.epoch and m.step == self.step and not self.committed
                and self.context is not None and self.context.id == (m.home or m.context.id))

    def _words_after(self, m: _WMoment) -> list:
        rest = self.words[len(m.words):] + self.held + self.after
        self.held, self.after, self.closing = [], [], None
        return rest

    # -- live text: connectives while typing ("own", "own+end": a tentative next step from the latest connective)
    def text_connectives(self, words: list | None = None) -> list[int]:
        """Word counts of the step at which a connective begins after typing started: text unless split."""
        ws = self.words if words is None else words
        if self.typing is None or self.settings.text_connective == "step":
            return []
        return [i for i in range(max(self.typing_at, 1), len(ws)) if connective_lag(ws[i:], self.step_connectives)]

    def _probe(self) -> list[Decision]:
        ws = self.words
        at = next(iter(self.text_connectives()[::-1]), None)          # the latest one
        if at is None or len(ws) - at <= connective_lag(ws[at:], self.step_connectives) or at not in self.moments:
            return []                                   # no connective yet, or nothing said after it
        ctx = self.probe_context(self.context) if self.probe_context else self.context
        p = self._moment(ctx, ws[at:])
        p.probe, p.home = at, self.context.id
        self.probing = p
        if p.fast is None and W.gate_pass(p.small, self.settings.theta):
            if self.asynchronous:
                self.queue.request(p)
                return []
            self._fetch(p)
        return self._probe_answer(p)

    def _probe_current(self, p: _WMoment) -> bool:
        """p is a tentative step from the latest connective (an answer for fewer of its words still counts)."""
        return (self.probing is not None and p.probe == self.probing.probe and self.typing is not None
                and not self.committed and self.closing in (None, p))

    def _probe_answer(self, p: _WMoment) -> list[Decision]:
        """The tentative step's own decision: it acts on its own -> the end decision at the connective."""
        if not self._probe_current(p):
            return []                                   # a later connective is probed now, or the step is over
        st = self.settings
        if p.fast is not None:
            answer = p.fast
        else:
            own_end = st.text_connective == "own+end"   # another free-text route acting splits too
            a, who, _ = W.decide(p.small, p.row or {}, theta=st.theta, tau=st.tau, end_here=False,
                                 hold=None if own_end else self._hold(p))
            answer = a if who == "2b:act" and a != self.typing else None
        if answer is None or not self.new_command(self.words[:p.probe], self.words[p.probe:], answer):
            return []
        return self._split(p)

    def _probe_end(self) -> list[Decision] | None:
        """"own+end" at the end of speech: the tentative step's end decision first. None = no split (the
        usual end decision follows), [] = its answer is pending (async), else the split."""
        p = self.probing
        if p is None or p.end_done or not self._probe_current(p) or p.words != self.words[p.probe:]:
            return None
        p.end_why = "end_of_speech"
        if p.fast is not None:
            p.end_done = True
            return None                                 # the fast path would have split already
        if p.row is None:
            if self.asynchronous:
                self.closing = p
                self.queue.request(p)
                return []
            self._fetch(p)
        return self._probe_end_answer(p)

    def _probe_end_answer(self, p: _WMoment) -> list[Decision] | None:
        p.end_done = True
        if self.closing is p:
            self.closing = None
        if not self._probe_current(p):
            return None
        st = self.settings
        a, _, _ = W.decide(p.small, p.row or {}, theta=st.theta, tau=st.tau, end_here=True, floor=st.floor)
        if a in SPECIALS or a == self.typing or not self.new_command(self.words[:p.probe], self.words[p.probe:], a):
            return None
        if st.text_connective == "own+end@m" and not end_split_sure(p.row or {}, a, p.context.by_id(), st.end_split_bar()):
            return None
        return self._split(p)

    def _split(self, p: _WMoment) -> list[Decision]:
        """The connective at p.probe starts a new command: the end decision on the words before it."""
        m0 = self.moments[p.probe]
        if self.closing is p:
            self.closing = None
        d = self._decide(m0, True, "connective")       # (closing if async and its answer is not back)
        if self.committed:
            d.carry = self._words_after(m0)
        return [d]

    # -- internals
    def _ended(self) -> bool:
        return self.committed or self.closing is not None

    def _score(self, word: str) -> Decision:
        d = super()._score(word)
        if self.live_text:
            self.moments[len(self.words)] = self.last
        return d

    def _moment(self, context: Context, words: list) -> _WMoment:
        t = time.perf_counter()
        raw = self.small.score(context, " ".join(words))
        small_ms = (time.perf_counter() - t) * 1000
        s = {**raw, "gold": raw.get("gold", []), "final": False}
        fp = self.settings.fast_path
        fast = app_hit(context.candidates, words, SK.aliases()) if fp else None
        m = _WMoment(context, list(words), self.step, self.epoch, s, small_ms, fast=fast)
        if fp and fast is None and SK.active() is not None:      # the owner's memory: off in every evaluation
            sk, cid = SK.parse(words), SK.route_id(context.candidates)
            if sk is not None and cid is not None:
                m.fast_end = cid
                if sk.ready:
                    m.fast, m.fast_who = cid, SK.WHO
            m.hold = SK.holding(words)
            if m.fast is None and m.fast_end is None and not m.hold:
                heard = app_heard(context.candidates, words)     # an app's name as the recogniser wrote it
                if heard is not None and heard[1] == "letters":  # "cap cut": the same letters, now
                    m.fast, m.fast_who = heard[0], WHO_HEARD
                elif heard is not None:                          # "ark", "massages": only if the step ends here
                    m.fast_late = heard[0]                       # and the models did not act before
        return m

    def _fetch(self, m: _WMoment) -> None:
        t = time.perf_counter()
        m.row = self.big.score(m.context, m.pending, m.small.get("shortlist"))
        m.big_ms = (time.perf_counter() - t) * 1000

    def _end_known(self, why: str) -> Decision | None:
        m = self.last
        if why == "connective" and self._may_type_at_connective(m) and (m.row is not None or not self.asynchronous):
            if m.row is None and m.fast is None:
                self._fetch(m)                 # the end decision needs it anyway
            d = self._text_at_connective(m)
            if d is not None:
                return d
        if m is None or m.decision is None:
            return None
        if m.decision.terminal and self.segmentation == "live":
            return None
        return self._decide(m, True, why)      # labelled: every moment is decided with the end known

    def _may_type_at_connective(self, m: _WMoment | None) -> bool:
        return (self.live_text and self.typing is None and self.settings.text_connective in PROBES and m is not None
                and m.decision is not None and not m.decision.terminal and m.fast is None and m.fast_end is None)

    def _text_at_connective(self, m: _WMoment) -> Decision | None:
        """Typing begins AT a connective: the end decision there (2B row present) is a one-slot route, so the
        connective is text unless the words after it act on their own (the probe rule), as after a START."""
        st = self.settings
        a, _, _ = W.decide(m.small, m.row or {}, theta=st.theta, tau=st.tau, end_here=True, floor=st.floor,
                           hold=self._hold(m))
        if not T.streamable(a, self._candidates(m.context)):
            return None
        self.typing, self.typing_at = a, len(m.words)
        self.connectives = ()
        return Decision(answer=NOT_YET, who="2b:end-text", terminal=False, step=m.step, word_index=len(m.words),
                        pending=m.pending, context_id=m.context.id, end_known=False, late="connective",
                        big_called=True, small=m.small, big=m.row, gate=W.gate_pass(m.small, st.theta),
                        t_word=arrival(m.words[-1]) if m.words else None, typing="start", typing_for=a)

    def _decide(self, m: _WMoment, end_known: bool, late: str | None) -> Decision:
        st = self.settings
        if m.fast is not None or (end_known and (m.fast_end is not None or m.fast_late is not None)):
            return self._apply(m, end_known, late)     # no model is asked
        if m.row is None and W.needs_big(m.small, theta=st.theta, end_here=end_known):
            if not self.asynchronous:
                self._fetch(m)
                return self._apply(m, end_known, late)
            if end_known:
                m.end_why = late
                self.closing = m
            else:
                m.gated = True
            self.queue.request(m)
            d = self._marker(m, end_known=end_known, late=late)
            m.decision = d
            return d
        return self._apply(m, end_known, late)

    def _marker(self, m: _WMoment, *, end_known: bool = False, late: str | None = None, stale: bool = False) -> Decision:
        """Not an answer: the 2B was asked (async) or its answer was dropped."""
        d = Decision(answer=NOT_YET, who="2b:stale" if stale else "2b:asked", terminal=False, step=m.step,
                     word_index=len(m.words), pending=m.pending, context_id=m.context.id, end_known=end_known,
                     late=late, gate=W.gate_pass(m.small, self.settings.theta), asked=not stale, stale=stale,
                     small=m.small, ms={"small": round(m.small_ms, 3)} if not (late or stale) else {},
                     t_word=arrival(m.words[-1]) if m.words else None)
        if self.typing is not None and not stale:
            d.typing, d.typing_for, d.kept = "update", self.typing, self.text_connectives(m.words)
        return d

    def _candidates(self, context: Context) -> dict:
        if self._cands is None or self._cands[0] != context.id:
            self._cands = (context.id, {c.id: c for c in context.candidates})
        return self._cands[1]

    def _hold(self, m: _WMoment) -> set | None:
        if not (self.settings.hold_text or self.live_text):
            return None
        return {i for i, c in self._candidates(m.context).items() if c.slots}

    def _apply(self, m: _WMoment, end_known: bool, late: str | None) -> Decision:
        st = self.settings
        if m.fast is not None:
            answer, who = m.fast, m.fast_who
        elif end_known and m.fast_end is not None:
            answer, who = m.fast_end, SK.WHO_END
        elif end_known and m.fast_late is not None:
            answer, who = m.fast_late, WHO_HEARD
        else:
            answer, who, _ = W.decide(m.small, m.row if m.row is not None else {}, theta=st.theta, tau=st.tau,
                                      end_here=end_known, floor=st.floor, hold=self._hold(m))
            if (m.hold or m.fast_end is not None) and not end_known and answer != NOT_YET:
                answer, who = NOT_YET, "rule:wait"   # "write a draft to ...": the rest decides (fastcu.skills)
        terminal = answer not in SPECIALS or (end_known and answer in (HANDOFF, NONE))
        tier = None
        if answer not in SPECIALS:
            tier = next((c.tier for c in m.context.candidates if c.id == answer), None)
        ms = {"small": round(m.small_ms, 3)} if late is None else {}
        if m.big_ms is not None and (m.decision is None or not m.decision.big_called):
            ms["big"] = round(m.big_ms, 3)          # the 2B was asked for this decision (not reused)
        d = Decision(answer=answer, who=who, terminal=terminal, step=m.step, word_index=len(m.words),
                     pending=m.pending, context_id=m.context.id, end_known=end_known, late=late, tier=tier,
                     confirm=gated({"choice": answer}, tier), big_called=m.row is not None, small=m.small,
                     big=m.row, ms=ms, gate=W.gate_pass(m.small, st.theta), own=who in ("2b:act", FAST_WHO, WHO_HEARD, SK.WHO),
                     t_word=arrival(m.words[-1]) if m.words else None)
        m.decision = d
        if self.live_text:
            self._typing_event(m, d)
        if terminal and self.segmentation == "live":
            self.committed = True
            self.acted = m
        return d

    def _typing_event(self, m: _WMoment, d: Decision) -> None:
        """Live text: start typing mode, or mark the decision as an update / the commit / a cancel."""
        if self.typing is None:
            if d.terminal or d.end_known or self.closing is not None or m.hold or m.fast_end is not None:
                return
            cands = self._candidates(m.context)
            gate = bool(d.gate)
            if m.row is None and m.fast is None and T.wants_big(m.small, cands, self.text_signal, gate):
                m.extra = True                        # an EXTRA 2B call: the gate is closed, decide did not need it
                if self.asynchronous:
                    self.queue.request(m)
                    d.asked = True
                    return
                self.queue.extra += 1
                self._fetch(m)
                d.big, d.big_called, d.ms["big"] = m.row, True, round(m.big_ms, 3)
            c = self.start_fn(m.small, m.row, cands, self.text_signal, gate)
            if c is None or c not in (self._hold(m) or ()):
                return
            self.typing, self.typing_at = c, len(m.words)
            d.typing, d.typing_for = "start", c
            if self.settings.text_connective != "step":
                self.connectives = ()                 # a connective is part of the text now
            return
        d.typing_for = self.typing
        d.typing = ("commit" if d.answer == self.typing else "cancel") if d.terminal else "update"
        d.kept = self.text_connectives(m.words)


def margins(small: dict, big: dict | None) -> dict:
    """The two numbers the policy reads (for printouts and traces)."""
    g = W.gate_margin(small)
    a = W.act_margin(big) if big else None
    return {"gate_margin": None if g is None or not math.isfinite(g) else round(g, 3),
            "act_margin": None if a is None or not math.isfinite(a) else round(a, 3)}
