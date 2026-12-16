"""End-of-speech (EOS) decision rule: an evaluation policy, off unless asked for.

The product knows when the person stopped talking (the speech recogniser's end-of-speech
event; a typed command ends with Return). Once speech has ended, waiting is never the right
answer: the system must act, hand off, or say none. The rule is:

    at end of speech, drop @not_yet and take the best remaining answer
    (best candidate, @handoff or @none, by the picker's own scores).

It has no fitted parameter and needs no training. Gold rules (fastcu.schema.expand) are
unchanged: the last word of every step accepts only the step's gold.

Where the rule applies (`variant`):
  final     at the last word of the LAST step of each command, where speech really ends.
            This is the honest variant.
  boundary  at the last word of EVERY step, as if a perfect step-boundary detector existed.
            UPPER BOUND ONLY. In "open spotify and play jazz" nothing in the audio says that
            the first step ended after "spotify"; only the next words reveal it, and the
            harness does not model that. Do not quote it as an achievable number.

The rule only changes answers at last-word moments. Wrong fire (fastcu.metrics) is measured
at earlier words, so it is identical under every variant; a wrong candidate taken at the
last word counts against right-first-time, and `wrong_act_at_last_word` (below) counts it.

The no-wait answer needs only the decision's best candidate and the three fixed-answer
scores (`Decision.detail`, or the same keys in a decision row), so existing decision files
can be re-decided offline with the same result as a fresh run.
"""
from __future__ import annotations

from dataclasses import replace
from typing import Iterable

from .schema import NOT_YET, HANDOFF, NONE, SPECIALS

VARIANTS = ("final", "boundary")
UPPER_BOUND = {"final": False, "boundary": True}


def at_end_of_speech(step_index: int, is_final: bool, last_step: int, variant: str) -> bool:
    """Does the rule apply at this moment? `last_step` is the command's last step index."""
    if variant not in VARIANTS:
        raise ValueError(f"unknown end-of-speech variant {variant!r} (use one of {VARIANTS})")
    if not is_final:
        return False
    return variant == "boundary" or step_index == last_step


def no_wait_choice(detail: dict) -> str:
    """Best answer other than @not_yet, from a score detail (fastcu.evaluate.score_detail) or a
    decision row. Ties go to the earlier of (candidate, hand off, none), as the harness's stable
    sort over option_ids() (candidates first, then the fixed answers in SPECIALS order) does."""
    fx = detail.get("fixed") or {}
    opts = []
    if detail.get("best_cand") is not None and detail.get("best_cand_score") is not None:
        opts.append((detail["best_cand_score"], detail["best_cand"]))
    for s in (HANDOFF, NONE):
        if fx.get(s) is not None:
            opts.append((fx[s], s))
    if not opts:
        raise ValueError("no score for any answer other than wait")
    best = opts[0]
    for o in opts[1:]:
        if o[0] > best[0]:
            best = o
    return best[1]


def no_wait_choice_from_scores(scores: dict[str, float], option_ids: list[str]) -> str:
    """The same answer from a full score dict (reference implementation, used in tests)."""
    ranked = sorted((o for o in option_ids if o != NOT_YET), key=lambda o: -scores[o])
    return ranked[0]


def last_steps(commands) -> dict[str, int]:
    """command id -> index of its last step (from fastcu.schema.Command objects)."""
    return {c.id: len(c.steps) - 1 for c in commands}


def last_steps_from_rows(rows: Iterable[dict]) -> dict[str, int]:
    """command id -> highest step index seen in decision rows. Only right when the rows cover
    every step of each command (a full run, not a --moments-file subset)."""
    out: dict[str, int] = {}
    for r in rows:
        out[r["command_id"]] = max(out.get(r["command_id"], 0), r["step_index"])
    return out


def _choice(detail: dict | None, raw: str, applies: bool) -> str:
    if not applies or raw != NOT_YET:
        return raw
    return no_wait_choice(detail or {})


# ---------------------------------------------------------------- Decision objects (fresh runs)

def apply_to_decisions(decisions, variant: str, last_step: dict[str, int]):
    """New Decision objects with the rule applied; the input list is not changed."""
    out = []
    for d in decisions:
        m = d.moment
        applies = at_end_of_speech(m.step_index, m.is_final, last_step[m.command_id], variant)
        ch = _choice(d.detail, d.choice, applies)
        out.append(d if ch == d.choice else replace(d, choice=ch))
    return out


def annotate_row(row: dict, variants: Iterable[str], last_step: dict[str, int]) -> dict:
    """Add the rule's answer to a decision row (fastcu.evaluate.decision_row), in place:
    row["eos"] = {variant: {"applies": bool, "choice": str, "ok": bool}}, plus
    row["last_step"] (is this step the command's last). The raw "choice"/"ok" are untouched."""
    is_last = row["step_index"] == last_step[row["command_id"]]
    row["last_step"] = is_last
    row["eos"] = {}
    for v in variants:
        applies = at_end_of_speech(row["step_index"], row["final"], last_step[row["command_id"]], v)
        ch = _choice(row, row["choice"], applies)
        row["eos"][v] = {"applies": applies, "choice": ch, "ok": ch in row["gold"]}
    return row


# ---------------------------------------------------------------- decision rows (offline)

def apply_to_rows(rows: list[dict], variant: str | None, last_step: dict[str, int] | None = None) -> list[dict]:
    """Rows as they would read under the rule: copies with "choice" and "ok" replaced (and
    "raw_choice"/"raw_ok" kept). variant None or "raw" returns the rows unchanged.

    Uses the row's stored row["eos"][variant] when a run recorded it, else re-decides from the
    row's best candidate and fixed scores. `last_step` defaults to the rows' own highest step
    index per command (right for full runs); pass fastcu.eos.last_steps(commands) otherwise."""
    if variant in (None, "raw"):
        return rows
    if variant not in VARIANTS:
        raise ValueError(f"unknown end-of-speech variant {variant!r}")
    if last_step is None:
        last_step = last_steps_from_rows(rows)
    out = []
    for r in rows:
        stored = (r.get("eos") or {}).get(variant)
        if stored is not None:
            ch = stored["choice"]
        else:
            applies = at_end_of_speech(r["step_index"], r["final"], last_step[r["command_id"]], variant)
            ch = _choice(r, r["choice"], applies)
        out.append({**r, "choice": ch, "ok": ch in r["gold"], "raw_choice": r["choice"], "raw_ok": r["ok"]})
    return out


def wrong_act_at_last_word(rows: list[dict]) -> tuple[int, int]:
    """(last-word moments where a candidate was taken and it was wrong, last-word moments).
    These are actions a person would have to undo; the rule can only add to them."""
    fin = [r for r in rows if r["final"]]
    return sum(r["choice"] not in SPECIALS and not r["ok"] for r in fin), len(fin)
