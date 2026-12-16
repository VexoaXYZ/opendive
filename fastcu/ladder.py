"""The full system as a composition of parts, from decision files only: error attribution,
oracle ladders, and the system variants of results/pilot-v1-errors.

The full system (results/posttrain-v1, scripts/full_system_report.py) is, at every moment:

    1. WHEN   the small model answers wait, a candidate (= "act"), @handoff or @none, after the
              end-of-speech rule (fastcu.eos) and any wait offset have been applied to its rows;
    2. TYPE   if it does not wait, its answer decides the kind of answer: act on a candidate, hand
              off, or say none;
    3. WHICH  if it acts, the big model's best candidate among its shortlist (bienc:32) is fired
              (scripts/cascade_report.cascade). Its own fixed answers are ignored.

`system_rows(small, big, steps)` rebuilds exactly that (it reproduces cascade(); a test checks
it) and lets each part be replaced by a perfect one (`oracles`) or by a variant (`big_abstain`):

  when       perfect timing: wait at every word before a step's last word, commit at the last
             word of every step (no early fire, no wait at a step's end). Includes `boundary`.
  boundary   perfect step-boundary signal only: the end-of-speech rule at the last word of every
             step (fastcu.eos variant "boundary"); early fires are kept.
  type       perfect none / hand-off decision: when the system commits, the kind of answer is the
             step's gold kind (candidate, @handoff, @none).
  shortlist  perfect shortlist: the gold is never cut. Where it was cut, the picker is ASSUMED
             to pick it (optimistic: the picker never saw it, so its real choice is unknown).
  picker     perfect picker given the shortlist: picks a gold candidate whenever the shortlist
             kept one at that moment.

All five together give 100% command success by construction (tested). The harness's
definitions are kept (fastcu.metrics): a step is right when its last-word answer is in the gold;
a command succeeds when every step is right and no candidate was fired wrongly at an earlier
word. Abstains (@none / @handoff) before a step's last word are not failures in that
definition; `strict_command_ok` also counts them (reported as a side number).

Variants (`big_abstain`), decided on principle before any test number was computed
(runs/NOTES-errors.md): an abstain is a terminal answer, so the big model's @handoff / @none is
honoured only at end of speech; before it, a big-model abstain over a small-model fire means
"do not act yet" (wait).
  veto         the small model fires -> the big model's best answer other than wait (best
               candidate, @handoff, @none; fastcu.eos.no_wait_choice). If that is an abstain:
               at end of speech it is the answer, before it the system waits.
  veto+rescue  as veto, and at end of speech, if the small model abstains, the big model's best
               answer other than wait is taken (it may fire its best candidate).
  veto-any     (secondary) the big model's abstain is answered at any moment. Metric-lenient:
               an abstain before a step's last word is never a failure in fastcu.metrics.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from itertools import combinations
from typing import Iterable

from .eos import at_end_of_speech, no_wait_choice
from .gate import CAUGHT
from .schema import HANDOFF, NONE, NOT_YET, SPECIALS

ORACLES = ("when", "boundary", "type", "shortlist", "picker")
BIG_ABSTAIN = (None, "veto", "veto+rescue", "veto-any")
GOLD_SPECIAL = {"handoff": HANDOFF, "none": NONE}


@dataclass
class StepInfo:
    """What the ladder needs to know about one step of the test set."""
    gold_type: str                       # candidate | handoff | none
    gold_ids: list[str]                  # gold candidate ids (candidate steps)
    kind: str                            # gold candidate kind, or "none" / "handoff"
    tiers: dict[str, str] = field(default_factory=dict)   # candidate id -> tier on the step's screen
    cmd_in_domain: bool = False          # the command's first step is on Finder, Notes or Spotify
    n_steps: int = 1                     # steps of its command
    last: bool = True                    # is it the command's last step
    text: str = ""
    utterance: str = ""
    fire_at: int = 0
    tags: list[str] = field(default_factory=list)


def step_infos(commands, contexts, in_domain_apps=("Finder", "Notes", "Spotify")) -> dict[tuple[str, int], StepInfo]:
    out = {}
    for c in commands:
        for i, s in enumerate(c.steps):
            ctx = contexts[s.context_id]
            kinds = {x.id: x.kind for x in ctx.candidates}
            g = s.gold
            kind = kinds.get(g.candidate_ids[0], "-") if g.type == "candidate" else g.type
            out[(c.id, i)] = StepInfo(
                gold_type=g.type, gold_ids=list(g.candidate_ids), kind=kind,
                tiers={x.id: x.tier for x in ctx.candidates},
                cmd_in_domain=contexts[c.steps[0].context_id].front_app in in_domain_apps,
                n_steps=len(c.steps), last=(i == len(c.steps) - 1), text=s.text,
                utterance=c.utterance, fire_at=s.fire_at, tags=list(s.tags))
    return out


def last_steps_from_infos(steps: dict[tuple[str, int], StepInfo]) -> dict[str, int]:
    out: dict[str, int] = {}
    for (cid, i) in steps:
        out[cid] = max(out.get(cid, 0), i)
    return out


def _abstain(x: str) -> bool:
    return x in (HANDOFF, NONE)


def decide(s: dict, b: dict, info: StepInfo, *, eos_here: bool, oracles: frozenset = frozenset(),
           big_abstain: str | None = None) -> tuple[str, str]:
    """(answer, who decided it) at one moment. `s` is the small model's row with its policy
    (end-of-speech rule, offsets) already applied to "choice"; `b` the big model's row of the
    same moment; `eos_here`: end of speech is known at this moment (fastcu.eos.at_end_of_speech)."""
    final = s["final"]
    ch = s["choice"]
    # 1. when
    if "when" in oracles:
        commit = final
    elif "boundary" in oracles and final:
        commit = True
    else:
        commit = ch != NOT_YET
    if not commit:
        return NOT_YET, "small:when"
    if ch == NOT_YET:                    # an oracle made it commit: the small model's best non-wait answer
        ch = no_wait_choice(s)
    # 2. type
    who = "small"
    if "type" in oracles:
        typ = info.gold_type
        who = "oracle:type"
    else:
        typ = "candidate" if ch not in SPECIALS else ("handoff" if ch == HANDOFF else "none")
        if big_abstain and b is not None:
            if typ == "candidate":
                bc = no_wait_choice(b)
                if _abstain(bc):
                    if big_abstain == "veto-any" or eos_here:
                        return bc, "big:veto"
                    return NOT_YET, "big:veto-wait"
            elif big_abstain == "veto+rescue" and eos_here:
                bc = no_wait_choice(b)
                if _abstain(bc):
                    return bc, "big:rescue"
                typ, who = "candidate", "big:rescue"
    if typ != "candidate":
        return GOLD_SPECIAL[typ], who
    # 3. which
    pick = b["best_cand"]
    gold_c = [g for g in s["gold"] if g not in SPECIALS]
    if gold_c and pick not in gold_c:
        kept = b.get("shortlist_has_gold")
        if ("picker" in oracles and kept) or ("shortlist" in oracles and kept is False):
            pick = gold_c[0]
    return pick, who


def join(small: list[dict], big: list[dict]) -> list[tuple[dict, dict]]:
    by = {r["id"]: r for r in big}
    miss = [r["id"] for r in small if r["id"] not in by]
    if miss:
        raise ValueError(f"{len(miss)} small-model moments have no big-model row, e.g. {miss[:3]}")
    return [(s, by[s["id"]]) for s in small]


def system_rows(small: list[dict], big: list[dict], steps: dict[tuple[str, int], StepInfo], *,
                variant: str = "final", oracles: Iterable[str] = (), big_abstain: str | None = None,
                step_end: Iterable[str] = ()) -> list[dict]:
    """Rows of the full system (choice / ok replaced, raw small answer kept as small_choice, plus
    `who` and the fired candidate's tier). `small` must already carry its policy (apply the
    end-of-speech rule with fastcu.eos.apply_to_rows first); `variant` only says where end of
    speech is known, for the big-abstain variants; `step_end` adds moment ids where the end of
    the step is known otherwise (a detected step boundary, fastcu.boundary), treated the same."""
    o = frozenset(oracles)
    bad = o - set(ORACLES)
    if bad:
        raise ValueError(f"unknown oracle(s) {sorted(bad)}")
    if big_abstain not in BIG_ABSTAIN:
        raise ValueError(f"unknown big_abstain {big_abstain!r}")
    last = last_steps_from_infos(steps)
    se = set(step_end)
    out = []
    for s, b in join(small, big):
        info = steps[(s["command_id"], s["step_index"])]
        eh = at_end_of_speech(s["step_index"], s["final"], last[s["command_id"]], variant) or s["id"] in se
        ch, who = decide(s, b, info, eos_here=eh, oracles=o, big_abstain=big_abstain)
        called = s["choice"] not in SPECIALS or (big_abstain == "veto+rescue" and eh and _abstain(s["choice"]))
        out.append({**s, "choice": ch, "ok": ch in s["gold"], "small_choice": s["choice"], "who": who,
                    "big_called": called,
                    "tier": info.tiers.get(ch) if ch not in SPECIALS else None,
                    "big_best": b["best_cand"], "shortlist_has_gold": b.get("shortlist_has_gold"),
                    "gold_rank": b.get("gold_rank")})
    return out


# ---------------------------------------------------------------- outcomes

def fired_wrong(r: dict) -> bool:
    """A candidate was executed and it was wrong (a gate-caught action was not executed)."""
    return r["choice"] not in SPECIALS and r["choice"] != CAUGHT and not r["ok"]


def _bad_before_last(r: dict) -> bool:
    return fired_wrong(r) or r["choice"] == CAUGHT


def command_ok(rows: list[dict]) -> dict[str, bool]:
    """fastcu.metrics / scripts/pilot_report.command_ok definition."""
    ok: dict[str, bool] = {}
    for r in rows:
        g = ok.get(r["command_id"], True)
        g = g and (r["ok"] if r["final"] else not _bad_before_last(r))
        ok[r["command_id"]] = g
    return ok


def strict_command_ok(rows: list[dict]) -> dict[str, bool]:
    """As command_ok, and an abstain before a step's last word that its gold does not accept
    (e.g. @none at word 2 of a candidate step) also fails the command."""
    ok: dict[str, bool] = {}
    for r in rows:
        g = ok.get(r["command_id"], True)
        if r["final"]:
            g = g and r["ok"]
        else:
            g = g and not _bad_before_last(r) and not (_abstain(r["choice"]) and not r["ok"])
        ok[r["command_id"]] = g
    return ok


def step_ok(rows: list[dict]) -> dict[tuple[str, int], bool]:
    """A step is clean when its last word is right and nothing was fired wrongly before it."""
    ok: dict[tuple[str, int], bool] = {}
    for r in rows:
        k = (r["command_id"], r["step_index"])
        g = ok.get(k, True)
        g = g and (r["ok"] if r["final"] else not _bad_before_last(r))
        ok[k] = g
    return ok


def irreversible_wrong(rows: list[dict]) -> dict:
    """Steps with a wrong final-tier (irreversible) candidate fired: at the last word, before it,
    either."""
    last, early = set(), set()
    for r in rows:
        if fired_wrong(r) and r.get("tier") == "final":
            (last if r["final"] else early).add((r["command_id"], r["step_index"]))
    return {"last_word": len(last), "early": len(early), "steps": len(last | early)}


def big_calls(rows: list[dict]) -> dict:
    """Big-model calls (rows from system_rows): at every moment it is asked, and at most once per
    step (the first time; in the product an action commits the step)."""
    every = sum(bool(r.get("big_called")) for r in rows)
    first = len({(r["command_id"], r["step_index"]) for r in rows if r.get("big_called")})
    n = len({r["command_id"] for r in rows})
    return {"every": every, "first_per_step": first, "per_command_every": every / n if n else None,
            "per_command_first": first / n if n else None}


def summary(rows: list[dict]) -> dict:
    fin = [r for r in rows if r["final"]]
    waits = [r for r in rows if not r["final"] and NOT_YET in r["gold"]]
    ok = command_ok(rows)
    st = strict_command_ok(rows)
    return {"commands": len(ok), "command_ok": sum(ok.values()), "strict_command_ok": sum(st.values()),
            "steps": len(fin), "right_first_time": sum(r["ok"] for r in fin),
            "wait_moments": len(waits), "wrong_fire": sum(fired_wrong(r) for r in waits),
            "wrong_act_last_word": sum(fired_wrong(r) for r in fin),
            "irreversible": irreversible_wrong(rows)}


# ---------------------------------------------------------------- attribution

CAUSES = (
    "early fire: right action before its words were complete",
    "early fire: wrong candidate on a candidate step",
    "early fire: candidate on a none / hand-off step",
    "waited at the end of a non-last step",
    "abstained (@none/@handoff) on a candidate step",
    "gold cut by the shortlist",
    "picker chose a wrong candidate",
    "acted on a none step",
    "acted on a hand-off step",
    "wrong abstain kind (@none vs @handoff)",
    "wrong irreversible action caught by the confirmation gate",
)


CAUGHT_CAUSE = CAUSES[10]


def cause(r: dict, info: StepInfo) -> str:
    """Why this moment failed (it must be a failure: a wrong fire before the last word, or a
    wrong last-word answer)."""
    ch = r["choice"]
    if ch == CAUGHT:
        return CAUGHT_CAUSE
    if not r["final"]:
        if info.gold_type != "candidate":
            return CAUSES[2]
        return CAUSES[0] if ch in info.gold_ids else CAUSES[1]
    if ch == NOT_YET:
        return CAUSES[3]
    if info.gold_type == "candidate":
        if ch in SPECIALS:
            return CAUSES[4]
        return CAUSES[5] if r.get("shortlist_has_gold") is False else CAUSES[6]
    if ch not in SPECIALS:
        return CAUSES[7] if info.gold_type == "none" else CAUSES[8]
    return CAUSES[9]


def failures(rows: list[dict], steps: dict[tuple[str, int], StepInfo]) -> dict[str, dict]:
    """command id -> {"first": (step index, cause, row), "all": [(step, cause), ...]} for every
    failed command (first = earliest failing moment in speaking order)."""
    by: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by[r["command_id"]].append(r)
    out = {}
    for cid, rs in by.items():
        rs = sorted(rs, key=lambda r: (r["step_index"], r["word_index"]))
        bad = [r for r in rs if (not r["ok"]) if r["final"] or _bad_before_last(r)]
        if not bad:
            continue
        seen, allc = set(), []
        for r in bad:
            key = (r["step_index"], cause(r, steps[(cid, r["step_index"])]))
            if key not in seen:
                seen.add(key)
                allc.append(key)
        f = bad[0]
        out[cid] = {"first": (f["step_index"], cause(f, steps[(cid, f["step_index"])]), f), "all": allc}
    return out


# ---------------------------------------------------------------- ladders

def ladder_sets(singles: Iterable[str] = ORACLES, pairs: bool = True) -> list[tuple[str, ...]]:
    xs = [()] + [(o,) for o in singles]
    if pairs:
        xs += [p for p in combinations(singles, 2) if set(p) != {"when", "boundary"}]
    return xs


def slice_counts(ok: dict, members: dict[str, str]) -> dict[str, tuple[int, int]]:
    """{slice: (successes, n)} for a key -> bool map and key -> slice name map."""
    c: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for k, v in ok.items():
        s = members[k]
        c[s][0] += v
        c[s][1] += 1
    return {k: (v[0], v[1]) for k, v in c.items()}


def command_slices(steps: dict[tuple[str, int], StepInfo]) -> dict[str, dict[str, str]]:
    """Slice name maps over command ids: steps (single / multi) and screen (in-domain / held-out,
    by the first step's screen, as the pilot reports)."""
    first = {cid: info for (cid, i), info in steps.items() if i == 0}
    return {"steps": {cid: ("single-step" if i.n_steps == 1 else "multi-step") for cid, i in first.items()},
            "screen": {cid: ("in-domain" if i.cmd_in_domain else "held-out") for cid, i in first.items()}}
