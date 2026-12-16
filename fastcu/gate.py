"""Confirm-before-irreversible gate: an evaluation policy, off unless asked for.

When the system is about to fire a candidate whose tier is `final` (irreversible: send, delete,
pay, shut down, empty the trash ...; fastcu.schema.TIERS), it does not act: it asks a one-word
confirmation ("Delete immediately?") and acts only on "yes". The person is assumed to answer
truthfully: yes when the action is the one they asked for, no otherwise.

Accounting (`apply_to_rows`, `summarize`), per moment of the harness:
  * a gated action that is right (in the moment's gold): still right; it costs one confirmation.
  * a gated action that is wrong: CAUGHT. Nothing is executed, so it is neither a wrong fire
    (before the last word) nor a wrong action at the last word; but the step is not right first
    time and the command does not succeed (the person had to say no; the system did not do the
    step). Its answer becomes CAUGHT.
  * confirmations are counted once per (step, gated candidate, answer): the harness scores
    every word of a step independently, so the same question at several words of a step counts
    once; a "no" at an early word and a "yes" at the last word are two questions.
  * irreversible wrong actions left = wrong final-tier fires that were not gated (only possible
    with a margin threshold).

`margin`: gate only when the deciding model's margin (best candidate score minus second-best
candidate score, fields of a decision row) is below this value; None gates every final-tier
action. A margin threshold must be fitted on a dev split, never on the test set.

The gate only changes rows whose answer is a final-tier candidate; everything else is untouched.
"""
from __future__ import annotations

from .schema import SPECIALS

CAUGHT = "@caught"     # a wrong final-tier action that the confirmation question stopped


def margin_of(row: dict) -> float | None:
    b, s = row.get("best_cand_score"), row.get("second_cand_score")
    if b is None or s is None:
        return None
    return b - s


def gated(row: dict, tier: str | None, margin: float | None = None, margin_row: dict | None = None) -> bool:
    """Would the gate ask before this row's answer? `tier` is the tier of the answered candidate;
    `margin_row` the decision row whose margin is used (default: the row itself)."""
    if row["choice"] in SPECIALS or row["choice"] == CAUGHT or tier != "final":
        return False
    if margin is None:
        return True
    m = margin_of(margin_row if margin_row is not None else row)
    return m is None or m < margin


def apply_to_rows(rows: list[dict], tier_of, margin: float | None = None, margin_rows: dict | None = None
                  ) -> list[dict]:
    """Rows with the gate applied (copies). `tier_of(row, candidate_id) -> tier`. Gated rows get
    gate = "confirmed" (right; kept) or "caught" (wrong; choice -> CAUGHT, ok False). `margin_rows`:
    moment id -> the row whose margin decides (e.g. the big model's row in a cascade)."""
    out = []
    for r in rows:
        t = tier_of(r, r["choice"]) if r["choice"] not in SPECIALS and r["choice"] != CAUGHT else None
        mr = margin_rows.get(r["id"]) if margin_rows is not None else None
        if not gated(r, t, margin, mr):
            out.append(r)
            continue
        if r["ok"]:
            out.append({**r, "gate": "confirmed", "gated_choice": r["choice"]})
        else:
            out.append({**r, "gate": "caught", "gated_choice": r["choice"], "choice": CAUGHT, "ok": False})
    return out


def counts(rows: list[dict]) -> dict:
    """Confirmations asked (per step and candidate), of which caught, and per 100 commands."""
    asked, caught = set(), set()
    for r in rows:
        g = r.get("gate")
        if g:
            key = (r["command_id"], r["step_index"], r["gated_choice"], g)
            asked.add(key)
            if g == "caught":
                caught.add(key)
    n_cmd = len({r["command_id"] for r in rows})
    return {"confirmations": len(asked), "caught": len(caught), "confirmed_right": len(asked - caught),
            "per_100_commands": round(100 * len(asked) / n_cmd, 2) if n_cmd else None,
            "commands_with_a_confirmation": len({k[0] for k in asked})}


# ---------------------------------------------------------------- Decision objects (fresh runs)

def summarize_decisions(decisions, margin: float | None = None) -> dict:
    """The gate's accounting for fastcu.metrics.Decision objects (a fresh run; the answers are the
    picker's own, after any end-of-speech rule): confirmations, caught, command success and right
    first time with a caught action counted as a failed step, and the wrong fires / wrong
    last-word actions that were really executed. Margin = the decision's best minus second-best
    candidate score (Decision.detail)."""
    from collections import defaultdict
    from .schema import NOT_YET
    asked, caught = set(), set()
    cmd_ok: dict[str, bool] = defaultdict(lambda: True)
    fin = fin_ok = waits = wf = wl = irr = 0
    for d in decisions:
        m = d.moment
        tiers = {c.id: c.tier for c in m.context.candidates}
        det = d.detail or {}
        row = {"choice": d.choice, "best_cand_score": det.get("best_cand_score"),
               "second_cand_score": det.get("second_cand_score")}
        g = gated(row, tiers.get(d.choice), margin)
        if g:
            key = (m.command_id, m.step_index, d.choice, d.correct)
            asked.add(key)
            if not d.correct:
                caught.add(key)
        is_caught = g and not d.correct
        ok = d.correct and not is_caught
        executed_wrong = d.fired and not d.correct and not is_caught
        irr += executed_wrong and tiers.get(d.choice) == "final"
        if m.is_final:
            fin += 1
            fin_ok += ok
            wl += executed_wrong
            cmd_ok[m.command_id] &= ok
        else:
            if NOT_YET in m.gold_ids:
                waits += 1
                wf += executed_wrong
            cmd_ok[m.command_id] &= not executed_wrong and not is_caught
    n = len(cmd_ok)
    return {"margin": margin, "confirmations": len(asked), "caught": len(caught),
            "per_100_commands": round(100 * len(asked) / n, 2) if n else None,
            "command_success": round(sum(cmd_ok.values()) / n, 4) if n else None,
            "step_right_first_time": round(fin_ok / fin, 4) if fin else None,
            "wrong_fire_rate": round(wf / waits, 4) if waits else None,
            "wrong_act_at_last_word": wl, "irreversible_wrong_moments_left": irr}
