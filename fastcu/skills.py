"""Rules that use OpenDive's memory (fastcu.memory): a known site, a mail draft, an app by the name you
call it. Like the app-name fast path (fastcu.fastpath) they are answered with no model call, and they
are off entirely unless a memory is in use (`use`): every offline evaluation runs without them.

  "open my browser"                 the app-name fast path with the names from the memory's [apps] table;
                                    "browser" without an entry there is this Mac's default browser
  "go to gmail"                     the "Open website" route on a site the memory or its built-in list
                                    knows, AT the site's name (like an app at its name)
  "write a draft to siobhan"         the same route on Gmail's compose address with To filled in, AT the
                                    name when the memory has that person's email. It is a DRAFT: nothing
                                    here presses Send, and no rule or route in fastcu does.
  "open the downloads folder"       from any app (the Finder route is only offered with Finder in front): a
                                    folder of the home folder by its name, AT the word "folder"
  an unknown person, an address spoken out, "the" / "my" before a site, a name that is the start of a
  longer known one: decided only when the end of the step is known (more words could follow)

No new candidate is added to any screen: both rules answer with the "Open website" route that every screen
already has, and the plan (fastcu.live.hands) takes the address from here instead of from the slot filler.
While the words heard could still become a draft command ("write a", "write a draft to") the models are
not allowed to act on their own or to start typing (`holding`).
"""
from __future__ import annotations

import os
import re
import urllib.parse
from dataclasses import dataclass

from . import memory as M
from .fastpath import ARTICLES, LEAD_WORDS

WHO = "rule:skill"                   # answered at the deciding word
WHO_END = "rule:skill-end"           # answered when the end of the step was known
WEB_OPEN = "route:web.open"
SITE_VERBS = tuple(tuple(v.split()) for v in (
    "go to", "open", "open up", "pull up", "bring up", "show", "show me", "switch to", "jump to",
    "navigate to", "visit", "head to", "take me to", "launch"))
DRAFT_VERBS = frozenset(("write", "draft", "compose", "start", "create", "begin", "prepare"))
DRAFT_ADJ = frozenset(("new", "quick", "short", "blank"))
MAIL_WORDS = frozenset(("draft", "email", "mail", "gmail", "message"))
MAIL_NEEDS = frozenset(("draft", "email", "mail", "gmail"))      # "a message to sam" alone is iMessage's
HEARD_VERBS = {"right": "write", "rite": "write", "wright": "write", "ride": "write", "righter": "write"}
HEARD_NOUNS = {"draught": "draft", "drafts": "draft", "draughts": "draft"}
BROWSER_ALIASES = ("browser", "web browser")
GMAIL = "https://mail.google.com/mail/"

_MEM: M.Memory | None = None
_BROWSER: str | None = None          # this Mac's default browser (the app's name), when it could be read


def use(memory: M.Memory | None, default_browser: str | None = None) -> None:
    """Turn the rules on with this memory (None: off)."""
    global _MEM, _BROWSER
    _MEM, _BROWSER = memory, default_browser


def active() -> M.Memory | None:
    return _MEM


_ON_CHANGE: list = []


def on_change(fn) -> None:
    """Call `fn()` whenever the memory changed ("remember ...", "forget ..."): the recogniser re-reads the names."""
    _ON_CHANGE.append(fn)


def changed() -> None:
    for fn in list(_ON_CHANGE):
        try:
            fn()
        except Exception:
            pass


def known_names(apps=()) -> list[str]:
    """The names this Mac knows, for the recogniser (fastcu.live.namebias): the people of the memory (whole
    names and first names), its sites and app names, the built-in sites, and the installed apps given."""
    names: list[str] = []
    if _MEM is not None:
        for p in _MEM.people:
            names += [p, p.split()[0]]
        names += list(_MEM.names)
        names += list(_MEM.sites) + list(_MEM.apps) + list(_MEM.apps.values())
        names += list(M.SITES)
    names += [str(a) for a in apps]
    seen, out = set(), []
    for n in names:
        k = " ".join(n.split()).casefold()
        if k and k not in seen:
            seen.add(k)
            out.append(" ".join(n.split()))
    return out


def aliases() -> dict | None:
    """Spoken name (a tuple of words) -> app name, for fastcu.fastpath.app_hit. None when off."""
    if _MEM is None:
        return None
    out = {tuple(k.split()): v for k, v in _MEM.apps.items()}
    if _BROWSER:
        for a in BROWSER_ALIASES:
            out.setdefault(tuple(a.split()), _BROWSER)
    return out


def browser() -> str | None:
    """The browser to open addresses in when the memory names one (else the Mac's default: plain `open`)."""
    return _MEM.apps.get("browser") if _MEM is not None else None


@dataclass
class Skill:
    kind: str                        # "site" | "draft" | "folder"
    ready: bool                      # may be answered now (False: only once the end of the step is known)
    url: str = ""
    value: str = ""                  # what the address stands for: "gmail", "siobhan"
    what: str = ""                   # the plan's line
    label: tuple = ("", "")          # (present, past) for the interface
    problem: str = ""                # cannot be done: why (the plan fails with it)


def _tokens(words) -> tuple[list[str], list[str]]:
    """One token per heard word that has letters or digits (lower case, possessive and punctuation off),
    with the raw words they came from; lead words ("and", "then", "please") taken off the front."""
    toks, raws = [], []
    for w in words:
        t = M.key(str(w).replace("-", ""))
        if t:
            toks.append(t.replace(" ", ""))
            raws.append(str(w))
    i = 0
    while i < len(toks) and toks[i] in LEAD_WORDS:
        i += 1
    return toks[i:], raws[i:]


def _draft_person(toks: list[str]):
    """None: not a draft command. "partial": could still become one. Else the index where the person starts."""
    n, i = len(toks), 0
    if n == 0:
        return None
    # the same sounds, other words (Earlybird, 2026-12-15: "right a draught to ...", "ride a draft to ..."):
    # read as the mail words only here, where a mail word has to follow for the rule to hold
    toks = [HEARD_VERBS.get(t, t) if k == 0 else HEARD_NOUNS.get(t, t) for k, t in enumerate(toks)]
    if toks[0] == "email":                                     # "email siobhan"
        return "partial" if n == 1 else (1 if toks[1] not in ("to", "for", "is", "address", "of") else None)
    if toks[0] in DRAFT_VERBS:
        i = 1
    elif toks[0] != "new":
        return None
    if i < n and toks[i] == "me":
        i += 1
    if i < n and toks[i] in ("a", "an", "the", "my"):
        i += 1
    while i < n and toks[i] in DRAFT_ADJ:
        i += 1
    nouns = []
    while i < n and len(nouns) < 2:
        if toks[i] == "e" and toks[i + 1:i + 2] == ["mail"]:    # "e mail"
            nouns.append("email")
            i += 2
        elif toks[i] in MAIL_WORDS:
            nouns.append(toks[i])
            i += 1
        else:
            break
    if not nouns:
        return "partial" if i == n and i > 0 else None
    if i == n:
        return "partial"                                       # "write a message": "... in gmail to" may follow
    if toks[i] == "in":
        if i + 1 == n:
            return "partial"
        if toks[i + 1] != "gmail":
            return None
        nouns.append("gmail")
        i += 2
    if not MAIL_NEEDS & set(nouns):
        return None
    if i == n:
        return "partial"
    if toks[i] not in ("to", "for"):
        return None
    return "partial" if i + 1 == n else i + 1


def compose_url(email: str, mem: M.Memory | None = None) -> str:
    """Gmail's compose window with To filled in (it becomes a draft there; nothing is sent)."""
    base = (mem.sites.get("gmail") if mem is not None else None) or GMAIL
    if not base.startswith(GMAIL):
        base = GMAIL
    return base.rstrip("/") + "/?view=cm&fs=1&to=" + urllib.parse.quote(email, safe="@")


def _draft(toks, raws, at: int, mem: M.Memory) -> Skill:
    said = " ".join(toks[at:])
    typed = M.spoken_email(" ".join(raws[at:]))
    if typed is not None:                                       # an address said or typed out: its end is not known
        return Skill("draft", False, compose_url(typed, mem), typed, f"new Gmail draft to {typed} (not sent)",
                     (f"Start a draft to {typed}", f"Started a draft to {typed}"))
    for k in range(len(toks) - at, 0, -1):                      # the longest known name the words start with
        name = " ".join(toks[at:at + k])
        hit = mem.person(name, loose=k == len(toks) - at)      # the loosest match only for all the words
        if hit is not None:
            # the name as it is saved when the recogniser spelt it its own way ("shiv on" -> "Siobhan")
            show = M.show_name(name if hit[0].startswith(M.key(name)) or M._squash(M.key(name)) in M._squash(hit[0])
                               or M._near(M._squash(hit[0].split()[0]), M._squash(M.key(name))) else hit[0])
            ready = k == len(toks) - at and not mem.longer_person(name)
            return Skill("draft", ready, compose_url(hit[1], mem), name, f"new Gmail draft to {show} (not sent)",
                         (f"Start a draft to {show}", f"Started a draft to {show}"))
    show = M.show_name(said)
    return Skill("draft", False, "", said, f"new Gmail draft to {show}",
                 (f"Start a draft to {show}", f"Started a draft to {show}"),
                 problem=f"no email saved for {show}; say “remember that {show}’s email is …”")


def _site(toks, mem: M.Memory) -> Skill | None:
    names = mem.site_names()
    for v in SITE_VERBS:
        if tuple(toks[:len(v)]) != v or len(toks) == len(v):
            continue
        rest = toks[len(v):]
        article = rest[0] in ARTICLES and len(rest) > 1
        name = " ".join(rest[1:] if article else rest)
        if name in names:
            longer = any(s.startswith(name + " ") for s in names)
            url = mem.site(name)
            show = M.show_name(name)
            return Skill("site", not article and not longer, url, name, f"open {url} in the browser",
                         (f"Open {show}", f"Opened {show}"))
    return None


def _folder(toks) -> Skill | None:
    """"open the downloads folder", from any app: a folder of the home folder by its name, AT the word "folder"
    (it closes the name). A name no folder has is left to the models (it may be something on the screen)."""
    if len(toks) < 3 or toks[-1] not in ("folder", "directory"):
        return None
    for v in SITE_VERBS:
        if tuple(toks[:len(v)]) != v:
            continue
        name = toks[len(v):-1]
        name = name[1:] if name[:1] and name[0] in ARTICLES else name
        if not name:
            continue
        from .live.hands import find_folder          # (hands imports this module)
        path = find_folder(" ".join(name))
        if path is not None:
            show = os.path.basename(path.rstrip("/\\"))
            return Skill("folder", True, path, " ".join(name), f"open the folder {path} in Finder",
                         (f"Open the {show} folder", f"Opened the {show} folder"))
    return None


def parse(words) -> Skill | None:
    """The site, draft or folder command these words of a step are, if they are one (None when the rules are
    off)."""
    mem = _MEM
    if mem is None:
        return None
    toks, raws = _tokens(words)
    at = _draft_person(toks)
    if isinstance(at, int):
        return _draft(toks, raws, at, mem)
    return (_site(toks, mem) or _folder(toks)) if at is None else None


def holding(words) -> bool:
    """The words so far could still become a draft command: the models neither act nor start typing yet."""
    if _MEM is None:
        return False
    toks, _ = _tokens(words)
    return _draft_person(toks) == "partial"


def route_id(candidates) -> str | None:
    """The "Open website" route on this screen (its id carries a suffix in the data sets)."""
    for c in candidates:
        if c.id == WEB_OPEN or (c.kind == "route" and c.id.rsplit("-", 1)[0] == WEB_OPEN):
            return c.id
    return None


SPELL_NOT_AFTER = frozenset("type write search open go play say dictate draft email find send reply".split())


def memory_command(words) -> str | None:
    """"remember" / "forget" when a command starts with that word (after lead words); "spell" when the word
    that just came is "spelled" after a short name ("shiv on spelled s i o b h a n"); else None."""
    if _MEM is None:
        return None
    toks, _ = _tokens(words)
    if toks and toks[0] in ("remember", "forget"):
        return toks[0]
    if len(toks) >= 2 and toks[-1] in ("spelled", "spelt") and toks[0] not in SPELL_NOT_AFTER:
        name = toks[:-2] if toks[-2] == "is" else toks[:-1]
        if 1 <= len(name) <= 4:
            return "spell"
    return None


# A person's name is expected after these words: only there is a heard word matched to a stored name by sound
# (anywhere else "see his" would become a name). What [names] says is heard for a name is replaced anywhere.
NAME_AFTER = frozenset("hi hey hello dear thanks email message ask tell call cc ping text".split())
NAME_AFTER_2 = frozenset((a, b) for a, b in (
    ("draft", "to"), ("email", "to"), ("message", "to"), ("mail", "to"), ("reply", "to"), ("send", "to"),
    ("search", "for"), ("look", "for"), ("thanks", "to"), ("note", "to")))


# Words said before a command that are no part of it (owner, 2026-12-15: "Sometimes ill say filler words like
# 'Ah great can you open my browser' and it should still understand what to do"). Only interjections: polite
# starts ("can you", "please") are the models' and the app rule's own lead words. Not "right" (heard for
# "write"), "next" ("next track"), "like" ("like this song"), "yes" (an answer).
FILLERS = frozenset(("ah", "aha", "oh", "uh", "um", "er", "erm", "eh", "hmm", "hm", "mm", "huh", "great", "cool",
                     "nice", "awesome", "perfect", "sweet", "alright", "alrighty", "okay", "ok", "so", "well",
                     "yeah", "yep", "yup", "wow", "thanks", "anyway", "actually", "now", "hey"))


def filler(word) -> bool:
    """A word before a command's first real word that the command does not need (only with a memory in use:
    every offline evaluation runs without this)."""
    return _MEM is not None and str(word).lower().strip(".,!?") in FILLERS


# "play" as the recogniser gave it on the owner's voice (2026-12-15: "Play some jazz on Spotify" came out
# "please some jazz on on spotify" and "place some jazz on spotify"; "Open Spotify and play some jazz" came out
# "open spotify and place him jazz" and "open spotify and place some jazz"). Only where a command's verb stands
# (first, or right after "and" / "then") and before a word that cannot follow the word heard ("please some"
# is no command); after Spotify was named in the same command, "place" there is "play" whatever follows.
PLAY_HEARD = frozenset(("please", "place", "plays", "played", "plate", "pray", "prey", "fray", "clay"))
PLAY_NEXT = frozenset(("some", "something", "music", "me"))
SOME_HEARD = frozenset(("him", "sum", "son", "sim", "sam"))


_FRONT = ""                          # the app in front at the last screen read (the session says so)


def front(name) -> None:
    global _FRONT
    _FRONT = str(name or "").casefold()


def only_lead(pending: str) -> bool:
    """A step that is nothing but lead words ("open spotify and" ... a pause: the "and" alone): no command.
    Only with a memory in use."""
    words = [w.lower().strip(".,!?") for w in str(pending).split()]
    return _MEM is not None and bool(words) and all(w in LEAD_WORDS or w in FILLERS for w in words)


OPEN_HEARD = frozenset(("opens", "opened", "opening"))     # a command's first word: "open"
SPOTIFY_HEARD = frozenset(("modify", "notify", "spotifi"))  # right after an open verb ("opens modify")
OPEN_VERBS = frozenset(("open", "launch", "start"))


def first_word_heard(hyp):
    words = [w for w, _ in hyp]
    if len(words) >= 2:
        fixed = None
        for i, w in enumerate(words):
            lead = all(x in LEAD_WORDS or x in FILLERS for x in words[:i])
            if w in OPEN_HEARD and lead and i + 1 < len(words):
                fixed = fixed or list(hyp)
                fixed[i] = ("open", hyp[i][1])
            elif w in SPOTIFY_HEARD and i > 0 and (fixed or hyp)[i - 1][0] in OPEN_VERBS:
                fixed = fixed or list(hyp)
                fixed[i] = ("spotify", hyp[i][1])
        if fixed:
            hyp, words = fixed, [w for w, _ in fixed]
    out = None
    for i, w in enumerate(words[:-1]):
        if w not in PLAY_HEARD:
            continue
        nxt, linked = words[i + 1], i > 0 and words[i - 1] in ("and", "then")
        first = all(x in LEAD_WORDS for x in words[:i])
        # with Spotify named before it in the command, or in front when the command starts ("pray kind of blue")
        named = w != "please" and ((linked and "spotify" in words[:i]) or (first and _FRONT == "spotify"))
        if ((first or linked) and nxt in PLAY_NEXT and not (w == "please" and nxt == "me")) or named:
            out = out or list(hyp)
            out[i] = ("play", hyp[i][1])
            if named and nxt in SOME_HEARD:
                out[i + 1] = ("some", hyp[i + 1][1])
    return out or hyp


def rewrite_heard(hyp):
    """[(word, confidence)] as the recogniser gave them -> the same with known names as they are written:
    "shiv on" -> "siobhan" once the owner said how it is spelled ([names], anywhere), and a stored person's
    name by letters or sound right after a word a name follows ("draft to", "search for", "hi")."""
    mem = _MEM
    hyp = first_word_heard(hyp)
    if mem is None or not hyp or not (mem.names or mem.people):
        return hyp
    heard, words, out, i = mem.heard_as(), [w for w, _ in hyp], [], 0
    while i < len(words):
        hit = None
        for n in (4, 3, 2, 1):
            if i + n <= len(words) and tuple(words[i:i + n]) in heard:
                hit = (n, heard[tuple(words[i:i + n])])
                break
        if hit is None and mem.people and out and (
                out[-1][0] in NAME_AFTER or tuple(w for w, _ in out[-2:]) in NAME_AFTER_2):
            for n in (3, 2, 1):
                if i + n <= len(words):
                    like = mem.name_like(" ".join(words[i:i + n]))
                    if like is not None:
                        hit = (n, like)
                        break
        if hit is None:
            out.append(hyp[i])
            i += 1
            continue
        conf = min(c for _, c in hyp[i:i + hit[0]])
        out += [(w, conf) for w in hit[1].split()]
        i += hit[0]
    return out


def default_browser_name() -> str | None:
    """This computer's default browser (the app's name), or None when it cannot be read."""
    import sys
    if sys.platform == "win32":
        try:
            import winreg
            from .win.apps import friendly_exe_name
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice",
            ) as k:
                prog_id, _ = winreg.QueryValueEx(k, "ProgId")
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf"{prog_id}\shell\open\command") as k:
                cmd, _ = winreg.QueryValueEx(k, "")
            m = re.search(r'"([^"]+\.exe)"|([^\s"]+\.exe)', str(cmd), re.I)
            if m:
                exe = m.group(1) or m.group(2)
                return friendly_exe_name(exe)
        except Exception:
            return None
        return None
    try:
        from AppKit import NSWorkspace
        from Foundation import NSURL
        url = NSWorkspace.sharedWorkspace().URLForApplicationToOpenURL_(NSURL.URLWithString_("https://example.com"))
        if url is None:
            return None
        return re.sub(r"\.app$", "", url.lastPathComponent() or "") or None
    except Exception:
        return None
