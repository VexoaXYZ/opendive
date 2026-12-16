"""Time each part of the pipeline on this machine.

  python -m fastcu.mac.bench --set data/golden/draft --models rules embed-minilm \
      --devices cpu mps --out results/mac/

For every picker and device:  load time, then per-decision latency (p50 / p95 / mean)
at option-list sizes 8, 16, 32, 64 and 128, over 50 timed calls after 5 warm-up calls,
and peak resident memory. Each picker/device pair runs in its own Python process, so
the memory figure belongs to that picker alone and a crash cannot stop the others.

Also timed: the non-model parts (app scan, menu walk, element walk, tab fetch; 10
repeats each on whatever app is in front; macOS only) and a rapidfuzz prefilter of the
heard text against 500 labels.

Output: one JSON file in --out plus a short table. The file holds numbers, app names
and machine facts (chip, cores, memory, OS version): no window titles, labels or host
name, so it is safe to copy off the machine.

The harness only calls `Picker.load()` and `Picker.score(moment)`, so it works with
any picker in the registry. It makes no network calls itself; a picker's `load()` may
download weights the first time (use --offline to forbid that).
"""
from __future__ import annotations

import argparse
import inspect
import json
import os
import random
import subprocess
import sys
import tempfile
import time
import traceback
from dataclasses import replace
from datetime import datetime

from ..schema import (Candidate, Context, Gold, Moment, NOT_YET, load_commands, load_contexts)
from .machine import machine_facts, peak_rss_mb

SIZES = (8, 16, 32, 64, 128)
FALLBACK_TEXTS = ("open spotify", "new tab", "turn the volume down", "search my mail for the invoice",
                  "close this window", "switch to the calendar tab", "take a screenshot",
                  "make the text bigger", "go back", "play the next song", "open system settings",
                  "mute")


# ------------------------------------------------------------------ statistics

def percentile(sorted_xs: list[float], p: float) -> float:
    """Linear interpolation between closest ranks (the usual default)."""
    if not sorted_xs:
        raise ValueError("no samples")
    k = (len(sorted_xs) - 1) * p
    lo = int(k)
    hi = min(lo + 1, len(sorted_xs) - 1)
    return sorted_xs[lo] + (sorted_xs[hi] - sorted_xs[lo]) * (k - lo)


def summarize(samples_ms: list[float]) -> dict:
    if not samples_ms:
        return {"n": 0}
    xs = sorted(samples_ms)
    return {"n": len(xs), "p50_ms": round(percentile(xs, 0.50), 3),
            "p95_ms": round(percentile(xs, 0.95), 3), "mean_ms": round(sum(xs) / len(xs), 3),
            "min_ms": round(xs[0], 3), "max_ms": round(xs[-1], 3)}


# ------------------------------------------------------------------ realistic inputs

def heard_texts(commands) -> list[str]:
    """The step texts of the golden set, in order, without repeats."""
    seen, out = set(), []
    for cmd in commands or []:
        for step in cmd.steps:
            t = step.text.strip()
            if t and t not in seen:
                seen.add(t)
                out.append(t)
    return out or list(FALLBACK_TEXTS)


def bench_context(contexts: dict[str, Context], n: int, seed: int = 0) -> tuple[Context, int]:
    """A context with exactly n candidates, sampled from the golden set.

    Starts from the context with the most candidates (so the options belong together),
    tops up from the other contexts, and only then repeats candidates under new ids.
    Returns (context, how many candidates are such repeats).
    """
    if not contexts:
        raise ValueError("the golden set has no contexts")
    rng = random.Random(seed * 1000 + n)
    ordered = sorted(contexts.values(), key=lambda c: -len(c.candidates))
    base = ordered[0]
    pool: list[Candidate] = []
    seen_text: set[str] = set()
    for ctx in ordered:
        for c in ctx.candidates:
            line = c.render()
            if line not in seen_text:
                seen_text.add(line)
                pool.append(c)
    base_ids = {id(c) for c in base.candidates}
    own = [c for c in pool if id(c) in base_ids]
    rest = [c for c in pool if id(c) not in base_ids]
    if len(own) >= n:
        chosen = rng.sample(own, n)
    else:
        chosen = own + rng.sample(rest, min(n - len(own), len(rest)))
    padded = 0
    out: list[Candidate] = []
    used: set[str] = set()
    i = 0
    while len(out) < n:
        if not chosen:
            raise ValueError("the golden set has no candidates")
        c = chosen[i % len(chosen)]
        rep = i // len(chosen)
        cid = c.id if rep == 0 else f"{c.id}#{rep + 1}"
        while cid in used:
            cid += "'"
        used.add(cid)
        out.append(c if cid == c.id else replace(c, id=cid))
        padded += rep > 0
        i += 1
    rng.shuffle(out)
    ctx = Context(id=f"bench_n{n}", front_app=base.front_app, window_title=base.window_title,
                  focused=base.focused, candidates=out, source="bench")
    return ctx, padded


def make_moment(ctx: Context, text: str, i: int = 0) -> Moment:
    n = len(text.split())
    return Moment(id=f"{ctx.id}/{i}", command_id=f"bench{i}", step_index=0, word_index=n, n_words=n,
                  heard=text, pending=text, context=ctx, gold_ids=[NOT_YET], is_final=True,
                  step_gold=Gold(type="none"))


# ------------------------------------------------------------------ the latency harness

def make_sync(device: str | None):
    """A function that waits for queued GPU work, so a timed call includes its real cost."""
    if device == "mps":
        import torch
        return torch.mps.synchronize
    if device and device.startswith("cuda"):
        import torch
        return torch.cuda.synchronize
    return lambda: None


def time_picker(picker, contexts: dict[str, Context], texts: list[str], sizes=SIZES, timed: int = 50,
                warmup: int = 5, sync=lambda: None, seed: int = 0, max_seconds: float = 300.0,
                clock=time.perf_counter) -> dict:
    """Per-decision latency at each option-list size. One size failing does not stop the rest."""
    out: dict[str, dict] = {}
    for n in sizes:
        try:
            ctx, padded = bench_context(contexts, n, seed)
            moments = [make_moment(ctx, texts[i % len(texts)], i) for i in range(warmup + timed)]
            t0 = clock()
            scores = picker.score(moments[0])
            sync()
            first_ms = (clock() - t0) * 1000
            missing = set(moments[0].option_ids()) - set(scores)
            if missing:
                raise RuntimeError(f"no score for {len(missing)} option(s), e.g. {sorted(missing)[:3]}")
            for m in moments[1:warmup]:
                picker.score(m)
            sync()
            samples: list[float] = []
            started = clock()
            for m in moments[warmup:]:
                t0 = clock()
                picker.score(m)
                sync()
                samples.append((clock() - t0) * 1000)
                if clock() - started > max_seconds:
                    break
            res = summarize(samples)
            res.update({"n_candidates": n, "n_options": len(moments[0].option_ids()),
                        "repeated_candidates": padded, "first_call_ms": round(first_ms, 3),
                        "warmup": warmup, "cut_short": len(samples) < timed})
        except Exception as e:
            res = {"n_candidates": n, "error": f"{type(e).__name__}: {e}"}
        out[str(n)] = res
    return out


def registry_factory(name: str):
    """(factory(device) -> picker, takes_device) for a picker name in the registry."""
    import importlib
    from ..models import REGISTRY
    if name not in REGISTRY:
        raise KeyError(f"unknown picker {name!r}; registered: {', '.join(sorted(REGISTRY))}")
    mod, cls_name = REGISTRY[name].split(":")
    cls = getattr(importlib.import_module(mod), cls_name)
    try:
        params = inspect.signature(cls).parameters
        takes_device = "device" in params or any(
            p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())
    except (TypeError, ValueError):
        takes_device = True
    return (lambda device: cls(device=device) if takes_device else cls()), takes_device


def check_device(device: str | None) -> None:
    if device == "mps":
        import torch
        if not torch.backends.mps.is_available():
            raise RuntimeError("MPS is not available (needs Apple Silicon and a torch build with MPS)")
    elif device and device.startswith("cuda"):
        import torch
        if not torch.cuda.is_available():
            raise RuntimeError("CUDA is not available")


def _mps_memory_mb() -> dict | None:
    try:
        import torch
        return {"allocated": round(torch.mps.current_allocated_memory() / 2**20, 1),
                "driver": round(torch.mps.driver_allocated_memory() / 2**20, 1)}
    except Exception:
        return None


def bench_one(factory, name: str, device: str | None, contexts, texts, takes_device: bool = True,
              sizes=SIZES, timed: int = 50, warmup: int = 5, seed: int = 0,
              max_seconds: float = 300.0) -> dict:
    """Load one picker and time it. Never raises: an error is recorded in the result."""
    res: dict = {"model": name, "device": device if takes_device else None,
                 "takes_device": takes_device, "ok": False,
                 "rss_mb": {"start": peak_rss_mb()}}
    try:
        if takes_device:
            check_device(device)
        sync = make_sync(device if takes_device else None)
        t0 = time.perf_counter()
        picker = factory(device)
        picker.load()
        sync()
        res["load_s"] = round(time.perf_counter() - t0, 3)
        res["picker_name"] = getattr(picker, "name", name)
        res["rss_mb"]["after_load"] = peak_rss_mb()
        res["sizes"] = time_picker(picker, contexts, texts, sizes, timed, warmup, sync, seed,
                                   max_seconds)
        try:
            res["info"] = json.loads(json.dumps(picker.info(), default=str))
        except Exception as e:
            res["info"] = {"info_error": f"{type(e).__name__}: {e}"}
        if device == "mps" and takes_device:
            res["mps_memory_mb"] = _mps_memory_mb()
        errors = [f"n={k}: {v['error']}" for k, v in res["sizes"].items() if "error" in v]
        res["ok"] = not errors
        if errors:
            res["error"] = "; ".join(errors)
    except BaseException as e:               # includes SystemExit from a picker; still record it
        if isinstance(e, KeyboardInterrupt):
            raise
        res["error"] = f"{type(e).__name__}: {e}"
        res["traceback"] = traceback.format_exc(limit=6)
    res["rss_mb"]["peak"] = peak_rss_mb()
    return res


# ------------------------------------------------------------------ one worker process per picker

def scrub_home(obj, home: str | None = None):
    """Replace the home folder (which holds the user name) with "~" in every string, so
    tracebacks in a failed model's result do not put the user name in the results file."""
    home = (home if home is not None else os.path.expanduser("~")).rstrip("/")
    if not home or home == "~":
        return obj
    if isinstance(obj, str):
        return obj.replace(home, "~")
    if isinstance(obj, dict):
        return {k: scrub_home(v, home) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [scrub_home(v, home) for v in obj]
    return obj


def load_set(set_dir: str):
    contexts = load_contexts(os.path.join(set_dir, "contexts.jsonl"))
    cmd_path = os.path.join(set_dir, "commands.jsonl")
    commands = load_commands(cmd_path) if os.path.exists(cmd_path) else []
    return contexts, commands


def worker_main(args) -> int:
    contexts, commands = load_set(args.set)
    try:
        factory, takes_device = registry_factory(args.model)
    except Exception as e:
        res = {"model": args.model, "device": args.device, "ok": False,
               "error": f"{type(e).__name__}: {e}", "traceback": traceback.format_exc(limit=6)}
    else:
        res = bench_one(factory, args.model, args.device, contexts, heard_texts(commands),
                        takes_device, tuple(args.sizes), args.timed, args.warmup, args.seed,
                        args.max_seconds)
    with open(args.worker_out, "w") as f:
        json.dump(res, f)
    return 0


def run_worker(model: str, device: str, args, runner=subprocess.run) -> dict:
    """Run one picker/device pair in a fresh Python process and read back its result."""
    fd, path = tempfile.mkstemp(prefix="fastcu-bench-", suffix=".json")
    os.close(fd)
    cmd = [sys.executable, "-m", "fastcu.mac.bench", "--worker", "--set", args.set,
           "--model", model, "--device", device, "--worker-out", path,
           "--timed", str(args.timed), "--warmup", str(args.warmup), "--seed", str(args.seed),
           "--max-seconds", str(args.max_seconds), "--sizes", *[str(s) for s in args.sizes]]
    env = dict(os.environ)
    if args.offline:
        env.update({"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"})
    t0 = time.perf_counter()
    try:
        r = runner(cmd, capture_output=True, text=True, timeout=args.worker_timeout, env=env)
        with open(path) as f:
            text = f.read()
        if text.strip():
            res = json.loads(text)
        else:
            tail = (r.stderr or "").strip().splitlines()[-8:]
            res = {"model": model, "device": device, "ok": False,
                   "error": f"worker exited with code {r.returncode} and no result",
                   "stderr_tail": tail}
    except subprocess.TimeoutExpired:
        res = {"model": model, "device": device, "ok": False,
               "error": f"worker timed out after {args.worker_timeout:.0f} s"}
    except Exception as e:
        res = {"model": model, "device": device, "ok": False, "error": f"{type(e).__name__}: {e}"}
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
    res["wall_s"] = round(time.perf_counter() - t0, 2)
    return res


def bench_models(args, contexts, commands, log=print) -> list[dict]:
    results = []
    for model in args.models:
        for i, device in enumerate(args.devices):
            if args.in_process:
                try:
                    factory, takes = registry_factory(model)
                    res = bench_one(factory, model, device, contexts, heard_texts(commands), takes,
                                    tuple(args.sizes), args.timed, args.warmup, args.seed,
                                    args.max_seconds)
                except Exception as e:
                    res = {"model": model, "device": device, "ok": False,
                           "error": f"{type(e).__name__}: {e}"}
                res["in_process"] = True       # memory figures then include earlier pickers
            else:
                res = run_worker(model, device, args)
            results.append(res)
            dev = res.get("device") or "-"
            if res.get("ok"):
                log(f"  {model} [{dev}] ok: load {res.get('load_s')} s, "
                    f"peak {res.get('rss_mb', {}).get('peak')} MB")
            else:
                log(f"  {model} [{dev}] FAILED: {res.get('error')}")
            if res.get("takes_device") is False:
                break                           # no device argument: one run says it all
    return results


# ------------------------------------------------------------------ non-model parts

def bench_prefilter(labels: list[str], texts: list[str], n_labels: int = 500, repeats: int = 100,
                    warmup: int = 5, clock=time.perf_counter) -> dict:
    """Fuzzy match of the heard text against n_labels candidate labels (top 10)."""
    try:
        from rapidfuzz import fuzz, process, utils
    except ImportError as e:
        return {"error": f"rapidfuzz is not installed: {e}"}
    uniq = list(dict.fromkeys(x for x in labels if x))
    if not uniq:
        return {"error": "no labels to match against"}
    pool = [uniq[i % len(uniq)] if i < len(uniq) else f"{uniq[i % len(uniq)]} {i // len(uniq) + 1}"
            for i in range(n_labels)]
    out: dict = {"n_labels": n_labels, "unique_labels": min(len(uniq), n_labels), "scorers": {}}
    for sname in ("WRatio", "token_set_ratio", "partial_ratio"):
        scorer = getattr(fuzz, sname)
        samples = []
        for i in range(warmup + repeats):
            q = texts[i % len(texts)]
            t0 = clock()
            process.extract(q, pool, scorer=scorer, processor=utils.default_process, limit=10)
            if i >= warmup:
                samples.append((clock() - t0) * 1000)
        out["scorers"][sname] = summarize(samples)
    return out


def bench_capture_parts(repeats: int = 10, delay: float = 0.0, tabs: bool = True) -> tuple[dict, list[str]]:
    """(timings of the capture parts, labels of one live capture for the prefilter).

    The labels are used in memory only and are not written anywhere.
    """
    if sys.platform != "darwin":
        return {"skipped": f"needs macOS (this is {sys.platform})"}, []
    from . import capture, permissions
    from .ax import MacReader, MacUnavailable
    try:
        reader = MacReader()
    except MacUnavailable as e:
        return {"error": str(e)}, []
    if not reader.trusted():
        reader.prompt_trust()
        return {"error": "Accessibility permission is missing",
                "help": permissions.accessibility_help()}, []
    if delay > 0:
        print(f"timing the capture parts in {delay:g} s: switch to the app to measure ...", flush=True)
        reader.pump(delay)
    opts = capture.Options(tabs=tabs, tab_timeout=10.0)
    try:
        raw = capture.time_parts(reader, repeats, opts)
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"}, []
    out = {"front_app": raw["front_app"], "repeats": repeats, "parts": {}}
    for name, part in raw["parts"].items():
        samples = part.pop("samples_ms", None)
        out["parts"][name] = {**(summarize(samples) if samples else {}), **part}
    out["ax_errors"] = reader.ax.error_summary()
    labels: list[str] = []
    try:
        cap = capture.capture_once(reader, capture.Options(tabs=False))
        labels = [c.text for c in cap.context.candidates]
        out["live_capture_counts"] = cap.sidecar["counts"]
    except Exception as e:
        out["live_capture_error"] = f"{type(e).__name__}: {e}"
    return out, labels


# ------------------------------------------------------------------ report

def format_table(result: dict) -> str:
    sizes = [str(s) for s in result["settings"]["sizes"]]
    lines = []
    m = result["machine"]
    lines.append(f"machine: {m.get('chip') or m.get('arch')}, {m.get('memory_gb')} GB, "
                 f"{m.get('system')} {m.get('macos') or ''}, python {m.get('python')}, "
                 f"torch {m.get('torch')}, MPS {'yes' if m.get('mps_available') else 'no'}"
                 + (f", power: {m['power_source']}" if m.get("power_source") else ""))
    if result["models"]:
        lines.append("per-decision latency, ms p50/p95, by number of candidates:")
        head = f"  {'model':24s} {'device':6s} {'load s':>7s} {'peak MB':>8s}"
        lines.append(head + "".join(f" {('n=' + s):>13s}" for s in sizes))
        for r in result["models"]:
            row = (f"  {r.get('model', '?')[:24]:24s} {(r.get('device') or '-'):6s} "
                   f"{_num(r.get('load_s'), '7.2f')} {_num((r.get('rss_mb') or {}).get('peak'), '8.0f')}")
            for s in sizes:
                c = (r.get("sizes") or {}).get(s) or {}
                cell = (f"{_short(c['p50_ms'])}/{_short(c['p95_ms'])}" if "p50_ms" in c
                        else ("error" if "error" in c else "-"))
                row += f" {cell:>13s}"
            lines.append(row)
            if not r.get("ok"):
                lines.append(f"      FAILED: {str(r.get('error'))[:200]}")
    cp = result.get("capture_parts") or {}
    if cp.get("parts"):
        lines.append(f"non-model parts, ms p50/p95 over {cp.get('repeats')} runs "
                     f"(front app: {cp.get('front_app')}):")
        for name, p in cp["parts"].items():
            if "p50_ms" in p:
                size = ", ".join(f"{k} {p[k]}" for k in ("apps", "nodes", "candidates", "tabs")
                                 if p.get(k) is not None)
                cut = f", cut short by {p['truncated']} limit" if p.get("truncated") else ""
                lines.append(f"  {name:14s} {_short(p['p50_ms']):>8s} / {_short(p['p95_ms']):<8s} ({size}{cut})")
            else:
                lines.append(f"  {name:14s} skipped: {p.get('skipped')}")
    elif cp:
        lines.append(f"non-model parts: {cp.get('skipped') or cp.get('error')}")
        if cp.get("help"):
            lines.append(cp["help"])
    pf = result.get("prefilter") or {}
    for sname, s in (pf.get("scorers") or {}).items():
        lines.append(f"  prefilter {sname:16s} {_short(s['p50_ms']):>8s} / {_short(s['p95_ms']):<8s} "
                     f"({pf['n_labels']} labels, {pf['unique_labels']} distinct, "
                     f"from {pf.get('label_source')})")
    if pf.get("error"):
        lines.append(f"  prefilter: {pf['error']}")
    return "\n".join(lines)


def _num(v, fmt: str) -> str:
    width = int(fmt.split(".")[0])
    return format(v, fmt) if isinstance(v, (int, float)) else " " * (width - 1) + "-"


def _short(v: float) -> str:
    return f"{v:.2f}" if v < 10 else (f"{v:.1f}" if v < 100 else f"{v:.0f}")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m fastcu.mac.bench", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--set", default="data/golden/draft",
                    help="golden-set folder (contexts.jsonl, commands.jsonl) to sample options from")
    ap.add_argument("--models", nargs="*", default=None, help="picker names (default: all registered)")
    ap.add_argument("--devices", nargs="+", default=["cpu", "mps"])
    ap.add_argument("--out", default="results/mac")
    ap.add_argument("--sizes", nargs="+", type=int, default=list(SIZES))
    ap.add_argument("--timed", type=int, default=50, help="timed calls per size (default 50)")
    ap.add_argument("--warmup", type=int, default=5, help="untimed calls per size first (default 5)")
    ap.add_argument("--repeats", type=int, default=10, help="repeats for the non-model parts")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--max-seconds", type=float, default=300.0,
                    help="safety valve: stop timing one size after this long")
    ap.add_argument("--worker-timeout", type=float, default=1800.0)
    ap.add_argument("--offline", action="store_true",
                    help="set HF_HUB_OFFLINE=1 for the pickers: no model downloads")
    ap.add_argument("--in-process", action="store_true",
                    help="run pickers in this process (debugging; memory figures then add up)")
    ap.add_argument("--skip-models", action="store_true")
    ap.add_argument("--skip-capture", action="store_true", help="skip the macOS capture timings")
    ap.add_argument("--no-tabs", action="store_true", help="do not time the browser tab fetch")
    ap.add_argument("--delay", type=float, default=0.0,
                    help="seconds to wait before timing the capture parts (to switch app)")
    ap.add_argument("--tag", default="")
    # internal: one picker/device pair in a child process
    ap.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--model", help=argparse.SUPPRESS)
    ap.add_argument("--device", help=argparse.SUPPRESS)
    ap.add_argument("--worker-out", help=argparse.SUPPRESS)
    return ap


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if args.worker:
        return worker_main(args)
    try:
        contexts, commands = load_set(args.set)
    except (OSError, ValueError) as e:
        print(f"cannot read the golden set in {args.set}: {e}", file=sys.stderr)
        return 1
    if args.models is None:
        from ..models import REGISTRY
        args.models = sorted(REGISTRY)
    started = datetime.now()
    result: dict = {
        "started_at": started.isoformat(timespec="seconds"), "tag": args.tag,
        "settings": {"set": args.set, "sizes": list(args.sizes), "timed": args.timed,
                     "warmup": args.warmup, "repeats": args.repeats, "seed": args.seed,
                     "devices": list(args.devices), "offline": bool(args.offline),
                     "isolation": "in-process" if args.in_process else "one process per picker and device",
                     "contexts_in_set": len(contexts),
                     "largest_context": max((len(c.candidates) for c in contexts.values()), default=0)},
        "machine": machine_facts(),
        "models": [], "capture_parts": {}, "prefilter": {},
    }
    texts = heard_texts(commands)

    labels: list[str] = []
    if args.skip_capture:
        result["capture_parts"] = {"skipped": "--skip-capture"}
    else:
        result["capture_parts"], labels = bench_capture_parts(args.repeats, args.delay,
                                                              tabs=not args.no_tabs)
    source = "a live capture" if len(labels) >= 50 else "the golden set"
    if source == "the golden set":
        labels = [c.text for ctx in contexts.values() for c in ctx.candidates]
    result["prefilter"] = bench_prefilter(labels, texts)
    result["prefilter"]["label_source"] = source

    if not args.skip_models:
        print(f"timing {len(args.models)} picker(s) on {', '.join(args.devices)} "
              f"({args.timed} timed calls per size) ...", flush=True)
        result["models"] = bench_models(args, contexts, commands)
    result["finished_at"] = datetime.now().isoformat(timespec="seconds")

    os.makedirs(args.out, exist_ok=True)
    stem = "bench-" + started.strftime("%Y%m%d-%H%M%S") + (f"-{args.tag}" if args.tag else "")
    path = os.path.join(args.out, stem + ".json")
    result = scrub_home(result)
    with open(path, "w") as f:
        json.dump(result, f, indent=1)
    print(format_table(result))
    print(f"written: {path}")
    failed = [r for r in result["models"] if not r.get("ok")]
    return 1 if failed and len(failed) == len(result["models"]) else 0


if __name__ == "__main__":
    sys.exit(main())
