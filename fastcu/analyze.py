"""Read every model's decisions in one results folder and write a plain-language comparison.

  python -m fastcu.analyze --runs results/bakeoff-cpu --out results/bakeoff-cpu

Inputs: <model>[-tag].decisions.jsonl written by fastcu.evaluate (and <model>[-tag].json
for parameter counts, <model>[-tag].error.json for failed models). Outputs: summary.md
(tables for a non-specialist) and summary.json (the same numbers, machine-readable).

Every number comes from the decision rows. Nothing is typed in by hand.
"""
from __future__ import annotations

import argparse
import glob
import json
import math
import os
import random
from collections import defaultdict
from typing import Callable, Iterable

from .metrics import wilson, auc, mcnemar_exact

NOT_YET, HANDOFF, NONE = "@not_yet", "@handoff", "@none"
SPECIALS = (NOT_YET, HANDOFF, NONE)
SEED = 20261205
N_BOOT = 400
SMALL_N = 20
WRONG_FIRE_TARGETS = (0.01, 0.05)
TAG_GROUPS = {
    "phrasing": ["literal", "paraphrase", "indirect", "filler", "asr-noise"],
    "kind of answer": ["app", "system", "menu", "route", "element", "tab"],
    "other": ["near-miss", "slot", "command-words-in-slot", "multi", "final-tier"],
}
CONFIDENCES = {
    "best_minus_wait": "best candidate's score minus the wait answer's score",
    "best_minus_second": "best candidate's score minus the second-best candidate's score",
    "prob_best": "probability of the best candidate over all options shown (softmax of the scores)",
}


# ---------------------------------------------------------------- loading

def load_runs(runs: str) -> tuple[dict[str, list[dict]], dict[str, dict], dict[str, dict]]:
    rows, reports, errors = {}, {}, {}
    for p in sorted(glob.glob(os.path.join(runs, "*.decisions.jsonl"))):
        name = os.path.basename(p)[: -len(".decisions.jsonl")]
        with open(p) as f:
            rows[name] = [json.loads(l) for l in f if l.strip()]
        rp = os.path.join(runs, name + ".json")
        if os.path.exists(rp):
            with open(rp) as f:
                reports[name] = json.load(f)
    for p in sorted(glob.glob(os.path.join(runs, "*.error.json"))):
        name = os.path.basename(p)[: -len(".error.json")]
        if name not in rows:
            with open(p) as f:
                errors[name] = json.load(f)
    return rows, reports, errors


# ---------------------------------------------------------------- row predicates

def is_cand_final(r: dict) -> bool:
    return r["final"] and r["gold_type"] == "candidate"


def should_wait(r: dict) -> bool:
    return (not r["final"]) and NOT_YET in r["gold"]


def act_right(r: dict) -> bool:
    """Acting on the best candidate right now would be right."""
    return r.get("best_cand") is not None and r["best_cand"] in r["gold"]


def confidence(r: dict, kind: str) -> float:
    b = r.get("best_cand_score")
    if b is None:
        return -math.inf
    if kind == "best_minus_wait":
        w = (r.get("fixed") or {}).get(NOT_YET)
        return -math.inf if w is None else b - w
    if kind == "best_minus_second":
        s = r.get("second_cand_score")
        return math.inf if s is None else b - s
    if kind == "prob_best":
        p = r.get("p_best")
        return -math.inf if p is None else p
    raise ValueError(kind)


# ---------------------------------------------------------------- small stats

def _ci(k: int, n: int) -> dict:
    w = wilson(k, n)
    return {"k": k, "n": n, "rate": (k / n) if n else None,
            "lo": w[0] if w else None, "hi": w[1] if w else None, "small": n < SMALL_N}


def cluster_bootstrap(rows: list[dict], stat: Callable[[list[dict]], float | None],
                      seed: int = SEED, reps: int = N_BOOT) -> tuple[float, float] | None:
    """95% percentile interval, resampling whole commands (moments of one command move together)."""
    by = defaultdict(list)
    for r in rows:
        by[r["command_id"]].append(r)
    keys = sorted(by)
    if len(keys) < 2:
        return None
    rng = random.Random(seed)
    vals = []
    for _ in range(reps):
        sample = [r for k in (rng.choice(keys) for _ in keys) for r in by[k]]
        v = stat(sample)
        if v is not None:
            vals.append(v)
    if not vals:
        return None
    vals.sort()
    return (vals[int(0.025 * (len(vals) - 1))], vals[int(0.975 * (len(vals) - 1))])


def pct(xs: list[float], p: float) -> float | None:
    if not xs:
        return None
    xs = sorted(xs)
    return xs[min(len(xs) - 1, max(0, round(p * (len(xs) - 1))))]


def split_commands(command_ids: Iterable[str], seed: int = SEED) -> tuple[set[str], set[str]]:
    ids = sorted(set(command_ids))
    random.Random(seed).shuffle(ids)
    h = len(ids) // 2
    return set(ids[:h]), set(ids[h:])


# ---------------------------------------------------------------- 1. ranking when it is time

def ranking(rows: list[dict]) -> dict:
    fin = [r for r in rows if is_cand_final(r)]
    kept = [r for r in fin if r.get("shortlist_has_gold") is not False]

    def block(rs):
        n = len(rs)
        t1 = sum(1 for r in rs if r.get("gold_rank") == 1)
        t3 = sum(1 for r in rs if r.get("gold_rank") is not None and r["gold_rank"] <= 3)
        mrr_f = lambda s: (sum(1 / r["gold_rank"] for r in s if r.get("gold_rank")) / len(s)) if s else None
        lohi = cluster_bootstrap(rs, mrr_f)
        return {"top1": _ci(t1, n), "top3": _ci(t3, n),
                "mrr": {"value": mrr_f(rs), "lo": lohi[0] if lohi else None, "hi": lohi[1] if lohi else None}}

    ties = sum(1 for r in fin if (r.get("gold_ties") or 0) > 0 and r.get("gold_rank") is not None
               and r["gold_rank"] - r["gold_ties"] == 1)
    return {"end_to_end": block(fin), "given_shortlist_kept_gold": block(kept),
            "n_steps": len(fin), "n_gold_cut": len(fin) - len(kept),
            "n_top1_lost_to_ties": ties}


# ---------------------------------------------------------------- 2. wait-or-act signal

def _choose_threshold(rows: list[dict], kind: str, target: float) -> float:
    """Lowest threshold whose wrong-fire rate on these rows is <= target (act if conf >= t)."""
    waits = [r for r in rows if should_wait(r)]
    bad = sorted((confidence(r, kind) for r in waits if not act_right(r)), reverse=True)
    allowed = int(math.floor(target * len(waits) + 1e-9))
    if len(bad) <= allowed:
        return -math.inf
    v = bad[allowed]                   # the (allowed+1)-th largest: must not fire on it
    return math.inf if v == math.inf else math.nextafter(v, math.inf)


def _policy(rows: list[dict], kind: str, t: float) -> dict:
    waits = [r for r in rows if should_wait(r)]
    fin = [r for r in rows if is_cand_final(r)]
    wf = sum(1 for r in waits if confidence(r, kind) >= t and not act_right(r))
    right = sum(1 for r in fin if confidence(r, kind) >= t and act_right(r))
    wrong_last = sum(1 for r in fin if confidence(r, kind) >= t and not act_right(r))
    return {"right_last_word": right / len(fin) if fin else None,
            "wrong_fire": wf / len(waits) if waits else None,
            "wrong_act_last_word": wrong_last / len(fin) if fin else None,
            "n_steps": len(fin), "n_wait": len(waits)}


def wait_or_act(rows: list[dict], seed: int = SEED) -> dict:
    a, b = split_commands((r["command_id"] for r in rows), seed)
    half = {"A": [r for r in rows if r["command_id"] in a], "B": [r for r in rows if r["command_id"] in b]}
    out = {}
    for kind in CONFIDENCES:
        stat = lambda s, k=kind: auc([confidence(r, k) for r in s if act_right(r)],
                                     [confidence(r, k) for r in s if not act_right(r)])
        value = stat(rows)
        lohi = cluster_bootstrap(rows, stat, seed)
        res = {"auc": value, "auc_lo": lohi[0] if lohi else None, "auc_hi": lohi[1] if lohi else None,
               "targets": {}}
        for target in WRONG_FIRE_TARGETS:
            runs = []
            for fit, test in (("A", "B"), ("B", "A")):
                t = _choose_threshold(half[fit], kind, target)
                runs.append({"fit_on": fit, "threshold": t, **_policy(half[test], kind, t)})
            avg = lambda key: (sum(x[key] for x in runs if x[key] is not None) / len(runs))
            res["targets"][str(target)] = {
                "right_last_word": avg("right_last_word"), "wrong_fire_heldout": avg("wrong_fire"),
                "wrong_act_last_word": avg("wrong_act_last_word"),
                "folds": [{**x, "threshold": (None if math.isinf(x["threshold"]) else x["threshold"])}
                          for x in runs]}
        out[kind] = res
    out["n_moments"] = len(rows)
    out["n_act_right"] = sum(1 for r in rows if act_right(r))
    out["split"] = {"seed": seed, "commands_A": len(a), "commands_B": len(b)}
    return out


# ---------------------------------------------------------------- 3. hand-off and none

def fixed_answers(rows: list[dict]) -> dict:
    fin = [r for r in rows if r["final"]]
    cand = [r for r in fin if r["gold_type"] == "candidate"]
    out = {}
    for gt, sid in (("handoff", HANDOFF), ("none", NONE)):
        pos = [r for r in fin if r["gold_type"] == gt]
        rel = lambda r: ((r.get("fixed") or {}).get(sid) or 0.0) - (r.get("best_cand_score") or 0.0)
        out[gt] = {"auc_vs_candidate_steps": auc([rel(r) for r in pos], [rel(r) for r in cand]),
                   "argmax": _ci(sum(1 for r in pos if r["ok"]), len(pos)),
                   "n": len(pos), "n_candidate_steps": len(cand),
                   "false_alarms_on_candidate_steps": _ci(sum(1 for r in cand if r["choice"] == sid), len(cand))}
    return out


# ---------------------------------------------------------------- 4. slices

def slices(rows: list[dict]) -> dict:
    fin = [r for r in rows if is_cand_final(r)]
    out = {}
    for group, tags in TAG_GROUPS.items():
        out[group] = {}
        for t in tags:
            rs = [r for r in fin if t in r["tags"]]
            out[group][t] = _ci(sum(1 for r in rs if r.get("gold_rank") == 1), len(rs))
    return out


# ---------------------------------------------------------------- 5. latency and shortlist

def latency(rows: list[dict]) -> dict:
    ms = [r["ms"] for r in rows]
    by = defaultdict(list)
    for r in rows:
        by[r["n_options"]].append(r["ms"])
    sl = [r["shortlist_ms"] for r in rows if r.get("shortlist_ms") is not None]
    fin = [r for r in rows if is_cand_final(r)]
    act = [r for r in rows if r.get("shortlist_has_gold") is not None]
    return {"p50_ms": pct(ms, 0.5), "p95_ms": pct(ms, 0.95),
            "mean_options": sum(r["n_options"] for r in rows) / len(rows) if rows else None,
            "min_options": min((r["n_options"] for r in rows), default=None),
            "max_options": max((r["n_options"] for r in rows), default=None),
            "shortlist_p50_ms": pct(sl, 0.5), "shortlist_p95_ms": pct(sl, 0.95),
            "shortlist_recall_last_word": (sum(1 for r in fin if r.get("shortlist_has_gold"))
                                           / len(fin)) if fin else None,
            "shortlist_recall_all_acting": (sum(1 for r in act if r["shortlist_has_gold"])
                                            / len(act)) if act else None}


def argmax_as_is(rows: list[dict]) -> dict:
    fin = [r for r in rows if r["final"]]
    waits = [r for r in rows if should_wait(r)]
    wf = sum(1 for r in waits if r["choice"] not in SPECIALS and not r["ok"])
    return {"right_first_time": _ci(sum(1 for r in fin if r["ok"]), len(fin)),
            "wrong_fire": _ci(wf, len(waits)),
            "chose_wait_share": sum(1 for r in rows if r["choice"] == NOT_YET) / len(rows) if rows else None}


# ---------------------------------------------------------------- pairwise

def pairwise(rows: dict[str, list[dict]]) -> list[dict]:
    hits = {m: {r["id"]: r.get("gold_rank") == 1 for r in rs if is_cand_final(r)} for m, rs in rows.items()}
    names = sorted(hits)
    out = []
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            common = sorted(set(hits[a]) & set(hits[b]))
            only_a = sum(1 for k in common if hits[a][k] and not hits[b][k])
            only_b = sum(1 for k in common if hits[b][k] and not hits[a][k])
            p = mcnemar_exact(only_a, only_b)
            out.append({"a": a, "b": b, "n": len(common), "only_a_right": only_a, "only_b_right": only_b,
                        "diff": (only_a - only_b) / len(common) if common else None,
                        "p_value": p, "within_noise": p >= 0.05})
    return out


def analyze(rows: dict[str, list[dict]], reports: dict[str, dict] | None = None,
            errors: dict[str, dict] | None = None) -> dict:
    reports, errors = reports or {}, errors or {}
    models = {}
    for name, rs in rows.items():
        rep = reports.get(name, {})
        info = rep.get("info", {}) if isinstance(rep.get("info"), dict) else {}
        models[name] = {
            "n_moments": len(rs), "n_commands": len({r["command_id"] for r in rs}),
            "ranking": ranking(rs), "wait_or_act": wait_or_act(rs), "fixed_answers": fixed_answers(rs),
            "slices": slices(rs), "latency": latency(rs), "argmax_as_is": argmax_as_is(rs),
            "params_m": info.get("params_m", 0 if name.startswith("rules") else None),
            "prefilter": (rep.get("prefilter") or {}), "device": rep.get("device"),
            "set_mtime": rep.get("set_mtime"), "calibrated": rep.get("calibrated"),
        }
    ids = {n: {r["id"] for r in rs} for n, rs in rows.items()}
    same = len({frozenset(v) for v in ids.values()}) <= 1
    return {"models": models, "pairwise_top1": pairwise(rows), "failed": {k: v.get("error") for k, v in errors.items()},
            "same_moments_for_all_models": same, "seed": SEED, "bootstrap_reps": N_BOOT}


# ---------------------------------------------------------------- markdown

def _p(x, d=1) -> str:
    return "-" if x is None else f"{100 * x:.{d}f}%"


def _ci_s(c: dict) -> str:
    if not c or c.get("rate") is None:
        return "- (n=0)"
    s = f"{_p(c['rate'])} [{_p(c['lo'], 0)}-{_p(c['hi'], 0)}] (n={c['n']})"
    return s + " *too small*" if c["small"] else s


def _f(x, d=3) -> str:
    return "-" if x is None else f"{x:.{d}f}"


def _pts(x) -> str:
    return "-" if x is None else f"{100 * x:+.1f} pts"


def _params(pm) -> str:
    return "-" if pm is None else (f"{pm:g}M" if pm else "0 (no model)")


def _ms(x) -> str:
    return "-" if x is None else (f"{x:.1f}" if x < 100 else f"{x:.0f}")


def render(res: dict) -> str:
    M = res["models"]
    order = sorted(M, key=lambda n: -(M[n]["ranking"]["end_to_end"]["top1"]["rate"] or 0))
    L: list[str] = []
    a = L.append
    any_m = M[order[0]] if order else {}
    pf = any_m.get("prefilter") or {}
    pf_s = "none (full candidate list)" if not pf or pf.get("name") in (None, "none") else f"`{pf['name']}` keeping {pf['k']} candidates"
    a("# Base-model comparison (untrained models, draft golden set)")
    a("")
    a(f"Models: {', '.join(f'`{n}`' for n in order)}. Shortlist before the model: {pf_s}. "
      f"Device: {any_m.get('device')}. Golden set files last modified: "
      f"{(any_m.get('set_mtime') or {}).get('commands.jsonl', '?')} (commands), "
      f"{(any_m.get('set_mtime') or {}).get('contexts.jsonl', '?')} (contexts).")
    if any_m:
        a(f"Each model made {any_m['n_moments']} decisions over {any_m['n_commands']} commands.")
    if not res["same_moments_for_all_models"]:
        a("")
        a("**Warning: the models were not run on the same decision moments. Comparisons below are only over shared steps.**")
    if res["failed"]:
        a("")
        a("Failed models (no numbers): " + "; ".join(f"`{k}`: {v}" for k, v in res["failed"].items()))
    a("")
    a("## Words used here")
    a("")
    a("- **Step**: one instruction inside a command (\"open spotify\"). A command has one to three steps.")
    a("- **Moment**: one instant at which the model must decide, i.e. after each new word of a step.")
    a("- **Candidate**: an action the computer offers (an app, a menu command, a button, a tab, a prepared action). "
      "Besides the candidates there are always three **fixed answers**: *wait* (not enough words yet), "
      "*hand off* (needs a bigger agent) and *none* (nothing listed does it).")
    a("- **Shortlist**: a cheap first pass that keeps the K most likely candidates out of 100 to 144. "
      "If it drops the right one, the model cannot recover; those steps count as wrong below (end to end).")
    a("- **Top-1 / top-3**: the right candidate is ranked first / in the first three by the model.")
    a("- **MRR** (mean reciprocal rank): 1 if the right candidate is first, 1/2 if second, 1/3 if third, ... averaged. "
      "Higher is better; 1.0 is perfect.")
    a("- **[lo-hi]**: 95% interval: with this many steps the true rate is very likely in this range. "
      "Two models whose intervals overlap a lot may not really differ; see the paired test.")
    a("- **AUC** (area under the curve): the chance that a randomly chosen *should act* moment gets a higher "
      "confidence than a randomly chosen *should not act* moment. 0.5 is a coin flip, 1.0 is perfect separation.")
    a("- **Wrong fire**: acting on the wrong thing at a moment when the right move was to wait. The person would have to undo it.")
    a(f"- Slices with fewer than {SMALL_N} steps are marked *too small*: their numbers move by 5 points or more with one step.")
    a("")

    a("## 1. Final ranking")
    a("")
    a("Main number: at the last word of each step whose right answer is a candidate, is the right candidate "
      "ranked first among the candidates? (Fixed answers ignored; ties with a wrong candidate count as a miss.)")
    a("")
    a("| Rank | Model | Params | Top-1 at last word [95%] | Top-3 | MRR | Wait-or-act AUC (best minus wait) | "
      "Right at last word with wrong fires <= 5% | p50 ms per decision | Options shown |")
    a("|---|---|---|---|---|---|---|---|---|---|")
    for i, n in enumerate(order, 1):
        m = M[n]
        e = m["ranking"]["end_to_end"]
        w = m["wait_or_act"]["best_minus_wait"]
        k5 = max(CONFIDENCES, key=lambda k: m["wait_or_act"][k]["targets"]["0.05"]["right_last_word"] or 0)
        best5 = m["wait_or_act"][k5]["targets"]["0.05"]["right_last_word"]
        a(f"| {i} | `{n}` | {_params(m['params_m'])} | {_ci_s(e['top1'])} | "
          f"{_p(e['top3']['rate'])} | {_f(e['mrr']['value'])} | {_f(w['auc'])} | {_p(best5)} (`{k5}`) | "
          f"{_ms(m['latency']['p50_ms'])} | {m['latency']['mean_options']:.0f} |")
    a("")
    a("\"Right at last word with wrong fires <= 5%\" is the best of the three confidence definitions in section 3 "
      "(named in brackets), measured on held-out commands. Taking the best of three adds a little optimism.")
    a("")
    a("### Are the top-1 differences real? (paired test over the same steps)")
    a("")
    a("McNemar's exact test: it only looks at steps where exactly one of the two models is right. "
      "p < 0.05 means the difference is unlikely to be luck; otherwise it is **within noise**. "
      "No correction for several comparisons is applied, so treat p between 0.01 and 0.05 with care.")
    a("")
    a("| Model A | Model B | Steps | Only A right | Only B right | A minus B | p | Verdict |")
    a("|---|---|---|---|---|---|---|---|")
    for p in res["pairwise_top1"]:
        a(f"| `{p['a']}` | `{p['b']}` | {p['n']} | {p['only_a_right']} | {p['only_b_right']} | "
          f"{_pts(p['diff'])} | "
          f"{p['p_value']:.3g} | {'within noise' if p['within_noise'] else 'real difference'} |")
    a("")

    a("## 2. Ranking when it is time to act")
    a("")
    a("End to end = the shortlist plus the model. *Given a good shortlist* = only the steps where the shortlist kept "
      "a right candidate, so the model alone is judged.")
    a("")
    a("| Model | Steps | Top-1 end to end | Top-3 end to end | MRR end to end [95%] | Steps lost by the shortlist | "
      "Top-1 given a good shortlist | Top-3 given a good shortlist | Steps where a tie cost top-1 |")
    a("|---|---|---|---|---|---|---|---|---|")
    for n in order:
        r = M[n]["ranking"]
        e, g = r["end_to_end"], r["given_shortlist_kept_gold"]
        a(f"| `{n}` | {r['n_steps']} | {_ci_s(e['top1'])} | {_ci_s(e['top3'])} | "
          f"{_f(e['mrr']['value'])} [{_f(e['mrr']['lo'])}-{_f(e['mrr']['hi'])}] | {r['n_gold_cut']} | "
          f"{_ci_s(g['top1'])} | {_ci_s(g['top3'])} | {r['n_top1_lost_to_ties']} |")
    a("")
    a("MRR interval: resampling whole commands (400 resamples, fixed seed).")
    a("")

    a("## 3. Does the model know when to wait?")
    a("")
    a("**Read this first.** None of these models was ever taught to wait. Their *wait* score is just how well the "
      "sentence \"Wait: the instruction is not finished yet\" matches the words heard, which says little. "
      "So instead of the model's own choice, each model is turned into a simple rule: *act on the best candidate "
      "if confidence >= t, otherwise wait*. Confidence is defined three ways:")
    a("")
    for k, v in CONFIDENCES.items():
        a(f"- `{k}`: {v}.")
    a("")
    a("A moment counts as *should act* when acting on the model's best candidate right then would be right. "
      "The AUC says how well the confidence separates those moments from all others (moments where it should wait, "
      "where its best candidate is wrong, or where the step is a hand-off or none).")
    a("")
    a("Then t is chosen so that wrong fires stay at or below 1% or 5% of the moments where waiting is right, and "
      "we read how many steps (whose answer is a candidate) are then right at their last word. "
      "To avoid flattering the numbers, t is chosen on one half of the commands and measured on the other half, "
      "both ways round, and the two results are averaged (split by command, fixed seed). The *held-out wrong fires* "
      "column shows how far the target was kept on the unseen half.")
    a("")
    a("This is a reading of the raw signal each untrained model carries (a floor for what training can build on "
      "and a ceiling for what an untrained model gives), **not** a product number.")
    a("")
    a("| Model | Confidence | AUC [95%] | Right at last word, wrong fires <= 1% | held-out wrong fires | "
      "Right at last word, wrong fires <= 5% | held-out wrong fires |")
    a("|---|---|---|---|---|---|---|")
    for n in order:
        w = M[n]["wait_or_act"]
        for k in CONFIDENCES:
            t1, t5 = w[k]["targets"]["0.01"], w[k]["targets"]["0.05"]
            a(f"| `{n}` | `{k}` | {_f(w[k]['auc'])} [{_f(w[k]['auc_lo'])}-{_f(w[k]['auc_hi'])}] | "
              f"{_p(t1['right_last_word'])} | {_p(t1['wrong_fire_heldout'])} | "
              f"{_p(t5['right_last_word'])} | {_p(t5['wrong_fire_heldout'])} |")
    a("")
    a("For comparison, the models' own top choice as-is (not like for like: `rules` has a built-in wait threshold, "
      "the neural models do not):")
    a("")
    a("| Model | Right first time (own top choice, all steps) | Wrong fires (own top choice) | Share of moments it chose wait |")
    a("|---|---|---|---|")
    for n in order:
        x = M[n]["argmax_as_is"]
        a(f"| `{n}` | {_ci_s(x['right_first_time'])} | {_ci_s(x['wrong_fire'])} | {_p(x['chose_wait_share'])} |")
    a("")

    a("## 4. Hand-off and none")
    a("")
    a("At the last word of hand-off and none steps: does the fixed answer's score (minus the best candidate's score) "
      "rank those steps above ordinary candidate steps (AUC), and does the model pick the fixed answer as its top choice?")
    a("")
    a("| Model | Hand-off AUC | Hand-off chosen | Hand-off chosen wrongly on candidate steps | None AUC | None chosen | None chosen wrongly on candidate steps |")
    a("|---|---|---|---|---|---|---|")
    for n in order:
        f = M[n]["fixed_answers"]
        a(f"| `{n}` | {_f(f['handoff']['auc_vs_candidate_steps'])} | {_ci_s(f['handoff']['argmax'])} | "
          f"{_ci_s(f['handoff']['false_alarms_on_candidate_steps'])} | {_f(f['none']['auc_vs_candidate_steps'])} | "
          f"{_ci_s(f['none']['argmax'])} | {_ci_s(f['none']['false_alarms_on_candidate_steps'])} |")
    a("")

    a("## 5. Where models win and lose (top-1 at last word, end to end, by kind of step)")
    a("")
    for group, tags in TAG_GROUPS.items():
        a(f"**By {group}**")
        a("")
        a("| Model | " + " | ".join(tags) + " |")
        a("|---|" + "---|" * len(tags))
        for n in order:
            a(f"| `{n}` | " + " | ".join(_ci_s(M[n]["slices"][group][t]) for t in tags) + " |")
        a("")
    a("Tag meanings: *literal* words close to the label; *paraphrase* other words; *indirect* says the goal, not the "
      "action; *filler* extra words around it; *asr-noise* a speech-recognition slip; *near-miss* a close wrong "
      "candidate exists; *slot* the step carries free text (a search query, a message); *command-words-in-slot* that "
      "free text contains words that sound like other commands; *multi* the step is part of a multi-step command; "
      "*final-tier* the action cannot be undone.")
    a("")

    a("## 6. Speed and the shortlist")
    a("")
    a("| Model | Params | Options shown (min-max) | p50 ms | p95 ms | Shortlist p50 ms | Shortlist kept a right answer, last word | Same, all acting moments |")
    a("|---|---|---|---|---|---|---|---|")
    for n in order:
        l = M[n]["latency"]
        a(f"| `{n}` | {_params(M[n]['params_m'])} | {l['min_options']}-{l['max_options']} | {_ms(l['p50_ms'])} | "
          f"{_ms(l['p95_ms'])} | {_ms(l['shortlist_p50_ms'])} | {_p(l['shortlist_recall_last_word'])} | "
          f"{_p(l['shortlist_recall_all_acting'])} |")
    a("")
    a("The shortlist recall caps the end-to-end top-1: no model can be right on a step whose right answer was cut. "
      "Times are wall-clock per decision on the machine named above, one model at a time, after one warm-up call. "
      "Parameter counts come from each run's report file.")
    a("")

    a("## What this does and does not show")
    a("")
    a("- It shows how well each **untrained** model ranks the right action when the words are complete, "
      "and how much usable signal it carries for *wait* versus *act*. That is the starting point for post-training, "
      "not the trained result.")
    a("- The contexts are **hand-written** (draft set), not captured from a real Mac. Real screens have more and messier "
      "candidates; real speech comes from more than one person.")
    a("- The step boundaries are given to the model (it is told which words belong to the step in progress). "
      "A live system has to find them itself.")
    a("- Text slots (the search query, the message) are not scored: a step counts as right if the action is right.")
    a("- Timings are from this machine (CPU or a data-centre GPU), **not** from a Mac. Use them to compare models with "
      "each other, not to promise a speed.")
    a("- The shortlist design was chosen while looking at this same set, so its recall is slightly optimistic.")
    a("- Pointwise models (the embedding model and the cross-encoder rerankers) are given the front-app and window "
      "line glued to the heard words as their query (the shared adapter convention, `instruction_text` in "
      "`fastcu/models/base.py`). Rules and the shortlist read the heard words alone. A side check outside this run "
      "suggests the extra line costs pointwise models a lot of top-1, so their numbers here are a lower bound "
      "until their adapters can be run on the heard words alone.")
    a("- Intervals treat steps as independent; steps of one multi-step command are not quite independent, so the "
      "true intervals are a little wider.")
    a("")
    return "\n".join(L) + "\n"


def _clean(x):
    if isinstance(x, float) and (math.isinf(x) or math.isnan(x)):
        return None
    if isinstance(x, dict):
        return {k: _clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_clean(v) for v in x]
    return x


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description="Compare models from one results folder")
    ap.add_argument("--runs", required=True, help="folder with <model>.decisions.jsonl files")
    ap.add_argument("--out", default=None, help="where to write summary.md / summary.json (default: --runs)")
    args = ap.parse_args(argv)
    rows, reports, errors = load_runs(args.runs)
    if not rows:
        raise SystemExit(f"no *.decisions.jsonl in {args.runs}")
    res = analyze(rows, reports, errors)
    out = args.out or args.runs
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "summary.json"), "w") as f:
        json.dump(_clean(res), f, indent=2)
    md = render(res)
    with open(os.path.join(out, "summary.md"), "w") as f:
        f.write(md)
    print(md)


if __name__ == "__main__":
    main()
