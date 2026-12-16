"""The app-name fast path: "open spotify" opens Spotify at the word "spotify", with no model call.

The one rule in the system, kept because of what it buys (owner, 2026-12-08: "If I say open spotify
and... it should open spotify immediately. This is crucial"):

  * the words heard for the step are exactly  [lead words] <open verb> <app name>, or
    [lead words] <open verb> [the|my] <app name> app, where <app name> is the text of an app candidate
    on the current screen list ("open the music" alone does not fire: after an article more is coming,
    "app" or "folder");
  * then that candidate is the answer NOW: 0 ms, the same on every eagerness setting, and it does not
    depend on how sure the 2B is on a screen it has not seen (Mac dry run 2026-12-08: the 2B's act
    margin for "open spotify" was 4.02, under the balanced bar of 4.25, and 2.85 for "open finder"
    with Finder in front; each 2B call also took 0.4-0.5 s).

Opening an app is look tier (nothing is changed), and if the person goes on ("open spotify settings")
the app they named is open and the rest is decided as the next step on its screen.

Measured (labels as they are, the verb list written before looking): right at every step it fires
on, 27 of 27 on the pilot-v2 dev split and 38 of 38 on real-v1 (results/whenfast-v1/README.md).
Everything else is decided by the models (fastcu.whenbig).
"""
from __future__ import annotations

import re
from typing import Iterable

VERBS: tuple[tuple[str, ...], ...] = tuple(tuple(v.split()) for v in (
    "open", "open up", "launch", "start", "start up", "switch to", "switch over to", "go to", "jump to",
    "bring up", "pull up", "fire up", "show", "show me"))
LEAD_WORDS = frozenset(("and", "then", "now", "next", "please", "ok", "okay", "hey", "um", "uh", "so", "also",
                        "can", "could", "would", "you"))
ARTICLES = frozenset(("the", "my"))
WHO = "rule:app"


def _norm(text: str) -> list[str]:
    return re.sub(r"[^a-z0-9 ]", " ", text.lower()).split()


def app_hit(candidates: Iterable, words: Iterable[str], aliases: dict | None = None) -> str | None:
    """The id of the app candidate these heard words name with an open verb, else None.
    aliases (fastcu.skills, from the owner's memory file; None in every offline evaluation): a name the
    owner uses, as a tuple of words -> the app's name. "open my browser" / "open the browser" / "open
    browser" then open that app at the alias: the owner defined it, so nothing more is coming."""
    ws = _norm(" ".join(words))
    i = 0
    while i < len(ws) and ws[i] in LEAD_WORDS:
        i += 1
    ws = ws[i:]
    rests = [ws[len(v):] for v in VERBS if tuple(ws[:len(v)]) == v and len(ws) > len(v)]
    if not rests:
        return None
    names = {}
    for c in candidates:
        if c.kind == "app":
            names.setdefault(tuple(_norm(c.text)), c.id)
    for rest in rests if aliases else ():
        r = tuple(rest[1:] if rest[0] in ARTICLES and len(rest) > 1 else rest)
        target = tuple(_norm(aliases.get(r, "")))
        if not target:
            continue
        if target in names:
            return names[target]
        part = [cid for n, cid in names.items()                 # "chrome" for "Google Chrome": if only one fits
                if any(n[i:i + len(target)] == target for i in range(len(n) - len(target) + 1))]
        if len(part) == 1:
            return part[0]
    for rest in rests:
        if tuple(rest) in names:                        # "open spotify"
            return names[tuple(rest)]
        if rest[-1] == "app":                           # "open the spotify app": the article says more is coming
            r = rest[1:-1] if rest[0] in ARTICLES else rest[:-1]
            if tuple(r) in names:
                return names[tuple(r)]
    return None


WHO_HEARD = "rule:app-heard"


def app_heard(candidates: Iterable, words: Iterable[str]) -> tuple[str, str] | None:
    """(app candidate id, how) when the words after an open verb are an app's name AS A RECOGNISER WRITES IT:
    "cap cut" for CapCut, "text edit" for TextEdit (how "letters": the same letters, spaces aside), "ark" for
    Arc, "automata" for Automator (how "near": one letter off in a name of five letters or more; how "sound":
    the same consonant sounds, three or more). Only when exactly one installed app fits, only without an
    article ("open the ..." has more coming), and not while the words are the start of a longer app name.
    The policy opens a "letters" match at once and the two looser ones only when the step ends there. Live voice only (the caller turns it on with the owner's memory);
    `app_hit` is asked first and every offline evaluation uses `app_hit` alone."""
    from . import memory as M
    ws = _norm(" ".join(words))
    i = 0
    while i < len(ws) and ws[i] in LEAD_WORDS:
        i += 1
    ws = ws[i:]
    rests = [ws[len(v):] for v in VERBS if tuple(ws[:len(v)]) == v and len(ws) > len(v)]
    names = {}
    for c in candidates:
        if c.kind == "app":
            names.setdefault(" ".join(_norm(c.text)), c.id)
            if "." in c.text.strip("."):                   # "zoom.us" is called "zoom"
                names.setdefault(" ".join(_norm(c.text.split(".")[0])), c.id)
    for rest in rests:
        if rest[-1] == "app" and len(rest) > 1:
            rest = rest[1:-1] if rest[0] in ARTICLES else rest[:-1]
        if not rest:
            continue
        said = " ".join(rest)
        sq = said.replace(" ", "")
        hits = {cid for n, cid in names.items() if n.replace(" ", "") == sq}
        if len(hits) == 1:
            return hits.pop(), "letters"                   # also "a side" for Aside
        if hits or rest[0] in ARTICLES or rest[0] in ("a", "an"):
            continue
        if any(n.replace(" ", "").startswith(sq) for n in names):
            continue                                       # "system", "text": the start of a longer app name
        for how, fits in (("near", lambda n: len(sq) >= 5 and M._near(n.replace(" ", ""), sq)),
                          ("sound", lambda n: len(M._sound(said)) >= 3 and M._sound(n) == M._sound(said))):
            hits = [cid for n, cid in names.items() if fits(n)]
            if len(hits) == 1:
                return hits[0], how
            if hits:
                break
    return None


def moments(commands, contexts) -> dict[str, str]:
    """moment id -> app candidate id, for every moment of these commands where the rule fires
    (the step's words heard so far, on the step's screen): the offline twin of the live check."""
    from .schema import expand
    out = {}
    for c in commands:
        for m in expand(c, contexts):
            hit = app_hit(m.context.candidates, m.pending.split())
            if hit is not None:
                out[m.id] = hit
    return out
