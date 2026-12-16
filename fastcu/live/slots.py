"""Free-text slots of route candidates ("search for X", "type X", "play X"): a plain word rule.

Neither shipped model fills slots (the bi-encoder and the d1-2b only pick the route), so the live
runtime needs something. This is the simplest honest thing: the slot value is the words after the
LAST trigger word near the start of the step (minus fillers and a trailing "on spotify" / "for me"
style tail). It was written by looking at data/train/pilot-v1 only; `python -m fastcu.live.slots`
reports exact match on a set (evaluation only). The session always prints the value before acting,
and anything typed into Terminal asks first.

Learned filler (results/slots-v1; the default `runs/slots-v2/final`: results/typing-data-v1):
`fill_route(cand, pending, filler)` uses a fastcu.slots span model
when one is given (a checkpoint folder or a loaded Filler; `load_learned` returns None when the folder
has no checkpoint) and falls back to this word rule otherwise. It always says which was used
("learned" or "heuristic"); the session prints the values and the source before acting.
"""
from __future__ import annotations

import argparse
import os
import re

LEAD = ("um", "uh", "hey", "okay", "ok", "so", "and", "then", "next", "please", "can", "could", "would",
        "you", "i", "want", "to", "just", "go", "ahead")
# trigger words, per slot name; the value starts after the last one found in the first words
TRIGGERS = {
    "query": ("search", "find", "look", "up", "for", "play", "hear", "listen", "to", "about", "mention",
              "mentions", "mentioning", "called", "titled", "named", "open", "note", "notes", "web",
              "internet", "google", "locate", "check", "files", "file", "access", "any", "entries", "that"),
    "text": ("type", "input", "enter", "write", "saying", "says", "that", "with", "text", "down", "words",
             "phrase", "note", "memo", "entry", "jot"),
    "url": ("open", "go", "to", "visit", "website", "the", "check", "out", "pull", "up"),
    "command": ("run", "execute", "type", "command"),
    "path": ("to", "folder", "open", "go", "the", "my"),
    "recipient": ("text", "message", "to", "tell"),
}
TAILS = ("on spotify", "in spotify", "on the internet", "on the web", "online", "via google", "on google",
         "for me", "please", "in notes", "in my notes", "in finder", "on my mac", "in obsidian")
WINDOW = 6          # triggers count only among the first words of the step


def _strip_tail(words: list[str]) -> list[str]:
    changed = True
    while changed and words:
        changed = False
        text = " ".join(words)
        for t in TAILS:
            if text.endswith(" " + t) and len(words) > len(t.split()):
                words = words[:-len(t.split())]
                changed = True
    return words


def fill(slot: str, pending: str) -> str:
    """The value of one slot from the step's words ("" when nothing is left)."""
    words = pending.lower().split()
    while words and words[0] in LEAD:
        words = words[1:]
    trig = TRIGGERS.get(slot, TRIGGERS["query"])
    cut = 0
    for i, w in enumerate(words[:min(WINDOW, len(words) - 1)]):     # leave at least one word
        if w in trig:
            cut = i + 1
    rest = words[cut:] or words
    return " ".join(_strip_tail(rest))


def fill_all(slots: list[str], pending: str) -> dict[str, str]:
    """Every slot of a route. Two-slot routes (recipient + text) are not split: say so."""
    if len(slots) > 1:
        return {s: "" for s in slots}
    return {s: fill(s, pending) for s in slots}


# the default learned filler (since 2026-12-14; slots-v1 before: `--slots runs/slots-v1/final`); fetched and checked
# by fastcu/live/weights.py (pairs.py SLOT_FILLERS / DEFAULT_SLOTS), docs/live.md "Model pairs"
DEFAULT_LEARNED = "runs/slots-v2/final"
_LOADED: dict = {}


def load_learned(path: str | None):
    """The learned filler of a checkpoint folder (cached), or None when `path` is empty, "none" or has
    no checkpoint (meta.json + encoder/ + head.pt)."""
    if not path or path == "none":
        return None
    if not all(os.path.exists(os.path.join(path, f)) for f in ("meta.json", "encoder", "head.pt")):
        return None
    if path not in _LOADED:
        from ..slots.model import load
        _LOADED[path] = load(path)
    return _LOADED[path]


def fill_route(cand, pending: str, filler=None) -> tuple[dict[str, str], str]:
    """(slot values, "learned" | "heuristic") for a route candidate. `filler`: a Filler, a checkpoint
    folder, or None (heuristic)."""
    if isinstance(filler, str):
        filler = load_learned(filler)
    if filler is not None and cand.slots:
        values = filler.fill(cand, pending, list(cand.slots))
        if dictation(cand) and values.get("text"):
            words, v = pending.split(), values["text"].split()
            at = next((i for i in range(len(words) - len(v) + 1) if words[i:i + len(v)] == v), None)
            if at is not None and keep_article(words, at) != at:
                values = {"text": " ".join(words[at - 1:at + len(v)])}
        return values, "learned"
    return fill_all(list(cand.slots), pending), "heuristic"


TEXT_ARTICLES = frozenset(("the", "a", "an"))
DICTATION = ("route:type", "route:notes.new_note", "route:textedit.new_document")   # the text is typed word for word


def dictation(cand) -> bool:
    """A route whose one slot is text to type as said (a calendar event's "text" is a title: not one)."""
    return list(cand.slots) == ["text"] and (cand.id in DICTATION or cand.id.rsplit("-", 1)[0] in DICTATION)


def keep_article(words: list[str], start: int) -> int:
    """Dictated text is verbatim: an article right before the filler's first text word belongs to the text.
    ("type the quick brown fox" lost its "the" on the Mac, 2026-12-15: the filler learned from search queries,
    where the article stays outside. The guard changes no value on any dev or evaluation set: runs/NOTES-ui.md.)"""
    return start - 1 if start >= 1 and str(words[start - 1]).lower().strip(".,!?") in TEXT_ARTICLES else start


def norm(v: str) -> str:
    return re.sub(r"\s+", " ", v.strip().lower())


def exact_match(set_dir: str) -> dict:
    from ..schema import load_commands
    n = ok = 0
    misses = []
    for c in load_commands(os.path.join(set_dir, "commands.jsonl")):
        for s in c.steps:
            if s.gold.type != "candidate" or not s.gold.slots:
                continue
            got = fill_all(list(s.gold.slots), s.text)
            n += 1
            hit = all(norm(got[k]) == norm(v) for k, v in s.gold.slots.items())
            ok += hit
            if not hit and len(misses) < 15:
                misses.append({"text": s.text, "gold": s.gold.slots, "got": got})
    return {"set": set_dir, "slot_steps": n, "exact": ok, "rate": round(ok / n, 3) if n else None, "misses": misses}


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--set", default="data/train/pilot-v1")
    a = ap.parse_args(argv)
    import json
    print(json.dumps(exact_match(a.set), indent=1))


if __name__ == "__main__":
    main()
