"""The streaming decision policy: the evaluated system (results/pilot-v1-errors, "A1 + 2B veto +
rescue + connective") run word by word, as it must run live. Independent of macOS and of the
models: the two models come in behind two narrow interfaces, so fakes and recorded score rows
can drive it (fastcu.live.replay replays real-v1 through it from the saved decision files).

    p = Policy(small, big, wait_offset=8.78)      # offset: the when-model's threshold-u1.json
    p.begin(context)                              # a new step on a fresh screen
    for d in p.hear("open"): ...                  # one or more Decisions per heard word
    for d in p.end_of_speech(): ...               # Enter (typed) / end-of-speech event (voice)

One definition of the policy. Every rule is the offline function, called on one moment:

  1. the small model scores the screen's candidates + wait / hand off / none; the dev-fitted wait
     offset is added to the wait score (fastcu.rl.threshold.with_offset);
  2. fastcu.ladder.decide(..., big_abstain="veto+rescue") turns that and the 2B's row into the
     answer. The 2B row is LAZY (`_LazyRow`): the 2B is called only if decide reads it, i.e.
     when the small model commits to a candidate, or at a known end of step when it abstains;
  3. at a known end of step the wait is dropped first (fastcu.eos.no_wait_choice), exactly as
     fastcu.eos.apply_to_rows / fastcu.boundary.apply_to_rows rewrite a row;
  4. the end of the step becomes known one word AFTER its last word: by end_of_speech(), or by the
     next heard words being a connective (fastcu.boundary.LIVE_CONNECTIVES: "and", "then",
     "after that"). The previous moment is then decided again with the end known ("late"
     decision) if its own decision did not end the step. Offline, that is the row of that moment.

What ends a step ("terminal"): a candidate (acted on), or @handoff / @none where the end of the
step is known. A small-model abstain before that is not acted on (keep listening): the offline
metric ignores early abstains, so this is the same reading. A final-tier candidate is flagged
`confirm` (fastcu.gate.gated): the caller asks before acting.

Two segmentations:
  live      (the product) a terminal answer ends the step; the caller acts, captures the screen
            again and calls begin(); the words heard after the boundary (the connective) are
            handed back in Decision.carry and must be heard again in the new step.
  labelled  (offline parity only) the caller calls begin() at each labelled step start; terminal
            answers do not end the step, every word is scored, as the harness does.
"""
from __future__ import annotations

import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Callable, Protocol

from ..boundary import LIVE_CONNECTIVES as CONNECTIVES, _norm, connective_lag, only_connectives
from ..eos import no_wait_choice
from ..gate import gated
from ..ladder import decide
from ..rl.threshold import with_offset
from ..schema import HANDOFF, NONE, NOT_YET, SPECIALS, Context
from ..train.calibrate import choice_with_offset

BIG_ABSTAIN = "veto+rescue"          # the evaluated variant; fixed, not a knob
SEGMENTATIONS = ("live", "labelled")


# ---------------------------------------------------------------- model interfaces

class SmallModel(Protocol):
    """The "when" model and shortlister (trained bi-encoder). score() returns a decision row:
    best_cand, best_cand_score, second_cand_score, fixed {@not_yet, @handoff, @none}, choice,
    and shortlist (the top-K candidate ids for the 2B, best first)."""
    def score(self, context: Context, pending: str) -> dict: ...


class BigModel(Protocol):
    """The "which" model (post-trained d1-2b) on the shortlist: returns a row with best_cand,
    best_cand_score and fixed {@not_yet, @handoff, @none}."""
    def score(self, context: Context, pending: str, shortlist: list[str] | None) -> dict: ...


def row_from_scores(scores: dict[str, float], candidate_ids: list[str]) -> dict:
    """A decision row from one moment's scores (same fields and tie rules as
    fastcu.evaluate.score_detail / run: ties go to the earlier candidate in screen order, and to
    candidate, wait, hand off, none in that order)."""
    cs = sorted(candidate_ids, key=lambda c: -scores[c])
    row = {"best_cand": cs[0] if cs else None,
           "best_cand_score": scores[cs[0]] if cs else None,
           "second_cand_score": scores[cs[1]] if len(cs) > 1 else None,
           "fixed": {s: scores[s] for s in SPECIALS}, "gold": []}
    row["choice"] = choice_with_offset(row, 0.0)
    return row


class _LazyRow(Mapping):
    """The 2B's row of one moment, computed on first read (decide reads it only when needed)."""

    def __init__(self, fn: Callable[[], dict]):
        self._fn, self._row, self.ms = fn, None, None

    @property
    def called(self) -> bool:
        return self._row is not None

    def _get(self) -> dict:
        if self._row is None:
            t = time.perf_counter()
            self._row = self._fn()
            self.ms = (time.perf_counter() - t) * 1000
        return self._row

    def __getitem__(self, k):
        return self._get()[k]

    def __iter__(self):
        return iter(self._get())

    def __len__(self):
        return len(self._get())

    def row(self) -> dict | None:
        return self._row


# ---------------------------------------------------------------- decisions

@dataclass
class Decision:
    answer: str                  # candidate id, @not_yet, @handoff or @none
    who: str                     # ladder.decide: small:when | small | big:veto | big:veto-wait | big:rescue
    terminal: bool               # this answer ends the step (act, hand off, or say none)
    step: int                    # step number in this command (0-based)
    word_index: int              # words of the step heard at the decided moment
    pending: str                 # those words
    context_id: str
    end_known: bool              # decided with the end of the step known
    late: str | None = None      # None, or "connective" / "end_of_speech": decided after its moment
    tier: str | None = None      # tier of the answered candidate
    confirm: bool = False        # final tier: ask before acting (fastcu.gate)
    big_called: bool = False     # the 2B was called for this moment (now or earlier)
    small: dict = field(default_factory=dict)   # the small row after the wait offset
    big: dict | None = None
    carry: list[str] = field(default_factory=list)   # live: words to hear again in the next step
    ms: dict = field(default_factory=dict)      # small / big model time for this decision
    # set by the whenbig policy (fastcu.live.policy_whenbig) only
    gate: bool | None = None     # the small-model gate was open at this moment
    own: bool = False            # acted on its own (no end signal: mid-sentence)
    asked: bool = False          # the 2B was asked and its answer is not back yet (async)
    stale: bool = False          # a 2B answer that came back too late and was dropped
    t_word: float | None = None  # arrival time of the deciding word (monotonic seconds)
    # LIVE TEXT (whenbig policy with settings.live_text; fastcu.live.policy_whenbig): what this decision
    # means for the text being typed. None outside typing mode. "start" / "update" ride on NON-terminal
    # decisions (nothing is acted on: answer stays what it was, usually @not_yet); "commit" / "cancel" ride
    # on the terminal decision that ends the step: "commit" = it answers the typed candidate (Enter or
    # the route's equivalent, after the usual confirmation), "cancel" = it answers anything else (remove
    # the typed text, then handle the answer as usual). `terminal` and `own` keep their meaning.
    typing: str | None = None
    typing_for: str | None = None   # the candidate whose text is being typed
    kept: list[int] = field(default_factory=list)   # live text: word counts where a connective was kept as text

    @property
    def acts(self) -> bool:
        return self.terminal and self.answer not in SPECIALS


@dataclass
class _Moment:
    context: Context
    words: list[str]
    step: int
    small: dict                  # after the offset
    big: _LazyRow
    small_ms: float
    decision: Decision | None = None


def _starts_connective(words: list[str], connectives=CONNECTIVES) -> bool:
    """The words are a proper beginning of a longer connective ("after" of "after that")."""
    ws = tuple(_norm(w) for w in words)
    return any(len(ws) < len(c) and c[:len(ws)] == ws for c in connectives)


class Policy:
    def __init__(self, small: SmallModel, big: BigModel, wait_offset: float = 0.0,
                 segmentation: str = "live", connectives=CONNECTIVES):
        if segmentation not in SEGMENTATIONS:
            raise ValueError(f"segmentation must be one of {SEGMENTATIONS}")
        self.small, self.big = small, big
        self.wait_offset = float(wait_offset)
        self.segmentation = segmentation
        self.connectives = connectives
        self.context: Context | None = None
        self.step = -1
        self.words: list[str] = []
        self.held: list[str] = []
        self.last: _Moment | None = None
        self.last_words: list[str] = []          # the words of the step `last` belongs to
        self.committed = False

    # -- steps
    def begin(self, context: Context) -> list["Decision"]:
        """Start a new step on this screen. Live: only after the previous step ended (or at the
        start of a command). Labelled: at each labelled step start; words still held (a possible
        "after that") are scored on the old step first and returned."""
        out: list[Decision] = []
        if self.segmentation == "labelled" and self.held and self.context is not None:
            words, self.held = self.held, []
            out = [self._score(w) for w in words]
        else:
            self.held = []
        if self.segmentation == "live":
            self.last = None
        self.context = context
        self.step += 1
        self.words = []
        self.committed = False
        return out

    def reset(self) -> None:
        """Drop everything pending (the "stop" word, Ctrl-C, end of a command)."""
        self.__init__(self.small, self.big, self.wait_offset, self.segmentation, self.connectives)

    @property
    def pending(self) -> str:
        return " ".join(self.words + self.held)

    # -- words
    def hear(self, word: str) -> list[Decision]:
        if self.context is None:
            raise RuntimeError("call begin(context) before hear()")
        if self.committed:
            raise RuntimeError("the step has ended: capture the screen again and call begin()")
        self.held.append(word)
        out: list[Decision] = []
        while self.held:
            lag = connective_lag(self.held, self.connectives)
            if lag is None and _starts_connective(self.held, self.connectives):
                break                                   # "after": wait for the next word
            if lag is not None and self.last is not None and only_connectives(self.last_words, self.connectives):
                lag = None                              # the open step has heard only connectives
                todo = [self.held.pop(0)]               # ("and then ..."): there is nothing to end
            elif lag is not None:
                conn, self.held = self.held[:lag], self.held[lag:]
                late = self._end_known("connective")
                if late is not None:
                    out.append(late)
                if self._ended():
                    late.carry = conn + self.held
                    self.held = []
                    return out
                todo = conn
            else:
                todo = [self.held.pop(0)]
            for w in todo:
                d = self._score(w)
                out.append(d)
                if self._ended():
                    d.carry = todo[todo.index(w) + 1:] + self.held
                    self.held = []
                    return out
        return out

    def end_of_speech(self) -> list[Decision]:
        """The person stopped (Enter, or the speech layer's end-of-speech event)."""
        if self.context is None or self.committed:
            return []
        out: list[Decision] = []
        words, self.held = self.held, []
        for i, w in enumerate(words):
            d = self._score(w)
            out.append(d)
            if self._ended():
                d.carry = words[i + 1:]
                return out
        late = self._end_known("end_of_speech")
        if late is not None:
            out.append(late)
        return out

    def rescreen(self, context: Context) -> Decision | None:
        """The screen changed under a pending decision (front app changed between capture and
        action): decide the last moment again on the new screen, with the same end-known flag."""
        self.context = context
        m = self.last
        if m is None or m.decision is None:
            return None
        self.committed = False
        n = self._moment(context, m.words)
        return self._decide(n, m.decision.end_known, m.decision.late)

    # -- internals
    def _ended(self) -> bool:
        """The step takes no more words (a subclass may also stop while an answer is pending)."""
        return self.committed

    def _moment(self, context: Context, words: list[str]) -> _Moment:
        pending = " ".join(words)
        t = time.perf_counter()
        raw = self.small.score(context, pending)
        small_ms = (time.perf_counter() - t) * 1000
        s = with_offset([{**raw, "gold": raw.get("gold", []), "final": False}], self.wait_offset)[0]
        big = _LazyRow(lambda: self.big.score(context, pending, raw.get("shortlist")))
        return _Moment(context, list(words), self.step, s, big, small_ms)

    def _score(self, word: str) -> Decision:
        self.words.append(word)
        m = self._moment(self.context, self.words)
        self.last = m
        self.last_words = list(self.words)
        return self._decide(m, False, None)

    def _end_known(self, why: str) -> Decision | None:
        m = self.last
        if m is None or m.decision is None or m.decision.terminal:
            return None
        return self._decide(m, True, why)

    def _decide(self, m: _Moment, end_known: bool, late: str | None) -> Decision:
        s = m.small
        if end_known and s["choice"] == NOT_YET:          # fastcu.eos / fastcu.boundary rewrite
            s = {**s, "choice": no_wait_choice(s)}
        big_before = m.big.ms
        answer, who = decide(s, m.big, None, eos_here=end_known, big_abstain=BIG_ABSTAIN)
        terminal = answer not in SPECIALS or (end_known and answer in (HANDOFF, NONE))
        tier = None
        if answer not in SPECIALS:
            tier = next((c.tier for c in m.context.candidates if c.id == answer), None)
        ms = {"small": round(m.small_ms, 3) if late is None else 0.0}
        if m.big.called and m.big.ms is not None and big_before is None:
            ms["big"] = round(m.big.ms, 3)
        d = Decision(answer=answer, who=who, terminal=terminal, step=m.step, word_index=len(m.words),
                     pending=" ".join(m.words), context_id=m.context.id, end_known=end_known, late=late,
                     tier=tier, confirm=gated({"choice": answer}, tier), big_called=m.big.called,
                     small=s, big=m.big.row(), ms=ms)
        m.decision = d
        if terminal and self.segmentation == "live":
            self.committed = True
        return d
