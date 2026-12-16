"""Live text (type free text as it is said, Enter waits for the end decision): the policy's typing events
(fastcu.live.policy_whenbig), the live forms of the routes against the simulated Mac (fastcu.live.hands /
macos), the session wiring (fastcu.live.session) and the pinned replay numbers (fastcu.live.replay_whenbig)."""
import functools
import math
import os

import pytest

from fastcu import whenbig as W
from fastcu.live import hands as H
from fastcu.live import policy_whenbig as PW
from fastcu.live.policy import row_from_scores
from fastcu import livetext as T
from fastcu.live.policy_whenbig import WhenbigPolicy, Word
from fastcu.schema import Candidate, Context, HANDOFF, NONE, NOT_YET

# the v2 pair has no live-text settings file: the unit tests use the hold-point START (text_start "hold") or a
# hand-made fitted signal (`fitted`)
load_settings = functools.partial(PW.load_settings, pair="v2", options=32, end_floor=False, fast_path=False,
                                  text_start="hold")

TY = "route:type"
SP = "app:Spotify"
NF = "menu:finder.file.new_folder"
TR_RUN = "route:terminal.run"
CTX = Context(id="scr", front_app="Finder", candidates=[
    Candidate(SP, "app", "Spotify", tier="look"),
    Candidate(NF, "menu", "File > New Folder"),
    Candidate(TY, "route", "Type text", slots=["text"], tier="change"),
    Candidate(TR_RUN, "route", "Run shell command", app="Terminal", slots=["command"], tier="final")])
IDS = [c.id for c in CTX.candidates]
ST = load_settings("balanced", "95", live_text=True)
OPEN, ACT, WAIT = -1.0, ST.tau + 1.0, ST.tau - 1.0
SEND = "route:messages.send"


def fitted(st=ST, mo=0.5, lean_mw=-15.0):
    """`st` with a fitted big+lean START (thresholds made up for the fakes; the real ones: the pair's file)."""
    from dataclasses import replace
    return replace(st, text_start="fitted", text_fit={"signal": "big+lean", "big": {"mo": mo, "mw": -math.inf},
                                                      "lean": {"mw": lean_mw}, "typing_mode": "agree"})


class Small:
    """pending -> (gate margin, best candidate); default: the gate is closed."""

    def __init__(self, table, default=(20.0, NF)):
        self.table, self.default, self.calls = table, default, []

    def score(self, context, pending, shortlist=None):
        self.calls.append(pending)
        margin, best = self.table.get(pending, self.default)
        s = {i: -10.0 for i in IDS}
        s[best] = 0.0
        s.update({NOT_YET: margin, HANDOFF: -20.0, NONE: -20.0})
        row = row_from_scores(s, IDS)
        row["shortlist"] = IDS
        return row


class Big:
    """pending -> (best answer, act margin); a prefix rule: the longest key that starts the words."""

    def __init__(self, table, default=(TY, -5.0)):
        self.table, self.default, self.calls = table, default, []

    def score(self, context, pending, shortlist=None):
        self.calls.append(pending)
        best, margin = self.table.get(pending, self.default)
        s = {i: 1e-6 for i in IDS}
        s.update({NOT_YET: 0.5, HANDOFF: 1e-6, NONE: 1e-6})
        s[best] = 0.3 if best in (HANDOFF, NONE) else 0.5 * math.exp(margin)
        return row_from_scores(s, IDS)


def prefixes(words, value):
    return {" ".join(words[:k]): value for k in range(1, len(words) + 1)}


def feed(p, words, eos=True):
    out = []
    p.begin(CTX)
    for w in words:
        out += p.hear(w)
    if eos:
        out += p.end_of_speech()
    return out


def typing(ds):
    return [(d.typing, d.word_index, d.terminal, d.answer) for d in ds if d.typing]


HELLO = "type hello world how are you doing today".split()


def hello_policy(st=ST, **kw):
    small = prefixes(HELLO, (OPEN, TY))
    big = {" ".join(HELLO[:k]): (TY, ACT) for k in range(2, len(HELLO) + 1)}
    return WhenbigPolicy(Small(small), Big(big), st, **kw)


# ---------------------------------------------------------------- settings and the default START

def test_live_text_is_off_by_default_and_changes_nothing_then():
    assert PW.DEFAULT_LIVE_TEXT is False and PW.load_settings().live_text is False
    # own+end@m and pointer are the defaults since 2026-12-14 (were own and the fitted agree): results/typing-data-v1
    assert PW.DEFAULT_TEXT_CONNECTIVE == "own+end@m" and PW.TEXT_CONNECTIVES == ("own", "own+end", "own+end@m", "text", "step")
    assert PW.DEFAULT_TEXT_TYPING == "pointer" and PW.load_settings(live_text=True).text_connective == "own+end@m"
    assert PW.DEFAULT_TEXT_START == "fitted"
    off = load_settings("balanced", "95")
    ds = feed(hello_policy(off), HELLO[:2], eos=False)
    assert all(d.typing is None for d in ds)
    assert (ds[1].answer, ds[1].terminal) == (TY, True)               # fires on its own at "hello", as before
    assert "live text (start: hold point, connectives while typing: own+end@m)" in ST.describe()
    assert "connectives while typing: own)" in load_settings(live_text=True, text_connective="own").describe()
    with pytest.raises(ValueError):
        load_settings(live_text=True, text_connective="maybe")
    with pytest.raises(ValueError):
        load_settings(live_text=True, text_start="sometime")




def test_hold_point_start_is_where_hold_text_holds_one_slot_routes():
    """text_start "hold" = fastcu.livetext signal "own": a candidate exactly where fastcu.whenbig.decide(hold=...)
    answers HOLD_WHO, if it has ONE slot (Send message, two slots, is never typed live)."""
    ctx = Context(id="scr2", front_app="Messages", candidates=CTX.candidates + [
        Candidate(SEND, "route", "Send message", slots=["recipient", "text"], tier="final")])
    ids = [c.id for c in ctx.candidates]
    cands = {c.id: c for c in ctx.candidates}
    hold = {i for i, c in cands.items() if c.slots}
    sig = ST.text_signal()

    def rows(pend, gate, best, margin):
        s = {i: -10.0 for i in ids}
        s[TY] = 0.0
        s.update({NOT_YET: gate, HANDOFF: -20.0, NONE: -20.0})
        b = {i: 1e-6 for i in ids}
        b.update({NOT_YET: 0.5, HANDOFF: 1e-6, NONE: 1e-6})
        b[best] = 0.3 if best in (HANDOFF, NONE) else 0.5 * math.exp(margin)
        return row_from_scores(s, ids), row_from_scores(b, ids)
    for gate, best, margin in [(OPEN, TY, ACT), (OPEN, TY, WAIT), (OPEN, NF, ACT), (20.0, TY, ACT),
                               (OPEN, NONE, ACT), (OPEN, TR_RUN, ACT), (OPEN, SEND, ACT)]:
        s, b = rows("x", gate, best, margin)
        g = W.gate_pass(s, ST.theta)
        who = W.decide(s, b, theta=ST.theta, tau=ST.tau, end_here=False, hold=hold)[1]
        got = T.start(s, b, cands, sig, gate_open=g)
        assert (got is not None) == (who == W.HOLD_WHO and best != SEND), (gate, best, margin)
    assert not T.wants_big(rows("x", 20.0, TY, ACT)[0], cands, sig, False)       # no extra 2B call


# ---------------------------------------------------------------- the policy, synchronous

def test_start_update_commit_on_the_same_candidate():
    ds = feed(hello_policy(), HELLO)
    t = typing(ds)
    assert t[0] == ("start", 2, False, NOT_YET)                         # the hold point: "type hello"
    assert [x[0] for x in t[1:-1]] == ["update"] * 6
    assert t[-1] == ("commit", 8, True, TY)
    end = ds[-1]
    assert (end.late, end.own, end.pending, end.typing_for) == ("end_of_speech", False, " ".join(HELLO), TY)
    assert next(d for d in ds if d.typing == "start").who == W.HOLD_WHO


def test_a_connective_is_part_of_the_text_by_default():
    """Default rule "own": the words after "and" do not act on their own -> text; Decision.kept says where."""
    words = "type i will be there at five and bring the snacks".split()
    small = prefixes(words, (OPEN, TY))
    big = {" ".join(words[:k]): (TY, ACT) for k in range(2, len(words) + 1)}
    for rule in ("own", "own+end", "text"):
        st = load_settings("balanced", "95", live_text=True, text_connective=rule)
        ds = feed(WhenbigPolicy(Small(small), Big(big), st), words)
        (end,) = [d for d in ds if d.terminal]
        assert (end.typing, end.late, end.pending, end.carry) == ("commit", "end_of_speech", " ".join(words), []), rule
        assert end.kept == [7], rule                                     # "and" is word 8: kept at 7 words
        fill = lambda ws: " ".join(ws[1:7])                               # a filler that cuts at "and"
        assert T.committed_text(fill, end.pending.split(), end.kept) == "i will be there at five and bring the snacks"
    # the alternative: the connective ends the step as without live text
    st = load_settings("balanced", "95", live_text=True, text_connective="step")
    ds = feed(WhenbigPolicy(Small(small), Big(big), st), words[:8], eos=False)
    end = next(d for d in ds if d.terminal)
    assert (end.typing, end.late, end.pending) == ("commit", "connective", "type i will be there at five")
    assert end.carry == ["and"]


def test_cancel_when_the_end_decision_answers_something_else():
    small = prefixes(HELLO[:3], (OPEN, TY))
    for other in (NONE, HANDOFF, NF):
        big = {"type hello": (TY, ACT), "type hello world": (other, WAIT)}
        ds = feed(WhenbigPolicy(Small(small), Big(big), ST), HELLO[:3])
        end = ds[-1]
        assert (end.typing, end.terminal, end.answer, end.typing_for) == ("cancel", True, other, TY), other


def test_an_own_fire_on_another_candidate_cancels():
    small = prefixes(HELLO[:3], (OPEN, TY))
    big = {"type hello": (TY, ACT), "type hello world": (NF, ACT + 3)}
    ds = feed(WhenbigPolicy(Small(small), Big(big), ST), HELLO[:3], eos=False)
    assert (ds[-1].typing, ds[-1].own, ds[-1].answer) == ("cancel", True, NF)


def test_free_text_never_fires_on_its_own_with_live_text():
    ds = feed(hello_policy(), HELLO, eos=False)
    assert not any(d.terminal for d in ds)


def test_start_is_injectable():
    """The colleague's START (fastcu/livetext.py) plugs in here: called with the rows of each moment."""
    seen = []

    def start(small, big, cands, signal, gate_open):
        seen.append((small["best_cand"], big is None, sorted(cands) == sorted(IDS), signal == ST.text_signal(), gate_open))
        return TY

    ds = feed(WhenbigPolicy(Small({}), Big({}), ST, start=start), ["type", "hi"])
    assert typing(ds)[0] == ("start", 1, False, NOT_YET)                # word 1, the gate closed, no 2B row
    assert seen[0] == (NF, True, True, True, False)
    ds = feed(WhenbigPolicy(Small({}), Big({}), ST, start=lambda *a: NF), ["new", "folder"])
    assert not any(d.typing for d in ds)                                 # only a free-text candidate can start
    ds = feed(WhenbigPolicy(Small({}), Big({}), ST, start=lambda *a: None), ["type", "hi"])
    assert not any(d.typing for d in ds)


def test_fitted_start_makes_an_extra_2b_call_when_the_small_model_leans_to_a_route():
    """big+lean: the gate is closed at "type hello", but the small model's best is a one-slot route: ONE extra
    2B call; its best non-wait answer is Type text with a margin over the rest -> START (the 2B still waits)."""
    st = fitted()
    small = {"type": (10.0, NF), "type hello": (10.0, TY), "type hello world": (10.0, TY)}   # gate closed, leans
    big = Big({"type hello": (TY, WAIT)})
    p = WhenbigPolicy(Small(small), big, st)
    ds = feed(p, HELLO[:3], eos=False)
    assert big.calls == ["type hello"] and p.queue.extra == 1          # not at "type" (no lean), not after the start
    s = next(d for d in ds if d.typing == "start")
    assert (s.word_index, s.typing_for, s.gate, s.big_called, s.answer) == (2, TY, False, True, NOT_YET)
    # the margin over the other non-wait answers is under the fitted bar: no start, still one call per word
    big2 = Big({"type hello": (TY, WAIT)})
    ds = feed(WhenbigPolicy(Small(small), big2, fitted(mo=50.0)), HELLO[:3], eos=False)
    assert not any(d.typing for d in ds) and big2.calls == ["type hello", "type hello world"]
    # a two-slot route never leans (Send message waits for the end)
    assert not T.lean({"best_cand": SEND}, {SEND: Candidate(SEND, "route", "Send", slots=["recipient", "text"])},
                      st.text_signal())


def test_async_extra_call_goes_through_the_queue_and_never_takes_the_slot_from_a_gated_call():
    st = fitted()
    small = {"type hello": (10.0, TY), "type hello world": (OPEN, TY), "type hello world how": (10.0, TY)}
    lau = Launcher()
    p = WhenbigPolicy(Small(small), Big({"type hello": (TY, WAIT)}), st, launch=lau)
    p.begin(CTX)
    ds = p.hear("type") + p.hear("hello")
    (m,) = lau.started
    assert m.extra and m.pending == "type hello" and ds[-1].asked and p.queue.extra == 1
    p.hear("world")                                       # gate open: waits behind the extra call
    assert p.queue.waiting.pending == "type hello world"
    p.hear("how")                                         # a newer lean word does NOT replace the gated one
    assert p.queue.waiting.pending == "type hello world" and p.queue.extra_skipped == 1
    out = answer(p, m)
    assert [(d.typing, d.typing_for, d.word_index) for d in out] == [("start", TY, 2)]
    # an extra answer for a step that is over is stale
    lau2 = Launcher()
    p2 = WhenbigPolicy(Small(small), Big({"type hello": (TY, WAIT)}), st, launch=lau2)
    p2.begin(CTX)
    p2.hear("type"), p2.hear("hello")
    p2.reset()
    (d,) = answer(p2, lau2.started[0])
    assert d.stale and d.typing is None


def test_labelled_segmentation_does_not_type():
    p = hello_policy(segmentation="labelled")
    assert not any(d.typing for d in feed(p, HELLO))


# ---------------------------------------------------------------- the probe rule (a new command after a connective)

PROBE = load_settings("balanced", "95", live_text=True, text_connective="own")
OWN_END = load_settings("balanced", "95", live_text=True, text_connective="own+end")


def test_probe_a_new_command_after_the_connective_ends_the_text_there():
    words = "type hello and open spotify".split()
    small = prefixes(words[:2], (OPEN, TY))
    big = {"type hello": (TY, ACT), "type hello and": (TY, ACT), "type hello and open": (TY, ACT),
           "type hello and open spotify": (TY, ACT)}
    st = load_settings("balanced", "95", live_text=True, text_connective="own", fast_path=True)
    p = WhenbigPolicy(Small(small), Big(big), st)
    ds = feed(p, words, eos=False)
    end = ds[-1]
    assert (end.typing, end.answer, end.late, end.pending) == ("commit", TY, "connective", "type hello")
    assert end.carry == ["and", "open", "spotify"] and p.committed


def test_probe_with_the_2b_and_the_new_command_hook():
    words = "type hello and new folder".split()
    small = {**prefixes(words[:2], (OPEN, TY)), "and new": (OPEN, NF), "and new folder": (OPEN, NF)}
    big = {"type hello": (TY, ACT), "and new": (NF, WAIT), "and new folder": (NF, ACT)}
    ds = feed(WhenbigPolicy(Small(small), Big(big), PROBE), words, eos=False)
    assert (ds[-1].typing, ds[-1].late, ds[-1].carry) == ("commit", "connective", ["and", "new", "folder"])
    calls = []
    p = WhenbigPolicy(Small(small), Big(big), PROBE, new_command=lambda b, a, ans: calls.append((b, a, ans)) and False)
    ds = feed(p, words)
    assert calls == [(["type", "hello"], ["and", "new", "folder"], NF)]
    assert (ds[-1].typing, ds[-1].late, ds[-1].pending) == ("commit", "end_of_speech", " ".join(words))
    # a free-text candidate after the connective is not a new command (it is held, as everywhere)
    big2 = {**big, "and new folder": (TR_RUN, ACT)}
    ds = feed(WhenbigPolicy(Small(small), Big(big2), PROBE), words)
    assert ds[-1].late == "end_of_speech"
    # ... with "own+end" it is (another route acting on its own splits); the typed route itself never does
    ds = feed(WhenbigPolicy(Small(small), Big(big2), OWN_END), words, eos=False)
    assert (ds[-1].typing, ds[-1].late, ds[-1].carry) == ("commit", "connective", ["and", "new", "folder"])
    big3 = {**big, "and new folder": (TY, ACT)}
    ds = feed(WhenbigPolicy(Small(small), Big(big3), OWN_END), words)
    assert ds[-1].late == "end_of_speech" and ds[-1].pending == " ".join(words)


def test_own_end_the_end_decision_after_the_connective_splits_at_the_end_of_speech():
    """"own+end": the 2B does not act on its own on "and new folder", but its end decision on those words is
    New Folder -> the text ends at "and" (rule "own": it stays text)."""
    words = "type hello and new folder".split()
    small = prefixes(words[:2], (OPEN, TY))                              # gate closed on the probe words
    big = {"type hello": (TY, ACT), "and new folder": (NF, WAIT), "and new": (NONE, WAIT)}
    ds = feed(WhenbigPolicy(Small(small), Big(big), OWN_END), words)
    (end,) = [d for d in ds if d.terminal]
    assert (end.typing, end.answer, end.late, end.pending, end.carry) == ("commit", TY, "connective", "type hello",
                                                                         ["and", "new", "folder"])
    ds = feed(WhenbigPolicy(Small(small), Big(big), PROBE), words)
    (end,) = [d for d in ds if d.terminal]
    assert (end.typing, end.late, end.pending) == ("commit", "end_of_speech", " ".join(words))
    # an end decision of @none / the typed route on those words keeps them as text
    for other in (NONE, TY):
        ds = feed(WhenbigPolicy(Small(small), Big({**big, "and new folder": (other, WAIT)}), OWN_END), words)
        assert [d.late for d in ds if d.terminal] == ["end_of_speech"], other


class SureBig(Big):
    """Big, with p(none) per pending: the end decision's margin over none / hand off."""

    def __init__(self, table, none, default=(TY, -5.0)):
        super().__init__(table, default)
        self.none = none

    def score(self, context, pending, shortlist=None):
        row = super().score(context, pending, shortlist)
        if pending in self.none:
            row["fixed"][NONE] = self.none[pending]
        return row


def test_own_end_m_splits_only_on_a_sure_end_decision_that_takes_no_text():
    """"own+end@m": as "own+end" at the end of speech, but only for a candidate without free text whose
    log p - log max(p(none), p(hand off)) >= END_SPLIT_BAR; otherwise the words stay text (rule "own")."""
    words = "type hello and new folder".split()
    small = prefixes(words[:2], (OPEN, TY))
    big = {"type hello": (TY, ACT), "and new folder": (NF, WAIT), "and new": (NONE, WAIT)}
    m = load_settings("balanced", "95", live_text=True, text_connective="own+end@m")
    ds = feed(WhenbigPolicy(Small(small), Big(big), m), words)          # margin over none ~ 16 >= the bar
    (end,) = [d for d in ds if d.terminal]
    assert (end.late, end.pending, end.carry) == ("connective", "type hello", ["and", "new", "folder"])
    p_nf = 0.5 * math.exp(WAIT)
    unsure = SureBig(big, {"and new folder": p_nf / math.exp(PW.END_SPLIT_BAR - 1.0)})
    ds = feed(WhenbigPolicy(Small(small), unsure, m), words)            # under the bar: text
    assert [(d.late, d.pending) for d in ds if d.terminal] == [("end_of_speech", " ".join(words))]
    ds = feed(WhenbigPolicy(Small(small), unsure, OWN_END), words)      # "own+end" splits on it
    assert [d.late for d in ds if d.terminal] == ["connective"]
    free = {**big, "and new folder": (TR_RUN, WAIT)}                     # a free-text route: never under @m
    ds = feed(WhenbigPolicy(Small(small), Big(free), m), words)
    assert [d.late for d in ds if d.terminal] == ["end_of_speech"]
    assert PW.end_split_sure({"best_cand": NF, "best_cand_score": 0.5, "fixed": {NONE: 1e-4, HANDOFF: 1e-5}},
                             NF, CTX.by_id())
    assert not PW.end_split_sure({"best_cand": TR_RUN, "best_cand_score": 0.9, "fixed": {NONE: 1e-9}},
                                 TR_RUN, CTX.by_id())


def test_typing_begins_at_a_connective_when_the_end_decision_there_is_a_route():
    """"play search | and destroy by the stooges": no START before "and"; the end decision at the connective is
    a one-slot route, so typing begins there and the connective is text unless the words after act."""
    words = "type search and destroy by the stooges".split()
    small = prefixes(words, (20.0, TY))                                  # the gate never opens
    big = {"type search": (TY, WAIT)}                                    # the end decision at "and": Type text
    for rule in ("own", "own+end"):
        st = load_settings("balanced", "95", live_text=True, text_connective=rule)
        ds = feed(WhenbigPolicy(Small(small), Big(big), st), words)
        t = typing(ds)
        assert t[0] == ("start", 2, False, NOT_YET) and next(d for d in ds if d.typing == "start").late == "connective"
        (end,) = [d for d in ds if d.terminal]
        assert (end.typing, end.late, end.pending, end.kept) == ("commit", "end_of_speech", " ".join(words), [2]), rule
    # "text" and "step" rules, or an end decision that is no one-slot route: the connective ends the step
    for st, b in ((load_settings("balanced", "95", live_text=True, text_connective="step"), big),
                  (PROBE, {"type search": (NF, WAIT)})):
        ds = feed(WhenbigPolicy(Small(small), Big(b), st), words[:3], eos=False)
        assert next(d for d in ds if d.terminal).late == "connective"


# ---------------------------------------------------------------- async 2B

class Launcher:
    def __init__(self):
        self.started = []

    def __call__(self, m):
        self.started.append(m)


def answer(p, m):
    return p.on_big(m, p.big.score(m.context, m.pending, None), 300.0)


def test_async_start_update_commit():
    lau = Launcher()
    p = hello_policy(launch=lau)
    p.begin(CTX)
    ds = []
    for w in HELLO[:4]:
        ds += p.hear(Word(w, 0.0))
    starts = []
    while lau.started and not starts:                    # answers come back in order; "type" waits
        m = lau.started.pop(0)
        out = answer(p, m)
        starts = [d for d in out if d.typing == "start"]
        ds += out
    (s,) = starts                                         # the newest waiting word ran: "type hello" never did
    assert (s.word_index, s.typing_for, s.terminal) == (4, TY, False)
    more = p.hear(Word("are", 0.0))
    assert more and all(d.typing == "update" for d in more)              # markers carry the update too
    ds = p.end_of_speech()
    assert p.closing is not None and all(not d.terminal for d in ds)
    for _ in range(10):
        if not p.waiting():
            break
        m = p.queue.inflight
        ds = answer(p, m)
    end = [d for d in ds if d.terminal]
    assert end and (end[-1].typing, end[-1].answer, end[-1].late) == ("commit", TY, "end_of_speech")


def test_async_probe_answer_ends_the_text_at_the_connective():
    words = "type hello and new folder".split()
    small = {**prefixes(words[:2], (OPEN, TY)), "and new folder": (OPEN, NF)}
    big = {"type hello": (TY, ACT), "and new folder": (NF, ACT)}
    lau = Launcher()
    p = WhenbigPolicy(Small(small), Big(big), PROBE, launch=lau)
    p.begin(CTX)
    for w in words[:2]:
        p.hear(w)
    answer(p, lau.started[0])                             # "type": not yet; "type hello" runs next
    answer(p, lau.started[1])                             # "type hello" -> start
    assert p.typing == TY
    for w in words[2:]:
        p.hear(w)
    probe = lau.started[-1]
    assert probe.probe == 2 and probe.pending == "and new folder"
    p.hear("now")                                         # heard while the probe runs: carried too
    (d,) = answer(p, probe)
    assert (d.typing, d.late, d.pending, d.carry) == ("commit", "connective", "type hello",
                                                      ["and", "new", "folder", "now"])


def test_async_own_end_waits_for_the_tentative_steps_end_decision():
    words = "type hello and new folder".split()
    small = prefixes(words[:2], (OPEN, TY))
    big = {"type hello": (TY, ACT), "and new folder": (NF, WAIT)}
    lau = Launcher()
    p = WhenbigPolicy(Small(small), Big(big), OWN_END, launch=lau)
    p.begin(CTX)
    for w in words[:2]:
        p.hear(w)
    answer(p, lau.started[0]), answer(p, lau.started[1])
    assert p.typing == TY
    for w in words[2:]:
        p.hear(w)                                         # the probe words: gate closed, no call
    assert p.end_of_speech() == [] and p.waiting()       # the probe's end decision is asked first
    probe = p.queue.inflight
    assert probe.probe == 2 and probe.end_why == "end_of_speech"
    ds = answer(p, probe)
    assert [(d.typing, d.late, d.pending) for d in ds] == [("commit", "connective", "type hello")]
    assert ds[0].carry == ["and", "new", "folder"]
    # an end decision that is no other candidate: the usual end follows when the session asks again
    p = WhenbigPolicy(Small(small), Big({**big, "and new folder": (NONE, WAIT)}), OWN_END, launch=Launcher())
    p.begin(CTX)
    for w in words[:2]:
        p.hear(w)
    answer(p, p.launch.started[0]), answer(p, p.launch.started[1])
    for w in words[2:]:
        p.hear(w)
    p.end_of_speech()
    assert answer(p, p.queue.inflight) == [] and not p.waiting() and p.closing is None
    ds = p.end_of_speech()
    while p.waiting():
        ds = answer(p, p.queue.inflight)
    end = [d for d in ds if d.terminal]
    assert (end[-1].typing, end[-1].late, end[-1].pending) == ("commit", "end_of_speech", " ".join(words))


def test_async_typing_begins_at_a_connective_when_its_answer_comes_back():
    words = "type search and destroy".split()
    small = prefixes(words, (20.0, TY))
    lau = Launcher()
    p = WhenbigPolicy(Small(small), Big({"type search": (TY, WAIT)}), PROBE, launch=lau)
    p.begin(CTX)
    for w in words[:3]:
        p.hear(w)
    m = p.closing
    assert m is not None and m.pending == "type search" and m.end_why == "connective"
    p.hear("destroy")                                     # heard while the answer is out: held for later
    ds = answer(p, m)
    assert ds[0].typing == "start" and ds[0].late == "connective" and p.typing == TY and p.closing is None
    assert p.words == words and all(d.typing == "update" for d in ds[1:]) and len(ds) == 3
    ds = p.end_of_speech()
    while p.waiting():
        ds = answer(p, p.queue.inflight)
    end = [d for d in ds if d.terminal]
    assert (end[-1].typing, end[-1].pending, end[-1].kept) == ("commit", " ".join(words), [2])


# ---------------------------------------------------------------- hands: the live forms on the simulated Mac

from fastcu.live.macos import MacOps, utf16_chunks  # noqa: E402
from fastcu.live.screen import Capturer  # noqa: E402
from fastcu.mac import ax  # noqa: E402

from fake_macos import World  # noqa: E402
from test_live_hands import finder_menubar, finder_window  # noqa: E402


@pytest.fixture
def world(monkeypatch, tmp_path):
    w = World()
    w.add_app("Finder", "com.apple.finder", 400, finder_menubar(), finder_window(), front=True,
              focused={"role": "AXTextField", "description": "Search", "value": ""})
    w.add_app("Terminal", "com.apple.Terminal", 500, {"role": "AXMenuBar", "children": []},
              finder_window(), focused={"role": "AXTextArea", "description": "shell", "value": ""})
    w.front_pid = 400
    w.install(monkeypatch)
    w.installed = []
    return w


def capture(world, front="Finder"):
    world.front_pid = 400 if front == "Finder" else 500
    return Capturer(ax.MacReader(), app_scanner=lambda: world.installed).capture()


@pytest.fixture
def hands(world):
    return H.Hands(MacOps(ax.MacReader()))


def focused(world, pid=400):
    return world.app_elements[pid].attrs["AXFocusedUIElement"]


def test_type_live_edits_only_its_own_tail(world, hands):
    screen = capture(world)
    lt = hands.live(screen.candidate(TY), screen)
    assert (lt.mode, lt.confirm_reason, lt.reason) == (H.TYPE, "", "")
    assert hands.live_begin(lt, dry_run=False).status == H.DONE
    for text, want in [("hello", "hello"), ("hello wor", "hello wor"), ("hello world", "hello world"),
                       ("hello there", "hello there"), ("hello there friend", "hello there friend")]:
        r = hands.live_update(lt, text, dry_run=False)
        assert r.status == H.DONE and world.field() == want == lt.typed
    n_keys = len([e for e in world.events if e.get("key") == 51 and e["down"]])
    assert n_keys == 5                                    # "world" -> "there": 5 backspaces, nothing else
    assert hands.live_commit(lt, dry_run=False).status == H.DONE and world.field() == "hello there friend"
    assert hands.live_cancel(lt, dry_run=False).status == H.DONE and world.field() == "" and lt.typed == ""
    assert all(e.get("flags") == 0 for e in world.events if "text" in e)


def test_dry_run_types_nothing_but_keeps_count(world, hands):
    screen = capture(world)
    lt = hands.live(screen.candidate(TY), screen)
    for r in (hands.live_begin(lt), hands.live_update(lt, "hello wor"), hands.live_commit(lt), hands.live_cancel(lt)):
        assert r.status == H.DRY_RUN
    assert world.events == [] and world.ran == []
    assert hands.live_update(lt, "a\nb\tc").what == "[typing] a b c"   # never a newline or a tab


def test_the_focused_element_must_be_a_text_field_and_nothing_selected(world, hands):
    screen = capture(world)
    focused(world).attrs["AXRole"] = "AXButton"
    lt = hands.live(screen.candidate(TY), screen)
    r = hands.live_begin(lt, dry_run=False)
    assert r.status == H.FAILED and r.reason == "there is no text field here to type into" and world.events == []
    focused(world).attrs.update({"AXRole": "AXTextField", "AXSelectedTextRange": (2, 3)})
    r = hands.live_begin(hands.live(screen.candidate(TY), screen), dry_run=False)
    assert r.status == H.FAILED and "selected" in r.reason


def _window(world, *fields):
    """Finder's window with these extra text fields; the keyboard focus is on a button."""
    from fake_macos import element
    from fastcu.mac import tree as T
    from test_live_hands import el
    app = world.app_elements[400]
    kids = [el("AXButton", [10, 40, 30, 30], description="Back"),
            el("AXTextField", [900, 40, 200, 24], subrole="AXSearchField", placeholder="Search")] + list(fields)
    app.attrs["AXFocusedWindow"] = element(el("AXWindow", [0, 25, 1200, 800], title="Doc", children=kids), T.ELEMENT_ATTRS, 400)
    focused(world).attrs["AXRole"] = "AXButton"
    return app


def test_with_no_field_focused_the_one_obvious_field_takes_the_text(world, hands, monkeypatch):
    """Owner, 2026-12-15: "if I ask it to type something and its not focused on a field it could probably
    figure it out right?" One document / message area in the window: it gets the focus and the text."""
    from test_live_hands import el
    monkeypatch.setattr(H, "FOCUS_WAIT_S", 0.02)
    screen = capture(world)
    app = _window(world, el("AXTextArea", [100, 100, 800, 500], description="Document", value=""))
    lt = hands.live(screen.candidate(TY), screen)
    assert hands.live_begin(lt, dry_run=False).status == H.DONE
    assert app.attrs["AXFocusedUIElement"].attrs["AXDescription"] == "Document"       # not the toolbar search
    assert hands.live_update(lt, "hello", dry_run=False).status == H.DONE and world.field() == "hello"
    # two places it could go: nothing is guessed, nothing is typed
    world.events.clear()
    app = _window(world, el("AXTextField", [100, 100, 300, 24], description="Name", value=""),
                  el("AXTextField", [100, 140, 300, 24], description="Email", value=""))
    r = hands.live_begin(hands.live(screen.candidate(TY), screen), dry_run=False)
    assert r.status == H.FAILED and r.reason == "click where the text should go first; there are 2 text fields here"
    assert world.events == [] and app.attrs["AXFocusedUIElement"].attrs["AXRole"] == "AXButton"
    # several fields but one text area (a form's fields above a message): the area
    app = _window(world, el("AXTextField", [100, 100, 300, 24], description="Subject", value=""),
                  el("AXTextArea", [100, 140, 800, 400], description="Message", value=""))
    assert hands.live_begin(hands.live(screen.candidate(TY), screen), dry_run=False).status == H.DONE
    assert app.attrs["AXFocusedUIElement"].attrs["AXDescription"] == "Message"


def test_a_moved_cursor_stops_the_edit(world, hands):
    screen = capture(world)
    el = focused(world)
    el.attrs["AXSelectedTextRange"] = (4, 0)
    lt = hands.live(screen.candidate(TY), screen)
    hands.live_begin(lt, dry_run=False)
    assert lt.caret0 == 4
    assert hands.live_update(lt, "hi", dry_run=False).status == H.DONE      # the caret is where it started
    r = hands.live_update(lt, "hi there", dry_run=False)                   # the fake caret did not follow
    assert r.status == H.FAILED and "cursor moved" in r.reason and world.field() == "hi" and lt.typed == "hi"
    el.attrs["AXSelectedTextRange"] = (6, 0)              # where the caret is after "hi": fine
    assert hands.live_update(lt, "hi there", dry_run=False).status == H.DONE
    el.attrs["AXSelectedTextRange"] = (1, 0)              # someone clicked: no backspace into their text
    r = hands.live_cancel(lt, dry_run=False)
    assert r.status == H.FAILED and "left" in r.reason and world.field() == "hi there"


def test_a_space_goes_in_first_when_the_text_before_the_caret_does_not_end_in_one(world, hands):
    screen = capture(world)
    el = focused(world)
    el.attrs.update({"AXValue": "bring the snacks", "AXSelectedTextRange": (16, 0)})
    lt = hands.live(screen.candidate(TY), screen)
    hands.live_begin(lt, dry_run=False)
    assert lt.lead == " " and world.field() == ""                       # nothing typed before the first word
    el.attrs["AXSelectedTextRange"] = (16, 0)
    hands.live_update(lt, "hello", dry_run=False)
    assert world.field() == " hello" and lt.typed == "hello"
    el.attrs["AXSelectedTextRange"] = (22, 0)
    hands.live_update(lt, "", dry_run=False)                            # all taken back: the space too
    assert world.field() == ""
    el.attrs["AXSelectedTextRange"] = (16, 0)
    assert hands.live_update(lt, "hi", dry_run=False).status == H.DONE and world.field() == " hi"
    el.attrs["AXSelectedTextRange"] = (19, 0)
    assert hands.live_cancel(lt, dry_run=False).status == H.DONE and world.field() == ""
    for value, caret in (("snacks ", 7), ("", 0), ("x", 0), ("line\n", 5)):   # after a space, at the start
        el.attrs.update({"AXValue": value, "AXSelectedTextRange": (caret, 0)})
        lt = hands.live(screen.candidate(TY), screen)
        hands.live_begin(lt, dry_run=False)
        assert lt.lead == "", (value, caret)


def test_without_a_readable_caret_a_space_only_after_fastcus_own_commit_in_the_same_field(world, hands):
    screen = capture(world)
    el = focused(world)
    el.attrs.pop("AXSelectedTextRange", None)
    lt = hands.live(screen.candidate(TY), screen)
    hands.live_begin(lt, dry_run=False)
    assert lt.lead == ""
    hands.live_update(lt, "bring the snacks", dry_run=False)
    hands.live_commit(lt, dry_run=False)
    lt = hands.live(screen.candidate(TY), screen)
    hands.live_begin(lt, dry_run=False)
    hands.live_update(lt, "hello", dry_run=False)
    hands.live_commit(lt, dry_run=False)
    assert world.field() == "bring the snacks hello"                    # not "snackshello"


def test_new_note_textedit_calendar_and_searches_open_their_field_first(world, hands):
    screen = capture(world)
    for cid, app, key, enter, cancel_key in [
            ("route:notes.new_note", "Notes", 45, False, None), ("route:textedit.new_document", "TextEdit", 45, False, None),
            ("route:calendar.new_event", "Calendar", 45, True, 53), ("route:finder.search", "Finder", 3, False, None),
            ("route:notes.search", "Notes", 3, False, None), ("route:system_settings.search", "System Settings", 3, False, None),
            ("route:preview.find", "Preview", 3, False, None), ("route:obsidian.search", "Obsidian", 3, False, None)]:
        world.events.clear()
        c = Candidate(cid, "route", cid, app=app, slots=["text"])
        lt = hands.live(c, screen)
        assert lt.mode == H.TYPE and not lt.form.verified, cid
        assert hands.live_begin(lt, dry_run=False).status == H.DONE
        assert world.events[0]["key"] == key and world.events[0]["flags"]            # the shortcut, with modifiers
        hands.live_update(lt, "lunch at noon", dry_run=False)
        hands.live_commit(lt, dry_run=False)
        assert world.field() == "lunch at noon" + ("\n" if enter else ""), cid
        world.events.clear()
        lt2 = hands.live(c, screen)
        hands.live_begin(lt2, dry_run=False)
        hands.live_update(lt2, "abc", dry_run=False)
        r = hands.live_cancel(lt2, dry_run=False)
        assert world.field() == "" and r.status == H.DONE
        assert (world.events[-2]["key"] == cancel_key) if cancel_key else True
        assert lt.form.left in r.what


def test_spotify_search_is_reissued_as_the_text_grows(world, hands):
    screen = capture(world)
    c = Candidate("route:spotify.search", "route", "Search", app="Spotify", slots=["query"])
    lt = hands.live(c, screen)
    assert lt.mode == H.REISSUE
    hands.live_begin(lt, dry_run=False)
    for t in ("miles", "miles davis", "miles davis"):
        hands.live_update(lt, t, dry_run=False)
    assert world.ran == [["/usr/bin/open", "spotify:search:miles"], ["/usr/bin/open", "spotify:search:miles%20davis"]]
    assert world.events == [] and "last search" in hands.live_cancel(lt, dry_run=False).what




def test_routes_without_a_field_preview_only_and_unsupported_ones_say_why(world, hands):
    screen = capture(world)
    for cid in ("route:web.search", "route:web.open", "route:finder.go_to_folder"):
        lt = hands.live(screen.candidate(cid), screen)
        assert lt.mode == H.PREVIEW and not lt.typing, cid
        assert hands.live_update(lt, "cheap flights", dry_run=False).what == "[preview] cheap flights"
        assert hands.live_begin(lt, dry_run=False).status == H.DONE
    assert world.events == [] and world.ran == []
    for cid, why in (("route:messages.send", "final tier"), ("route:messages.search", "no scriptable")):
        lt = hands.live(Candidate(cid, "route", cid, app="Messages", slots=["text"]), screen)
        assert lt.mode == H.PREVIEW and why in lt.reason, cid
    blocked = H.Hands(MacOps(ax.MacReader()), allow_apps={"Notes"})
    lt = blocked.live(screen.candidate(TY), screen)
    assert lt.mode == H.PREVIEW and "allowed" in lt.reason


def test_terminal_types_live_only_at_an_idle_prompt(world, hands):
    screen = capture(world, "Terminal")
    run = screen.candidate(TR_RUN)
    assert run is not None
    world.tool_result["osascript"] = (0, "false\n", "")
    lt = hands.live(run, screen)
    assert (lt.mode, lt.confirm_reason, lt.form.enter) == (H.TYPE, "types into a terminal", True)
    assert world.ran[-1][-1] == 'tell application "Terminal" to get busy of selected tab of front window'
    lt = hands.live(screen.candidate(TY), screen)
    assert (lt.mode, lt.confirm_reason) == (H.TYPE, "types into a terminal")
    for out, why in (((0, "true\n", ""), "busy"), ((1, "", "not allowed"), "could not read")):
        world.tool_result["osascript"] = out
        lt = hands.live(run, screen)
        assert lt.mode == H.PREVIEW and why in lt.reason
    world.tool_result["osascript"] = (0, "false\n", "")
    screen.front["name"] = "iTerm2"
    assert "idle prompt" in hands.live(screen.candidate(TY), screen).reason


def test_a_live_executor_exception_is_a_failed_result(world, hands, monkeypatch):
    screen = capture(world)
    lt = hands.live(screen.candidate(TY), screen)
    hands.live_begin(lt, dry_run=False)
    monkeypatch.setattr(hands.ops, "type_text", lambda s: (_ for _ in ()).throw(OSError("boom")))
    r = hands.live_update(lt, "x", dry_run=False)
    assert r.status == H.FAILED and "boom" in r.reason and lt.typed == ""


def test_text_helpers():
    assert H.text_diff("hello world", "hello there") == (5, "there")
    assert H.text_diff("", "ab") == (0, "ab") and H.text_diff("abc", "ab") == (1, "")
    assert H.clean_text("ls\nrm -rf /\r\x1b") == "ls rm -rf /  "
    assert utf16_chunks("a" * 45) == ["a" * 20, "a" * 20, "a" * 5]
    assert utf16_chunks("ab\U0001F600" * 7, 20)[0] == "ab\U0001F600" * 5        # 4 UTF-16 units each
    assert all(len(c.encode("utf-16-le")) // 2 <= 20 for c in utf16_chunks("x\U0001F600" * 30))


# ---------------------------------------------------------------- the session

import queue  # noqa: E402

from fastcu.live import trace as TRC  # noqa: E402
from fastcu.live.session import BigAnswer, Session  # noqa: E402
from fastcu.live.speech import END, STOP, WORD, LineSource, WordEvent  # noqa: E402

from test_live_session import Model  # noqa: E402

YES = {TY: 0.99, NOT_YET: 0.001}
S_SMALL = {"type hello": {TY: 9.0}, "type hello world": {TY: 9.0}, "type hello world please": {TY: 9.0},
           "run ls": {TR_RUN: 9.0}, "run ls dash la": {TR_RUN: 9.0},
           "search the web for cats": {"route:web.search": 9.0}}
S_BIG = {"type hello": YES, "type hello world": YES, "type hello world please": YES,
         "run ls": {TR_RUN: 0.99, NOT_YET: 0.001}, "run ls dash la": {TR_RUN: 0.99, NOT_YET: 0.001},
         "search the web for cats": {"route:web.search": 0.99, NOT_YET: 0.001}}


def session(world, tmp_path, small=None, big=None, dry_run=False, ask=None, allow=None, launch=None, **st):
    out = []
    st = {"text_start": "hold", **st}
    settings = PW.load_settings("balanced", "95", fast_path=False, pair="v2", live_text=True, **st)
    pol = WhenbigPolicy(Model(small or S_SMALL), Model(big or S_BIG), settings, launch=launch)
    reader = ax.MacReader()
    sess = Session(pol, Capturer(reader, app_scanner=lambda: world.installed),
                   H.Hands(MacOps(reader), allow_apps=allow), trace=TRC.Trace(str(tmp_path / "t")), out=out.append,
                   ask=ask, dry_run=dry_run, settle_s=0)
    return sess, out


def typing_events(sess):
    return [e for e in TRC.read(sess.trace.path) if e["event"] == "typing"]


def test_session_dry_run_prints_the_typing_and_does_nothing(world, tmp_path):
    sess, out = session(world, tmp_path, dry_run=True)
    sess.run(LineSource(["type hello world"]))
    lines = [o.strip() for o in out if o.strip().startswith("[")]
    assert "[typing] start: type into the focused field of Finder (dry run)" in lines
    assert lines[-3:] == ["[typing] hello", "[typing] hello world", "[commit] (no Enter) 'hello world'"]
    assert world.events == [] and world.ran == []
    ev = typing_events(sess)
    assert [e["phase"] for e in ev] == ["start", "update", "update", "commit"]
    assert ev[1]["text"] == "hello" and ev[1]["word_to_typing_ms"] is not None and ev[-1]["status"] == "dry_run"
    s = TRC.summarize(TRC.read(sess.trace.path))
    assert s["typing"]["phases"] == {"start": 1, "update": 2, "commit": 1} and s["typing"]["commits_done"] == 1
    assert "hello" not in str(s)
    fire = next(e for e in TRC.read(sess.trace.path) if e["event"] == "fire")
    assert (fire["candidate"], fire["own"], fire["end_signal"]) == (TY, False, "end_of_speech")


def test_session_types_live_and_commits_at_the_end(world, tmp_path):
    sess, out = session(world, tmp_path)
    sess.on_event(WordEvent(WORD, "type"))
    sess.on_event(WordEvent(WORD, "hello"))
    assert world.field() == ""                            # mode "agree": a word is typed once two fills keep it
    sess.on_event(WordEvent(WORD, "world"))
    assert world.field() == "hello"                       # typed before the command is over, one word behind
    sess.on_event(WordEvent(END))
    assert world.field() == "hello world" and sess.live is None and sess.policy.context is None
    res = [e for e in TRC.read(sess.trace.path) if e["event"] == "result"]
    assert res[-1]["status"] == "done" and "live text" in res[-1]["what"]


class _PointerFiller:
    """A learned filler stand-in: the value is every word after the first; start scores peak at word 1."""
    def fill(self, cand, text, slots=None):
        return {n: " ".join(text.split()[1:]) for n in (slots or cand.slots)}

    def word_scores(self, cand, text, slot):
        n = len(text.split())
        return [5.0 if i == 1 else 0.0 for i in range(n)], [float(i) for i in range(n)]


def test_session_pointer_typing_mode(world, tmp_path):
    sess, out = session(world, tmp_path, text_typing="pointer")
    sess.hands.slots = _PointerFiller()
    sess.on_event(WordEvent(WORD, "type"))
    sess.on_event(WordEvent(WORD, "hello"))
    assert world.field() == ""                            # the start word is not chosen yet
    sess.on_event(WordEvent(WORD, "world"))
    assert world.field() == "hello"                       # start kept from two prefixes, one word behind
    sess.on_event(WordEvent(END))
    assert world.field() == "hello world"                 # the committed value is the filler's span
    sess, out = session(world, tmp_path, text_typing="pointer")     # no learned filler: falls back to "agree"
    sess.run(LineSource(["type hello world"]))
    assert [e["text"] for e in typing_events(sess) if e["phase"] == "update"][-2:] == ["hello", "hello world"]


def test_session_cancel_removes_exactly_the_typed_text(world, tmp_path):
    big = {**S_BIG, "type hello world": {NONE: 0.9, NOT_YET: 0.01}}
    sess, out = session(world, tmp_path, big=big)
    sess.run(LineSource(["type hello world"]))
    assert world.field() == "" and any("[cancel] removed 5 characters" in o for o in out)
    assert any("[none]" in o for o in out)
    assert [e["phase"] for e in typing_events(sess)][-1] == "cancel"


@pytest.mark.parametrize("how", ["stop word", "ctrl-c"])
def test_session_stop_word_and_ctrl_c_cancel(world, tmp_path, how):
    sess, out = session(world, tmp_path)
    for w in ["type", "hello", "world"]:
        sess.on_event(WordEvent(WORD, w))
    assert world.field() == "hello"
    if how == "stop word":
        sess.on_event(WordEvent(WORD, "stop"))
        sess.on_event(WordEvent(END))
    else:
        sess.on_event(WordEvent(STOP))
    assert world.field() == "" and sess.live is None and f"[stopped: {how}]" in "\n".join(out)


def test_session_stops_typing_when_the_front_app_changes(world, tmp_path):
    sess, out = session(world, tmp_path)
    for w in ["type", "hello", "world"]:
        sess.on_event(WordEvent(WORD, w))
    world.front_pid = 500                                 # the user switched to Terminal
    sess.on_event(WordEvent(WORD, "please"))
    sess.on_event(WordEvent(END))
    assert world.field() == "hello"                       # nothing typed (or deleted) in the other app
    text = "\n".join(out)
    assert "[typing stopped] the front app changed" in text and "[not committed]" in text
    assert [e["phase"] for e in typing_events(sess)] == ["start", "update", "stop", "commit"]


def test_session_terminal_types_then_asks_with_the_full_text(world, tmp_path):
    world.tool_result["osascript"] = (0, "false\n", "")
    asked = []
    sess, out = session(world, tmp_path, ask=lambda q: asked.append(q) or False)
    world.front_pid = 500
    sess.run(LineSource(["run ls dash la"]))
    assert asked == ["  confirm: Terminal: type at the prompt 'ls dash la' -- irreversible (final tier)?"]
    assert world.field() == "" and "[declined]" in "\n".join(out)
    world.events.clear()
    sess2, out2 = session(world, tmp_path, ask=lambda q: True)
    sess2.run(LineSource(["run ls dash la"]))
    assert world.field() == "ls dash la\n"                # Enter only after the yes
    assert not any("do script" in " ".join(r) for r in world.ran)


def test_session_busy_terminal_previews_and_runs_as_today(world, tmp_path):
    world.tool_result["osascript"] = (0, "true\n", "")
    sess, out = session(world, tmp_path, ask=lambda q: True)
    world.front_pid = 500
    sess.run(LineSource(["run ls"]))
    text = "\n".join(out)
    assert "preview only: the front Terminal tab is busy" in text and "[preview] ls" in text
    assert world.events == [] and 'do script "ls" in front window' in world.ran[-1][-1]


def test_dry_run_does_not_ask_terminal_whether_it_is_busy(world, tmp_path):
    """A dry run contacts no app (the Mac dry run of 2026-12-14: the busy query can raise a permission prompt)."""
    world.tool_result["osascript"] = (0, "true\n", "")       # would say busy if it were asked
    sess, out = session(world, tmp_path, dry_run=True)
    world.front_pid = 500
    sess.run(LineSource(["run ls"]))
    text = "\n".join(out)
    assert world.ran == [] and world.events == []
    assert "[typing] ls" in text and "busy" not in text


def test_session_blocked_app_is_not_typed_into(world, tmp_path):
    sess, out = session(world, tmp_path, allow={"Notes"})
    sess.run(LineSource(["type hello world"]))
    assert world.events == [] and "is not in the allowed apps" in "\n".join(out)
    assert any("[blocked]" in o for o in out)


def test_session_preview_route_runs_the_one_shot_action_at_commit(world, tmp_path):
    sess, out = session(world, tmp_path)
    sess.run(LineSource(["search the web for cats"]))
    assert "[preview] cats" in "\n".join(out)
    assert world.ran[-1] == ["/usr/bin/open", "https://www.google.com/search?q=cats"]


def test_session_async_typing(world, tmp_path):
    started = []
    sess, out = session(world, tmp_path, launch=started.append)
    sess.events = queue.Queue()
    for w in ["type", "hello"]:
        sess.dispatch(WordEvent(WORD, w))

    def back(m):
        sess.dispatch(BigAnswer(m, sess.policy.big.score(m.context, m.pending), 300.0))
    assert [m.pending for m in started] == ["type hello"] and world.field() == ""
    back(started[0])                                      # "type hello": START
    assert sess.live is not None and world.field() == ""
    sess.dispatch(WordEvent(WORD, "world"))
    assert world.field() == "hello"
    sess.dispatch(WordEvent(END))
    while sess.ending:
        back(sess.policy.queue.inflight)
    assert world.field() == "hello world" and sess.policy.context is None
    assert [e["phase"] for e in typing_events(sess)][-1] == "commit"


def test_session_probe_commits_the_text_and_does_the_new_command(world, tmp_path):
    small = {**S_SMALL, "and new folder": {NF: 9.0}}
    big = {**S_BIG, "and new folder": {NF: 0.99, NOT_YET: 0.001}}
    sess, out = session(world, tmp_path, small=small, big=big, text_connective="own")
    sess.run(LineSource(["type hello and new folder"]))
    assert world.field() == "hello"                       # " and new" was typed, then removed again
    assert ("New Folder", "AXPress") in world.performed
    ups = [e["text"] for e in typing_events(sess) if e["phase"] == "update"]
    assert ups == ["hello", "hello and", "hello"]          # one word behind ("agree"); the split removes " and"


def test_session_commits_the_text_after_a_kept_connective(world, tmp_path):
    """The slot filler alone cuts dictation at "and"; the committed text keeps every word from the kept
    connective on (fastcu.livetext.committed_text), the same text the replay scores."""
    words = "type see you at five and bring the snacks"
    small = {" ".join(words.split()[:k]): {TY: 9.0} for k in range(2, 10)}
    big = {" ".join(words.split()[:k]): YES for k in range(2, 10)}
    sess, out = session(world, tmp_path, small=small, big=big, dry_run=True)
    sess.run(LineSource([words]))
    text = "\n".join(out)
    assert "[commit] (no Enter) 'see you at five and bring the snacks'" in text
    assert "[typing] see you at five and" in text         # "and" was typed as text, one word behind


def test_session_dry_run_shows_typing_enter_and_cancel(world, tmp_path):
    """What the first Mac dry run shows: [typing] lines while speaking, [enter] for a terminal, [cancel] when
    the end decision is something else."""
    world.tool_result["osascript"] = (0, "false\n", "")      # an idle prompt
    world.front_pid = 500
    sess, out = session(world, tmp_path, dry_run=True)
    sess.run(LineSource(["run ls dash la"]))
    lines = [o.strip() for o in out if o.strip().startswith("[")]
    assert lines[1] == "[typing] start: Terminal: type at the prompt (dry run)" and "[typing] ls dash" in lines
    assert any(o.strip().startswith("confirm: Terminal: type at the prompt 'ls dash la'") and "dry run" in o for o in out)
    assert lines[-1] == "[enter] 'ls dash la'"
    world.front_pid = 400
    big = {**S_BIG, "type hello world": {NONE: 0.9, NOT_YET: 0.01}}
    sess, out = session(world, tmp_path, big=big, dry_run=True)
    sess.run(LineSource(["type hello world"]))
    assert any(o.strip().startswith("[cancel]") for o in out) and world.events == []


def test_cli_has_the_live_text_flags():
    from fastcu.live import __main__ as cli
    a = cli.build_parser().parse_args([])
    assert (a.live_text, a.text_connective, a.text_start, a.text_typing) == (False, "own+end@m", "fitted", "pointer")
    a = cli.build_parser().parse_args(["--live-text", "--text-connective", "own+end", "--text-start", "hold"])
    assert (a.live_text, a.text_connective, a.text_start) == (True, "own+end", "hold")
    a = cli.build_parser().parse_args(["--live-text", "--text-connective", "own", "--text-typing", "agree"])
    assert (a.text_connective, a.text_typing) == ("own", "agree")             # the defaults before 2026-12-14
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["--text-connective", "sometimes"])


# ---------------------------------------------------------------- replay: pinned numbers (evaluation only)

LEARNED_SLOTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "runs", "slots-v1", "final")


@pytest.mark.skipif(not os.path.exists(LEARNED_SLOTS), reason="learned slot filler (runs/slots-v1/final) not present")
def test_live_text_replay_numbers_on_both_sets():
    """THE live-text numbers (results/live-text-v1/README.md, docs/live.md): the real WhenbigPolicy replayed end to
    end (v3a eager, gate 95, 16 options, fast path, end floor, learned slots), no lookahead: the words after a
    connective are heard by the tentative step while they are typed. Per run: whole commands (success, failure,
    unknown), wrong committed actions, typing starts, starts on a gold route, of them before the step's last word,
    starts ended in a cancel, one-slot free-text steps with the right route / and the exact committed text, extra
    2B calls. With live text off and --hold-text these are today's numbers (263 / 264, 309 / 315)."""
    from fastcu.live import replay_whenbig as RW
    from fastcu.live import slots as SL
    want = {
        "real-v1": {
            "live text off": (263, 47, 0, 24, 0, 0, 0, 0, 55, 50, 0),
            "hold text": (264, 46, 0, 23, 0, 0, 0, 0, 56, 51, 0),
            "live text, connective own": (265, 45, 0, 20, 64, 57, 40, 6, 55, 50, 42),
            "live text, connective own+end": (266, 44, 0, 21, 64, 57, 40, 4, 57, 52, 42),
            "live text, connective own+end@m": (267, 43, 0, 20, 64, 57, 40, 5, 57, 52, 42),
            "live text, connective text": (263, 47, 0, 21, 63, 56, 39, 5, 53, 49, 42),
            "live text, connective step": (264, 46, 0, 23, 63, 56, 39, 3, 56, 51, 42),
            "live text, hold-point start, connective own": (265, 45, 0, 20, 24, 21, 2, 3, 55, 50, 0)},
        "blind-v1": {
            "live text off": (309, 46, 1, 29, 0, 0, 0, 0, 65, 62, 0),
            "hold text": (315, 40, 1, 23, 0, 0, 0, 0, 71, 68, 0),
            "live text, connective own": (316, 39, 1, 21, 76, 71, 61, 5, 71, 68, 66),
            "live text, connective own+end": (315, 40, 1, 23, 76, 71, 61, 3, 71, 68, 66),
            "live text, connective own+end@m": (316, 39, 1, 21, 76, 71, 61, 5, 71, 68, 66),
            "live text, connective text": (314, 41, 1, 21, 76, 71, 61, 4, 69, 66, 66),
            "live text, connective step": (315, 40, 1, 23, 76, 71, 61, 3, 71, 68, 66),
            "live text, hold-point start, connective own": (317, 38, 1, 21, 22, 19, 6, 2, 71, 68, 0)}}
    filler = SL.load_learned(LEARNED_SLOTS)
    for ts, runs in want.items():
        r = RW.live_text_report(pair="v3a", test_set=ts, end_to_end=True, filler=filler)
        for name, w in runs.items():
            v = r[name]
            oc, t, ft = v["outcomes"], v["typing"], v["free_text"]
            got = (oc.get("success", 0), oc.get("failure", 0), oc.get("unknown", 0), v["wrong_committed_actions"],
                   t["starts"], t["starts_right_route"], t["right_starts_before_the_steps_last_word"], t["wrong_starts"],
                   ft["right_route"], ft["right_route_and_text"], v["extra_2b_calls"])
            assert got == w, (ts, name, got)
        assert set(r) - {"pair", "set", "end_to_end", "settings", "slots"} == set(runs)
        # earliness on the steps that are no free-text route is untouched by the typing (rule "text" aside)
        e = {k: r[k]["earliness_non_text_steps"] for k in ("live text off", "live text, connective own")}
        assert (e["live text off"]["own_right"], e["live text off"]["own_wrong"]) == \
               (e["live text, connective own"]["own_right"], e["live text, connective own"]["own_wrong"])


DEFAULT_SLOTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "runs", "slots-v2", "final")


@pytest.mark.skipif(not os.path.exists(DEFAULT_SLOTS), reason="default slot filler (runs/slots-v2/final) not present")
def test_live_text_replay_numbers_with_the_standard_since_2026_12_14():
    """The standard since 2026-12-14 (runs/NOTES-text-defaults.md): slot filler runs/slots-v2/final, connective rule
    own+end@m (typing mode pointer changes no replay number: the committed text is the filler's span). Same tuple as
    above; the slots-v1 numbers stay pinned there. Live text off: only the committed text changes with the filler
    (real-v1 50 -> 52, blind-v1 62 -> 60 exact texts)."""
    from fastcu.live import policy_whenbig as PW
    from fastcu.live import replay_whenbig as RW
    from fastcu.live import slots as SL
    assert SL.DEFAULT_LEARNED == "runs/slots-v2/final" and PW.DEFAULT_TEXT_CONNECTIVE == "own+end@m"
    want = {"real-v1": {"live text off": (263, 47, 0, 24, 0, 0, 0, 0, 55, 52, 0),
                        "live text, connective own+end@m": (267, 43, 0, 20, 64, 57, 40, 5, 57, 54, 42)},
            "blind-v1": {"live text off": (309, 46, 1, 29, 0, 0, 0, 0, 65, 60, 0),
                         "live text, connective own+end@m": (316, 39, 1, 21, 76, 71, 61, 5, 71, 66, 66)}}
    filler = SL.load_learned(DEFAULT_SLOTS)
    for ts, runs in want.items():
        r = RW.live_text_report(pair="v3a", test_set=ts, end_to_end=True, filler=filler, runs=list(runs))
        for name, w in runs.items():
            v = r[name]
            oc, t, ft = v["outcomes"], v["typing"], v["free_text"]
            got = (oc.get("success", 0), oc.get("failure", 0), oc.get("unknown", 0), v["wrong_committed_actions"],
                   t["starts"], t["starts_right_route"], t["right_starts_before_the_steps_last_word"], t["wrong_starts"],
                   ft["right_route"], ft["right_route_and_text"], v["extra_2b_calls"])
            assert got == w, (ts, name, got)


def test_session_a_route_with_only_a_live_form_runs_it_in_one_go_at_the_end(world, tmp_path):
    """With live text on, a field-only route decided at the end without a START (the hold point never
    came) is typed at once and committed: Finder search has no one-shot executor."""
    FS = "route:finder.search"
    small = {"search finder for taxes": {FS: 9.0}}
    big = {"search finder for taxes": {FS: 0.6, NOT_YET: 0.4}}       # under tau: no START, decided at the end
    sess, out = session(world, tmp_path, small=small, big=big)
    sess.run(LineSource(["search finder for taxes"]))
    assert world.events[0]["key"] == 3 and world.events[0]["flags"]     # cmd-f
    assert world.field() == "taxes" and [e["phase"] for e in typing_events(sess)] == ["start", "update", "commit"]
    sess2, out2 = session(world, tmp_path, small=small, big=big, allow={"Notes"})
    sess2.run(LineSource(["search finder for taxes"]))
    assert any("[blocked]" in o for o in out2)


