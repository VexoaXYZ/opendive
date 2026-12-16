"""The simple alternative to RL: one wait offset, fitted on the DEV split to maximise the same
return the RL objective optimises.

  python -m fastcu.rl.threshold --run runs/pv1-bienc --out results/pilot-v1-rl/dev [--undo-scale 1]

c is added to the @not_yet logit at every moment (c < 0 = wait less), as in
fastcu.train.calibrate, but the target is the environment's greedy return per step under the
end-of-speech "final" policy (fastcu.rl.env), not command success. The grid is
calibrate.offset_grid (every switch point between wait and the best other answer), ties go to
the smallest |c|. Dev rows come from the run's own dev split (calibrate.dev_rows: rebuilt from
the checkpoint config and checked against split.json); they are cached as
<out>/<name>.dev.decisions.jsonl. Nothing reads the test set.

Test rows are re-decided offline with the fitted offset (`apply`): a decision row's best
candidate and fixed-answer scores are enough (calibrate.choice_with_offset).
"""
from __future__ import annotations

import argparse
import json
import os

from ..schema import HANDOFF, NONE, NOT_YET
from ..train.calibrate import choice_with_offset, offset_grid
from . import env as E


def with_offset(rows: list[dict], c: float) -> list[dict]:
    """Rows as the picker would have written them with c added to the wait logit."""
    if c == 0.0:
        return rows
    out = []
    for r in rows:
        ch = choice_with_offset(r, c)
        fx = dict(r["fixed"])
        fx[NOT_YET] = fx[NOT_YET] + c
        out.append({**r, "choice": ch, "ok": ch in r["gold"], "fixed": fx})
    return out


def with_offsets(rows: list[dict], wait: float = 0.0, abstain: float = 0.0) -> list[dict]:
    """Two-parameter version: `wait` added to the @not_yet logit, `abstain` to both @handoff
    and @none. The answer is re-decided from the row's best candidate and fixed scores, ties
    to the earlier of (candidate, wait, hand off, none) as the harness's stable sort does."""
    if wait == 0.0 and abstain == 0.0:
        return rows
    out = []
    for r in rows:
        fx = dict(r["fixed"])
        fx[NOT_YET] += wait
        fx[HANDOFF] += abstain
        fx[NONE] += abstain
        opts = ([(r["best_cand_score"], r["best_cand"])] if r.get("best_cand") is not None else []) + \
               [(fx[NOT_YET], NOT_YET), (fx[HANDOFF], HANDOFF), (fx[NONE], NONE)]
        best = opts[0]
        for o in opts[1:]:
            if o[0] > best[0]:
                best = o
        out.append({**r, "choice": best[1], "ok": best[1] in r["gold"], "fixed": fx})
    return out


def with_tier_offsets(rows: list[dict], wait: float, abstain: dict, step_tier: dict) -> list[dict]:
    """Tier-aware version: `wait` added to @not_yet everywhere, and abstain[tier] added to both
    @handoff and @none at the moments whose best candidate has that tier (look/change/final):
    "be more careful before firing a risky action". Same tie rule as with_offsets."""
    out = []
    for r in rows:
        t = step_tier[(r["command_id"], r["step_index"])].get(r.get("best_cand"), "change") \
            if r.get("best_cand") is not None else None
        a = abstain.get(t, 0.0) if t else 0.0
        out += with_offsets([r], wait, a)
    return out


def fit_tiers(rows, step_tier, last, rcfg: E.RewardConfig, wait: float, policy: str = "final",
              early_ok=None, n_abstain: int = 41, rounds: int = 2) -> tuple[dict, float, dict]:
    """Per-tier abstain offsets for a fixed wait offset, by coordinate ascent on the dev return
    (each tier's grid = abstain_grid of the rows whose best candidate has that tier; ties ->
    smallest |offset|). Returns (abstain by tier, dev return per step, dev summary)."""
    from ..schema import TIERS
    ab = {t: 0.0 for t in TIERS}

    def score(a):
        rr = with_tier_offsets(rows, wait, a, step_tier)
        return E.summarize(E.rollout(rr, step_tier, last, rcfg, policy, early_ok=early_ok))
    best = score(ab)
    for _ in range(rounds):
        for t in TIERS:
            sub = [r for r in rows if r.get("best_cand") is not None and
                   step_tier[(r["command_id"], r["step_index"])].get(r["best_cand"], "change") == t]
            for g in sorted(abstain_grid(sub, n_abstain), key=abs):
                cand = {**ab, t: g}
                s = score(cand)
                if s["return_per_step"] > best["return_per_step"] + 1e-12:
                    ab, best = cand, s
    return ab, best["return_per_step"], best


def _thin(xs: list[float], n: int) -> list[float]:
    xs = sorted(xs)
    if len(xs) <= n:
        return xs
    return sorted({xs[round(i * (len(xs) - 1) / (n - 1))] for i in range(n)} | ({0.0} if 0.0 in xs else set()))


def abstain_grid(rows: list[dict], n: int = 41) -> list[float]:
    """0 plus midpoints between the offsets where a row's best abstain answer crosses its best
    candidate (thinned to about n quantiles)."""
    pts = sorted({r["best_cand_score"] - max(r["fixed"][HANDOFF], r["fixed"][NONE]) for r in rows
                  if r.get("best_cand") is not None and r["final"]})
    if not pts:
        return [0.0]
    pts = _thin(pts, n)
    mids = [(a + b) / 2 for a, b in zip(pts, pts[1:])] + [pts[0] - 1.0, pts[-1] + 1.0]
    return sorted({0.0} | set(mids))


def fit2(rows, step_tier, last, rcfg: E.RewardConfig, policy: str = "final", early_ok=None,
         n_wait: int = 61, n_abstain: int = 41, extra_wait=()) -> tuple[tuple[float, float], list[dict]]:
    """Best (wait, abstain) offsets for the return; ties -> smallest |wait| + |abstain|.
    extra_wait: wait offsets always on the grid (e.g. the one-parameter optimum, so the
    two-parameter fit is never worse than it on dev)."""
    wg = _thin(offset_grid(rows), n_wait) + [0.0] + list(extra_wait)
    ag = abstain_grid(rows, n_abstain)
    pts = []
    for a in ag:
        ra = with_offsets(rows, 0.0, a)
        for w in sorted(set(wg)):
            s = E.summarize(E.rollout(ra, step_tier, last, rcfg, policy, offset=w, early_ok=early_ok))
            pts.append({"wait": w, "abstain": a, **s})
    best = max(pts, key=lambda p: (p["return_per_step"], -abs(p["wait"]) - abs(p["abstain"])))
    return (best["wait"], best["abstain"]), pts


def curve(rows, step_tier, last, rcfg: E.RewardConfig, policy: str = "final", grid=None,
          early_ok=None) -> list[dict]:
    pts = []
    for c in (grid if grid is not None else offset_grid(rows)):
        s = E.summarize(E.rollout(rows, step_tier, last, rcfg, policy, offset=c, early_ok=early_ok))
        pts.append({"offset": c, **s})
    return pts


def fit(rows, step_tier, last, rcfg: E.RewardConfig, policy: str = "final", early_ok=None
        ) -> tuple[float, list[dict]]:
    pts = curve(rows, step_tier, last, rcfg, policy, early_ok=early_ok)
    best = max(pts, key=lambda p: (p["return_per_step"], -abs(p["offset"])))
    return best["offset"], pts


def load_rows(path: str) -> list[dict]:
    with open(path) as f:
        return [json.loads(l) for l in f if l.strip()]


def dev_rows_cached(run: str, out_dir: str, name: str, device: str = "cpu") -> list[dict]:
    p = os.path.join(out_dir, f"{name}.dev.decisions.jsonl")
    if os.path.exists(p):
        return load_rows(p)
    from ..train.calibrate import dev_rows
    rows, _ = dev_rows(run, "best", device)
    os.makedirs(out_dir, exist_ok=True)
    with open(p, "w") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    return rows


def dev_maps(run: str):
    """(step tiers, last step, early-ok candidates) of a run's dev split, from its config and
    split.json."""
    from ..train.checkpoint import load
    from ..train.data import combine, load_folder
    cfg, _, _ = load(run)
    with open(os.path.join(run, "split.json")) as f:
        dev_ids = set(json.load(f)["dev_commands"])
    corpus = combine([load_folder(fo) for fo in cfg["data"]["train"]])
    cmds = [c for c in corpus.commands if c.id in dev_ids]
    return E.step_tiers(cmds, corpus.contexts), E.last_step_of(cmds), E.step_early_ok(cmds)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--run", required=True)
    ap.add_argument("--name", default=None)
    ap.add_argument("--out", required=True)
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--undo-scale", type=float, default=1.0)
    ap.add_argument("--early-penalty", type=float, default=0.05)
    ap.add_argument("--early-gold-ok", action="store_true")
    ap.add_argument("--rows", default=None, help="dev decision rows to fit on (e.g. an RL run's "
                    "dev_best.decisions.jsonl) instead of scoring the run's checkpoint")
    args = ap.parse_args(argv)
    name = args.name or os.path.basename(os.path.normpath(args.run))
    rows = load_rows(args.rows) if args.rows else dev_rows_cached(args.run, args.out, name, args.device)
    tiers, last, eok = dev_maps(args.run)
    rcfg = E.RewardConfig(undo_scale=args.undo_scale, early_penalty=args.early_penalty,
                          early_gold_ok=args.early_gold_ok)
    c, pts = fit(rows, tiers, last, rcfg, early_ok=eok)
    raw = E.summarize(E.rollout(rows, tiers, last, rcfg, "final", early_ok=eok))
    (w2, a2), pts2 = fit2(rows, tiers, last, rcfg, early_ok=eok, extra_wait=[c])
    best2 = next(p for p in pts2 if p["wait"] == w2 and p["abstain"] == a2)
    res = {"run": args.run, "wait_offset": c, "reward": rcfg.to_dict(), "fitted_on": "dev split",
           "dev_at_0": raw, "dev_at_offset": next(p for p in pts if p["offset"] == c), "curve": pts,
           "two_param": {"wait_offset": w2, "abstain_offset": a2, "dev": best2}}
    ab, r3, s3 = fit_tiers(rows, tiers, last, rcfg, c, early_ok=eok)
    res["tier_param"] = {"wait_offset": c, "abstain_by_tier": ab, "dev": s3}
    os.makedirs(args.out, exist_ok=True)
    tag = f"u{args.undo_scale:g}" + (f"-ep{args.early_penalty:g}" if args.early_penalty != 0.05 else "") + \
        ("-outcome" if args.early_gold_ok else "")
    with open(os.path.join(args.out, f"{name}.threshold-{tag}.json"), "w") as f:
        json.dump(res, f, indent=1)
    print(json.dumps({"wait_offset": c, "dev_return_0": raw["return_per_step"],
                      "dev_return_c": res["dev_at_offset"]["return_per_step"],
                      "two_param": [w2, a2, best2["return_per_step"]], "tier_param": [ab, r3]}))


if __name__ == "__main__":
    main()
