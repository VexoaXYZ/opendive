"""Known names while Earlybird decodes: a bonus for the next token of a name the owner's Mac knows.

Earlybird decodes greedily, one token at a time. A name it never saw in training ("siobhan") loses, token by
token, to ordinary words that sound alike ("shiv on"). Here the names OpenDive knows (people and sites in the
owner's memory, installed apps) are turned into token sequences, and while decoding:

  * every token that CONTINUES a name whose first tokens are already written gets `bonus` (log-probability);
  * a token that STARTS a name gets `first`, which is 0: the model has to write a name's first token on its
    own. (With a start bonus of 2 the first tokens of 349 spellings won everywhere: "write" became "ride",
    "take a screenshot" became "faker screenshod"; results/names-probe-v1/README.md.)
  * names the tokenizer writes as ONE token are left alone: the model knows that word already, and a bonus
    on a common word ("notes", "home") would only make it appear where it was not said.

Nothing is forced: a name token still has to be close to the best token to win. The probabilities reported
with each word are the model's own (not raised by the bonus), so a word that only won through the bonus
counts as unsure and the commit rule waits for it to hold. Off unless names are given (every offline
evaluation of the recogniser is unchanged). Measured in results/names-probe-v1/README.md.
"""
from __future__ import annotations

import math

BONUS, FIRST = 4.0, 0.0


class NameBias:
    def __init__(self, tokenizer, names, bonus: float = BONUS, first: float = FIRST):
        self.bonus, self.first = float(bonus), float(first)
        self.next: dict[tuple, set] = {}          # the tokens written so far of a name -> the tokens that go on
        self.starts: set[int] = set()
        self.names: list[str] = []
        self.longest = 0
        seen = set()
        for name in names:
            name = " ".join(str(name).split())
            if not name:
                continue
            for form in {name, name.lower(), name.title(), name.capitalize()}:
                ids = tuple(tokenizer.encode(form, add_special_tokens=False))
                if len(ids) < 2 or ids in seen:
                    continue
                seen.add(ids)
                self.names.append(form)
                self.starts.add(ids[0])
                self.longest = max(self.longest, len(ids))
                for i in range(1, len(ids)):
                    self.next.setdefault(ids[:i], set()).add(ids[i])

    def __bool__(self) -> bool:
        return bool(self.next)

    def adds(self, toks) -> dict[int, float]:
        """token -> bonus, for the next token after `toks`."""
        out = {t: self.first for t in self.starts} if self.first else {}
        for n in range(1, min(len(toks), self.longest - 1) + 1):
            for t in self.next.get(tuple(toks[-n:]), ()):
                out[t] = self.bonus
        return out

    def pick(self, row, toks) -> int:
        """The best next token of a log-probability row, with the bonuses."""
        t = int(row.argmax())
        best = float(row[t])
        for cand, b in self.adds(toks).items():
            v = float(row[cand]) + b
            if v > best:
                t, best = cand, v
        return t


def install(stream, bias: NameBias) -> None:
    """Make an Earlybird Stream decode with the bonuses (its own greedy loop, with `bias.pick` for argmax)."""
    import torch.nn.functional as F

    def decode(cross, max_new):
        s = stream
        prev = s.hyp
        cache = [None] * len(s.dec.layers)
        logp = F.log_softmax(s._dec([s.bos] + prev, 0, cache, cross), dim=-1)
        keep = 0
        while keep < len(prev) and keep < max_new and bias.pick(logp[keep], prev[:keep]) == prev[keep]:
            keep += 1
        toks = prev[:keep]
        probs = [math.exp(logp[i, t]) for i, t in enumerate(toks)]
        cache = [(k[:, :, : keep + 1], v[:, :, : keep + 1]) for k, v in cache]
        row = logp[keep]
        while len(toks) < max_new:
            t = bias.pick(row, toks)
            if t == s.eos:
                break
            toks.append(t)
            probs.append(math.exp(row[t]))
            if len(toks) >= max_new:
                break
            row = F.log_softmax(s._dec([t], len(toks), cache, cross)[-1], dim=-1)
        s.hyp, s.probs = toks, probs
        s.guess_toks, s.guess_probs = [], []
        if s.n_guess and len(toks) < max_new:
            s._guess(cache, cross, len(toks) + 1)
    stream._decode = decode
