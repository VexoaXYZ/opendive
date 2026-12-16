"""Human labels for the interface: "Open Spotify" / "Opened Spotify" / "Would open Spotify", and failure
reasons cut to a few words. Pure functions of a candidate (fastcu.schema.Candidate) and the slot values."""
from __future__ import annotations

import re

# route id (without the per-capture suffix) -> (present, past) with {v} = the slot value
ROUTE_LABELS = {
    "route:type": ("Type “{v}”", "Typed “{v}”"),
    "route:web.search": ("Search the web for “{v}”", "Searched the web for “{v}”"),
    "route:web.open": ("Open {v}", "Opened {v}"),
    "route:aside.search": ("Search Aside for “{v}”", "Searched Aside for “{v}”"),
    "route:aside.open": ("Open {v} in Aside", "Opened {v} in Aside"),
    "route:finder.go_to_folder": ("Go to {v}", "Went to {v}"),
    "route:finder.search": ("Search files for “{v}”", "Searched files for “{v}”"),
    "route:spotify.search": ("Search Spotify for “{v}”", "Searched Spotify for “{v}”"),
    "route:spotify.play": ("Play “{v}”", "Played “{v}”"),
    "route:notes.new_note": ("New note", "Made a new note"),
    "route:notes.search": ("Search Notes for “{v}”", "Searched Notes for “{v}”"),
    "route:textedit.new_document": ("New TextEdit document", "Made a new TextEdit document"),
    "route:calendar.new_event": ("New event “{v}”", "Added the event “{v}”"),
    "route:terminal.run": ("Run “{v}” in Terminal", "Ran “{v}” in Terminal"),
    "route:messages.send": ("Send a message", "Sent a message"),
}
# the same routes before their text is known (typing starts before the slot value is final)
ROUTE_NOVALUE = {
    "route:type": ("Type text", "Typed the text"),
    "route:terminal.run": ("Run in Terminal", "Ran in Terminal"),
    "route:notes.new_note": ("New note", "Made a new note"),
    "route:calendar.new_event": ("New event", "Added the event"),
    "route:finder.search": ("Search files", "Searched files"),
    "route:spotify.search": ("Search Spotify", "Searched Spotify"),
    "route:web.search": ("Search the web", "Searched the web"),
}
# first word of a verb phrase -> its past form (system action texts, element labels)
VERBS = {"turn": "Turned", "take": "Took", "open": "Opened", "show": "Showed", "put": "Put", "start": "Started",
         "switch": "Switched", "lock": "Locked", "eject": "Ejected", "empty": "Emptied", "mute": "Muted",
         "play": "Played", "log": "Logged", "restart": "Restarted", "shut": "Shut", "next": None,
         "previous": None}


def _route_base(cid: str) -> str:
    return cid if cid in ROUTE_LABELS else cid.rsplit("-", 1)[0]


def _lower_first(s: str) -> str:
    return s[:1].lower() + s[1:] if s[:2] != s[:2].upper() else s


def _short_value(v: str, n: int = 48) -> str:
    v = " ".join(str(v).split())
    return v if len(v) <= n else v[: n - 1].rstrip() + "…"


def labels(kind: str, cid: str, text: str, detail: str = "", slots: dict | None = None,
           app: str = "") -> tuple[str, str, str]:
    """(present, past, would) for a candidate: ("Open Spotify", "Opened Spotify", "Would open Spotify")."""
    v = _short_value(next(iter((slots or {}).values()), "")) if slots else ""
    if kind == "app":
        present, past = f"Open {text}", f"Opened {text}"
    elif kind == "menu":
        path = " › ".join(p.strip() for p in text.split(">"))
        present, past = f"Choose {path}", f"Chose {path}"
    elif kind == "element":
        role = (detail or "").lower()
        if "field" in role or "text" in role:
            present, past = f"Click into {text}", f"Clicked into {text}"
        else:
            present, past = f"Press {text}", f"Pressed {text}"
    elif kind == "tab":
        present, past = f"Switch to the tab {text}", f"Switched to the tab {text}"
    elif kind == "route":
        base = _route_base(cid)
        if base in ROUTE_LABELS and (v or "{v}" not in ROUTE_LABELS[base][0]):
            p, q = ROUTE_LABELS[base]
            present, past = p.format(v=v), q.format(v=v)
        elif base in ROUTE_NOVALUE:
            present, past = ROUTE_NOVALUE[base]
        else:
            present, past = text, text
    else:                                        # system and anything else: the action's own text
        first = text.split(" ", 1)[0].lower()
        if VERBS.get(first) and (" or " not in text or text.endswith(" on or off")):
            present, past = text, VERBS[first] + text[len(first):]
        else:
            present, past = text, text
    first = present.split(" ", 1)[0].lower()
    verb_like = kind in ("app", "menu", "element", "tab", "route") or bool(VERBS.get(first))
    would = ("Would " + _lower_first(present)) if verb_like else f"Would do: {present}"
    return present, past, would


_FRONT = re.compile(r"^front app is ")


def short_reason(status: str, reason: str) -> str:
    """A failure in a few words: the part before the first ';' or '(' , at most ~60 characters."""
    r = (reason or "").strip()
    if status == "blocked":
        return "not in the allowed apps"
    if status == "declined":
        return "you said no"
    if status == "stale":
        return "the screen changed"
    if _FRONT.match(r):
        return "the app did not come to the front"
    r = re.split(r";|\(| -- ", r, maxsplit=1)[0].strip().rstrip(":,.")
    if len(r) > 60:
        r = r[:59].rsplit(" ", 1)[0] + "…"
    return r


def confirm_reason(reason: str) -> str:
    """The session's confirmation reason as the card says it."""
    if "final tier" in reason or "irreversible" in reason:
        return "This cannot be undone."
    if "presses Return in a terminal" in reason:
        return "This presses Return in a terminal: it runs what is at the prompt."
    if "terminal" in reason and "Return" in reason:
        return "This types into a terminal and presses Return."
    if "terminal" in reason:
        return "This types into a terminal."
    return reason[:1].upper() + reason[1:] + ("" if reason.endswith(".") else ".")
