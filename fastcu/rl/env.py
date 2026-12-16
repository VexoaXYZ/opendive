"""The replay environment for the timing decision.

Episode = one STEP of a command. The state at word k is the moment `schema.expand` makes
(pending words so far + the screen); the actions are the moment's options (every candidate,
@not_yet, @handoff, @none). Any answer other than @not_yet ends the episode; @not_yet moves to
word k+1. A command's return is the sum of its steps' returns.

Why steps, not whole commands: the harness (schema.expand) replays the next step's words
whatever happened in this one, and every trained picker reads only the pending step's words.
So nothing the policy does in step i changes what it sees in step i+1, and the expected return
of a command is exactly the sum of its steps' expected returns. A command-level episode would
add no information, only longer products.

Reward (all numbers are RewardConfig fields; these are the defaults):
  answer in the moment's gold (schema.expand rules)          +correct (1)
  wrong candidate fired                                       -undo_scale * undo[tier] of the
                                                               FIRED candidate (look 1, change 2,
                                                               final 5)
  wrong @handoff / @none                                      -wrong_special (1)
  @not_yet at a word where acting was already right           -early_penalty (0.05) per word
  @not_yet at the step's last word (still waiting, words over) -timeout (1), episode ends

Firing is judged by the harness's gold sets, so the step's own candidate fired before its
`fire_at` word counts as a wrong fire (a guess), exactly as in fastcu.metrics.

End of speech (eos=True, the default): at the last word of the LAST step of a command @not_yet
is not available (fastcu.eos "final"). At the last word of a non-last step it stays available
and scores -timeout: the harness gives no step-boundary signal there (the current harness
semantics; fastcu.eos "boundary" would be the upper bound that removes it).
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field, asdict

from ..schema import NOT_YET, HANDOFF, NONE, SPECIALS, TIERS

OUTCOMES = ("correct", "wrong_look", "wrong_change", "wrong_final", "wrong_special", "timeout")


@dataclass
class RewardConfig:
    correct: float = 1.0
    early_penalty: float = 0.05
    undo: dict = field(default_factory=lambda: {"look": 1.0, "change": 2.0, "final": 5.0})
    undo_scale: float = 1.0
    wrong_special: float = 1.0
    timeout: float = 1.0
    eos: bool = True
    # False (default, harness semantics): the step's own candidate fired before its fire_at word
    # is a wrong fire (a guess), as in fastcu.metrics. True (outcome semantics): it counts as
    # correct when the step has no text slots (the action done is the right one; a slotted
    # action fired early would carry an incomplete slot, so it stays wrong).
    early_gold_ok: bool = False

    def undo_cost(self, tier: str) -> float:
        return self.undo_scale * self.undo.get(tier, self.undo["change"])

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict | None) -> "RewardConfig":
        return cls(**(d or {}))


def acting_right(gold_ids) -> bool:
    """Some answer other than wait is right at this moment."""
    return any(g != NOT_YET for g in gold_ids)


def wait_reward(gold_ids, is_final: bool, cfg: RewardConfig) -> float:
    if is_final:
        return -cfg.timeout
    return -cfg.early_penalty if acting_right(gold_ids) else 0.0


def effective_gold(gold_ids, early_ok, cfg: RewardConfig) -> set:
    """The moment's gold set, plus the step's own candidates under outcome semantics."""
    g = set(gold_ids)
    if cfg.early_gold_ok and early_ok:
        g |= set(early_ok)
    return g


def option_reward(o: str, gold_ids, is_final: bool, tier: str | None, cfg: RewardConfig,
                  early_ok=None) -> float:
    """Reward of answer o. The early penalty follows the label (gold_ids); with
    cfg.early_gold_ok a fired step candidate in `early_ok` also counts as correct."""
    if o == NOT_YET:
        return wait_reward(gold_ids, is_final, cfg)
    if o in effective_gold(gold_ids, early_ok, cfg):
        return cfg.correct
    if o in SPECIALS:
        return -cfg.wrong_special
    return -cfg.undo_cost(tier or "change")


def wait_available(is_final: bool, is_last_step: bool, cfg: RewardConfig) -> bool:
    return not (cfg.eos and is_final and is_last_step)


def outcome_of(o: str, gold_ids, is_final: bool, tier: str | None) -> str:
    """How an episode ended when answer `o` was given (o == NOT_YET only at the last word)."""
    if o == NOT_YET:
        if not is_final:
            raise ValueError("a wait before the last word does not end the episode")
        return "timeout"
    if o in gold_ids:
        return "correct"
    if o in SPECIALS:
        return "wrong_special"
    return "wrong_" + (tier if tier in TIERS else "change")


# ---------------------------------------------------------------- moments (training side)

def moment_rewards(m, option_ids: list[str], is_last_step: bool, cfg: RewardConfig
                   ) -> tuple[list[float], list[bool]]:
    """(reward per option, available per option) for one schema.Moment, in option_ids order."""
    tiers = {c.id: c.tier for c in m.context.candidates}
    gold, eok = set(m.gold_ids), early_ok_of_step(m.step_gold)
    r = [option_reward(o, gold, m.is_final, tiers.get(o), cfg, eok) for o in option_ids]
    avail = [o != NOT_YET or wait_available(m.is_final, is_last_step, cfg) for o in option_ids]
    return r, avail


def early_ok_of_step(g) -> list[str]:
    """Candidates that are a right outcome at any word of a step (outcome semantics): the
    step's gold candidates, unless the step has text slots."""
    return list(g.candidate_ids) if g.type == "candidate" and not g.slots else []


def step_early_ok(commands) -> dict[tuple[str, int], list[str]]:
    return {(c.id, i): early_ok_of_step(s.gold) for c in commands for i, s in enumerate(c.steps)}


def last_step_of(commands) -> dict[str, int]:
    return {c.id: len(c.steps) - 1 for c in commands}


# ---------------------------------------------------------------- decision rows (evaluation side)

def step_tiers(commands, contexts) -> dict[tuple[str, int], dict[str, str]]:
    """(command id, step index) -> {candidate id: tier} of the step's screen."""
    by_ctx = {k: {c.id: c.tier for c in v.candidates} for k, v in contexts.items()}
    return {(c.id, i): by_ctx[s.context_id] for c in commands for i, s in enumerate(c.steps)}


def row_choice(row: dict, policy: str, is_last_step: bool, offset: float = 0.0) -> str:
    """The greedy answer of a decision row (fastcu.evaluate.decision_row) under a policy.
    policy "raw": the recorded answer, or (offset != 0) the answer after adding `offset` to the
    wait logit; "final": the same, except that at the last word of the command's last step wait
    is dropped and the best remaining answer is taken (fastcu.eos)."""
    from .. import eos
    from ..train.calibrate import choice_with_offset
    if policy not in ("raw", "final"):
        raise ValueError(f"unknown policy {policy!r}")
    if policy == "final" and row["final"] and is_last_step:
        return eos.no_wait_choice(row)
    if offset == 0.0:
        return row["choice"]
    return choice_with_offset(row, offset)


def group_steps(rows: list[dict]) -> dict[tuple[str, int], list[dict]]:
    by: dict[tuple[str, int], list[dict]] = defaultdict(list)
    for r in rows:
        by[(r["command_id"], r["step_index"])].append(r)
    for v in by.values():
        v.sort(key=lambda r: r["word_index"])
    return dict(by)


def rollout_step(rows: list[dict], tiers: dict[str, str], cfg: RewardConfig, policy: str,
                 is_last_step: bool, offset: float = 0.0, early_ok=None) -> dict:
    """Play one step greedily through its decision rows. Returns the return, the outcome, the
    word it ended at and how many words late it acted (waits where acting was already right)."""
    G = 0.0
    late = 0
    for r in rows:
        ch = row_choice(r, policy, is_last_step, offset)
        gold = set(r["gold"])
        if ch == NOT_YET and not r["final"]:
            G += wait_reward(gold, False, cfg)
            late += acting_right(gold)
            continue
        G += option_reward(ch, gold, r["final"], tiers.get(ch), cfg, early_ok)
        return {"return": G, "outcome": outcome_of(ch, effective_gold(gold, early_ok, cfg), r["final"],
                                                    tiers.get(ch)),
                "word": r["word_index"], "n_words": r["n_words"], "late": late, "choice": ch,
                "gold_type": r["gold_type"],
                "early_gold_fire": ch not in r["gold"] and bool(early_ok) and ch in early_ok}
    raise ValueError(f"step {rows[0]['id']} has no last-word row")


def rollout(rows: list[dict], step_tier: dict, last: dict[str, int], cfg: RewardConfig,
            policy: str = "final", offset: float = 0.0, early_ok: dict | None = None
            ) -> dict[tuple[str, int], dict]:
    """(command id, step index) -> rollout_step result, for every step in the rows.
    early_ok: step_early_ok(commands); needed only to score cfg.early_gold_ok and to flag
    wrong fires that were the step's own (slot-free) candidate fired before fire_at."""
    if cfg.early_gold_ok and early_ok is None:
        raise ValueError("early_gold_ok needs the steps' gold candidates (early_ok)")
    out = {}
    for key, rs in group_steps(rows).items():
        out[key] = rollout_step(rs, step_tier[key], cfg, policy, key[1] == last[key[0]], offset,
                                (early_ok or {}).get(key))
    return out


def summarize(steps: dict[tuple[str, int], dict]) -> dict:
    """Mean return per step and per command, and the outcome shares."""
    n = len(steps)
    by_cmd: dict[str, float] = defaultdict(float)
    for (cid, _), s in steps.items():
        by_cmd[cid] += s["return"]
    out = {"n_steps": n, "n_commands": len(by_cmd),
           "return_per_step": sum(s["return"] for s in steps.values()) / n if n else None,
           "return_per_command": sum(by_cmd.values()) / len(by_cmd) if by_cmd else None,
           "late_words_per_step": sum(s["late"] for s in steps.values()) / n if n else None}
    for o in OUTCOMES:
        out[o] = sum(s["outcome"] == o for s in steps.values())
    out["wrong_candidate"] = out["wrong_look"] + out["wrong_change"] + out["wrong_final"]
    # earliness: words before the step's last word at which a correct episode acted
    corr = [s for s in steps.values() if s["outcome"] == "correct"]
    out["words_early_per_correct"] = (sum(s["n_words"] - s["word"] for s in corr) / len(corr)
                                      if corr else None)
    out["acted_before_last_word"] = sum(s["word"] < s["n_words"] for s in corr)
    out["wrong_before_last_word"] = sum(s["outcome"].startswith("wrong_") and s["outcome"] != "wrong_special"
                                        and s["word"] < s["n_words"] for s in steps.values())
    out["early_gold_fire"] = sum(bool(s.get("early_gold_fire")) for s in steps.values())
    return out


def is_finite(x) -> bool:
    return x is not None and math.isfinite(x)
