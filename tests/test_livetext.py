"""fastcu.livetext (free text typed live, Enter later) and the numbers of results/live-text-v1.

The pure functions are tested on hand-made rows; the pinned numbers read the saved v3a rows, the
results/live-text-v1 caches and settings (skipped when those files are missing)."""
from __future__ import annotations

import math
import os
import sys

import pytest

from fastcu import livetext as T
from fastcu.eos import no_wait_choice
from fastcu.schema import Candidate

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

CANDS = {c.id: c for c in (
    Candidate("route:spotify.play", "route", "Play", "Spotify", slots=["query"]),
    Candidate("route:messages.send", "route", "Send message", "Messages", slots=["recipient", "text"]),
    Candidate("menu:volume_up", "menu", "Playback > Volume Up", "Spotify"),
    Candidate("app:Spotify", "app", "Spotify"),
)}


def small_row(best, b, second, wait, handoff=0.0, none=0.0):
    return {"best_cand": best, "best_cand_score": b, "second_cand_score": second,
            "fixed": {"@not_yet": wait, "@handoff": handoff, "@none": none}}


def big_row(best, p, second, wait, handoff=0.001, none=0.001):
    return {"best_cand": best, "best_cand_score": p, "second_cand_score": second,
            "fixed": {"@not_yet": wait, "@handoff": handoff, "@none": none}}


ST = {"signal": "big+lean", "theta": 5.0, "tau": 3.9, "big": {"mo": 0.5, "mw": -math.inf},
      "lean": {"mw": -math.inf}, "small": {"m12": 1.0, "mab": 0.0, "mw": -math.inf}}


# ---------------------------------------------------------------- pure functions

def test_streamable_only_one_slot_routes():
    assert T.takes_text("route:messages.send", CANDS) and not T.streamable("route:messages.send", CANDS)
    assert T.streamable("route:spotify.play", CANDS)
    assert not T.streamable("menu:volume_up", CANDS) and not T.streamable(None, CANDS)


def test_big_answer_is_no_wait_choice():
    for b in (big_row("route:spotify.play", 0.2, 0.05, 0.7), big_row("menu:volume_up", 0.001, 0.0, 0.5, handoff=0.4)):
        assert T.big_answer(b) == no_wait_choice(b)


def test_start_big_route_with_margin_even_while_the_2b_waits():
    s = small_row("route:spotify.play", 10.0, 9.0, 12.0)          # gate closed (margin 2 <= 5: open)
    b = big_row("route:spotify.play", 0.2, 0.05, 0.7)             # waits, but knows the route (mo = log 4)
    assert T.start(s, b, CANDS, ST) == "route:spotify.play"
    assert T.start(s, big_row("route:spotify.play", 0.2, 0.15, 0.6), CANDS, ST) is None   # mo = log(4/3) < 0.5
    assert T.start(s, big_row("menu:volume_up", 0.9, 0.05, 0.05), CANDS, ST) is None
    assert T.start(s, None, CANDS, ST) is None
    assert T.start(s, b, CANDS, {**ST, "signal": "off"}) is None


def test_extra_call_only_when_the_small_model_leans_to_a_route():
    closed = small_row("route:spotify.play", 1.0, 0.0, 20.0)      # wait 19 over best: gate closed
    assert T.wants_big(closed, CANDS, ST, gate_open=False)
    assert not T.wants_big(closed, CANDS, {**ST, "signal": "big"}, gate_open=False)
    other = small_row("menu:volume_up", 1.0, 0.0, 20.0)
    assert not T.wants_big(other, CANDS, ST, gate_open=False)
    b = big_row("route:spotify.play", 0.2, 0.05, 0.7)
    assert T.start(closed, b, CANDS, ST, gate_open=False) == "route:spotify.play"
    assert T.start(closed, b, CANDS, {**ST, "signal": "big"}, gate_open=False) is None


def test_own_act_on_a_route_is_a_start_for_every_signal():
    s = small_row("menu:volume_up", 10.0, 9.0, 11.0)              # small leans elsewhere, gate open
    b = big_row("route:spotify.play", 0.95, 0.01, 0.01)           # act margin log 95 > 3.9
    for sig in ("small", "big", "big+lean", "own"):
        assert T.start(s, b, CANDS, {**ST, "signal": sig}, gate_open=True) == "route:spotify.play"


def test_two_slot_route_never_starts():
    s = small_row("route:messages.send", 10.0, 1.0, 1.0)
    b = big_row("route:messages.send", 0.99, 0.001, 0.001)
    assert T.start(s, b, CANDS, {**ST, "signal": "small"}, gate_open=True) is None


def test_send_guard_waits_while_send_message_is_close():
    cands = {**CANDS, "route:type": Candidate("route:type", "route", "Type text", "", slots=["text"])}
    s = small_row("route:type", 10.0, 9.0, 12.0)
    b = big_row("route:type", 0.6, 0.05, 0.3)                      # "text bobby": the 2B says Type text, mo = log 12
    assert T.start(s, b, cands, ST) == "route:type"               # rows without slot_p: never blocks (old rows)
    close = dict(b, slot_p={"route:type": 0.6, "route:messages.send": 0.6 / math.exp(T.SEND_GUARD - 0.5),
                            "route:spotify.play": 0.001})
    far = dict(b, slot_p={"route:type": 0.6, "route:messages.send": 0.6 / math.exp(T.SEND_GUARD + 0.5)})
    assert T.start(s, close, cands, ST) is None                   # Send message within the guard: no start yet
    assert T.start(s, far, cands, ST) == "route:type"
    assert T.start(s, close, cands, {**ST, "send_guard": None}) == "route:type"     # guard off
    assert not T.send_guard_blocks(close, "route:messages.send", cands, T.SEND_GUARD)  # only one-slot starts wait


def test_typed_text_modes():
    assert T.typed_text("history on", mode="raw") == "history on"
    assert T.typed_text("history on", mode="hold") == "history"
    assert T.typed_text("the", mode="hold") == ""
    assert T.typed_text("wifi password", "the wifi", mode="agree") == ""
    assert T.typed_text("folklore by taylor", "folklore by", mode="agree") == "folklore by"
    assert T.typed_text("folklore by taylor", mode="lag1") == "folklore by"


def test_pointer_text_keeps_the_first_start_two_prefixes_agree_on():
    w = "search finder for taxes in the name".split()
    starts = {2: 1, 3: 2, 4: 3, 5: 3, 6: 3, 7: 3}                 # "finder" then "for" then "taxes" (kept)
    assert T.pointer_text(w[:3], lambda k: starts[k], 2) == ""     # no two successive prefixes agree yet
    assert T.pointer_text(w[:5], lambda k: starts[k], 2) == "taxes"           # chosen at 5 words, one word behind
    assert T.pointer_text(w, lambda k: starts[k], 2) == "taxes in the"
    later = {**starts, 6: 0, 7: 0}                                 # the start is kept once chosen
    assert T.pointer_text(w, lambda k: later[k], 2) == "taxes in the"
    assert "pointer" in T.TYPING_MODES


def test_whenbig_settings_text_typing():
    from fastcu.live.policy_whenbig import load_settings
    from fastcu.live.policy_whenbig import DEFAULT_TEXT_TYPING
    st = load_settings(text_typing="pointer")
    # the default since 2026-12-14 is "pointer"; the old default (the fitted "agree") is still there explicitly
    assert DEFAULT_TEXT_TYPING == "pointer" and load_settings().text_mode() == "pointer" and st.text_mode() == "pointer"
    assert load_settings(text_typing="agree").text_mode() == "agree" == T.DEFAULT_TYPING_MODE
    assert load_settings(text_typing=None, live_text=True).text_mode() == "agree"    # None = the pair's fitted mode
    with pytest.raises(ValueError):
        load_settings(text_typing="nope")


def test_edit():
    assert T.edit("the wifi", "wifi password") == (2, "wifi password")
    assert T.edit("folklore by", "folklore by taylor") == (0, "taylor")
    assert T.edit("", "a") == (0, "a")


def test_connective_splits():
    r = "route:spotify.play"
    assert T.connective_splits(r, fast_hit="app:Spotify", big_act=None)
    assert T.connective_splits(r, fast_hit=None, big_act="menu:volume_up")
    assert not T.connective_splits(r, fast_hit=None, big_act=None)          # unclear: stays text
    assert not T.connective_splits(r, fast_hit=None, big_act=r)             # the same route: text goes on
    assert not T.connective_splits(r, fast_hit=None, big_act="@none")
    cands = {**CANDS, "route:web.search": Candidate("route:web.search", "route", "Search the web", slots=["query"])}
    assert T.connective_splits(r, fast_hit=None, big_act="route:web.search", candidates_by_id=cands,
                               settings={"split_on_route": True})
    assert not T.connective_splits(r, fast_hit=None, big_act="route:web.search", candidates_by_id=cands,
                                   settings={"split_on_route": False})


def test_commit_early_off_by_default():
    b = big_row("route:spotify.play", 0.999, 0.0, 0.0001)
    assert not T.commit_early(b, "route:spotify.play", {"commit_bar": None})
    assert T.commit_early(b, "route:spotify.play", {"commit_bar": 4.0})
    assert not T.commit_early(b, "route:web.search", {"commit_bar": 4.0})


# ---------------------------------------------------------------- the dev-fitted settings and the pinned numbers

SETTINGS = os.path.join(ROOT, "fastcu/live/livetext_settings-v3a.json")
need_rows = pytest.mark.skipif(not os.path.exists(SETTINGS) or not os.path.exists(
    os.path.join(ROOT, "results/v3-train/v3a/2b-dev-k16/d1-2b-v3a-dev.decisions.jsonl")),
    reason="saved v3a rows / results/live-text-v1 settings not present")


@need_rows
def test_recommended_settings():
    st = T.load_settings()
    assert st["signal"] == "big+lean" and st["typing_mode"] == "agree" and st["split_rule"] == "own+end"
    assert st["commit_bar"] is None
    assert st["big"]["mo"] == pytest.approx(0.51406, abs=1e-4) and st["big"]["mw"] == pytest.approx(-8.8324, abs=1e-3)
    assert st["theta"] == pytest.approx(5.1537, abs=1e-4) and st["tau"] == pytest.approx(3.8788, abs=1e-4)
    assert T.load_settings(fit="big@0.25%")["signal"] == "big"


@need_rows
def test_dev_fit_reproduces_the_recommended_thresholds():
    import live_text_start as S
    from live_text_data import load_split
    F = S.Feats(load_split("dev"), S.wb_settings())
    t, c = S.fit(F, "big+lean", 0.01)
    st = T.load_settings()
    assert t["mo"] == pytest.approx(st["big"]["mo"]) and c["right"] == 96 and c["wrong"] == 6


@need_rows
@pytest.mark.parametrize("name", ["dev", "real-v1", "blind-v1"])
def test_pure_start_matches_the_vectorised_report(name):
    """fastcu.livetext.start, called moment by moment as the policy would, gives the same first start per
    step as scripts/live_text_start (the tables)."""
    import live_text_start as S
    from live_text_data import load_split
    from fastcu import whenbig as W
    st = T.load_settings()
    sp = load_split(name)
    F = S.Feats(sp, S.wb_settings())
    res = S.evaluate(F, "big+lean", {"mo": st["big"]["mo"], "bmw": st["big"]["mw"], "lean": st["lean"]["mw"]})
    for j, step in enumerate(sp.steps_list):
        cs = sp.cands(step.context_id)
        got = None
        for k, i in enumerate(step.ids, 1):
            s = sp.small[i]
            gate = W.gate_pass(s, st["theta"])
            b = sp.big[i] if T.wants_big(s, cs, st, gate) else None
            r = T.start(s, b, cs, st, gate_open=gate)
            if r:
                got = (k, r)
                break
        want = None if res[j] is None else (int(F.k[res[j][0]]), res[j][1])
        assert got == want, step.ids[0]


@need_rows
def test_q1_pinned():
    import live_text_start as S
    from live_text_data import load_split
    st = T.load_settings()
    t = {"mo": st["big"]["mo"], "bmw": st["big"]["mw"], "lean": st["lean"]["mw"]}
    want = {"real-v1": (64, 60, 42, 37, 7), "blind-v1": (77, 72, 62, 46, 5)}
    for name, w in want.items():
        r = S.report(S.Feats(load_split(name), S.wb_settings()), "big+lean", t)
        assert (r["streamable_free_text_steps"], r["started_right"], r["started_before_last_word"],
                r["started_by_first_text_word"], r["wrong_starts"]) == w


@need_rows
def test_q3_connective_rule_pinned():
    import live_text_end as END
    st = T.load_settings()
    t = {"mo": st["big"]["mo"], "bmw": st["big"]["mw"], "lean": st["lean"]["mw"]}
    r = END.run("big+lean", t)
    dev = r["q3"]["dev"]["tally"]["own+end"]
    assert (dev["split_right"], dev["split_wrong (text cut)"], dev["kept_wrong (next command typed as text)"]) == (8, 1, 0)
    pr = r["q3"]["probe"]["tally"]
    assert pr["own+end"]["split_right"] == 19 and pr["own+end"]["kept_right"] == 17
    assert pr["own"]["split_right"] == 14 and pr["own"]["kept_right"] == 20
    assert r["q4"]["blind-v1"]["at_dev_bar"]["wrong_commits"] == 5
