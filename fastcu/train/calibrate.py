"""Wait calibration on the DEV split: one additive offset on the wait answer's logit.

  python -m fastcu.train.calibrate --run runs/<name> [--device cuda] [--checkpoint best]

Trained models over-wait at the last word (they learn "wait" from the ~80% of moments
that accept it, and nothing in the words says a step is over). The simplest fix that
keeps the model unchanged: add a constant c to the @not_yet logit at every moment
(c < 0 = wait less). c is chosen on the run's own dev commands (split.json side of the
same config: never the test set), to maximise dev command success (every step right at
its last word and no wrong fire before it), ties broken by the smallest |c|.

Writes <run>/cal/calibration.json: {"base": "<checkpoint>", "wait_offset": c, ...} plus the
whole dev curve. `fastcu.evaluate --models <family>@<run>/cal` then scores with the
offset applied (fastcu.train.pickers); `<family>@<run>` stays the raw model.
"""
from __future__ import annotations

import argparse
import json
import math
import os

from ..schema import NOT_YET, HANDOFF, NONE, SPECIALS

CAL_DIR = "cal"
CAL_FILE = "calibration.json"


def choice_with_offset(row: dict, c: float) -> str:
    """Top option of a decision row (fastcu.evaluate.decision_row) after adding c to the
    wait logit. The row's best candidate and the three fixed scores are enough: every other
    candidate scores below the best one. Ties go to the earlier of (candidate, wait, hand
    off, none), as a stable sort over option_ids() (candidates first) would."""
    fx = row.get("fixed") or {}
    opts = []
    if row.get("best_cand") is not None:
        opts.append((row["best_cand_score"], row["best_cand"]))
    opts.append((fx[NOT_YET] + c, NOT_YET))
    opts.append((fx[HANDOFF], HANDOFF))
    opts.append((fx[NONE], NONE))
    best = opts[0]
    for o in opts[1:]:
        if o[0] > best[0]:
            best = o
    return best[1]


def metrics_with_offset(rows: list[dict], c: float) -> dict:
    """Headline numbers (fastcu.metrics.report definitions) with the offset applied."""
    fin = n_fin_ok = waits = wf = 0
    cmd_ok: dict[str, bool] = {}
    for r in rows:
        ch = choice_with_offset(r, c)
        ok = ch in r["gold"]
        fired_wrong = ch not in SPECIALS and not ok
        good = cmd_ok.get(r["command_id"], True)
        if r["final"]:
            fin += 1
            n_fin_ok += ok
            good = good and ok
        else:
            good = good and not fired_wrong
            if NOT_YET in r["gold"]:
                waits += 1
                wf += fired_wrong
        cmd_ok[r["command_id"]] = good
    n_cmd = len(cmd_ok)
    return {"offset": c,
            "step_right_first_time": n_fin_ok / fin if fin else None,
            "wrong_fire_rate": wf / waits if waits else None,
            "command_success": sum(cmd_ok.values()) / n_cmd if n_cmd else None,
            "n_steps": fin, "n_wait": waits, "n_commands": n_cmd}


def offset_grid(rows: list[dict], n: int = 400) -> list[float]:
    """0 plus the midpoints between the offsets where some row's choice switches between
    wait and its best other option (and one step beyond each end), so no grid point sits on
    a tie. Switch points are thinned to at most n evenly spaced quantiles first."""
    pts = set()
    for r in rows:
        fx = r.get("fixed") or {}
        others = [fx[HANDOFF], fx[NONE]] + ([r["best_cand_score"]] if r.get("best_cand") is not None else [])
        pts.add(max(others) - fx[NOT_YET])
    pts = sorted(p for p in pts if math.isfinite(p))
    if not pts:
        return [0.0]
    if len(pts) > n:
        pts = [pts[round(i * (len(pts) - 1) / (n - 1))] for i in range(n)]
    mids = [(a + b) / 2 for a, b in zip(pts, pts[1:])] + [pts[0] - 1.0, pts[-1] + 1.0]
    return sorted({0.0} | set(mids))


def fit_offset(rows: list[dict], metric: str = "command_success") -> tuple[float, list[dict]]:
    """Best offset for `metric` on these rows (ties: smallest |offset|), and the whole curve."""
    curve = [metrics_with_offset(rows, c) for c in offset_grid(rows)]
    best = max(curve, key=lambda m: (m[metric] if m[metric] is not None else -1, -abs(m["offset"])))
    return best["offset"], curve


def dev_rows(run: str, checkpoint: str, device: str) -> tuple[list[dict], dict]:
    """Decision rows of the run's dev split, scored by the checkpoint through the harness."""
    from .. import evaluate as ev
    from .checkpoint import build_from
    from .data import prepare
    from .evaluation import DevSet
    ck = os.path.join(run, checkpoint)
    fam, model, cfg, meta = build_from(ck, device)
    with open(os.path.join(run, "split.json")) as f:
        split = json.load(f)
    data = prepare({**cfg, "device": device})
    if sorted(c.id for c in data.dev_cmds) != sorted(split["dev_commands"]):
        raise ValueError(f"{run}: the dev split rebuilt from the checkpoint config differs from split.json")
    devset = DevSet(data.dev_moments, fam.eval_prefilter, device)
    picker = fam.make_picker(model, device, "dev")
    picker.warm(devset.contexts)
    decisions = ev.run(picker, devset.reduced, has_gold=devset.has_gold)
    return [ev.decision_row(d) for d in decisions], {"family": cfg["family"], "step": meta.get("step"),
                                                     "eval_prefilter": fam.eval_prefilter}


def calibrate(run: str, checkpoint: str = "best", device: str = "cpu", metric: str = "command_success") -> dict:
    rows, info = dev_rows(run, checkpoint, device)
    c, curve = fit_offset(rows, metric)
    raw = metrics_with_offset(rows, 0.0)
    chosen = metrics_with_offset(rows, c)
    out = {"base": checkpoint, "wait_offset": c, "chosen_by": f"max dev {metric}, ties -> smallest |offset|",
           "fitted_on": "dev split (split.json dev_commands)", **info,
           "dev_raw": raw, "dev_calibrated": chosen, "curve": curve}
    d = os.path.join(run, CAL_DIR)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, CAL_FILE), "w") as f:
        json.dump(out, f, indent=1)
    return out


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--run", required=True, help="run folder (holds split.json and the checkpoint)")
    ap.add_argument("--checkpoint", default="best")
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--metric", default="command_success",
                    choices=["command_success", "step_right_first_time"])
    args = ap.parse_args(argv)
    out = calibrate(args.run, args.checkpoint, args.device, args.metric)
    print(json.dumps({k: out[k] for k in ("wait_offset", "dev_raw", "dev_calibrated")}))


if __name__ == "__main__":
    main()
