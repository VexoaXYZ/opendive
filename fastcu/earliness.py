"""Earliness: does the system act on its own, mid-sentence, as soon as the action is clear?

Core product behaviour (owner, 2026-12-08): "open spotify and ..." must open Spotify at the word
"spotify", not at "and" and not at the end of the sentence. Whole-command success with end signals
(end of speech, connective boundary) hides this, so every result reports the numbers below next to
accuracy. They are computed on the system's OWN decisions: the rows before any end-of-speech or
connective rewrite (fastcu.eos, fastcu.boundary), i.e. what fires while the person is still talking.

Per step whose gold is a candidate, in speaking order (rows: fastcu.ladder.system_rows or any
decision rows with id / command_id / step_index / word_index / choice / gold / ok / final):

  earliest   the first word at which acting is right (the first moment whose gold holds a candidate:
             Step.fire_at, Step.also_at; usually the step's last word)
  own_right  the first candidate the system fires on its own is right;
             words_late = its word minus `earliest` (0 = acted the moment the action was clear)
  own_wrong  the first candidate it fires on its own is wrong (before or at the last word)
  waited     it never fires on its own: it needs an end signal (one word late at a connective,
             a pause at end of speech)

For none / hand-off steps: `fired` when a candidate is fired on its own (always wrong).
An abstain (@none / @handoff) is not a fire. Nothing here reads anything but the rows.
"""
from __future__ import annotations

from collections import defaultdict

from .schema import SPECIALS


def _is_cand(x: str) -> bool:
    return x not in SPECIALS


def step_timing(rows: list[dict], accept: dict | None = None) -> dict[tuple[str, int], dict]:
    """(command id, step index) -> timing record of the system's own decisions on that step.

    `accept` (optional, sensitivity analyses only; labels are not changed): (command id, step
    index) -> (word, [candidate ids]): from that word on, firing one of those ids also counts as
    right, and on time when it is before the labelled earliest word (words_late 0).

    Added fields (no existing one changed): "fired" (the first fired candidate) and, for own_wrong,
    "wrong_kind": "early_gold" (a gold candidate of the step's last word, fired before the labels
    allow it) or "other"."""
    by: dict[tuple[str, int], list[dict]] = defaultdict(list)
    for r in rows:
        by[(r["command_id"], r["step_index"])].append(r)
    out = {}
    for key, rs in by.items():
        rs = sorted(rs, key=lambda r: r["word_index"])
        last = rs[-1]
        cand_step = any(_is_cand(g) for g in last["gold"])
        fired = next((r for r in rs if _is_cand(r["choice"])), None)
        acc = (accept or {}).get(key)

        def right(r):
            return bool(r["ok"]) or (acc is not None and r["word_index"] >= acc[0] and r["choice"] in acc[1])
        rec = {"candidate_step": cand_step, "n_words": last["word_index"],
               "fired_at": fired["word_index"] if fired else None,
               "fired_ok": right(fired) if fired else None,
               "tier": fired.get("tier") if fired else None,
               "fired": fired["choice"] if fired else None}
        if cand_step:
            earliest = next(r["word_index"] for r in rs if any(_is_cand(g) for g in r["gold"]))
            rec["earliest"] = earliest
            if fired is None:
                rec["outcome"] = "waited"
            elif right(fired):
                rec["outcome"] = "own_right"
                rec["words_late"] = max(0, fired["word_index"] - earliest)
            else:
                rec["outcome"] = "own_wrong"
                rec["wrong_kind"] = "early_gold" if fired["choice"] in last["gold"] else "other"
        else:
            rec["outcome"] = "fired" if fired else "quiet"
        out[key] = rec
    return out


def summary(rows: list[dict], accept: dict | None = None) -> dict:
    """Counts over steps. Rates to report: own_right / candidate_steps (acted right on its own),
    on_time / candidate_steps (at the earliest right word), waited / candidate_steps (needs an
    end signal), own_wrong / candidate_steps and fired_on_abstain_steps (wrong actions on its own)."""
    t = step_timing(rows, accept)
    c = [v for v in t.values() if v["candidate_step"]]
    a = [v for v in t.values() if not v["candidate_step"]]
    right = [v for v in c if v["outcome"] == "own_right"]
    return {"candidate_steps": len(c),
            "own_right": len(right),
            "on_time": sum(v["words_late"] == 0 for v in right),
            "mean_words_late_when_right": (sum(v["words_late"] for v in right) / len(right)) if right else None,
            "own_wrong": sum(v["outcome"] == "own_wrong" for v in c),
            "waited": sum(v["outcome"] == "waited" for v in c),
            "abstain_steps": len(a),
            "fired_on_abstain_steps": sum(v["outcome"] == "fired" for v in a)}


# ---------------------------------------------------------------- systems: own decisions and end-signal fallback
#
# Added for results/earliness-v1 (scripts/earliness_report.py). Nothing above changes.
#
#   own rows   every moment decided with NO end of step known (ladder.decide(eos_here=False)): what
#              the system fires while the person is still talking. `summary` reads these.
#   full rows  `compose`: the own fire where there is one; else, where the end of the step is known
#              (end of speech of the last step, a connective boundary), the shipped fallback answer
#              (wait dropped, 2B veto + rescue: what fastcu.ladder.system_rows gives there); else the
#              own non-fire answer. For offset policies this is exactly the standard pipeline
#              (with_offset -> eos.apply_to_rows("final") -> boundary.apply_to_rows -> system_rows;
#              tests/test_earliness.py checks it). Whole-command success etc. read these.

def _tier(steps, r, ch):
    return steps[(r["command_id"], r["step_index"])].tiers.get(ch) if _is_cand(ch) else None


def own_rows(small: list[dict], big: list[dict] | None, steps, big_abstain: str | None = "veto+rescue") -> list[dict]:
    """The system's own decisions (no end known anywhere). `small` carries the policy's offsets;
    `big` None = the small model alone (its own best candidate is fired)."""
    from .ladder import decide, join
    pairs = join(small, big) if big is not None else [(s, None) for s in small]
    out = []
    for s, b in pairs:
        if b is None:
            ch, who, called = s["choice"], "small", False
        else:
            info = steps[(s["command_id"], s["step_index"])]
            ch, who = decide(s, b, info, eos_here=False, big_abstain=big_abstain)
            called = _is_cand(s["choice"])
        out.append({**s, "choice": ch, "ok": ch in s["gold"], "small_choice": s["choice"], "who": who,
                    "big_called": called, "tier": _tier(steps, s, ch), "end_known": False})
    return out


def end_known_ids(rows: list[dict], steps, boundary_ids=()) -> set[str]:
    """Moments where the end of the step is known: the last word of each command's last step (end
    of speech) and the given connective-boundary moments (fastcu.boundary.boundary_moments keys)."""
    from .ladder import last_steps_from_infos
    last = last_steps_from_infos(steps)
    out = {r["id"] for r in rows if r["final"] and r["step_index"] == last[r["command_id"]]}
    return out | set(boundary_ids)


def compose(own: list[dict], small: list[dict], big: list[dict] | None, steps, end_ids: set[str],
            big_abstain: str | None = "veto+rescue") -> list[dict]:
    """Full system rows: own candidate fires are kept; elsewhere at end-known moments the fallback
    (small model's best non-wait answer, then the 2B with `big_abstain`, as system_rows decides with
    the end known). `small`: the rows the fallback reads (any offset: the wait is dropped there)."""
    from .eos import no_wait_choice
    from .ladder import decide
    from .schema import NOT_YET
    sb = {s["id"]: s for s in small}
    bb = {b["id"]: b for b in big} if big is not None else {}
    out = []
    for o in own:
        if _is_cand(o["choice"]) or o["id"] not in end_ids:
            out.append(o)
            continue
        s = sb[o["id"]]
        if s["choice"] == NOT_YET:
            s = {**s, "choice": no_wait_choice(s)}
        if big is None:
            ch, who, called = s["choice"], "small:end", False
        else:
            info = steps[(s["command_id"], s["step_index"])]
            ch, who = decide(s, bb[o["id"]], info, eos_here=True, big_abstain=big_abstain)
            called = _is_cand(s["choice"]) or (big_abstain == "veto+rescue" and not _is_cand(s["choice"]))
        out.append({**o, "choice": ch, "ok": ch in o["gold"], "who": who,
                    "big_called": bool(o.get("big_called")) or called, "tier": _tier(steps, o, ch),
                    "end_known": True})
    return out


def trigger_rows(gate: list[dict] | None, big: list[dict], steps, tau: float | None = None,
                 tier_tau: dict | None = None, score: dict | None = None,
                 app_gate: list[dict] | None = None, app_tau: float | None = None) -> list[dict]:
    """Own rows of a two-stage trigger. At a moment where the gate is open (`gate` rows: the small
    model with a gate offset does not wait; None = always open) the 2B is called; it fires its best
    candidate iff its best non-wait answer is a candidate and the score (2B p_best, or `score[id]`)
    is >= the threshold: `tier_tau[tier of that candidate]` if given (None there = never fire on its
    own), else `tau` (None = never). Otherwise the answer is @not_yet.

    Kind-aware variant (`app_gate` rows and `app_tau` given): when the 2B's top is an app ("app:"
    id), `app_gate` and `app_tau` apply instead; the 2B is called where either gate is open."""
    from .eos import no_wait_choice
    from .schema import NOT_YET
    gb = {g["id"]: g for g in gate} if gate is not None else None
    ab = {g["id"]: g for g in app_gate} if app_gate is not None else None
    out = []
    for b in big:
        main_open = gb is None or gb[b["id"]]["choice"] != NOT_YET
        app_open = ab is not None and ab[b["id"]]["choice"] != NOT_YET
        open_ = main_open or app_open
        ch = NOT_YET
        if open_:
            top = no_wait_choice(b)
            if _is_cand(top):
                is_app = ab is not None and top.startswith("app:")
                t = steps[(b["command_id"], b["step_index"])].tiers.get(top)
                thr = app_tau if is_app else (tier_tau.get(t) if tier_tau is not None else tau)
                sc = score[b["id"]] if score is not None else b["p_best"]
                if (app_open if is_app else main_open) and thr is not None and sc >= thr:
                    ch = top
        out.append({k: b[k] for k in ("id", "command_id", "step_index", "word_index", "final", "gold")} |
                   {"choice": ch, "ok": ch in b["gold"], "who": "trigger", "big_called": open_,
                    "tier": _tier(steps, b, ch), "end_known": False})
    return out


# ---------------------------------------------------------------- the report columns

def big_calls_live(rows: list[dict]) -> int:
    """2B calls as the live system makes them: at moments up to and including each step's first
    terminal answer (a candidate, or an abstain with the end of the step known)."""
    by: dict[tuple[str, int], list[dict]] = defaultdict(list)
    for r in rows:
        by[(r["command_id"], r["step_index"])].append(r)
    n = 0
    for rs in by.values():
        for r in sorted(rs, key=lambda r: r["word_index"]):
            n += bool(r.get("big_called"))
            if _is_cand(r["choice"]) or (r.get("end_known") and not _is_cand(r["choice"]) and r["choice"][0] == "@"
                                         and r["choice"] != "@not_yet"):
                break
    return n


def report(own: list[dict], full: list[dict], accept: dict | None = None) -> dict:
    """Every earliness column for one policy: `summary` of the own rows, plus from the full rows
    whole-command success, wrong early fire per waiting moment, irreversible wrong steps and 2B
    calls (live-style)."""
    from .ladder import command_ok, summary as lsummary
    e = summary(own, accept)
    t = step_timing(own, accept)
    e["own_wrong_early_gold"] = sum(v.get("wrong_kind") == "early_gold" for v in t.values())
    s = lsummary(full)
    calls = big_calls_live(full)
    n_cmd = s["commands"]
    return {**e, "wrong_own": e["own_wrong"] + e["fired_on_abstain_steps"],
            "commands": n_cmd, "command_ok": s["command_ok"], "strict_command_ok": s["strict_command_ok"],
            "wait_moments": s["wait_moments"], "wrong_fire": s["wrong_fire"],
            "irreversible": s["irreversible"]["steps"], "big_calls": calls, "moments": len(full),
            "big_calls_per_command": calls / n_cmd if n_cmd else None,
            "big_calls_per_word": calls / len(full) if full else None,
            "_cmd_ok": command_ok(full)}


def own_right_steps(own: list[dict], accept: dict | None = None) -> dict[tuple[str, int], bool]:
    """Candidate step -> acted right on its own (for paired tests)."""
    return {k: v["outcome"] == "own_right" for k, v in step_timing(own, accept).items() if v["candidate_step"]}


# ---------------------------------------------------------------- live semantics (fastcu/live/replay.py)

def live_outcomes(full: list[dict], steps) -> dict[str, dict]:
    """command id -> {"outcome": success|failure|unknown, "why"} under live segmentation, from the
    full rows of a policy: a step ends at its first terminal answer and the following words start a
    new step on a fresh screen. Saved rows cover only the labelled steps, so a step that ends
    before its last word (right) or runs on past it is "unknown" (its tail would be re-scored),
    as fastcu.live.replay judges it."""
    from .schema import HANDOFF
    by: dict[str, dict[int, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for r in full:
        by[r["command_id"]][r["step_index"]].append(r)
    out = {}
    for cid, st in by.items():
        res = {"outcome": "success", "why": ""}
        last_si = max(st)
        for si in sorted(st):
            rs = sorted(st[si], key=lambda r: r["word_index"])
            n = rs[-1]["word_index"]
            t = next((r for r in rs if _is_cand(r["choice"]) or (r.get("end_known") and r["choice"] in
                                                                ("@handoff", "@none", "@caught"))), None)
            if t is None:
                res = {"outcome": "unknown", "why": "step never ended: runs on into the next step's words"}
                break
            right = t["choice"] in t["gold"]
            k = t["word_index"]
            if t["choice"] == HANDOFF and right:
                res = ({"outcome": "success", "why": ""} if si == last_si else
                       {"outcome": "unknown", "why": "handed off with later steps still to come"})
                break
            if k < n:
                if _is_cand(t["choice"]) and not right:
                    res = {"outcome": "failure", "why": "acted (wrong) before the step's last word"}
                else:
                    res = {"outcome": "unknown", "why": ("acted (right, early) before the step's last word: tail re-scored"
                                                         if _is_cand(t["choice"]) else
                                                         "abstained before the step's last word (end taken as known)")}
                break
            if not right:
                res = {"outcome": "failure", "why": "wrong answer at the step's last word"}
                break
        out[cid] = res
    return out


# ---------------------------------------------------------------- signals (section 2 of the report)

STOP = frozenset("the a an to of in on for and or my me this that it with at by from is be please can you i "
                 "your our its".split())


def content_words(text: str) -> list[str]:
    import re
    return [w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP]


def label_leaf(text: str) -> str:
    """A candidate's label as said: the part after the last '>' ("File > New Window" -> "New Window")."""
    return text.split(">")[-1].strip()


def features(s: dict, b: dict, label: str | None) -> dict:
    """Scores available at one moment, oriented so that larger = act now. `s`: small row (offset 0),
    `b`: 2B row, `label`: the 2B top candidate's label on the screen. The step's length is NOT used
    (unknown while the person speaks)."""
    from .schema import HANDOFF, NONE, NOT_YET
    fx, bx = s["fixed"], b["fixed"]
    other = max(s["best_cand_score"], fx[HANDOFF], fx[NONE])
    pend = content_words(s.get("pending", ""))
    lab = content_words(label_leaf(label)) if label else []
    cover = (sum(w in pend for w in lab) / len(lab)) if lab else 0.0
    return {"small_act_margin": other - fx[NOT_YET],
            "small_top12": s["best_cand_score"] - (s["second_cand_score"] if s.get("second_cand_score") is not None
                                                   else s["best_cand_score"]),
            "small_cand_vs_abstain": s["best_cand_score"] - max(fx[HANDOFF], fx[NONE]),
            "big_p_best": b["p_best"],
            "big_top12": b["best_cand_score"] - (b["second_cand_score"] or 0.0),
            "big_not_abstain": -(bx[HANDOFF] + bx[NONE]),
            "big_not_wait": -bx[NOT_YET],
            "agree": float(s["best_cand"] == b["best_cand"]),
            "word_index": float(s["word_index"]),
            "label_equal": float(bool(lab) and " ".join(pend) == " ".join(lab)),
            "label_cover": cover,
            "label_all": float(bool(lab) and cover == 1.0)}


# ---------------------------------------------------------------- the owner's scoring rule (2026-12-08)
#
# "acting early with the right action is fine like if I say open X it can act immediately": the step's
# own action, fired before the word the labels name (Step.fire_at), is RIGHT. The labels are too strict
# there (results/pilot-v1-errors found the same by hand). Not extended to steps whose action takes a
# spoken value (gold slots): before the value is said the action cannot be carried out as meant.

def early_ok_steps(commands) -> dict[tuple[str, int], list[str]]:
    """(command id, step index) -> the step's gold candidate ids, for candidate steps without slots."""
    out = {}
    for c in commands:
        for si, s in enumerate(c.steps):
            if s.gold.type == "candidate" and not s.gold.slots:
                out[(c.id, si)] = list(s.gold.candidate_ids)
    return out


def with_early_ok(rows: list[dict], commands) -> list[dict]:
    """Rows scored under the rule above: at every word of such a step its gold action is an accepted
    answer (so is waiting wherever it already was). Copies; labels on disk are not changed."""
    ok = early_ok_steps(commands)
    out = []
    for r in rows:
        extra = ok.get((r["command_id"], r["step_index"]))
        if extra is None:
            out.append(r)
            continue
        g = list(dict.fromkeys(list(r["gold"]) + extra))
        out.append({**r, "gold": g, "ok": r["choice"] in g if "choice" in r else r.get("ok")})
    return out
