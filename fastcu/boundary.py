"""A realistic step-boundary signal for the end-of-speech rule: connective words. Off unless
asked for.

fastcu.eos variant "boundary" assumes a perfect step-boundary detector (UPPER BOUND). This is the
non-oracle version: the step being spoken is treated as finished when the NEXT heard words are a
connective,

    "and", "then", "next", "after that"        ("and then" is caught at "and")

unless the step has so far heard only connective words (see boundary_moments),

and at that moment the end-of-speech rule is applied to it: a wait is replaced by the best
other answer (fastcu.eos.no_wait_choice), using the scores of the step's last word. The
decision is therefore taken one word late ("after that": two words late). The data carries no
pauses or punctuation (real-v1, pilot-v1 and pilot-v2 have no commas and no timing fields), so
the comma-pause cue of the brief cannot be used.

The signal is honest: it reads only the words, never the step segmentation of the labels. So it
also fires INSIDE a step whose words contain a connective ("go ahead and open terminal",
"play search and destroy"): there the wait is dropped too, and whatever the model answers is
scored at that moment (a candidate there is a wrong fire unless the step's gold already accepts
it). The re-decision uses the same scores, which is exact for the pickers here (stateless per
moment, reading only the pending step's words; the connective is not part of them). What it does
not model: after a FALSE boundary a product would also start a new step with the following
words; the harness keeps the labelled segmentation, so later moments of that step are scored as
labelled.
"""
from __future__ import annotations

from .eos import no_wait_choice
from .schema import NOT_YET

CONNECTIVES: tuple[tuple[str, ...], ...] = (("and",), ("then",), ("next",), ("after", "that"))

# What the live harness uses: the same list without "next". "next" is far more often part of a step
# ("skip to the next track", "next song please") than a step boundary: on the Mac (2026-12-08) "open
# spotify and skip to the next track" closed the step at "the", fired Next track, then fired it again
# for "next track". Dropping it was already the better variant on both dev sets
# (results/posttrain-v2/README.md: pilot-v2 dev 89.7 -> 90.9%, pilot-v1 dev 89.1 -> 89.4%). The saved
# reports under results/ keep CONNECTIVES (the list they were run with).
LIVE_CONNECTIVES: tuple[tuple[str, ...], ...] = (("and",), ("then",), ("after", "that"))


def _norm(w: str) -> str:
    return w.strip().lower().strip(".,;:!?")


def connective_lag(words_after: list[str], connectives=CONNECTIVES) -> int | None:
    """Words until the boundary is known (the connective's length) if the words that follow
    begin with a connective, else None."""
    ws = [_norm(w) for w in words_after]
    for c in connectives:
        if tuple(ws[:len(c)]) == c:
            return len(c)
    return None


def only_connectives(words: list[str], connectives=CONNECTIVES) -> bool:
    """The words heard so far carry no content: nothing, or only connective words ("and" of a
    step that starts "and then ..."). Such a step cannot be finished, so no boundary ends it."""
    vocab = {w for c in connectives for w in c}
    return all(_norm(w) in vocab for w in words)


def boundary_moments(commands, connectives=CONNECTIVES, skip_leading: bool = True) -> dict[str, dict]:
    """moment id -> {"lag": words late, "true": the moment is the last word of a non-last step}
    for every moment whose following words begin with a connective. skip_leading (default): no
    boundary while the step has heard only connective words (a step that starts "and then ..."
    would otherwise be closed at its "and"; found on the pilot-v2 dev split, where 178 steps start
    that way: results/posttrain-v2/README.md. real-v1 has no such step, so its numbers do not
    change)."""
    out = {}
    for c in commands:
        flat = [(si, k, w) for si, s in enumerate(c.steps) for k, w in enumerate(s.text.split(), 1)]
        n_words = {si: len(s.text.split()) for si, s in enumerate(c.steps)}
        for i, (si, k, _) in enumerate(flat[:-1]):
            if skip_leading and only_connectives(c.steps[si].text.split()[:k], connectives):
                continue
            lag = connective_lag([w for _, _, w in flat[i + 1:i + 3]], connectives)
            if lag:
                out[f"{c.id}/s{si}/w{k}"] = {"lag": lag, "true": k == n_words[si] and si < len(c.steps) - 1}
    return out


def apply_to_rows(rows: list[dict], moments: dict[str, dict]) -> list[dict]:
    """Rows (already under the end-of-speech rule, offsets etc.) with the connective rule applied:
    at a boundary moment a wait becomes the best other answer. Copies; rows that change get
    "boundary": {"lag", "true", "from": NOT_YET}."""
    out = []
    for r in rows:
        b = moments.get(r["id"])
        if b is None or r["choice"] != NOT_YET:
            out.append(r)
            continue
        ch = no_wait_choice(r)
        out.append({**r, "choice": ch, "ok": ch in r["gold"], "boundary": {**b, "from": NOT_YET}})
    return out


def stats(commands, rows_before: list[dict], rows_after: list[dict], moments: dict[str, dict]) -> dict:
    """How often the signal fires, where (true step ends vs inside a step), how many true step
    ends it misses, and what the removed waits became."""
    n_nonlast = sum(len(c.steps) - 1 for c in commands)
    true_b = sum(v["true"] for v in moments.values())
    changed = [r for r in rows_after if "boundary" in r]
    return {"boundary_moments": len(moments), "at_true_step_end": true_b, "inside_a_step": len(moments) - true_b,
            "non_last_steps": n_nonlast, "non_last_steps_without_connective": n_nonlast - true_b,
            "waits_removed": len(changed),
            "waits_removed_true": sum(r["boundary"]["true"] for r in changed),
            "waits_removed_inside": sum(not r["boundary"]["true"] for r in changed),
            "became_right": sum(r["ok"] for r in changed),
            "became_wrong_candidate": sum(r["choice"][0] != "@" and not r["ok"] for r in changed),
            "became_abstain_wrong": sum(r["choice"][0] == "@" and not r["ok"] for r in changed),
            "mean_lag_words": (sum(r["boundary"]["lag"] for r in changed) / len(changed)) if changed else None}


def split_stats(commands, connectives=CONNECTIVES) -> dict:
    """Label-free check on any data set (use a TRAINING set to validate): of the non-last steps,
    how many are followed by a connective (recall), and how many connective positions fall inside
    a step instead (false boundaries)."""
    m = boundary_moments(commands, connectives)
    n_nonlast = sum(len(c.steps) - 1 for c in commands)
    t = sum(v["true"] for v in m.values())
    return {"commands": len(commands), "multi_step": sum(len(c.steps) > 1 for c in commands),
            "non_last_steps": n_nonlast, "followed_by_connective": t,
            "recall": round(t / n_nonlast, 4) if n_nonlast else None,
            "connective_inside_a_step": len(m) - t,
            "precision": round(t / len(m), 4) if m else None}


# ---------------------------------------------------------------- Decision objects (fresh runs)

def apply_to_decisions(decisions, moments: dict[str, dict]):
    """fastcu.metrics.Decision objects with the connective rule applied (new objects where the
    answer changes; the input list is not changed). Apply the end-of-speech rule first
    (fastcu.eos.apply_to_decisions with variant "final")."""
    from dataclasses import replace
    out = []
    for d in decisions:
        if d.choice == NOT_YET and d.moment.id in moments:
            out.append(replace(d, choice=no_wait_choice(d.detail or {})))
        else:
            out.append(d)
    return out
