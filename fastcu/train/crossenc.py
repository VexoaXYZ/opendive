"""Fine-tuned cross-encoder (default cross-encoder/ms-marco-MiniLM-L6-v2), listwise.

Each moment is scored over a shortlist of K candidates (fastcu.prefilter, default
hybrid:32) plus the three fixed answers as SPECIAL_TEXT passages, with the shared
multi-positive softmax over those K + 3 logits. The query is the pending words alone
("heard" style).

Training only: if the shortlist lost every gold candidate, the best-ranked gold candidate
replaces the K-th entry (gold forcing), so every training moment has its answer in the
list. Shortlists are computed once per run on the full screens (prepare()); candidate
dropout then thins the screen before the cut, so the cut varies across epochs.

Evaluation never forces gold: dev metrics in the trainer and `fastcu.evaluate --prefilter
hybrid:32` both run the model behind the real shortlist. The dev LOSS (used for checkpoint
selection by default) is computed on gold-forced shortlists, as in training, because the
loss is undefined when the answer is missing.
"""
from __future__ import annotations

import time

import torch
from torch import nn

from ..models.base import Picker
from ..schema import SPECIAL_TEXT, SPECIALS, Moment
from .. import prefilter as pf
from .data import View
from .encoder import count, load_backbone, model_inputs
from .families import Family, Output, Scored


class CrossEncoderModel(nn.Module):
    def __init__(self, cfg: dict):
        super().__init__()
        self.cfg = cfg
        enc = cfg["encoder"]
        self.tokenizer, self.model = load_backbone(enc["name"], enc["revision"], enc["tiny"],
                                                   cfg["seed"], seq_cls=True)
        if enc["gradient_checkpointing"]:
            self.model.gradient_checkpointing_enable()
        if enc["freeze"]:
            raise ValueError("crossenc: encoder.freeze makes no sense for a cross-encoder (nothing else trains)")
        self.max_len = enc["max_query_tokens"] + enc["max_option_tokens"]

    def pair_logits(self, queries: list[str], passages: list[str]) -> torch.Tensor:
        b = self.tokenizer(queries, passages, padding=True, truncation="only_second",
                           max_length=self.max_len, return_tensors="pt")
        dev = next(self.model.parameters()).device
        return self.model(**model_inputs(self.model, b, dev)).logits.squeeze(-1)


class CrossEncoderFamily(Family):
    name = "crossenc"
    DEFAULTS = {
        "shortlist": "hybrid:32",   # train-time shortlist (gold forced in)
        "eval_prefilter": "hybrid:32",   # dev metrics: behind the real shortlist, no forcing
    }
    COMMON_OVERRIDES = {
        "encoder": {"name": "cross-encoder/ms-marco-MiniLM-L6-v2",
                    "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a", "max_query_tokens": 32},
        "train": {"contexts_per_batch": 4, "moments_per_context": 2},
        "augment": {"state_drop_window_p": 0.0},     # the cross-encoder never reads the state line
    }

    def __init__(self, cfg):
        super().__init__(cfg)
        self.eval_prefilter = cfg["model"]["eval_prefilter"]
        parsed = pf.parse_spec(cfg["model"]["shortlist"])
        if parsed is None:
            raise ValueError("crossenc: model.shortlist must be NAME:K (the listwise loss needs a shortlist)")
        self.sl_name, self.k = parsed
        pf.parse_spec(self.eval_prefilter)
        self.ranked: dict[str, list[str]] = {}

    def build(self):
        return CrossEncoderModel(self.cfg)

    def encoder_params(self, model):
        # the classifier layer of a pretrained cross-encoder is pretrained too
        return list(model.model.parameters())

    def prepare(self, data, device) -> None:
        sl = pf.make_shortlister(self.sl_name, device="cpu" if device == "mps" else device)
        sl.load()
        t0 = time.perf_counter()
        for m in data.train_moments + data.dev_moments:
            self.ranked[m.id] = sl.rank(m.pending, m.heard, m.context)
        self.prepare_seconds = time.perf_counter() - t0

    def shortlist(self, m: Moment, view_ids: list[str]) -> list[str]:
        """Top K of the view's candidates by the precomputed ranking; gold forced in (training)."""
        if m.id not in self.ranked:
            raise KeyError(f"no shortlist for {m.id}; prepare() was not run on it")
        present = set(view_ids)
        ranked = [c for c in self.ranked[m.id] if c in present]
        top = ranked[: self.k]
        gold = [c for c in ranked if c in set(m.gold_ids)]
        if gold and not any(c in set(m.gold_ids) for c in top):
            top = top[:-1] + [gold[0]] if len(top) >= self.k else top + [gold[0]]
        keep = set(top)
        return [c for c in view_ids if c in keep]       # screen order, as reduce_moment does

    def forward(self, model: CrossEncoderModel, views: list[View], train: bool) -> Output:
        qs, ps, spans = [], [], []
        items = []
        for v in views:
            by_id = {c.id: c for c in v.context.candidates}
            view_ids = [c.id for c in v.context.candidates]
            for m in v.moments:
                ids = self.shortlist(m, view_ids) + list(SPECIALS)
                texts = [by_id[c].render() for c in ids[:-len(SPECIALS)]] + [SPECIAL_TEXT[s] for s in SPECIALS]
                spans.append((len(qs), len(qs) + len(ids)))
                qs += [m.pending] * len(ids)
                ps += texts
                items.append((ids, m))
        logits = model.pair_logits(qs, ps)
        out = [Scored(logits[a:b][None], ids, [m]) for (a, b), (ids, m) in zip(spans, items)]
        return Output(out, None, {"pairs": len(qs)})

    def make_picker(self, model, device, name):
        return CrossEncoderPickerAdapter(model, device, name)


class CrossEncoderPickerAdapter(Picker):
    """Scores every option of the (usually shortlisted) moment: (pending words, option text) pairs."""
    calibrated = False

    def __init__(self, model: CrossEncoderModel, device: str, name: str):
        self.model, self.device, self.name = model.eval(), device, name

    @torch.no_grad()
    def score(self, moment: Moment) -> dict[str, float]:
        ids = moment.option_ids()
        texts = [c.render() for c in moment.context.candidates] + [SPECIAL_TEXT[s] for s in SPECIALS]
        s = self.model.pair_logits([moment.pending] * len(ids), texts).float().tolist()
        return dict(zip(ids, s))

    def info(self) -> dict:
        return {"family": "crossenc", "encoder": self.model.cfg["encoder"]["name"],
                "params_m": round(count(self.model) / 1e6, 2), "device": self.device,
                "per_decision": "one (pending words, option) pair per option shown",
                "train_shortlist": self.model.cfg["model"]["shortlist"]}
