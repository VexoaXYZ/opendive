"""whenbig: a recall-tuned small-model gate, then the 2B decides act now / not yet (results/whenbig-v1).

The owner's two-model design (2026-12-04): a very small, cheap model asks "has something actionable
been said so far?" at every word; only when it says maybe is the bigger decision model consulted,
and that model performs the action or answers "not yet". Composition, at each moment of a step
(decision rows only, so every result is offline and the gate can be changed after scoring):

  1. GATE    the small model's wait logit minus its best candidate's logit (`gate_margin`) is at
             most `theta` (fitted on DEV for a recall of the moments where acting is right;
             theta = inf passes every moment, a reference point, not a product).
  2. 2B      if the gate passes, the 2B (with a trained @not_yet) answers. Its best answer other
             than wait (`fastcu.eos.no_wait_choice`) is a candidate AND log p(candidate) -
             log p(@not_yet) > `tau` -> act now on that candidate. Otherwise keep listening:
             @not_yet, and also @handoff / @none, which are honoured only where the end of the step
             is known (veto: an abstain is terminal, so it waits for an end signal).
  3. END     at an end signal (end of speech at the last word of the last step; a connective
             boundary, `fastcu.boundary`, when given) waiting is no longer an answer: the 2B's best
             answer other than wait decides (as the shipped "veto + rescue" does at end of speech).
             The 2B is always consulted there, whatever the gate says.
  4. CONFIRM final-tier actions go through fastcu.gate (apply it to the rows afterwards).

`rows(...)` returns standard decision rows (choice / ok / final / tier / who / big_called), so
fastcu.earliness and fastcu.ladder.command_ok / summary apply. `own=True` gives the system's OWN
decisions (no end signal at all: what fires while the person is still talking), the rows the
earliness metric reads. Every moment is scored on its own, as fastcu.ladder does (no commit after
a fire), so a later wrong fire in a step still fails the command.

2B calls (`calls`): at a gate-passed moment or an end signal, until the step's first fire (in the
product a fire commits the step and the 2B is not asked again for it).
"""
from __future__ import annotations

import math
from collections import defaultdict
from typing import Iterable

from .eos import at_end_of_speech, no_wait_choice
from .ladder import StepInfo, join, last_steps_from_infos
from .fastpath import WHO as FAST_WHO
from .schema import NONE, NOT_YET, SPECIALS

EPS = 1e-12


def gate_margin(small: dict) -> float:
    """Small model: wait logit minus best candidate logit (lower = more likely actionable)."""
    if small.get("best_cand_score") is None:
        return math.inf
    return small["fixed"][NOT_YET] - small["best_cand_score"]


def gate_pass(small: dict, theta: float) -> bool:
    return theta == math.inf or gate_margin(small) <= theta


def act_margin(big: dict) -> float:
    """2B: log p(best candidate) - log p(@not_yet). Rows store probabilities (D1Picker rows)."""
    p_c = big.get("best_cand_score")
    p_w = (big.get("fixed") or {}).get(NOT_YET)
    if p_c is None or p_w is None:
        return -math.inf
    return math.log(max(p_c, EPS)) - math.log(max(p_w, EPS))


END_FLOOR_WHO = "2b:end-floor"
FLOOR_SHARE = 0.005


def end_margin(big: dict, choice: str) -> float:
    """2B at an end signal: log p(its forced choice) - log p(@not_yet). Very negative = the 2B is all but
    sure the words are not a finished command (the "please" or "for me" left after an early action:
    p(@not_yet) > 0.99 there, and the forced choice picks among crumbs)."""
    fx = big.get("fixed") or {}
    p_c = fx.get(choice) if choice in SPECIALS else big.get("best_cand_score")
    p_w = fx.get(NOT_YET)
    if p_c is None or p_w is None:
        return math.inf
    return math.log(max(p_c, EPS)) - math.log(max(p_w, EPS))


def fit_floor(big: list[dict], share: float = FLOOR_SHARE) -> tuple[float, dict]:
    """The end floor (fit on DEV only): over the last words of steps where the 2B's forced choice is a
    right action or hand-off, the largest observed margin such that at most `share` of them are at or
    below it. A forced choice at or below the floor becomes @none ("not a command")."""
    ms = sorted(end_margin(b, c) for b in big if b["final"]
                for c in [no_wait_choice(b)] if c != NONE and c in b["gold"])
    allowed = int(share * len(ms))
    floor = ms[allowed - 1] if allowed >= 1 else -math.inf
    return floor, {"right_end_decisions": len(ms), "at_or_below_floor": allowed, "share": share}


def needs_big(small: dict, *, theta: float, end_here: bool) -> bool:
    """Does `decide` read the 2B's row at this moment? (the live harness asks the 2B exactly then)"""
    return end_here or gate_pass(small, theta)


HOLD_WHO = "2b:hold-text"


def decide(small: dict, big: dict, *, theta: float, tau: float, end_here: bool,
           floor: float | None = None, hold: Iterable[str] | None = None) -> tuple[str, str, bool]:
    """(answer, who decided, 2B consulted) at one moment. `big` is read only if `needs_big`.
    `floor`: at an end signal a forced choice with `end_margin` at or below it is @none.
    `hold`: candidate ids that never fire on their own, only at an end signal (candidates that take
    free text: before the pause nobody can know that the text is complete)."""
    if not needs_big(small, theta=theta, end_here=end_here):
        return NOT_YET, "gate", False
    bc = no_wait_choice(big)
    if end_here:
        if floor is not None and bc != NONE and end_margin(big, bc) <= floor:
            return NONE, END_FLOOR_WHO, True
        return bc, "2b:end", True
    if bc not in SPECIALS and act_margin(big) > tau:
        if hold is not None and bc in hold:
            return NOT_YET, HOLD_WHO, True
        return bc, "2b:act", True
    return NOT_YET, ("2b:wait" if bc not in SPECIALS else "2b:abstain-wait"), True


def rows(small: list[dict], big: list[dict], steps: dict[tuple[str, int], StepInfo], *, theta: float,
         tau: float, own: bool = False, step_end: Iterable[str] = (), gold: dict[str, list[str]] | None = None,
         fast: dict[str, str] | None = None, floor: float | None = None,
         hold: Iterable[str] | None = None) -> list[dict]:
    """System rows. `small`: the small model's rows (raw, no offset); `big`: the 2B's rows of the same
    moments (trained @not_yet); `step_end`: moment ids where a step boundary is known (connective);
    `gold`: moment id -> gold ids to use instead of the rows' own (e.g. with Step.also_at folded);
    `fast`: moment id -> candidate id where the app-name fast path fires (fastcu.fastpath.moments):
    that candidate is the answer there, no model is asked."""
    last = last_steps_from_infos(steps)
    se = set(step_end)
    hold = set(hold) if hold is not None else None
    out = []
    for s, b in join(small, big):
        info = steps[(s["command_id"], s["step_index"])]
        end = (not own) and (at_end_of_speech(s["step_index"], s["final"], last[s["command_id"]], "final")
                             or s["id"] in se)
        if fast and s["id"] in fast:
            ch, who, called = fast[s["id"]], FAST_WHO, False
        else:
            ch, who, called = decide(s, b, theta=theta, tau=tau, end_here=end, floor=floor, hold=hold)
        g = gold[s["id"]] if gold is not None else s["gold"]
        out.append({"id": s["id"], "command_id": s["command_id"], "step_index": s["step_index"],
                    "word_index": s["word_index"], "final": s["final"], "gold": g, "choice": ch,
                    "ok": ch in g, "who": who, "big_called": called,
                    "tier": info.tiers.get(ch) if ch not in SPECIALS else None,
                    "best_cand_score": b.get("best_cand_score"), "second_cand_score": b.get("second_cand_score"),
                    "shortlist_has_gold": b.get("shortlist_has_gold"), "gate_margin": gate_margin(s),
                    "act_margin": act_margin(b)})
    return out


def calls(rs: list[dict]) -> dict:
    """2B calls until each step's first fire (a fire commits the step), per command and per word."""
    by: dict[tuple[str, int], list[dict]] = defaultdict(list)
    for r in rs:
        by[(r["command_id"], r["step_index"])].append(r)
    n = 0
    for v in by.values():
        for r in sorted(v, key=lambda r: r["word_index"]):
            n += bool(r["big_called"])
            if r["choice"] not in SPECIALS:
                break
    n_cmd = len({r["command_id"] for r in rs})
    return {"calls": n, "words": len(rs), "commands": n_cmd,
            "per_command": n / n_cmd if n_cmd else None, "per_word": n / len(rs) if rs else None}


def act_moments(rs: list[dict], gold: dict[str, list[str]] | None = None) -> list[str]:
    """Moment ids where acting on a candidate is right (the gold holds a candidate)."""
    return [r["id"] for r in rs if any(x not in SPECIALS for x in (gold[r["id"]] if gold else r["gold"]))]


def fit_theta(small: list[dict], recall: float, gold: dict[str, list[str]] | None = None) -> float:
    """Smallest gate threshold that passes at least `recall` of the act moments (fit on DEV only)."""
    ids = set(act_moments(small, gold))
    xs = sorted(gate_margin(r) for r in small if r["id"] in ids)
    if not xs:
        raise ValueError("no act moments")
    return xs[min(len(xs) - 1, max(0, math.ceil(recall * len(xs)) - 1))]


def gate_stats(small: list[dict], theta: float, gold: dict[str, list[str]] | None = None) -> dict:
    ids = set(act_moments(small, gold))
    p = [r for r in small if gate_pass(r, theta)]
    n_cmd = len({r["command_id"] for r in small})
    return {"theta": theta, "act_moments": len(ids), "recall": sum(r["id"] in ids for r in p) / len(ids),
            "passed": len(p), "pass_rate": len(p) / len(small), "passed_per_command": len(p) / n_cmd}


def tau_grid(big: list[dict], n: int = 400) -> list[float]:
    """Candidate act thresholds: quantiles of the 2B's act margins (plus +-inf)."""
    xs = sorted(x for x in (act_margin(b) for b in big) if math.isfinite(x))
    if not xs:
        return [0.0]
    qs = sorted({xs[min(len(xs) - 1, int(i * len(xs) / n))] for i in range(n)})
    return [-math.inf] + [q - 1e-9 for q in qs] + [xs[-1] + 1.0]


def wrong_own(summary: dict) -> int:
    """Wrong fires on the system's own (fastcu.earliness.summary): a wrong first fire on a candidate
    step plus any fire on a none / hand-off step."""
    return summary["own_wrong"] + summary["fired_on_abstain_steps"]


def fit_tau(small: list[dict], big: list[dict], steps: dict, *, theta: float, budget: float,
            gold: dict[str, list[str]] | None = None, grid: list[float] | None = None) -> tuple[float, dict]:
    """The act threshold with the most right own fires whose wrong own fires (`wrong_own`) stay within
    `budget` x candidate steps (fit on DEV only; ties -> the larger, more careful tau)."""
    from .earliness import summary
    best = None
    for tau in grid if grid is not None else tau_grid(big):
        s = summary(rows(small, big, steps, theta=theta, tau=tau, own=True, gold=gold))
        if wrong_own(s) > budget * s["candidate_steps"]:
            continue
        key = (s["own_right"], tau)
        if best is None or key > best[0]:
            best = (key, tau, s)
    if best is None:
        return math.inf, {}
    return best[1], best[2]
