"""StreamPicker: a streaming decision model over the whole screen (no shortlist).

Per screen (cached):   every candidate's rendered text -> encoder -> per-token vectors
                       (projected, normalised, <= max_option_tokens) + pooled vector, plus
                       learned kind / tier / belongs-to-front-app embeddings; the state line
                       (front app, window, focus) -> its own pooled vector.
Per word:              the pending step's words -> encoder (short text).
Head (new):            per candidate: MaxSim late interaction (mean over query tokens of the
                       best-matching option token), pooled cosine, FiLM-conditioned pooled
                       cosine and an elementwise query x option interaction, with the
                       candidate's side embeddings, through a small MLP; added to learned
                       multiples of MaxSim and cosine (so step 0 is a sensible zero-shot
                       matcher). Fixed answers (wait / hand off / none): an MLP over the
                       FiLM'd query vector, the state vector and the sorted top-k candidate
                       scores and their gaps. One softmax over everything.
Slots:                 start/end pointers over the query tokens, conditioned on the route's
                       pooled vector and the slot name's pooled vector.
See docs/streampicker.md for the design, deviations and ablation flags.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass

import torch
import torch.nn.functional as F
from torch import nn

from ..models.base import Picker
from ..schema import KINDS, SPECIALS, TIERS, Candidate, Context, Moment
from .data import View, char_to_token_span, slot_char_span
from .encoder import TextEncoder, count
from .families import Family, Output, Scored

NEG = -1e4


def _mlp(d_in: int, hidden: int, d_out: int, zero_last: bool) -> nn.Sequential:
    last = nn.Linear(hidden, d_out)
    if zero_last:
        nn.init.zeros_(last.weight)
        nn.init.zeros_(last.bias)
    return nn.Sequential(nn.Linear(d_in, hidden), nn.GELU(), nn.Linear(hidden, hidden), nn.GELU(), last)


@dataclass
class Bank:
    """Option side of one screen (or a subset of it), everything independent of the query."""
    ids: list[str]
    tok: torch.Tensor        # (N, L, p) normalised projected token vectors (0 where masked)
    tok_mask: torch.Tensor   # (N, L) bool: real, non-special tokens
    pool: torch.Tensor       # (N, H) raw pooled vectors (slot conditioning)
    pool_n: torch.Tensor     # (N, H) normalised pooled vectors
    side: torch.Tensor       # (N, d_side) kind / tier / front-app embeddings
    oint: torch.Tensor       # (N, p) option half of the query x option interaction

    def select(self, ids: list[str]) -> "Bank":
        if ids == self.ids:
            return self
        pos = {c: i for i, c in enumerate(self.ids)}
        missing = [c for c in ids if c not in pos]
        if missing:
            raise KeyError(f"candidates {missing[:3]} are not in the cached screen")
        idx = torch.tensor([pos[c] for c in ids], device=self.tok.device)
        return Bank(list(ids), self.tok[idx], self.tok_mask[idx], self.pool[idx], self.pool_n[idx],
                    self.side[idx], self.oint[idx])


@dataclass
class Query:
    h: torch.Tensor          # (B, Lq, H) token states
    pool: torch.Tensor       # (B, H)
    tok: torch.Tensor        # (B, Lq, p) normalised projected
    mask: torch.Tensor       # (B, Lq) real, non-special
    offsets: list            # per row: list of (start, end) char offsets
    special: list            # per row: list of 0/1


def state_text(ctx: Context) -> str:
    return ctx.line()


class StreamModel(nn.Module):
    def __init__(self, cfg: dict):
        super().__init__()
        self.cfg = cfg
        mc = cfg["model"]
        self.mc = mc
        self.encoder = TextEncoder(cfg["encoder"], cfg["seed"])
        H, p = self.encoder.hidden, mc["proj_dim"]
        self.late = bool(mc["late_interaction"])
        self.use_state = bool(mc["state_channel"])
        self.use_stats = bool(mc["score_stats"])
        self.k = int(mc["stats_k"])
        torch.manual_seed(cfg["seed"])
        self.tok_proj = nn.Linear(H, p)
        self.q_int = nn.Linear(H, p)
        self.o_int = nn.Linear(H, p)
        if self.use_state:
            self.film = nn.Linear(H, 2 * H)
            nn.init.zeros_(self.film.weight)
            nn.init.zeros_(self.film.bias)
        de, dt, df = mc["kind_dim"], mc["tier_dim"], mc["front_dim"]
        self.kind_emb = nn.Embedding(len(KINDS) + 1, de)
        self.tier_emb = nn.Embedding(len(TIERS) + 1, dt)
        self.front_emb = nn.Embedding(2, df)
        self.cand_mlp = _mlp(3 + p + de + dt + df, mc["mlp_hidden"], 1, zero_last=True)
        self.w_ms = nn.Parameter(torch.tensor(float(mc["init_scale"])))
        self.w_cos = nn.Parameter(torch.tensor(float(mc["init_scale"])))
        d_fix = H + (H if self.use_state else 0) + ((2 * self.k + 1) if self.use_stats else 0)
        self.fixed_mlp = _mlp(d_fix, mc["fixed_hidden"], len(SPECIALS), zero_last=False)
        self.slot_cond = nn.Linear(2 * H, H)
        self.slot_start = nn.Linear(H, H, bias=False)
        self.slot_end = nn.Linear(H, H, bias=False)

    # ------------------------------------------------------------ encoding
    def encode_texts(self, texts: list[str], max_len: int):
        h, pooled, batch = self.encoder.encode_texts(texts, max_len, self.cfg["encoder"]["option_chunk"])
        dev = h.device
        mask = batch["attention_mask"].to(dev).bool() & ~batch["special_tokens_mask"].to(dev).bool()
        return h, pooled, mask, batch

    def _tokvec(self, h: torch.Tensor, mask: torch.Tensor) -> torch.Tensor:
        return F.normalize(self.tok_proj(h), dim=-1) * mask.unsqueeze(-1)

    def side_ids(self, cands: list[Candidate], front_app: str) -> tuple[list[int], list[int], list[int]]:
        kind = [KINDS.index(c.kind) + 1 if c.kind in KINDS else 0 for c in cands]
        tier = [TIERS.index(c.tier) + 1 if c.tier in TIERS else 0 for c in cands]
        front = [int(bool(c.app) and c.app == front_app) for c in cands]
        return kind, tier, front

    def make_bank(self, cands: list[Candidate], front_app: str, h, pooled, mask) -> Bank:
        """Bank from already-encoded rows (one row per candidate, same order)."""
        dev = h.device
        k, t, f = self.side_ids(cands, front_app)
        side = torch.cat([self.kind_emb(torch.tensor(k, device=dev)),
                          self.tier_emb(torch.tensor(t, device=dev)),
                          self.front_emb(torch.tensor(f, device=dev))], -1)
        return Bank([c.id for c in cands], self._tokvec(h, mask), mask, pooled,
                    F.normalize(pooled, dim=-1), side, self.o_int(pooled))

    def encode_bank(self, cands: list[Candidate], front_app: str) -> Bank:
        h, pooled, mask, _ = self.encode_texts([c.render() for c in cands],
                                               self.cfg["encoder"]["max_option_tokens"])
        return self.make_bank(cands, front_app, h, pooled, mask)

    def encode_state(self, texts: list[str]) -> torch.Tensor | None:
        if not self.use_state:
            return None
        _, pooled, _, _ = self.encode_texts(texts, self.cfg["encoder"]["max_option_tokens"] * 2)
        return pooled

    def encode_query(self, texts: list[str]) -> Query:
        h, pooled, batch = self.encoder.encode_texts(texts, self.cfg["encoder"]["max_query_tokens"])
        # offsets need a second (cheap, CPU) tokenizer call; the encoder batch has none
        tb = self.encoder.tokenize(texts, self.cfg["encoder"]["max_query_tokens"], offsets=True)
        dev = h.device
        mask = batch["attention_mask"].to(dev).bool() & ~batch["special_tokens_mask"].to(dev).bool()
        return Query(h, pooled, self._tokvec(h, mask), mask, tb["offset_mapping"].tolist(),
                     tb["special_tokens_mask"].tolist())

    # ------------------------------------------------------------ scoring
    def condition(self, q: Query, state: torch.Tensor | None) -> torch.Tensor:
        if not self.use_state:
            return q.pool
        if state is None:
            raise ValueError("state channel is on but no state vector was given")
        gamma, beta = self.film(state).chunk(2, dim=-1)
        return q.pool * (1 + gamma) + beta

    def maxsim(self, q: Query, bank: Bank) -> torch.Tensor:
        """(B, N): for each query token the best option token (cosine), averaged over query tokens."""
        sim = torch.einsum("bqd,nld->bnql", q.tok, bank.tok)
        sim = sim.masked_fill(~bank.tok_mask[None, :, None, :], NEG).amax(-1)       # (B, N, Lq)
        qm = q.mask[:, None, :].to(sim.dtype)
        # an option with no real token (cannot happen with rendered labels) scores 0, not NEG
        sim = torch.where(bank.tok_mask.any(-1)[None, :, None], sim, torch.zeros_like(sim))
        return (sim * qm).sum(-1) / qm.sum(-1).clamp(min=1.0)

    def stats(self, cand: torch.Tensor) -> torch.Tensor:
        """Sorted top-k candidate scores, their k-1 gaps, logsumexp minus top-1, log N (detached)."""
        c = cand.detach().float()
        n = c.shape[1]
        top = c.topk(min(self.k, n), dim=1).values
        if top.shape[1] < self.k:
            top = torch.cat([top, top[:, -1:].expand(-1, self.k - top.shape[1])], 1)
        gaps = top[:, :-1] - top[:, 1:]
        lse = torch.logsumexp(c, 1, keepdim=True) - top[:, :1]
        logn = torch.full_like(lse, math.log(max(n, 1)))
        return torch.cat([top, gaps, lse, logn], 1).to(cand.dtype)

    def score(self, q: Query, bank: Bank, state: torch.Tensor | None) -> torch.Tensor:
        """(B, N + 3) logits: candidates in bank order, then wait, hand off, none."""
        B, N = q.pool.shape[0], len(bank.ids)
        qf = self.condition(q, state)
        qn = F.normalize(q.pool, dim=-1)
        cos_raw = qn @ bank.pool_n.T
        cos_film = F.normalize(qf, dim=-1) @ bank.pool_n.T
        ms = self.maxsim(q, bank) if self.late else torch.zeros_like(cos_raw)
        inter = self.q_int(qf)[:, None, :] * bank.oint[None, :, :]
        feats = torch.cat([ms[..., None], cos_raw[..., None], cos_film[..., None], inter,
                           bank.side[None].expand(B, N, -1)], -1)
        cand = self.cand_mlp(feats).squeeze(-1) + self.w_cos * cos_raw
        if self.late:
            cand = cand + self.w_ms * ms
        parts = [qf]
        if self.use_state:
            parts.append(state.expand(B, -1) if state.shape[0] == 1 else state)
        if self.use_stats:
            parts.append(self.stats(cand))
        fixed = self.fixed_mlp(torch.cat(parts, -1))
        return torch.cat([cand, fixed], 1)

    # ------------------------------------------------------------ slots
    def slot_logits(self, q: Query, rows: torch.Tensor, route_pool: torch.Tensor, name_pool: torch.Tensor):
        """Start / end logits (S, Lq) for S slot queries; rows index the query batch."""
        c = self.slot_cond(torch.cat([route_pool, name_pool], -1))
        h = q.h[rows]
        m = q.mask[rows]
        start = torch.einsum("slh,sh->sl", self.slot_start(h), c).masked_fill(~m, NEG)
        end = torch.einsum("slh,sh->sl", self.slot_end(h), c).masked_fill(~m, NEG)
        return start, end


def decode_span(start: torch.Tensor, end: torch.Tensor, max_span: int) -> tuple[int, int]:
    """argmax over s <= e < s + max_span of start[s] + end[e] (1-D tensors)."""
    L = start.shape[0]
    tot = start[:, None] + end[None, :]
    i = torch.arange(L, device=start.device)
    ok = (i[None, :] >= i[:, None]) & (i[None, :] < i[:, None] + max_span)
    flat = tot.masked_fill(~ok, -1e9).flatten().argmax().item()
    return divmod(flat, L)


def norm_slot(s: str) -> str:
    return " ".join(s.lower().split())


# ---------------------------------------------------------------- family

class StreamFamily(Family):
    name = "stream"
    DEFAULTS = {
        "proj_dim": 128,            # late-interaction token dim (ColBERT uses 128)
        "mlp_hidden": 256,
        "fixed_hidden": 512,
        "kind_dim": 16, "tier_dim": 8, "front_dim": 8,
        "stats_k": 8,
        "init_scale": 10.0,         # initial multiple of MaxSim and cosine in a candidate's logit
        "late_interaction": True,   # ablation: False = pooled only
        "state_channel": True,      # ablation: False = no state vector anywhere
        "score_stats": True,        # ablation: False = fixed-answer head without score statistics
        "slot_weight": 1.0,
        "slot_max_span": 16,
    }

    def build(self) -> StreamModel:
        return StreamModel(self.cfg)

    def encoder_params(self, model):
        return list(model.encoder.parameters())

    def forward(self, model: StreamModel, views: list[View], train: bool) -> Output:
        mc = model.mc
        max_opt = self.cfg["encoder"]["max_option_tokens"]
        # 1. every distinct option text, state line and slot name of the batch: one encoder pass
        texts: dict[str, int] = {}
        for v in views:
            for c in v.context.candidates:
                texts.setdefault(c.render(), len(texts))
        state_texts = list(dict.fromkeys(state_text(v.context) for v in views)) if model.use_state else []
        slot_names = sorted({n for v in views for m in v.moments if m.is_final
                             for n in m.step_gold.slots})
        h, pooled, mask, _ = model.encode_texts(list(texts), max_opt)
        st = model.encode_state(state_texts) if state_texts else None
        st_pos = {t: i for i, t in enumerate(state_texts)}
        name_pool = None
        if slot_names:
            _, name_pool, _, _ = model.encode_texts(slot_names, max_opt)
        # 2. queries of the whole batch: one encoder pass
        moments = [m for v in views for m in v.moments]
        q = model.encode_query([m.pending for m in moments])
        scored, slot_terms, row0 = [], [], 0
        for v in views:
            idx = torch.tensor([texts[c.render()] for c in v.context.candidates], device=h.device)
            bank = model.make_bank(v.context.candidates, v.context.front_app, h[idx], pooled[idx], mask[idx])
            B = len(v.moments)
            rows = torch.arange(row0, row0 + B, device=h.device)
            qv = Query(q.h[rows], q.pool[rows], q.tok[rows], q.mask[rows],
                       q.offsets[row0:row0 + B], q.special[row0:row0 + B])
            state = st[st_pos[state_text(v.context)]][None] if st is not None else None
            scored.append(Scored(model.score(qv, bank, state), v.option_ids, v.moments))
            # slot examples: last word of a step whose gold carries slots, conditioned on the gold route
            for b, m in enumerate(v.moments):
                if not (m.is_final and m.step_gold.slots):
                    continue
                route = next(c for c in m.step_gold.candidate_ids if c in bank.ids)
                r = bank.ids.index(route)
                for name, value in m.step_gold.slots.items():
                    cs = slot_char_span(m.pending, value)
                    span = char_to_token_span(qv.offsets[b], qv.special[b], *cs) if cs else None
                    if span is None:
                        continue
                    slot_terms.append((row0 + b, bank.pool[r], name_pool[slot_names.index(name)], span))
            row0 += B
        extra, logs = None, {}
        if slot_terms:
            rows = torch.tensor([t[0] for t in slot_terms], device=h.device)
            s_log, e_log = model.slot_logits(q, rows, torch.stack([t[1] for t in slot_terms]),
                                             torch.stack([t[2] for t in slot_terms]))
            gs = torch.tensor([t[3][0] for t in slot_terms], device=h.device)
            ge = torch.tensor([t[3][1] for t in slot_terms], device=h.device)
            sl = 0.5 * (F.cross_entropy(s_log.float(), gs) + F.cross_entropy(e_log.float(), ge))
            extra = mc["slot_weight"] * sl
            logs = {"slot_loss": float(sl.detach()), "n_slot": len(slot_terms)}
        return Output(scored, extra, logs)

    def make_picker(self, model, device, name):
        return StreamPickerAdapter(model, device, name)

    def dev_extra(self, model, picker, moments):
        return slot_exact_match(picker, moments)


# ---------------------------------------------------------------- harness adapter

class StreamPickerAdapter(Picker):
    """fastcu.models.base.Picker over a trained StreamModel.

    warm(contexts) encodes each screen once (options + state; the product would do this when
    a screen is captured) and records the time per screen. score(moment) then runs only the
    per-word work: encode the pending words, score against the cached screen. A shortlisted
    moment (evaluate --prefilter) is scored on its subset of the cached rows.
    """
    calibrated = False

    def __init__(self, model: StreamModel, device: str, name: str):
        self.model, self.device, self.name = model.eval(), device, name
        self._screens: dict[str, tuple[Bank, torch.Tensor | None]] = {}
        self.screen_ms: list[tuple[int, float]] = []
        self.lazy_screens = 0

    @torch.no_grad()
    def _encode_screen(self, ctx: Context):
        t0 = time.perf_counter()
        bank = self.model.encode_bank(ctx.candidates, ctx.front_app)
        st = self.model.encode_state([state_text(ctx)])
        if self.device.startswith("cuda"):
            torch.cuda.synchronize()
        self.screen_ms.append((len(ctx.candidates), (time.perf_counter() - t0) * 1000))
        self._screens[ctx.id] = (bank, st)

    def warm(self, contexts) -> None:
        for ctx in contexts:
            self._encode_screen(ctx)

    @torch.no_grad()
    def scores_tensor(self, moment: Moment) -> tuple[torch.Tensor, Query, Bank]:
        if moment.context.id not in self._screens:
            self.lazy_screens += 1          # reported in info(); evaluate.py always warms first
            self._encode_screen(moment.context)
        bank, st = self._screens[moment.context.id]
        bank = bank.select([c.id for c in moment.context.candidates])
        q = self.model.encode_query([moment.pending])
        return self.model.score(q, bank, st)[0], q, bank

    def score(self, moment: Moment) -> dict[str, float]:
        logits, _, bank = self.scores_tensor(moment)
        return dict(zip(bank.ids + list(SPECIALS), logits.float().tolist()))

    @torch.no_grad()
    def decode_slots(self, moment: Moment, route_id: str, q: Query | None = None,
                     bank: Bank | None = None, slot_names: list[str] | None = None) -> dict[str, str]:
        """Slot values for `route_id` read from the pending words (pointer head)."""
        if q is None or bank is None:
            _, q, bank = self.scores_tensor(moment)
        cand = {c.id: c for c in moment.context.candidates}[route_id]
        names = slot_names if slot_names is not None else list(cand.slots)
        if not names:
            return {}
        r = bank.ids.index(route_id)
        _, npool, _, _ = self.model.encode_texts(names, self.model.cfg["encoder"]["max_option_tokens"])
        rows = torch.zeros(len(names), dtype=torch.long, device=q.h.device)
        s, e = self.model.slot_logits(q, rows, bank.pool[r].expand(len(names), -1), npool)
        out = {}
        for i, n in enumerate(names):
            a, b = decode_span(s[i].float(), e[i].float(), self.model.mc["slot_max_span"])
            out[n] = moment.pending[q.offsets[0][a][0]:q.offsets[0][b][1]]
        return out

    def info(self) -> dict:
        ms = sorted(t for _, t in self.screen_ms)
        enc = count(self.model.encoder)
        tot = count(self.model)
        return {"family": "stream", "encoder": self.model.cfg["encoder"]["name"],
                "params_m": round(tot / 1e6, 2), "encoder_params_m": round(enc / 1e6, 2),
                "head_params_m": round((tot - enc) / 1e6, 2), "device": self.device,
                "per_decision": "query encoding + matching against the cached screen",
                "screen_encode_ms": {"n_screens": len(ms),
                                     "p50": round(ms[len(ms) // 2], 2) if ms else None,
                                     "mean": round(sum(ms) / len(ms), 2) if ms else None,
                                     "max": round(ms[-1], 2) if ms else None,
                                     "mean_candidates": round(sum(n for n, _ in self.screen_ms) /
                                                              len(ms), 1) if ms else None},
                "lazy_screen_encodes": self.lazy_screens,
                "ablation": {k: self.model.mc[k] for k in ("late_interaction", "state_channel", "score_stats")},
                "encoder_frozen": self.model.cfg["encoder"]["freeze"]}


def slot_exact_match(picker: StreamPickerAdapter, moments: list[Moment]) -> dict:
    """At the last word of steps whose gold carries slots.

    given_gold_route: every slot value read exactly (case and spacing ignored) when the
                      pointer is conditioned on the gold route (the head on its own).
    end_to_end:       the model's top option is a gold route AND every slot is exact.
    """
    rows = [m for m in moments if m.is_final and m.step_gold.slots]
    if not rows:
        return {"slot_n": 0, "slot_em_given_gold_route": None, "slot_em_end_to_end": None}
    ok_gold = ok_e2e = 0
    for m in rows:
        logits, q, bank = picker.scores_tensor(m)
        want = {k: norm_slot(v) for k, v in m.step_gold.slots.items()}
        route = next(c for c in m.step_gold.candidate_ids if c in bank.ids)
        got = picker.decode_slots(m, route, q, bank)
        ok_gold += all(norm_slot(got[k]) == v for k, v in want.items())
        opts = bank.ids + list(SPECIALS)
        top = opts[int(logits.argmax())]
        if top in m.step_gold.candidate_ids:
            got2 = picker.decode_slots(m, top, q, bank)
            ok_e2e += all(norm_slot(got2.get(k, "")) == v for k, v in want.items())
    n = len(rows)
    return {"slot_n": n, "slot_em_given_gold_route": round(ok_gold / n, 4),
            "slot_em_end_to_end": round(ok_e2e / n, 4)}
