"""Shortlist stage: cut a context's 100+ candidates down to the K most likely ones.

The product does this before the picker runs, so the picker reads about 32 options
instead of 130. Every shortlister ranks a context's candidates against the words heard
so far and keeps the top K. The three fixed answers (wait, hand off, none) are always
kept: they are not candidates, the picker always sees them.

A shortlister only ever sees what the product would see at that instant: the words of
the pending step, everything heard so far, and the context. It is never given the
Moment itself, so it cannot read the gold answer.

  fuzzy    character-level fuzzy match of the heard words against each candidate label.
  embed    cosine similarity of sentence embeddings (all-MiniLM-L6-v2), labels cached
           per context as the product would.
  hybrid   reciprocal-rank fusion of fuzzy and embed (score 1/(60 + rank) from each,
           summed; the standard constant from Cormack et al. 2009), plus two cheap
           signals that use only the heard words and the context:
             * an app whose full name is said as whole words ("open spotify") is pinned
               to the top;
           A third, optional signal (front_app_list: the front app's own candidates as an
           extra, weaker ranked list in the fusion) is implemented but OFF: on the draft
           set it lowered recall at K=16 and K=32 (0.974 -> 0.965 at K=32, last word),
           because most commands that target the front app already name its items.
  bienc@PATH  a trained bi-encoder checkpoint (fastcu.train, family bienc; PATH is a run
           folder, whose best/ is used, or a checkpoint folder) ranks the full screen by
           its candidate scores; spec "bienc@runs/pv1-bienc-fw3:32". It reads the pending
           words alone, as it was trained (results/pilot-v1-cascade/README.md).

  python -m fastcu.prefilter --set data/golden/draft --out results/bakeoff-cpu/shortlist.md
"""
from __future__ import annotations

import argparse
import dataclasses
import os
import re
import statistics
import time
from typing import Sequence

from .schema import Context, Moment, SPECIALS, load_commands, load_contexts, expand

METHODS = ("fuzzy", "embed", "hybrid")
RRF_K = 60.0

_LEAD = re.compile(r"^((please|can|could|would|will|you|go|ahead|and|then|now|hey|ok|okay|um|uh|"
                   r"so|i|want|to|like|just|for|me)\s+)*")
_NON_WORD = re.compile(r"[^a-z0-9]+")


def _norm(s: str) -> str:
    return _NON_WORD.sub(" ", s.lower()).strip()


def strip_lead(pending: str) -> str:
    """Drop leading politeness and filler words ("could you go ahead and ...")."""
    q = _norm(pending)
    out = _LEAD.sub("", q).strip()
    return out or q


class Shortlister:
    """Ranks every candidate of a context, best first. Subclasses implement `rank`."""
    name = "shortlister"

    def load(self) -> None:
        pass

    def scores(self, pending: str, heard: str, context: Context) -> list[float]:
        raise NotImplementedError

    def rank(self, pending: str, heard: str, context: Context) -> list[str]:
        s = self.scores(pending, heard, context)
        order = sorted(range(len(s)), key=lambda i: (-s[i], i))   # ties: list order
        return [context.candidates[i].id for i in order]


class FuzzyShortlister(Shortlister):
    """max(token-set ratio vs "label app", partial ratio vs label); rapidfuzz, 0..100."""
    name = "fuzzy"

    def __init__(self):
        self._targets: dict[str, list[tuple[str, str]]] = {}

    def _t(self, context: Context) -> list[tuple[str, str]]:
        key = context.id + f"#{len(context.candidates)}"
        if key not in self._targets:
            self._targets[key] = [(_norm(f"{c.text} {c.app}"), _norm(c.text))
                                  for c in context.candidates]
        return self._targets[key]

    def scores(self, pending: str, heard: str, context: Context) -> list[float]:
        from rapidfuzz import fuzz
        q = strip_lead(pending)
        out = []
        for full, label in self._t(context):
            s = fuzz.token_set_ratio(q, full)
            if len(label) >= 3:
                s = max(s, fuzz.partial_ratio(q, label))
            out.append(float(s))
        return out


class EmbedShortlister(Shortlister):
    """Cosine similarity between the pending words and each candidate's rendered line."""
    name = "embed"

    def __init__(self, repo: str = "sentence-transformers/all-MiniLM-L6-v2", device: str = "cpu"):
        from .models._common import resolve_device
        self.repo, self.device = repo, resolve_device(device)
        self._ctx: dict[tuple, object] = {}
        self.model = None

    def load(self) -> None:
        if self.model is None:
            from sentence_transformers import SentenceTransformer
            self.model = SentenceTransformer(self.repo, device=self.device)

    def scores(self, pending: str, heard: str, context: Context) -> list[float]:
        self.load()
        texts = tuple(c.render() for c in context.candidates)
        key = (context.id, hash(texts))
        if key not in self._ctx:
            self._ctx[key] = self.model.encode(list(texts), normalize_embeddings=True,
                                               convert_to_tensor=True)
        q = self.model.encode([strip_lead(pending)], normalize_embeddings=True,
                              convert_to_tensor=True)
        return (q @ self._ctx[key].T)[0].tolist()


def _ranks(scores: Sequence[float]) -> list[int]:
    """1-based rank of each item (ties share the best rank)."""
    order = sorted(range(len(scores)), key=lambda i: -scores[i])
    r = [0] * len(scores)
    prev, cur = None, 0
    for pos, i in enumerate(order, 1):
        if scores[i] != prev:
            cur, prev = pos, scores[i]
        r[i] = cur
    return r


def app_name_hits(pending: str, context: Context) -> list[bool]:
    """True for app candidates whose whole name is said as whole words."""
    q = f" {_norm(pending)} "
    out = []
    for c in context.candidates:
        name = _norm(c.text)
        out.append(c.kind == "app" and len(name) >= 3 and f" {name} " in q)
    return out


class HybridShortlister(Shortlister):
    name = "hybrid"

    def __init__(self, fuzzy: FuzzyShortlister | None = None, embed: EmbedShortlister | None = None,
                 pin_app_names: bool = True, front_app_list: bool = False, front_weight: float = 0.5):
        self.fuzzy = fuzzy or FuzzyShortlister()
        self.embed = embed or EmbedShortlister()
        self.pin_app_names, self.front_app_list, self.front_weight = (
            pin_app_names, front_app_list, front_weight)

    def load(self) -> None:
        self.embed.load()

    def scores(self, pending: str, heard: str, context: Context) -> list[float]:
        rf = _ranks(self.fuzzy.scores(pending, heard, context))
        re_ = _ranks(self.embed.scores(pending, heard, context))
        fused = [1 / (RRF_K + a) + 1 / (RRF_K + b) for a, b in zip(rf, re_)]
        if self.front_app_list:
            front = [i for i, c in enumerate(context.candidates) if c.app == context.front_app]
            front.sort(key=lambda i: -fused[i])
            for r, i in enumerate(front, 1):
                fused[i] += self.front_weight / (RRF_K + r)
        if self.pin_app_names:
            for i, hit in enumerate(app_name_hits(pending, context)):
                if hit:
                    fused[i] += 1.0
        return fused


class TrainedBiencShortlister(Shortlister):
    """A trained bi-encoder (fastcu.train family bienc) as the shortlister.

    Scores every candidate of the screen exactly as the bienc picker does (pending words
    embedded, dot product with the cached option vectors), and ranks by that. The fixed
    answers are not part of the ranking (they are always kept). Loading goes through the
    same checkpoint code as the picker (fastcu.train.checkpoint.build_from + make_picker);
    a calibrated folder (<run>/cal) is refused: the wait offset touches only the fixed
    answers, so it would make no difference to the ranking and the name would mislead.
    """
    FAMILY = "bienc"

    def __init__(self, path: str, device: str = "cpu"):
        self.path, self.device = path, device
        self.name = f"{self.FAMILY}@{path}"
        self.picker = None

    def load(self) -> None:
        if self.picker is not None:
            return
        from .models._common import resolve_device
        from .train.checkpoint import build_from
        from .train.pickers import label
        if os.path.exists(os.path.join(self.path, "calibration.json")):
            raise ValueError(f"{self.path}: use the run folder or its best/ checkpoint, not a calibrated folder")
        device = resolve_device(self.device)
        fam, model, cfg, _meta = build_from(self.path, device)
        if cfg["family"] != self.FAMILY:
            raise ValueError(f"{self.path} holds a {cfg['family']!r} checkpoint, not {self.FAMILY!r}")
        self.picker = fam.make_picker(model, device, "shortlist-" + label(self.FAMILY, self.path))

    def scores(self, pending: str, heard: str, context: Context) -> list[float]:
        self.load()
        s = self.picker.score(_ScreenProbe(context, pending))
        return [s[c.id] for c in context.candidates]


@dataclasses.dataclass
class _ScreenProbe:
    """What a bienc picker reads from a Moment (screen and pending words), and nothing else:
    the shortlister never holds the Moment, so it cannot see the gold answer."""
    context: Context
    pending: str

    def option_ids(self) -> list[str]:
        return [c.id for c in self.context.candidates]


TRAINED_PREFIX = TrainedBiencShortlister.FAMILY + "@"


def make_shortlister(name: str, device: str = "cpu") -> Shortlister:
    if name.startswith(TRAINED_PREFIX):
        return TrainedBiencShortlister(name[len(TRAINED_PREFIX):], device=device)
    if name == "fuzzy":
        return FuzzyShortlister()
    if name == "embed":
        return EmbedShortlister(device=device)
    if name == "hybrid":
        return HybridShortlister(embed=EmbedShortlister(device=device))
    raise ValueError(f"unknown shortlister {name!r}; use one of {METHODS}")


def parse_spec(spec: str | None) -> tuple[str, int] | None:
    """'hybrid:32' -> ('hybrid', 32); 'bienc@runs/x:32' -> ('bienc@runs/x', 32).
    None, '' or 'none' -> None (full list)."""
    if not spec or spec.lower() == "none":
        return None
    if spec.startswith(TRAINED_PREFIX):
        name, _, k = spec.rpartition(":")
        if len(name) <= len(TRAINED_PREFIX) or not k.isdigit() or int(k) < 1:
            raise ValueError(f"a trained shortlist is {TRAINED_PREFIX}PATH:K with K >= 1, got {spec!r}")
        return name, int(k)
    name, _, k = spec.partition(":")
    if name not in METHODS or not k.isdigit() or int(k) < 1:
        raise ValueError(f"--prefilter must be NAME:K with NAME in {METHODS} and K >= 1, got {spec!r}")
    return name, int(k)


def reduce_moment(moment: Moment, keep_ids: Sequence[str]) -> Moment:
    """The same Moment with only the kept candidates, in the context's original order.

    Original order (not shortlist order) so a list-reading picker gets no hint from
    position. Ids, gold and everything else are unchanged; a gold id that was cut simply
    cannot be chosen.
    """
    keep = set(keep_ids)
    ctx = dataclasses.replace(moment.context,
                              candidates=[c for c in moment.context.candidates if c.id in keep])
    return dataclasses.replace(moment, context=ctx)


@dataclasses.dataclass
class Shortlisted:
    moment: Moment          # reduced moment the picker sees
    ranked: list[str]       # every candidate id, best first
    seconds: float


def apply(shortlister: Shortlister, moment: Moment, k: int) -> Shortlisted:
    t0 = time.perf_counter()
    ranked = shortlister.rank(moment.pending, moment.heard, moment.context)
    dt = time.perf_counter() - t0
    return Shortlisted(reduce_moment(moment, ranked[:k]), ranked, dt)


def gold_candidates(moment: Moment) -> list[str]:
    return [g for g in moment.gold_ids if g not in SPECIALS]


def has_gold(ranked: Sequence[str], gold: Sequence[str], k: int) -> bool:
    top = set(ranked[:k])
    return any(g in top for g in gold)


# ---------------------------------------------------------------- recall table

def recall_table(moments: list[Moment], rankings: dict[str, list[list[str]]],
                 ks: Sequence[int]) -> dict:
    """rankings[method][i] is the ranking for moments[i]. Returns nested recall numbers."""
    fin = [i for i, m in enumerate(moments) if m.is_final and gold_candidates(m)]
    act = [i for i, m in enumerate(moments) if gold_candidates(m)]
    out = {"n_final": len(fin), "n_actionable": len(act), "methods": {}}
    for meth, rk in rankings.items():
        row = {}
        for k in ks:
            row[str(k)] = {
                "final": round(sum(has_gold(rk[i], gold_candidates(moments[i]), k) for i in fin) / len(fin), 4)
                if fin else None,
                "actionable": round(sum(has_gold(rk[i], gold_candidates(moments[i]), k) for i in act) / len(act), 4)
                if act else None,
            }
        out["methods"][meth] = row
    return out


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description="Shortlist recall of fuzzy / embed / hybrid")
    ap.add_argument("--set", required=True)
    ap.add_argument("--methods", nargs="+", default=list(METHODS), choices=METHODS)
    ap.add_argument("--ks", nargs="+", type=int, default=[8, 16, 32, 64])
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--out", default="", help="write a markdown table here (and .json next to it)")
    args = ap.parse_args(argv)
    import json
    contexts = load_contexts(os.path.join(args.set, "contexts.jsonl"))
    commands = load_commands(os.path.join(args.set, "commands.jsonl"))
    moments = [m for c in commands for m in expand(c, contexts)]
    rankings, lat = {}, {}
    shared_embed = EmbedShortlister(device=args.device)
    for meth in args.methods:
        sl = {"fuzzy": FuzzyShortlister, "embed": lambda: shared_embed,
              "hybrid": lambda: HybridShortlister(embed=shared_embed)}[meth]()
        sl.load()
        if moments:
            sl.rank(moments[0].pending, moments[0].heard, moments[0].context)   # warm-up
        rk, secs = [], []
        for m in moments:
            t0 = time.perf_counter()
            rk.append(sl.rank(m.pending, m.heard, m.context))
            secs.append(time.perf_counter() - t0)
        rankings[meth] = rk
        secs.sort()
        lat[meth] = {"p50_ms": round(secs[len(secs) // 2] * 1000, 2),
                     "p95_ms": round(secs[int(0.95 * (len(secs) - 1))] * 1000, 2)}
    tab = recall_table(moments, rankings, args.ks)
    tab["latency"] = lat
    tab["set"] = args.set
    tab["set_mtime"] = {f: time.strftime("%Y-%m-%d %H:%M:%S %Z", time.localtime(
        os.path.getmtime(os.path.join(args.set, f)))) for f in ("contexts.jsonl", "commands.jsonl")}
    n_cands = [len(m.context.candidates) for m in moments]
    lines = [
        "# Shortlist recall",
        "",
        f"Set `{args.set}` (files modified {tab['set_mtime']['commands.jsonl']} / "
        f"{tab['set_mtime']['contexts.jsonl']}): {len(moments)} decision moments, "
        f"{statistics.median(n_cands):.0f} candidates per context (median).",
        "",
        "Recall = share of moments where at least one right candidate survives the cut to K.",
        f"*Last word*: the last word of each step whose answer is a candidate (n = {tab['n_final']}).",
        f"*All acting moments*: every instant at which some candidate is an acceptable answer "
        f"(n = {tab['n_actionable']}; the last word plus the few earlier words where acting is already right).",
        "",
        "| Method | " + " | ".join(f"K={k} last word" for k in args.ks) + " | "
        + " | ".join(f"K={k} all acting" for k in args.ks) + " | p50 ms | p95 ms |",
        "|---|" + "---|" * (2 * len(args.ks) + 2),
    ]
    for meth in args.methods:
        r = tab["methods"][meth]
        lines.append(f"| {meth} | " + " | ".join(f"{r[str(k)]['final']:.3f}" for k in args.ks) + " | "
                     + " | ".join(f"{r[str(k)]['actionable']:.3f}" for k in args.ks)
                     + f" | {lat[meth]['p50_ms']} | {lat[meth]['p95_ms']} |")
    lines += ["", "Latency is per decision on this machine (embedding of the heard words; candidate "
              "labels are embedded once per context and cached, as the product would). "
              "The hybrid reuses the same embedder, so its time includes the embed and fuzzy passes.",
              "", "The shortlist methods were designed while looking at this same draft set, so these "
              "recall figures are slightly optimistic for unseen contexts."]
    md = "\n".join(lines) + "\n"
    print(md)
    if args.out:
        os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
        with open(args.out, "w") as f:
            f.write(md)
        with open(os.path.splitext(args.out)[0] + ".json", "w") as f:
            json.dump(tab, f, indent=2)


if __name__ == "__main__":
    main()
