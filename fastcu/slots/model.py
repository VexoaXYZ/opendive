"""SpanFiller: MiniLM-L6 (22M) + a start/end head over the words of the step.

Input, one row per (step, slot name):  segment A = the route's rendered label and the slot name
("Action: Send message [Messages] <recipient, text> (iMessage or SMS) | slot: recipient"),
segment B = the step's whitespace words. A word's start logit is read at its first sub-token,
its end logit at its last. The value is the best word span (start <= end, at most MAX_WORDS
words), returned in the step's own spelling. Multi-slot routes are rows of one batch.

`with_route=False` drops the route label (segment A is only "slot: <name>"): the ablation that
asks whether the filler needs to know the picked route.
"""
from __future__ import annotations

import json
import os

import torch
import torch.nn as nn

from ..schema import Candidate

BASE = "sentence-transformers/all-MiniLM-L6-v2"
MAX_WORDS = 40          # longest span considered (words)
MAX_TOKENS = 128
NEG = -1e4


def seg_a(cand: Candidate | None, slot: str, with_route: bool = True) -> str:
    if with_route and cand is not None:
        return f"{cand.render()} | slot: {slot}"
    return f"slot: {slot}"


class SpanFiller(nn.Module):
    def __init__(self, encoder, with_route: bool = True):
        super().__init__()
        self.enc = encoder
        self.head = nn.Linear(encoder.config.hidden_size, 2)
        self.with_route = with_route

    def forward(self, input_ids, attention_mask, token_type_ids=None):
        h = self.enc(input_ids=input_ids, attention_mask=attention_mask,
                     token_type_ids=token_type_ids).last_hidden_state
        return self.head(h)                       # (B, L, 2): start, end


def encode(tok, rows: list[tuple[str, list[str]]], max_tokens: int = MAX_TOKENS):
    """rows: (segment A text, step words). Returns the batch and, per row, the token index of
    each word's first and last sub-token (words cut by truncation are dropped)."""
    a = [r[0].split() for r in rows]
    b = [r[1] for r in rows]
    enc = tok(a, b, is_split_into_words=True, truncation=True, max_length=max_tokens,
              padding=True, return_tensors="pt")
    firsts, lasts = [], []
    for i in range(len(rows)):
        seq, wid = enc.sequence_ids(i), enc.word_ids(i)
        f, l = {}, {}
        for t, (s, w) in enumerate(zip(seq, wid)):
            if s == 1 and w is not None:
                f.setdefault(w, t)
                l[w] = t
        n = len(b[i])
        firsts.append([f.get(w, -1) for w in range(n)])
        lasts.append([l.get(w, -1) for w in range(n)])
    return enc, firsts, lasts


def word_logits(logits: torch.Tensor, firsts, lasts) -> tuple[list[torch.Tensor], list[torch.Tensor]]:
    """Per row: start logits (n_words,) at first sub-tokens, end logits at last sub-tokens."""
    st, en = [], []
    for i, (f, l) in enumerate(zip(firsts, lasts)):
        fi = torch.tensor([x if x >= 0 else 0 for x in f], dtype=torch.long)
        li = torch.tensor([x if x >= 0 else 0 for x in l], dtype=torch.long)
        ok = torch.tensor([x >= 0 for x in f])
        st.append(logits[i, fi, 0].masked_fill(~ok, NEG))
        en.append(logits[i, li, 1].masked_fill(~ok, NEG))
    return st, en


def span_scores(s: torch.Tensor, e: torch.Tensor, max_words: int = MAX_WORDS) -> torch.Tensor:
    """(n, n) score of every span [i, j]; -inf where j < i or the span is too long."""
    n = s.shape[0]
    m = s[:, None] + e[None, :]
    i = torch.arange(n)
    ok = (i[None, :] >= i[:, None]) & (i[None, :] - i[:, None] < max_words)
    return m.masked_fill(~ok, float("-inf"))


def best_span(s: torch.Tensor, e: torch.Tensor, max_words: int = MAX_WORDS) -> tuple[int, int, float]:
    m = span_scores(s, e, max_words)
    n = m.shape[0]
    k = int(torch.argmax(m))
    return k // n, k % n, float(m.view(-1)[k])


def best_disjoint(mats: list[torch.Tensor], top: int = 20) -> list[tuple[int, int]]:
    """One span per slot, no two overlapping, best total score (top-`top` spans of each slot are
    searched; two slots at most are searched jointly, more fall back to each slot's best)."""
    def tops(m):
        n = m.shape[0]
        v, k = torch.topk(m.view(-1), min(top, int(torch.isfinite(m).sum())))
        return [(int(x) // n, int(x) % n, float(y)) for x, y in zip(k, v)]
    if len(mats) != 2:
        return [best_span_from(m) for m in mats]
    best, arg = float("-inf"), None
    for a0, a1, sa in tops(mats[0]):
        for b0, b1, sb in tops(mats[1]):
            if (a1 < b0 or b1 < a0) and sa + sb > best:
                best, arg = sa + sb, [(a0, a1), (b0, b1)]
    return arg or [best_span_from(m) for m in mats]


def best_span_from(m: torch.Tensor) -> tuple[int, int]:
    n = m.shape[0]
    k = int(torch.argmax(m))
    return k // n, k % n


class Filler:
    """Inference wrapper: fill(cand, text) -> {slot: value}."""

    def __init__(self, model: SpanFiller, tok, meta: dict | None = None):
        self.model = model.eval()
        self.tok = tok
        self.meta = meta or {}

    @torch.inference_mode()
    def fill(self, cand: Candidate | None, text: str, slots: list[str] | None = None) -> dict[str, str]:
        names = list(slots if slots is not None else (cand.slots if cand else []))
        words = text.split()
        if not names or not words:
            return {n: "" for n in names}
        rows = [(seg_a(cand, n, self.model.with_route), words) for n in names]
        enc, f, l = encode(self.tok, rows)
        out = self.model(**{k: v for k, v in enc.items() if k in ("input_ids", "attention_mask", "token_type_ids")})
        st, en = word_logits(out, f, l)
        spans = best_disjoint([span_scores(s.float(), e.float()) for s, e in zip(st, en)])
        return {n: " ".join(words[a:b + 1]) for n, (a, b) in zip(names, spans)}

    @torch.inference_mode()
    def word_scores(self, cand: Candidate | None, text: str, slot: str) -> tuple[list[float], list[float]]:
        """The start and end score of every word of `text` for one slot (for the start-pointer view)."""
        words = text.split()
        if not words:
            return [], []
        enc, f, l = encode(self.tok, [(seg_a(cand, slot, self.model.with_route), words)])
        out = self.model(**{k: v for k, v in enc.items() if k in ("input_ids", "attention_mask", "token_type_ids")})
        st, en = word_logits(out, f, l)
        return [float(x) for x in st[0]], [float(x) for x in en[0]]


def start_pointer_span(start: list[float], end: list[float], frozen: int | None = None,
                       max_words: int = MAX_WORDS) -> tuple[int, int]:
    """The start-pointer view of one slot (results/typing-data-v1): the start is the best start word (or `frozen`,
    a start chosen earlier and kept), the end the best end word at or after it. Same model, other decoding."""
    n = len(start)
    s = frozen if frozen is not None and frozen < n else max(range(n), key=lambda i: start[i])
    e = max(range(s, min(n, s + max_words)), key=lambda j: end[j])
    return s, e


def save(model: SpanFiller, tok, path: str, meta: dict) -> None:
    os.makedirs(path, exist_ok=True)
    model.enc.save_pretrained(os.path.join(path, "encoder"))
    tok.save_pretrained(os.path.join(path, "encoder"))
    torch.save(model.head.state_dict(), os.path.join(path, "head.pt"))
    with open(os.path.join(path, "meta.json"), "w") as f:
        json.dump({**meta, "with_route": model.with_route, "max_words": MAX_WORDS}, f, indent=1)


def load(path: str, threads: int | None = None) -> Filler:
    from transformers import AutoModel, AutoTokenizer
    if threads:
        torch.set_num_threads(threads)
    with open(os.path.join(path, "meta.json")) as f:
        meta = json.load(f)
    enc = AutoModel.from_pretrained(os.path.join(path, "encoder"))
    m = SpanFiller(enc, with_route=meta.get("with_route", True))
    m.head.load_state_dict(torch.load(os.path.join(path, "head.pt"), map_location="cpu"))
    return Filler(m, AutoTokenizer.from_pretrained(os.path.join(path, "encoder")), meta)


def new(base: str = BASE, with_route: bool = True, tiny: bool = False):
    """A fresh SpanFiller and its tokenizer. tiny=True: a random 2-layer encoder (tests)."""
    from transformers import AutoConfig, AutoModel, AutoTokenizer
    tok = AutoTokenizer.from_pretrained(base)
    if tiny:
        cfg = AutoConfig.from_pretrained(base, hidden_size=32, num_hidden_layers=2, num_attention_heads=2,
                                         intermediate_size=64)
        enc = AutoModel.from_config(cfg)
    else:
        enc = AutoModel.from_pretrained(base)
    return SpanFiller(enc, with_route), tok
