"""The session's trace log: one JSONL file per session, local only.

    live_traces/session-20261208-101500.jsonl      (the folder ignores itself: a .gitignore with *)

PRIVACY: a trace holds what was on the screen (every candidate label of every capture) and every
word typed or said. It never leaves the Mac and is never committed. What can be sent back is the
summary (`python -m fastcu.live --summarize FILE`): counts and timings, no text.

Events (field "event"): session (config), capture (the Context, front app, timings), word,
decision, fire (per action: deciding word, own fire or end signal, deciding word -> action start),
plan, confirm, result, stale (front app changed), stale_answer (a 2B answer dropped: too late),
typing (live text: phase start / update / commit / cancel / stop, the text typed so far, its executor
time and the step's last word -> typed ms), handoff, stop, end. `export` turns a trace into a golden-
format set (contexts.jsonl + commands.jsonl) to label by hand and add to the tests.
"""
from __future__ import annotations

import json
import os
import time
from collections import Counter, defaultdict
from dataclasses import asdict
from datetime import datetime

DEFAULT_DIR = "live_traces"
SELF_IGNORE = "# private: screen text and what was said; never commit, never upload\n*\n"


class Trace:
    def __init__(self, folder: str | None = DEFAULT_DIR, now: datetime | None = None):
        self.t0 = time.monotonic()
        self.path = None
        if folder:
            os.makedirs(folder, exist_ok=True)
            gi = os.path.join(folder, ".gitignore")
            if not os.path.exists(gi):
                with open(gi, "w") as f:
                    f.write(SELF_IGNORE)
            self.path = os.path.join(folder, f"session-{(now or datetime.now()):%Y%m%d-%H%M%S}.jsonl")
        self.events: list[dict] = []

    def log(self, event: str, **data) -> dict:
        rec = {"t": round(time.monotonic() - self.t0, 4), "event": event, **data}
        self.events.append(rec)
        if self.path:
            with open(self.path, "a") as f:
                f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
        return rec


def decision_record(d) -> dict:
    """What a trace keeps of a policy Decision (the rows only by their deciding numbers)."""
    s = d.small or {}
    b = d.big or {}
    extra = {}
    if d.gate is not None:                       # the whenbig policy
        from .policy_whenbig import margins
        extra = {"gate": d.gate, "own": d.own, "asked": d.asked, **margins(s, d.big)}
    return {**extra, "answer": d.answer, "who": d.who, "terminal": d.terminal, "late": d.late, "step": d.step,
            "word_index": d.word_index, "pending": d.pending, "context_id": d.context_id,
            "end_known": d.end_known, "tier": d.tier, "confirm": d.confirm, "big_called": d.big_called,
            "carry": d.carry, "ms": d.ms,
            "small": {"choice": s.get("choice"), "best_cand": s.get("best_cand"),
                      "best_cand_score": s.get("best_cand_score"), "fixed": s.get("fixed")},
            "big": {"best_cand": b.get("best_cand"), "best_cand_score": b.get("best_cand_score"),
                    "fixed": b.get("fixed")} if d.big else None}


def context_record(ctx) -> dict:
    return asdict(ctx)


def read(path: str) -> list[dict]:
    with open(path) as f:
        return [json.loads(l) for l in f if l.strip()]


def _pct(xs: list[float]) -> dict:
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return {"n": 0}
    return {"n": len(xs), "p50": round(xs[len(xs) // 2], 1), "p95": round(xs[max(len(xs) // 2, int(0.95 * (len(xs) - 1)))], 1),
            "max": round(xs[-1], 1)}


def summarize(events: list[dict]) -> dict:
    """Numbers only (safe to send back): no words, no labels, no app names except the kinds."""
    c = Counter(e["event"] for e in events)
    who = Counter(e["who"] for e in events if e["event"] == "decision")
    late = Counter(e.get("late") for e in events if e["event"] == "decision" and e.get("late"))
    status = Counter((e.get("kind"), e.get("status")) for e in events if e["event"] == "result")
    fallbacks = sum(1 for e in events if e["event"] == "result" and e.get("fallback"))
    conf = Counter(("yes" if e.get("answer") else "no") for e in events if e["event"] == "confirm")
    t = defaultdict(list)
    for e in events:
        if e["event"] == "capture":
            for k in ("capture_total", "menu_walk", "element_walk", "apps_scan", "convert", "encode"):
                if e.get("timings_ms", {}).get(k) is not None:
                    t["capture." + k].append(e["timings_ms"][k])
        elif e["event"] == "decision":
            for k, v in (e.get("ms") or {}).items():
                t[k].append(v)
        elif e["event"] == "result":
            t["action"].append(e.get("ms"))
        elif e["event"] == "plan" and e.get("slots_ms") is not None:
            t["slots_fill"].append(e["slots_ms"])
        elif e["event"] == "word" and e.get("ms") is not None:
            t["word_total"].append(e["ms"])
    sess = next((e for e in events if e["event"] == "session"), {})
    return {"config": {k: sess.get(k) for k in ("dry_run", "device", "small_device", "merged", "wait_offset",
                                                 "big", "allow_apps_n", "policy", "eagerness", "gate", "theta",
                                                 "tau", "big_mode", "live_text", "text_connective", "text_start",
                                                 "handoff_mode", "handoff_provider")},
            "typing": typing(events),
            "agent": agent(events),
            "earliness": earliness(events),
            "commands": c["end"], "words": c["word"], "captures": c["capture"], "decisions": c["decision"],
            "who": dict(who), "late": dict(late), "stops": c["stop"], "stale": c["stale"], "handoffs": c["handoff"],
            "results": {f"{k}:{s}": n for (k, s), n in sorted(status.items(), key=str)},
            "coordinate_fallbacks": fallbacks, "confirmations": dict(conf),
            "slot_sources": dict(Counter(e["slots_source"] for e in events
                                         if e["event"] == "plan" and e.get("slots_source"))),
            "ms": {k: _pct(v) for k, v in sorted(t.items())}}


def agent(events: list[dict]) -> dict:
    """The online hand-off (numbers only, never the plan or the screen): runs by how they ended, model calls,
    actions by verdict, tokens (input includes the cache reads and writes)."""
    ends = [e for e in events if e["event"] == "agent" and e.get("phase") == "end"]
    tok = {k: sum(int(e.get(k) or 0) for e in ends)
           for k in ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")}
    return {"runs": len(ends), "status": dict(Counter(e.get("status") for e in ends)),
            "calls": sum(int(e.get("calls") or 0) for e in ends),
            "actions": dict(Counter(e.get("status") for e in events if e["event"] == "agent_result")),
            "online_handoffs": sum(1 for e in events if e["event"] == "handoff" and e.get("route") == "online"),
            "tokens": tok}


def earliness(events: list[dict]) -> dict:
    """How early the session acted (numbers only): actions fired on their own (mid-sentence, no end
    signal) vs at an end signal (connective / end of speech), words late (words the person had already
    said after the deciding word when the action started), deciding word -> action start (ms), the whenbig gate
    and 2B traffic, and 2B answers dropped as stale."""
    fires = [e for e in events if e["event"] == "fire"]
    own = [e for e in fires if e.get("own")]
    dec = [e for e in events if e["event"] == "decision"]
    words_after = [e.get("words_after", 0) for e in fires]
    return {"actions": len(fires), "own": len(own),
            "own_share": round(len(own) / len(fires), 3) if fires else None,
            "at_end_signal": dict(Counter(e.get("end_signal") for e in fires if not e.get("own"))),
            "words_late": {"mean": round(sum(words_after) / len(words_after), 2) if words_after else None,
                           "dist": dict(sorted(Counter(words_after).items()))},
            "word_to_action_ms": {"own": _pct([e.get("word_to_action_ms") for e in own]),
                                  "end_signal": _pct([e.get("word_to_action_ms") for e in fires if not e.get("own")])},
            "gate_open": sum(1 for e in dec if e.get("gate") and not e.get("late")),
            "big_calls": sum(1 for e in dec if (e.get("ms") or {}).get("big") is not None),
            "stale_answers_dropped": sum(1 for e in events if e["event"] == "stale_answer")}


def typing(events: list[dict]) -> dict:
    """Live text (numbers only): typing runs by how they ended, by mode, and the update timings."""
    ev = [e for e in events if e["event"] == "typing"]
    ups = [e for e in ev if e.get("phase") == "update"]
    return {"phases": dict(Counter(e.get("phase") for e in ev)),
            "modes": dict(Counter(e.get("mode") for e in ev if e.get("phase") == "start")),
            "commits_done": sum(1 for e in ev if e.get("phase") == "commit" and e.get("status") in ("done", "dry_run")),
            "failed": sum(1 for e in ev if e.get("status") == "failed"),
            "update_ms": _pct([e.get("ms") for e in ups]),
            "word_to_typing_ms": _pct([e.get("word_to_typing_ms") for e in ups])}


def export(events: list[dict], out_dir: str) -> tuple[int, int]:
    """A golden-format set from a trace: every screen as a context, every command as a command
    whose steps are the live steps, gold = what the system answered, tagged "unreviewed" (label by
    hand before use). Returns (contexts, commands)."""
    from ..schema import Command, Gold, Step, dump_jsonl, Context, Candidate
    ctxs, cmds, steps, words = {}, [], [], []
    n = 0
    for e in events:
        if e["event"] == "capture":
            c = e["context"]
            ctxs[c["id"]] = Context(**{**c, "candidates": [Candidate(**x) for x in c["candidates"]]})
        elif e["event"] == "decision" and e["terminal"]:
            a = e["answer"]
            g = Gold("handoff") if a == "@handoff" else Gold("none") if a == "@none" else Gold("candidate", [a])
            steps.append(Step(text=e["pending"], context_id=e["context_id"], gold=g, tags=["unreviewed"]))
        elif e["event"] == "word":
            words.append(e["word"])
        elif e["event"] == "end":
            if steps:
                n += 1
                cmds.append(Command(id=f"live-{n:03d}", utterance=" ".join(words), steps=steps,
                                    source="live-trace", tags=["unreviewed"]))
            steps, words = [], []
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, ".gitignore"), "w") as f:
        f.write(SELF_IGNORE)
    dump_jsonl(os.path.join(out_dir, "contexts.jsonl"), list(ctxs.values()))
    dump_jsonl(os.path.join(out_dir, "commands.jsonl"), cmds)
    return len(ctxs), len(cmds)
