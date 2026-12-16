"""Execute one chosen candidate on the Mac, per candidate kind of the schema.

    hands = Hands(MacOps(reader), allow_apps={"Finder", "Notes", "Spotify", "system"})
    plan = hands.plan(candidate, screen, pending_words)      # read-only: checks, what it would do
    result = hands.execute(plan, dry_run=True)               # dry run: reports, does nothing

Every executor: a precondition check (read only, also in a dry run), the action, a cheap
post-check where one exists, and a typed Result: done | failed (reason) | unsupported (not
supported yet, reason) | dry_run (what it would do) | blocked (allow-list) | stale (the front app
changed since the capture: the caller captures again and decides again).

Never a guessed click: a coordinate click is used only for an on-screen element that has a frame
but no AXPress action, and the Result says so (fallback="coordinates").

Kinds (fastcu.schema.KINDS):
  app      open -a (launch or bring to front), post-check: it is frontmost
  menu     AXPress on the item (found again by its path if the handle went stale); the menu's
           app must still be in front
  element  AXPress; text fields get the keyboard focus (AXFocused); post-check where readable
  tab      JXA in the browser: make it the current tab, bring the browser forward
  system   the table SYSTEM below (media keys, osascript, open, pmset, screencapture, key combos);
           the entries of UNSUPPORTED_SYSTEM say why they are not wired
  route    the table ROUTES below, with the slot values from fastcu.live.slots.fill_route
           (learned span model when given, else the word rule; Plan.slots_source says which)
  key      not supported yet (no capture produces it)

Live text (docs/live.md "Live text"): `live(candidate, screen)` gives a free-text route's live form
(LIVE_FORMS: type into a field / re-issue the action / preview only) with begin / update(text) / commit /
cancel, each returning a Result like the executors. Only text this run typed is ever changed (diff by
common prefix: backspaces + typed tail). None of the live forms has run on a Mac yet.
"""
from __future__ import annotations

import os
import re
import time
import urllib.parse
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable

from ..mac import tree as T
from ..mac.convert import TEXT_ROLES
from ..schema import Candidate
from .. import skills as SK
from . import see as SEE
from . import slots as SL
from .screen import Screen

DONE, FAILED, UNSUPPORTED, DRY_RUN, BLOCKED, STALE = "done", "failed", "unsupported", "dry_run", "blocked", "stale"
TERMINAL_APPS = {
    "terminal", "iterm", "iterm2", "warp", "ghostty", "kitty", "alacritty", "wezterm", "hyper",
    "windows terminal", "powershell", "pwsh", "command prompt", "cmd", "conhost", "mintty", "git bash", "wsl",
}


@dataclass
class Result:
    status: str
    candidate_id: str
    kind: str
    what: str
    reason: str = ""
    fallback: str | None = None
    post_check: str | None = None
    ms: float = 0.0

    @property
    def ok(self) -> bool:
        return self.status in (DONE, DRY_RUN)


@dataclass
class Plan:
    candidate_id: str
    kind: str
    what: str                                  # one line: what would happen
    target_app: str                            # for the allow-list ("system", "web" for global ones)
    run: Callable[[], "Result"] | None = None  # the action + post-check
    problem: str = ""                          # precondition failed: the reason
    problem_status: str = FAILED               # FAILED or UNSUPPORTED
    confirm_reason: str = ""                   # besides the policy's final-tier flag
    slots: dict = field(default_factory=dict)
    slots_source: str = ""                     # "learned" | "heuristic" (route slots only)
    slots_ms: float | None = None              # time to fill the slots
    label: tuple | None = None                 # (present, past) for the interface when the rule knows better
    skill: str = ""                            # "site" | "draft": a memory rule's plan (fastcu.skills)


def _ok(plan: Plan, post: str | None = None, fallback: str | None = None) -> Result:
    return Result(DONE, plan.candidate_id, plan.kind, plan.what, post_check=post, fallback=fallback)


def _fail(plan: Plan, reason: str) -> Result:
    return Result(FAILED, plan.candidate_id, plan.kind, plan.what, reason=reason)


def _q(s: str) -> str:
    """A string literal for AppleScript."""
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def spoken_url(words: str) -> str:
    """"my site dot com" -> "https://mysite.com"; keeps a scheme if one was given."""
    w = " " + words.strip().lower() + " "
    for a, b in ((" dot ", "."), (" slash ", "/"), (" colon ", ":"), (" dash ", "-")):
        w = w.replace(a, b)
    u = w.replace(" ", "")
    if not u:
        return ""
    if "." not in u and "/" not in u:
        u += ".com"
    return u if "://" in u else "https://" + u


def _open_argv(url: str) -> list[str]:
    """`open <url>`: the Mac's default browser, or the one the owner's memory names as "browser"."""
    b = SK.browser()
    return ["/usr/bin/open"] + (["-a", b] if b else []) + [url]


COMPOSE_WAIT_S, COMPOSE_POLL_S, COMPOSE_TABS = 8.0, 0.15, 3
COMPOSE_SCAN_NODES = 6000                 # _focus_body: the compose window's tree, breadth first, at most this many nodes


def _in_web_page(ops, el, depth: int = 40) -> bool:
    """The element is inside a web page (not the browser's own address bar)."""
    for _ in range(depth):
        el = ops.attr(el, "AXParent")
        if el is None:
            return False
        if ops.attr(el, "AXRole") == "AXWebArea":
            return True
    return False


PAGE_SCAN_NODES = 5000                    # the page in front: its tree, breadth first, at most this many nodes
PAGE_WAIT_S, PAGE_POLL_S = 2.5, 0.1       # after Compose is pressed: how long Gmail may take to open the draft
FOCUS_WAIT_S = 0.6                        # after a field was given the focus (and again after a click in it)
SEARCH_ROLES = ("AXTextField", "AXComboBox", "AXSearchField")
# "search the web for ...", "google ...", "... on google": the web is asked for by name, the page's own search
# field is not used. Looked for in the words around the query, never inside it.
WEB_SAID = re.compile(r"\b(google|bing|duckduckgo|web|internet|online)\b")


def _ax_label(ops, el) -> str:
    return " ".join(str(ops.attr(el, a) or "") for a in ("AXDescription", "AXTitle", "AXPlaceholderValue")).casefold()


def _is_search_field(ops, el) -> bool:
    role = ops.attr(el, "AXRole")
    if role not in SEARCH_ROLES:
        return False
    return role == "AXSearchField" or ops.attr(el, "AXSubrole") == "AXSearchField" or \
        re.search(r"\bsearch", _ax_label(ops, el)) is not None


def web_said(pending: str, query: str) -> bool:
    """The command names the web ("search the web for x", "google x", "x on google"): True. The words of the
    query itself do not count ("search for google pixel")."""
    words, q = pending.casefold().split(), query.casefold().split()
    for i in range(len(words) - len(q) + 1) if q else ():
        if words[i:i + len(q)] == q:
            words = words[:i] + words[i + len(q):]
            break
    return WEB_SAID.search(" ".join(words)) is not None


def _compose_body(ops, el) -> bool:
    label = " ".join(str(ops.attr(el, a) or "") for a in ("AXDescription", "AXTitle")).casefold()
    return "message body" in label


# ---------------------------------------------------------------- tables

# slug -> (method, argument). Methods: media (MEDIA_KEYS name), osa (AppleScript), app (open -a),
# key (key combo), cmd (argv; "{shot}" = a new screenshot path on the Desktop), wifi (toggle).
SYSTEM: dict[str, tuple[str, object]] = {
    "volume_up": ("osa", "set volume output volume ((output volume of (get volume settings)) + 10)"),
    "volume_down": ("osa", "set volume output volume ((output volume of (get volume settings)) - 10)"),
    "mute": ("osa", "set volume output muted (not (output muted of (get volume settings)))"),
    "brightness_up": ("media", "brightness_up"),
    "brightness_down": ("media", "brightness_down"),
    "keyboard_brightness_up": ("media", "illumination_up"),
    "keyboard_brightness_down": ("media", "illumination_down"),
    "play_pause": ("media", "play"),
    "next_track": ("media", "next"),
    "previous_track": ("media", "previous"),
    "dark_mode": ("osa", 'tell application "System Events" to tell appearance preferences to '
                         "set dark mode to not dark mode"),
    "wifi": ("wifi", None),
    "screenshot": ("cmd", ["/usr/sbin/screencapture", "-x", "{shot}"]),
    "screenshot_selection": ("cmd", ["/usr/sbin/screencapture", "-i", "{shot}"]),
    "screenshot_window": ("cmd", ["/usr/sbin/screencapture", "-iW", "{shot}"]),
    "screen_recording": ("app", "Screenshot"),
    "mission_control": ("app", "Mission Control"),
    "launchpad": ("app", "Launchpad"),
    "spotlight": ("key", "cmd-space"),
    "emoji_picker": ("key", "ctrl-cmd-space"),
    "switch_app": ("key", "cmd-tab"),
    "system_settings": ("app", "System Settings"),
    "force_quit": ("key", "cmd-opt-esc"),
    "lock_screen": ("key", "ctrl-cmd-q"),
    "sleep_display": ("cmd", ["/usr/bin/pmset", "displaysleepnow"]),
    "sleep": ("cmd", ["/usr/bin/pmset", "sleepnow"]),
    "screen_saver": ("app", "ScreenSaverEngine"),
    "empty_trash": ("osa", 'tell application "Finder" to empty trash'),
    "eject_disks": ("osa", 'tell application "Finder" to eject (every disk whose ejectable is true)'),
}
UNSUPPORTED_SYSTEM = {
    "do_not_disturb": "no public API; a Shortcuts shortcut could do it (owner's choice)",
    "night_shift": "no public API",
    "airdrop": "no public API",
    "low_power_mode": "needs sudo pmset",
    "stage_manager": "no public API",
    "bluetooth": "needs the blueutil tool",
    "app_expose": "no key code without the user's own Mission Control shortcut settings",
    "show_desktop": "the default key (F11 / fn-F11) depends on the keyboard settings",
    "notification_center": "no public API",
    "control_center": "no public API",
    "log_out": "deliberately not wired: final tier and ends the session (enable after the first sessions)",
    "restart": "deliberately not wired: final tier and ends the session (enable after the first sessions)",
    "shut_down": "deliberately not wired: final tier and ends the session (enable after the first sessions)",
}
WIN_SUPPORTED_SYSTEM = frozenset((
    "volume_up", "volume_down", "mute", "brightness_up", "brightness_down",
    "play_pause", "next_track", "previous_track", "dark_mode", "wifi",
    "screenshot", "screenshot_selection", "screenshot_window", "screen_recording",
    "mission_control", "show_desktop", "launchpad", "spotlight",
    "notification_center", "control_center", "emoji_picker", "switch_app",
    "system_settings", "force_quit", "lock_screen", "sleep_display", "sleep", "empty_trash",
))
WIN_LIVE_OPEN_KEY = {
    "route:notes.new_note": "ctrl-n",
    "route:textedit.new_document": "ctrl-n",
    "route:calendar.new_event": "ctrl-n",
    "route:finder.search": "ctrl-f",
    "route:notes.search": "ctrl-f",
    "route:system_settings.search": "ctrl-f",
    "route:preview.find": "ctrl-f",
    "route:obsidian.search": "ctrl-shift-f",
}
ROUTES = {
    "route:web.search": ("web_search", "web"),
    "route:web.open": ("web_open", "web"),
    "route:type": ("type", None),                     # into the focused field of the front app
    "route:aside.search": ("aside_search", "Aside"),
    "route:aside.open": ("aside_open", "Aside"),
    "route:finder.go_to_folder": ("go_to_folder", "Finder"),
    "route:spotify.search": ("spotify_search", "Spotify"),
    "route:spotify.play": ("spotify_play", "Spotify"),
    "route:notes.new_note": ("notes_new", "Notes"),
    "route:terminal.run": ("terminal_run", "Terminal"),
}
UNSUPPORTED_ROUTES = {
    "route:finder.search": "Finder has no scriptable search; would need typing into its search field",
    "route:notes.search": "Notes has no scriptable search",
    "route:messages.send": "final tier and needs a contact lookup: not wired before the owner opts in",
    "route:messages.search": "Messages has no scriptable search",
    "route:obsidian.open_note": "obsidian:// links need the vault name (owner's setting)",
    "route:obsidian.search": "obsidian:// links need the vault name (owner's setting)",
    "route:preview.find": "Preview has no scriptable find",
}


# ---------------------------------------------------------------- live text (docs/live.md "Live text")

TEXT_FIELD_ROLES = ("AXTextField", "AXTextArea", "AXComboBox", "AXSearchField")
TYPE, REISSUE, PREVIEW, STOPPED = "type", "reissue", "preview", "stopped"


@dataclass(frozen=True)
class LiveForm:
    """How a free-text route is typed live.
      type     keystrokes into a text field: `open_key` prepares it at START (None: the focused field as it
               is), the text is edited by backspaces + typing (only what this run typed), `enter` = Return
               at COMMIT, `cancel_key` is pressed after the text is removed at CANCEL, `left` says what
               CANCEL cannot undo;
      reissue  the route's one-shot action is re-run as the text grows (no keystrokes);
      preview  no field: the text so far is shown in fastcu's own output, the one-shot action runs at COMMIT.
    `verified`: run on the real Mac. Nothing in this table is yet."""
    mode: str
    open_key: str | None = None
    enter: bool = False
    cancel_key: str | None = None
    left: str = ""
    verified: bool = False
    play: bool = False             # reissue: press Spotify's top result's Play at COMMIT (route:spotify.play)


LIVE_FORMS: dict[str, LiveForm] = {
    "route:type": LiveForm(TYPE),
    "route:terminal.run": LiveForm(TYPE, enter=True),                 # at an idle prompt only (Hands.live)
    "route:notes.new_note": LiveForm(TYPE, "cmd-n", left="the new note (empty) is left in Notes"),
    "route:textedit.new_document": LiveForm(TYPE, "cmd-n", left="the new document (empty, unsaved) is left open"),
    "route:calendar.new_event": LiveForm(TYPE, "cmd-n", enter=True, cancel_key="esc"),   # the quick-event field
    "route:finder.search": LiveForm(TYPE, "cmd-f", left="the Finder window stays in search mode"),
    "route:notes.search": LiveForm(TYPE, "cmd-opt-f", left="the Notes search field stays open"),
    "route:system_settings.search": LiveForm(TYPE, "cmd-f"),
    "route:preview.find": LiveForm(TYPE, "cmd-f", left="the Preview search field stays open"),
    "route:obsidian.search": LiveForm(TYPE, "cmd-shift-f", left="the Obsidian search pane stays open"),  # default hotkey
    "route:spotify.search": LiveForm(REISSUE, left="Spotify keeps showing the last search"),
    "route:spotify.play": LiveForm(REISSUE, left="Spotify keeps showing the last search", play=True),
    "route:web.search": LiveForm(PREVIEW),
    "route:web.open": LiveForm(PREVIEW),
    "route:aside.search": LiveForm(PREVIEW),
    "route:aside.open": LiveForm(PREVIEW),
    "route:finder.go_to_folder": LiveForm(PREVIEW),
}
LIVE_WHAT = {"route:type": "type into the focused field of {app}", "route:terminal.run": "Terminal: type at the prompt",
             "route:notes.new_note": "Notes: new note, type the body", "route:textedit.new_document":
             "TextEdit: new document, type the text", "route:calendar.new_event": "Calendar: new event (quick event)",
             "route:finder.search": "Finder: search", "route:notes.search": "Notes: search",
             "route:system_settings.search": "System Settings: search", "route:preview.find": "Preview: find",
             "route:obsidian.search": "Obsidian: search", "route:spotify.search": "Spotify: search",
             "route:spotify.play": "Spotify: search, then play the top result"}


def clean_text(s: str) -> str:
    """What may be typed: no control characters (a newline or tab must never reach a field or a shell)."""
    return "".join(" " if (ord(ch) < 32 or ord(ch) == 127) else ch for ch in s)


def text_diff(typed: str, new: str) -> tuple[int, str]:
    """(characters to delete from the end of `typed`, text to type after) to turn `typed` into `new`."""
    k = 0
    while k < min(len(typed), len(new)) and typed[k] == new[k]:
        k += 1
    return len(typed) - k, new[k:]


@dataclass
class LiveText:
    """One run of typing mode for one step (Hands.live). `typed` is exactly what this run put there."""
    candidate_id: str
    route: str
    form: LiveForm
    mode: str                          # TYPE | REISSUE | PREVIEW (no typing) | STOPPED (typing was stopped)
    what: str
    target_app: str
    reason: str = ""                   # why not typing (preview) / why it stopped
    confirm_reason: str = ""           # besides the policy's final-tier flag
    typed: str = ""
    el: object = None                  # type: the field being typed into
    caret0: int | None = None          # type: the caret position at START, when readable
    terminal: bool = False
    pid: int | None = None
    lead: str = ""                     # type: " " goes in before the first character (the text before the caret
                                       # does not end in a space); `typed` never includes it

    def physical(self, text: str) -> str:
        """What is in the field for `text` typed by this run: the lead space comes with the first character."""
        return self.lead + text if text else ""

    @property
    def typing(self) -> bool:
        return self.mode in (TYPE, REISSUE)


class Hands:
    def __init__(self, ops, allow_apps: set[str] | None = None, shot_dir: str = "~/Desktop", slots=None,
                 see=None):
        """slots: the learned slot filler (fastcu.live.slots.fill_route): a Filler, a checkpoint folder,
        or None for the word-rule heuristic.
        see: the eyes (fastcu.live.see.Seer: one window grabbed in memory and read on the device), or None:
        only the accessibility tree is used."""
        self.ops = ops
        self.see = see
        self.slots = slots
        self.last_commit = None          # (pid, field) of the last live text committed without Enter
        self.allow = {a.casefold() for a in allow_apps} if allow_apps else None
        self.shot_dir = shot_dir

    @property
    def _is_win(self) -> bool:
        return getattr(self.ops, "platform", "darwin") == "win32"

    def _open_url_or_path(self, target: str, app: str | None = None):
        if self._is_win and hasattr(self.ops, "open_target"):
            return self.ops.open_target(target, app=app)
        if app:
            return self.ops.run(["/usr/bin/open", "-a", app, target])
        return self.ops.run(["/usr/bin/open", target])

    def _select_all_key(self) -> str:
        return "ctrl-a" if self._is_win else "cmd-a"

    def _doc_end_key(self) -> str:
        return "ctrl-end" if self._is_win else "cmd-down"

    def _is_spotify(self, info: dict) -> bool:
        if not info:
            return False
        bid = (info.get("bundle_id") or "").casefold()
        name = (info.get("name") or "").casefold()
        return bid in (SPOTIFY_BUNDLE, "spotify") or name == "spotify"

    # -- checks shared by every kind
    def allowed(self, plan: Plan) -> bool:
        return self.allow is None or (plan.target_app or "").casefold() in self.allow

    def front_changed(self, screen: Screen) -> bool:
        """Has another app come to the front since the capture?"""
        f = self.ops.front() or {}
        return (f.get("pid"), f.get("bundle_id")) != (screen.front.get("pid"), screen.front.get("bundle_id"))

    # -- planning
    def plan(self, cand: Candidate, screen: Screen, pending: str = "") -> Plan:
        fn = getattr(self, f"_plan_{cand.kind}", None)
        if fn is None:
            return Plan(cand.id, cand.kind, f"{cand.kind}: {cand.text}", screen.front.get("name", ""),
                        problem=f"candidate kind {cand.kind!r} is not supported yet", problem_status=UNSUPPORTED)
        return fn(cand, screen, screen.extras.get(cand.id) or {}, pending)

    def execute(self, plan: Plan, dry_run: bool = True) -> Result:
        t = time.perf_counter()
        if not self.allowed(plan):
            r = Result(BLOCKED, plan.candidate_id, plan.kind, plan.what,
                       reason=f"{plan.target_app!r} is not in the allowed apps")
        elif plan.problem:
            r = Result(plan.problem_status, plan.candidate_id, plan.kind, plan.what, reason=plan.problem)
        elif dry_run:
            r = Result(DRY_RUN, plan.candidate_id, plan.kind, plan.what)
        else:
            try:
                r = plan.run()
            except Exception as e:             # an executor must never take the session down
                r = _fail(plan, f"{type(e).__name__}: {e}")
        r.ms = round((time.perf_counter() - t) * 1000, 1)
        return r

    # -- app
    def _plan_app(self, c, screen, ex, pending) -> Plan:
        target = ex.get("path") or c.text
        p = Plan(c.id, "app", f"open {target}" if self._is_win else f"open -a {target}", c.text)
        path = ex.get("path") or ""
        is_virtual = self._is_win and (
            path.lower().startswith(("shell:", "ms-"))
            or (not os.path.isabs(path) and path.lower().endswith(".exe"))
        )
        if path and not is_virtual and not os.path.exists(path) and not ex.get("running"):
            p.problem = f"{path} is gone"

        def run():
            f = self.ops.activate(target)
            ok = bool(f) and ((f.get("name") or "").casefold() == c.text.casefold()
                              or (ex.get("bundle_id") and f.get("bundle_id") == ex.get("bundle_id")))
            return _ok(p, post=f"front app is {f.get('name')!r}") if ok else _fail(p, f"front app is {f!r}")
        p.run = run
        return p

    # -- menu
    def _plan_menu(self, c, screen, ex, pending) -> Plan:
        path = ex.get("path") or c.text.split(" > ")
        p = Plan(c.id, "menu", "menu " + " > ".join(path), screen.front.get("name", ""))
        if ex.get("enabled") is False:
            p.problem = "the menu item is disabled"

        def run():
            el = screen.handle(c.id)
            err = self.ops.perform(el, "AXPress") if el is not None else None
            if err == 0:
                return _ok(p)
            el = self.ops.menu_item(screen.front.get("pid"), path)        # the handle went stale
            if el is None:
                return _fail(p, "the menu item is no longer there")
            err = self.ops.perform(el, "AXPress")
            return _ok(p, post="found again by its path") if err == 0 else _fail(p, f"AXPress error {err}")
        p.run = run
        return p

    # -- element
    def _plan_element(self, c, screen, ex, pending) -> Plan:
        el = screen.handle(c.id)
        role = ex.get("role") or c.detail
        is_text = role in TEXT_ROLES
        p = Plan(c.id, "element", f"{'focus' if is_text else 'press'} {role} {c.text!r}", screen.front.get("name", ""))
        if el is None:
            p.problem = "no accessibility handle for this element (capture without handles?)"
        elif ex.get("enabled") is False:
            p.problem = "the element is disabled"

        # "play <something>" in Spotify, and the thing on the screen is a link (a tile on Home): the press only
        # opens its page. Owner, 2026-12-15: "it correctly selects it once, but then doesnt hit the play button
        # on the next screen to actually start playing that". So the page's own Play follows.
        then_play = (not is_text and role in ("AXLink", "link") and self._is_spotify(screen.front)
                     and says_play(pending) and not _norm(c.text).startswith(("play", "pause")))
        if then_play:
            p.what += ", then its page's Play"

        def run():
            if is_text:
                err = self.ops.set_attr(el, "AXFocused", True)
                if err != 0:
                    return _fail(p, f"could not focus it (error {err})")
                return _ok(p, post=f"focused={self.ops.attr(el, 'AXFocused')!r}")
            if "AXPress" in self.ops.action_names(el):
                before = self._spotify_before(screen.front.get("pid")) if then_play else None
                err = self.ops.perform(el, "AXPress")
                if err == 0 and then_play:
                    return self._spotify_page_play(p, c.text, screen.front.get("pid"), before)
                return _ok(p) if err == 0 else _fail(p, f"AXPress error {err}")
            f = ex.get("frame")
            if f and T.has_area(f):
                self.ops.click(f[0] + f[2] / 2, f[1] + f[3] / 2)
                return _ok(p, fallback="coordinates")
            return _fail(p, "no AXPress action and no frame to click")
        p.run = run
        return p

    # -- tab
    def _plan_tab(self, c, screen, ex, pending) -> Plan:
        b, w, i = ex.get("browser"), ex.get("window"), ex.get("index")
        p = Plan(c.id, "tab", f"{b}: window {w} tab {i} ({c.detail})", b or "")
        if not (b and w and i):
            p.problem = "the tab has no browser / window / index"
            return p
        flavor = "safari" if b == "Safari" else "chromium"
        js = (f'var a = Application({_q(b)}); var w = a.windows[{int(w) - 1}]; '
              + (f"w.currentTab = w.tabs[{int(i) - 1}];" if flavor == "safari" else f"w.activeTabIndex = {int(i)};")
              + " a.activate();")

        def run():
            if self._is_win:
                from ..win.tabs import switch_tab_win
                ok = switch_tab_win(self.ops.reader, b, int(w), int(i), c.text)
                return _ok(p) if ok else _fail(p, f"could not switch to tab {i} in {b}")
            r = self.ops.osascript(js, js=True)
            return _ok(p) if r.returncode == 0 else _fail(p, (r.stderr or "").strip()[:200])
        p.run = run
        return p

    # -- system
    def _plan_system(self, c, screen, ex, pending) -> Plan:
        slug = c.id.split(":", 1)[1].rsplit("-", 1)[0] if c.id.startswith("sys:") else c.id
        p = Plan(c.id, "system", c.text, "system")
        if self._is_win:
            if slug not in WIN_SUPPORTED_SYSTEM:
                p.problem = UNSUPPORTED_SYSTEM.get(slug, f"system action {slug!r} is not supported on Windows")
                p.problem_status = UNSUPPORTED
                return p
            p.what = f"{c.text} (windows: {slug})"

            def run_win():
                ok, info = self.ops.system_action(slug, shot_dir=self.shot_dir)
                return _ok(p, post=info or None) if ok else _fail(p, info or f"{slug} failed")
            p.run = run_win
            return p
        if slug in UNSUPPORTED_SYSTEM or slug not in SYSTEM:
            p.problem = UNSUPPORTED_SYSTEM.get(slug, f"system action {slug!r} has no executor")
            p.problem_status = UNSUPPORTED
            return p
        how, arg = SYSTEM[slug]
        p.what = f"{c.text} ({how}: {arg if not isinstance(arg, list) else ' '.join(arg)})"

        def run():
            if how == "media":
                self.ops.media_key(arg)
                return _ok(p)
            if how == "key":
                self.ops.key(arg)
                return _ok(p)
            if how == "app":
                f = self.ops.activate(arg)
                return _ok(p, post=f"front app is {(f or {}).get('name')!r}")
            if how == "wifi":
                return self._wifi(p)
            if how == "cmd":
                shot = os.path.join(os.path.expanduser(self.shot_dir),
                                    f"Screenshot fastcu {datetime.now():%Y-%m-%d at %H.%M.%S}.png")
                r = self.ops.run([a.replace("{shot}", shot) for a in arg])
            else:
                r = self.ops.osascript(arg)
            if r.returncode != 0:
                return _fail(p, (r.stderr or "").strip()[:200])
            post = None
            if slug.startswith("volume") or slug == "mute":
                q = self.ops.osascript("get volume settings")
                post = (q.stdout or "").strip()[:120] or None
            return _ok(p, post=post)
        p.run = run
        return p

    def _wifi(self, p: Plan) -> Result:
        r = self.ops.run(["/usr/sbin/networksetup", "-getairportpower", "en0"])
        if r.returncode != 0:
            return _fail(p, (r.stderr or r.stdout or "").strip()[:200])
        on = (r.stdout or "").strip().lower().endswith("on")
        r = self.ops.run(["/usr/sbin/networksetup", "-setairportpower", "en0", "off" if on else "on"])
        return _ok(p, post=f"Wi-Fi was {'on' if on else 'off'}") if r.returncode == 0 else \
            _fail(p, (r.stderr or "").strip()[:200])

    # -- route
    def _plan_route(self, c, screen, ex, pending) -> Plan:
        base = c.id.rsplit("-", 1)[0] if c.id not in ROUTES and c.id not in UNSUPPORTED_ROUTES else c.id
        sk = SK.parse(pending.split()) if base == SK.WEB_OPEN else None
        if sk is not None:                       # a known site or a mail draft: the address comes from the memory
            p = Plan(c.id, "route", sk.what, "Finder" if sk.kind == "folder" else "web", slots={c.slots[0] if c.slots else "url": sk.value},
                     slots_source="memory", slots_ms=0.0, label=sk.label, problem=sk.problem, skill=sk.kind)
            p.run = lambda: self._open_known(p, sk)
            return p
        t = time.perf_counter()
        values, source = SL.fill_route(c, pending, self.slots)
        ms = (time.perf_counter() - t) * 1000
        app = ROUTES.get(base, (None, None))[1] or screen.front.get("name", "")
        p = Plan(c.id, "route", f"{c.text} {values}", app, slots=values, slots_source=source, slots_ms=ms)
        if base in UNSUPPORTED_ROUTES or base not in ROUTES:
            p.problem = UNSUPPORTED_ROUTES.get(base, f"route {base!r} has no executor")
            p.problem_status = UNSUPPORTED
            return p
        if c.slots and not all(values.values()):
            p.problem = f"no value for slot(s) {list(c.slots)} in {pending!r}"
            return p
        how = ROUTES[base][0]
        v = next(iter(values.values()), "")
        front = (screen.front.get("name") or "").casefold()
        if how in ("type", "terminal_run") and (front in TERMINAL_APPS or how == "terminal_run"):
            p.confirm_reason = "types into a terminal"
        p.what = {"web_search": f"open the default browser on a web search for {v!r}",
                  "web_open": f"open {spoken_url(v)} in the default browser",
                  "type": f"type {v!r} into the focused field of {screen.front.get('name')}",
                  "aside_search": f"Aside: search for {v!r}",
                  "aside_open": f"Aside: open {spoken_url(v)}",
                  "go_to_folder": f"open the folder {v!r} in Finder",
                  "spotify_search": f"Spotify: search for {v!r}",
                  "spotify_play": f"Spotify: play the top result for {v!r}",
                  "notes_new": f"Notes: new note {v!r}",
                  "terminal_run": f"Terminal: run {v!r} in the front window"}[how]
        if how in ("web_open", "aside_open") and not spoken_url(v).split("://", 1)[1][:1].isalnum():
            p.problem = f"{v!r} does not read as a web address"
            return p
        if how == "go_to_folder":
            folder = find_folder(v)
            if folder is None:
                p.problem = f"no folder named {v!r} in the home folder"
                return p
            p.what = f"open the folder {folder} in Finder"
        here = how in ("web_search", "aside_search") and not web_said(pending, v)
        if here:
            p.what = f"search for {v!r}: in the page in front when it has a search field, else on the web"
        p.run = lambda: self._route(p, how, v, screen, here)
        return p

    def _route(self, p: Plan, how: str, v: str, screen: Screen, here: bool = False) -> Result:
        o = self.ops
        if how == "type":
            pid = screen.front.get("pid")
            el, why = self._typing_target(pid)
            if el is None:
                return _fail(p, why)
            v = self._lead_space(pid, el, o.selection(el)) + v
            err = o.set_attr(el, "AXSelectedText", v)
            if err != 0 and self._is_win:
                o.type_text(v)
                return _ok(p, post="typed via SendInput")
            if err != 0:
                return _fail(p, f"could not insert the text (error {err})")
            got = o.attr(el, "AXValue")
            return _ok(p, post="text is in the field" if isinstance(got, str) and v in got else "could not read it back")
        if how in ("web_search", "aside_search") and here:
            done = self._search_here(v)                    # the page in front has its own search field: use it
            if done:
                return _ok(p, post=done)
        if how == "web_search":
            url = "https://www.google.com/search?q=" + urllib.parse.quote_plus(v)
            r = self._open_url_or_path(url, SK.browser()) if self._is_win else o.run(_open_argv(url))
        elif how == "web_open":
            url = spoken_url(v)
            r = self._open_url_or_path(url, SK.browser()) if self._is_win else o.run(_open_argv(url))
        elif how == "aside_search":
            url = "https://www.google.com/search?q=" + urllib.parse.quote_plus(v)
            r = self._open_url_or_path(url, "Aside") if self._is_win else o.run(["/usr/bin/open", "-a", "Aside", url])
        elif how == "aside_open":
            url = spoken_url(v)
            r = self._open_url_or_path(url, "Aside") if self._is_win else o.run(["/usr/bin/open", "-a", "Aside", url])
        elif how == "go_to_folder":
            r = self._open_url_or_path(find_folder(v))
        elif how == "spotify_search":
            r = self._open_url_or_path("spotify:search:" + urllib.parse.quote(v))
        elif how == "spotify_play":
            return self._spotify_play(p, v, search=True)
        elif how == "notes_new":
            if self._is_win:
                o.activate("Notepad")
                o.key("ctrl-n")
                o.wait(0.2)
                o.type_text(v)
                return _ok(p, post="typed into Notepad")
            r = o.osascript(f'tell application "Notes" to make new note with properties {{body:{_q(v)}}}')
        elif how == "terminal_run":
            if self._is_win:
                o.type_text(v)
                o.wait(0.05)
                o.key("return")
                return _ok(p, post="entered into terminal")
            r = o.osascript(f'tell application "Terminal" to do script {_q(v)} in front window')
        else:
            return _fail(p, f"no executor for {how}")
        return _ok(p) if r.returncode == 0 else _fail(p, (r.stderr or "").strip()[:200])


    # -- a site or a mail draft from the memory rules (fastcu.skills)
    def _open_known(self, p: Plan, sk) -> Result:
        o = self.ops
        if sk.kind == "draft":
            done = self._compose_here(sk)                  # Gmail is the page in front: its own Compose, no new tab
            if done:
                return _ok(p, post=done)
        if self._is_win:
            r = self._open_url_or_path(sk.url, None if sk.kind == "folder" else SK.browser())
        else:
            r = o.run(["/usr/bin/open", sk.url] if sk.kind == "folder" else _open_argv(sk.url))
        if r.returncode != 0:
            return _fail(p, (r.stderr or "").strip()[:200] or f"could not open the {'folder' if sk.kind == 'folder' else 'browser'}")
        if sk.kind != "draft":
            return _ok(p)
        return _ok(p, post=self._wait_compose())

    def _wait_compose(self) -> str:
        """After Gmail's compose address was opened: wait (bounded) until the keyboard focus is in a text field
        of the page, then move it to the message body, so that "type ..." right after lands in the draft and
        not in the address bar of a page that is still loading. Nothing is typed and nothing is sent here."""
        o, t0 = self.ops, time.monotonic()
        seen = "the page did not show a field to type into"
        while time.monotonic() - t0 < COMPOSE_WAIT_S:
            pid = (o.front() or {}).get("pid")
            if pid is not None:
                self._web_tree(pid)                      # a Chromium browser shows its page's fields only when asked
            el = o.focused_element(pid) if pid is not None else None
            if el is not None and o.attr(el, "AXRole") in TEXT_FIELD_ROLES and _in_web_page(o, el):
                if _compose_body(o, el) or self._focus_body(pid):
                    return "the draft is open, the cursor is in the message"
                for tabs in range(COMPOSE_TABS + 1):
                    if _compose_body(o, el):
                        return "the draft is open, the cursor is in the message"
                    if tabs < COMPOSE_TABS:
                        o.key("tab")                          # To -> Subject -> Message Body
                        o.wait(COMPOSE_POLL_S)
                        el = o.focused_element(pid)
                    if el is None:
                        break
                return "the draft is open; the cursor may not be in the message"
            o.wait(COMPOSE_POLL_S)
        return seen

    # -- the page in front: act in it before opening anything (owner, 2026-12-15: "it opens a new tab with a new
    # link instead of doing stuff on the current page ... on linkedin it searched through google instead of just
    # typing and pressing enter in the linkedin searchbar"). Accessibility only: no AppleScript, no browser API.
    def _page(self, pid):
        """(web area, host) of the page in the front window of app `pid`; (None, "") when it shows no page."""
        o = self.ops
        if pid is None:
            return None, ""
        app = self._web_tree(pid)
        if app is None:
            return None, ""
        web = None
        el = o.focused_element(pid)
        for _ in range(40):                                # the page the keyboard focus is in, if it is in one
            if el is None:
                break
            if o.attr(el, "AXRole") == "AXWebArea":
                web = el
                break
            el = o.attr(el, "AXParent")
        if web is None:                                    # no focus in a page: the biggest page of the window
            def area(e):                                   # (a browser's side panel can be a small page of its own)
                size = o.attr(e, "AXSize") or [0, 0]
                return float(size[0]) * float(size[1])
            webs = self._find_all(o.attr(app, "AXFocusedWindow"), lambda e: o.attr(e, "AXRole") == "AXWebArea", 800, 6)
            web = max(webs, key=area) if webs else None
        if web is None:
            return None, ""
        url = o.attr(web, "AXURL")
        url = str(getattr(url, "absoluteString", lambda: url)() or "") if url is not None else ""
        return web, (urllib.parse.urlsplit(url).hostname or "").casefold()

    def _find(self, root, want, limit: int = PAGE_SCAN_NODES):
        """The first element under `root` (breadth first, at most `limit` nodes) that `want` accepts."""
        todo, seen = [root], 0
        while todo and seen < limit:
            el = todo.pop(0)
            seen += 1
            if el is None:
                continue
            if want(el):
                return el
            todo.extend(self.ops.attr(el, "AXChildren") or [])
        return None

    def _focus_in_page(self, pid, el, want) -> bool:
        return self._focus_in(pid, el, want, page=True)

    def _focus_in(self, pid, el, want, page: bool = False) -> bool:
        """Give `el` the keyboard focus (AXFocused, else a click in its middle) and check that the focus is now
        in an element that `want` accepts (page: and that is inside a web page)."""
        o = self.ops

        def there():
            f = o.focused_element(pid)
            return f is not None and want(f) and (not page or _in_web_page(o, f))
        for how in ("focus", "click"):
            try:
                if how == "focus":
                    o.set_attr(el, "AXFocused", True)
                else:
                    pos, size = o.attr(el, "AXPosition"), o.attr(el, "AXSize")
                    if not pos or not size:
                        return False
                    o.click(pos[0] + size[0] / 2, pos[1] + size[1] / 2)
            except RuntimeError:                           # the screen is locked: stop, the caller reports it
                raise
            except Exception:
                continue
            until = time.monotonic() + FOCUS_WAIT_S
            while True:
                if there():
                    self.focus_how = how
                    return True
                if time.monotonic() >= until:
                    break
                o.wait(PAGE_POLL_S)
        return False

    def _find_all(self, root, want, limit: int = PAGE_SCAN_NODES, most: int = 12) -> list:
        """Every element under `root` that `want` accepts (breadth first; stops at `limit` nodes or `most` hits)."""
        todo, seen, hits = [root], 0, []
        while todo and seen < limit and len(hits) < most:
            el = todo.pop(0)
            seen += 1
            if el is None:
                continue
            if want(el):
                hits.append(el)
            todo.extend(self.ops.attr(el, "AXChildren") or [])
        return hits

    def _typing_target(self, pid):
        """(element, "") for the text field the keyboard focus is in. When the focus is not in a text field
        (owner, 2026-12-15: "if I ask it to type something and its not focused on a field it could probably
        figure it out right?"): the ONE obvious field of the window in front gets the focus first: the only
        text field of the page (else of the window), or the only text area (the document, the message) among
        several fields. More than one candidate, or none: (None, why); nothing is guessed."""
        o = self.ops
        el = o.focused_element(pid)
        role = o.attr(el, "AXRole") if el is not None else None
        if role in TEXT_FIELD_ROLES:
            return el, ""
        app = self._web_tree(pid)
        win = o.attr(app, "AXFocusedWindow") if app is not None else None
        if win is None:
            return None, f"the focused element is not a text field ({role})"
        web, _ = self._page(pid)

        def usable(e):
            if o.attr(e, "AXRole") not in TEXT_FIELD_ROLES or o.attr(e, "AXEnabled") is False:
                return False
            if web is None and _is_search_field(o, e):     # an app's toolbar search is not "where the text goes"
                return False
            size = o.attr(e, "AXSize")
            return not size or (size[0] > 1 and size[1] > 1)
        fields = self._find_all(web if web is not None else win, usable)
        if not fields:
            return None, "there is no text field here to type into"
        areas = [e for e in fields if o.attr(e, "AXRole") == "AXTextArea"]
        pick = fields[0] if len(fields) == 1 else areas[0] if len(areas) == 1 else None
        if pick is None:
            return None, f"click where the text should go first; there are {len(fields)} text fields here"
        role = o.attr(pick, "AXRole")
        if not self._focus_in(pid, pick, lambda e: o.attr(e, "AXRole") == role):
            return None, "the text field here did not take the cursor; click in it first"
        el = o.focused_element(pid)
        if getattr(self, "focus_how", "") == "click" and o.attr(el, "AXValue"):
            o.key(self._doc_end_key())                     # a click lands mid-text: new text goes at the end
            o.wait(0.05)
        return el, ""

    def _search_here(self, q: str) -> str:
        """Type `q` into the search field of the page in front and press Return. "" when the front app shows
        no page, the page has no search field, or the field does not take the focus (the caller then searches
        the web as before; nothing was typed)."""
        o = self.ops
        pid = (o.front() or {}).get("pid")
        web, host = self._page(pid)
        if web is None:
            return ""
        field = self._find(web, lambda e: _is_search_field(o, e))
        if field is None or not self._focus_in_page(pid, field, lambda e: _is_search_field(o, e)):
            return ""
        if o.attr(o.focused_element(pid), "AXValue"):
            o.key(self._select_all_key())                  # an earlier search is replaced, not added to
            o.wait(0.05)
        o.type_text(q)
        o.wait(0.15)
        o.key("return")
        return f"searched {host or 'the page in front'} with its own search field"

    def _compose_here(self, sk) -> str:
        """A draft when Gmail is the page in front: press Gmail's own Compose button, put the address in To, move
        the cursor to the message body. "" when Gmail is not in front or shows no Compose button (the caller
        then opens the compose address as before). Nothing presses Send and no Return is pressed."""
        o = self.ops
        to = (urllib.parse.parse_qs(urllib.parse.urlsplit(sk.url).query).get("to") or [""])[0]
        want_host = (urllib.parse.urlsplit(sk.url).hostname or "").casefold()
        pid = (o.front() or {}).get("pid")
        web, host = self._page(pid)
        if web is None or not to or host != want_host:
            return ""
        button = self._find(web, lambda e: o.attr(e, "AXRole") == "AXButton" and _ax_label(o, e).strip() == "compose")
        before = o.focused_element(pid)                    # where the cursor was before the draft opened
        if button is None or o.perform(button) != 0:
            return ""

        def named_to(e):
            return o.attr(e, "AXRole") in TEXT_FIELD_ROLES and \
                re.search(r"\b(to|recipients)\b", _ax_label(o, e)) is not None

        def is_to(e):                                      # the To field by its label, or (Gmail does not always
            if named_to(e):                                # label it) the field the new draft moved the cursor to
                return True
            return o.attr(e, "AXRole") in TEXT_FIELD_ROLES and not (before is not None and _same_element(before, e)) \
                and not re.search(r"\b(subject|message body|search)\b", _ax_label(o, e))
        until, el = time.monotonic() + PAGE_WAIT_S, None
        while time.monotonic() < until:                    # Gmail puts the cursor in To when the draft opens
            el = o.focused_element(pid)
            if el is not None and is_to(el) and _in_web_page(o, el):
                break
            el = None
            o.wait(PAGE_POLL_S)
        if el is None:
            field = self._find(web, named_to)
            if field is None or not self._focus_in_page(pid, field, named_to):
                return "pressed Compose in the Gmail page in front; the To field did not take the cursor"
        o.type_text(to)
        o.wait(0.2)
        if self._focus_body(pid):
            return "the draft is open in the Gmail page in front, the cursor is in the message"
        return "the draft is open in the Gmail page in front; the cursor may not be in the message"

    # -- Spotify: play the top result of a search (no Web API, no AppleScript, no sign-in): the desktop app's
    # accessibility tree, which Spotify (Chromium) builds only once AXManualAccessibility is set on it.
    def _spotify_pid(self):
        for a in self.ops.running_apps():
            if a.get("regular") and self._is_spotify(a):
                return a.get("pid")
        return None

    def _focus_body(self, pid) -> bool:
        """Put the keyboard focus straight into the draft's message body (AXFocused on Gmail's "Message Body"):
        on the real page (Aside, 2026-12-15) Gmail focuses Subject and a Tab from there lands on a group of the
        page, not in the body. No key is pressed. False when the body is not found or does not take the focus."""
        o = self.ops
        try:
            win = o.attr(o.app_element(pid), "AXFocusedWindow")
        except Exception:
            return False
        todo, seen, body = [win], 0, None
        while todo and seen < COMPOSE_SCAN_NODES and body is None:
            el = todo.pop(0)
            seen += 1
            if el is None:
                continue
            if o.attr(el, "AXRole") in TEXT_FIELD_ROLES and _compose_body(o, el):
                body = el
                break
            todo.extend(o.attr(el, "AXChildren") or [])
        if body is None:
            return False
        try:
            o.set_attr(body, "AXFocused", True)
        except Exception:
            return False
        for _ in range(4):
            o.wait(COMPOSE_POLL_S / 2)
            el = o.focused_element(pid)
            if el is not None and _compose_body(o, el):
                return True
        return False

    def _web_tree(self, pid):
        """Ask a Chromium app (Aside, Chrome, Arc, Spotify...) for its web contents' accessibility tree, once per
        process: AXManualAccessibility, and AXEnhancedUserInterface when that one is refused (it can slow window
        animations, so only as the fallback). Harmless for other apps. Returns the app element or None."""
        flagged = self.__dict__.setdefault("_web_flagged", {})
        try:
            app = self.ops.app_element(pid)
        except Exception:
            return None
        if pid not in flagged:
            ok = False
            for attr in ("AXManualAccessibility", "AXEnhancedUserInterface"):
                try:
                    ok = self.ops.set_attr(app, attr, True) == 0
                except Exception:
                    ok = False
                if ok:
                    break
            flagged[pid] = ok
        return app

    def _spotify_tree(self, pid=None, again: bool = False):
        """Spotify (Chromium) builds its accessibility tree only for a client that asks, once per process, and
        it takes a few seconds the first time. Both flags: AXManualAccessibility is refused by some versions.
        `again`: the tree has collapsed (Spotify drops its page's tree while hidden or in the background and
        does not rebuild it by itself when read: owner's Mac, 2026-12-15): ask anew, off and on."""
        pid = pid or self._spotify_pid()
        if pid is None:
            return None
        app = self.ops.app_element(pid)
        if again or getattr(self, "_spotify_flagged", None) != pid:
            for attr, value in ((("AXEnhancedUserInterface", False),) if again else ()) + (
                    ("AXManualAccessibility", True), ("AXEnhancedUserInterface", True)):
                try:
                    self.ops.set_attr(app, attr, value)
                except Exception:
                    pass
            self._spotify_flagged = pid
        return app

    def _spotify_play(self, p: Plan, q: str, search: bool = True) -> Result:
        """Open spotify:search:<q> (unless the live search already did), wait (bounded) until the results for
        `q` show, press the top result's Play, and check that the player says Pause (it plays)."""
        o, t0 = self.ops, time.monotonic()
        q = spotify_query(q)
        if search:
            r = self._open_url_or_path("spotify:search:" + urllib.parse.quote(q))
            if r.returncode != 0:
                return _fail(p, (r.stderr or "").strip()[:200] or "could not open Spotify's search")
        deadline, scan, pid = t0 + SPOTIFY_WAIT_S, {}, None
        last_text, since = None, t0
        press, played, last_card, card_since = None, "", None, t0
        asked_at, asks, searched_at, searches, off_n = t0 - SPOTIFY_REASK_S, 0, t0, 1, 0
        see_text, see_since, seen_page, seen_row = None, t0, None, None
        while True:
            pid = pid or self._spotify_pid()
            if pid is not None:
                if getattr(self, "_spotify_flagged", None) != pid:
                    asked_at = time.monotonic()                # asked for the first time just now: give it a moment
                app = self._spotify_tree(pid)
                scan = spotify_scan(o, app)
                now = time.monotonic()
                off = isinstance(scan.get("field"), str) and _norm(scan["field"]) != _norm(q)
                off_n = off_n + 1 if off else 0
                if scan.get("nodes", 0) < SPOTIFY_TREE_NODES:
                    if deadline - t0 < SPOTIFY_WAIT_S + SPOTIFY_TREE_S:
                        deadline += SPOTIFY_TREE_S             # the tree is still being built (first time: ~4 s)
                    if now - asked_at >= SPOTIFY_REASK_S and asks < SPOTIFY_REASKS:
                        # ... or it has collapsed (Spotify was hidden or behind): it does not come back by
                        # itself, but it does about a third of a second after being asked again (owner's Mac,
                        # 2026-12-15), so ask at once
                        asked_at, asks = now, asks + 1
                        self._spotify_tree(pid, again=True)
                        deadline = max(deadline, now + SPOTIFY_TREE_S)
                elif search and searches < 2 and off_n >= 2 and (asks or now - searched_at >= SPOTIFY_RESEARCH_S):
                    # the page is there but not on this search (Spotify was just brought forward and stayed on
                    # its home page): search once more; at once when the tree had to be asked for again
                    searched_at, searches = now, 2
                    self._open_url_or_path("spotify:search:" + urllib.parse.quote(q))
                    deadline = max(deadline, now + SPOTIFY_WAIT_S)
                # only on the page of THIS search: the field reads the query. (Until 2026-12-15 a tree without
                # a field, or a top result without text, was taken after a wait: on the owner's Mac that
                # clicked the first Play of Spotify's Home page while the search was still loading.)
                field_ok = isinstance(scan["field"], str) and _norm(scan["field"]) == _norm(q)
                text = scan.get("top_text", "") if scan["top"] is not None else None
                if text != last_text:
                    last_text, since = text, now
                # the field shows the new search before the list below it re-renders: press only when the top
                # result belongs to this query and has stayed the same for a moment (not the previous search's)
                if scan["top"] is not None and field_ok and now - since >= SPOTIFY_STABLE_S and \
                        text and result_matches(q, text):
                    press = scan["top"]
                    break
                # the top result has no Play button of its own (a genre, for "play some jazz"): the first
                # result card that belongs to the query and has its own button ("Play Jazz Classics")
                card = next(((b, name) for b, name in scan.get("cards", []) if _card_matches(q, name)), None) \
                    if scan["top"] is None and field_ok else None
                if (card[1] if card else None) != last_card:
                    last_card, card_since = (card[1] if card else None), now
                if card is not None and now - t0 >= SPOTIFY_CARD_S and now - card_since >= SPOTIFY_STABLE_S:
                    press, played = card
                    break
                # the top result is something else ("play jazz": a music video came first): the first result
                # with its own button that belongs to the query, from the whole list
                if scan["top"] is not None and text and field_ok and not result_matches(q, text) and \
                        now - searched_at >= SPOTIFY_CARD_S and now - since >= SPOTIFY_STABLE_S:
                    full = spotify_scan(o, app, all_cards=True)
                    card = next(((b, name) for b, name in full.get("cards", []) if _card_matches(q, name)), None)
                    if card is not None and full.get("top_text", "") == text:
                        scan, (press, played) = full, card
                        break
                # the same page, looked at (the picture of the window, read on the device): it does not wait
                # for Spotify's tree, which is gone for a while after Spotify comes forward
                seen = self._look(pid)
                if seen is not None:
                    page = SEE.spotify_page(seen, q)
                    rows = page["rows"] if page["search"] else []
                    # the first result when it belongs to the query, else (a moment later) the first that does
                    row = next((r for i, r in enumerate(rows) if r["play"] is not None and (
                        result_matches(q, r["text"]) if i == 0 else
                        now - searched_at >= SPOTIFY_CARD_S and _card_matches(q, r["title"]))), None)
                    key = (rows[0]["text"], row["text"]) if row is not None else None
                    if key != see_text:
                        see_text, see_since = key, now
                    if row is not None and now - see_since >= SPOTIFY_STABLE_S:
                        seen_page, seen_row = page, row
                        break
                    if search and searches < 2 and scan.get("field") is None and not page["field"] and \
                            now - searched_at >= SPOTIFY_SEE_RESEARCH_S:
                        searched_at, searches = now, 2      # the window still does not show this search
                        self._open_url_or_path("spotify:search:" + urllib.parse.quote(q))
                        deadline = max(deadline, now + SPOTIFY_WAIT_S)
            if time.monotonic() >= deadline:
                if pid is None:
                    why = "Spotify is not running"
                elif scan.get("top") is not None and last_text and not result_matches(q, last_text):
                    why = (f"Spotify's top result ({last_text[:60]!r}) is not {q!r}: nothing played, the search "
                           f"is left showing")
                    return _fail(p, why)
                elif scan.get("nodes"):
                    why = f"no Play button for {q!r} in Spotify's results"
                else:
                    why = "Spotify shows no accessibility tree (AXManualAccessibility was refused)"
                return _fail(p, f"{why} within {deadline - t0:.0f} s")
            o.wait(SPOTIFY_POLL_S)
        if seen_page is not None:
            return self._spotify_see_play(p, q, pid, app, scan, seen_page, seen_row)
        # the result's own Play, then (if the player does not take it up) the next results that belong to the
        # query and have a named button. Owner, 2026-12-15: "it just played the currently selected song instead
        # of what i told it to do": the first row's Play did not start the album, the player resumed its own.
        row = scan.get("top_row") if press is scan.get("top") else \
            next((r for (b, _), r in zip(scan.get("cards", []), scan.get("card_rows", [])) if b is press), None)
        tries = [(press, played or last_text or "", played, row)]
        before, was, player, pressed_any, i, how = scan.get("now"), scan.get("transport"), {}, False, -1, ""
        while i + 1 < min(len(tries), SPOTIFY_TRIES):
            i += 1
            button, text, name, row = tries[i]
            how = self._spotify_start(button, row, pid)
            if not how and i == 0 and len(tries) == 1:
                return _fail(p, "could not press Play on the result")
            if not how:
                continue
            pressed_any = True
            until = time.monotonic() + SPOTIFY_PLAYING_WAIT_S
            while True:
                player = spotify_scan(o, app, want_top=False)
                started = spotify_started(player, before, q, text)
                if started or (started is None and player["transport"] == "pause"):
                    via = " (clicked the result)" if how == "click" else ""
                    if name and i:
                        return _ok(p, post=f"playing {name!r} (the first result did not start){via}")
                    return _ok(p, post=(f"playing {name!r} (the top result has no Play button)" if name
                                        else "playing") + via)
                if time.monotonic() >= until:
                    break
                o.wait(SPOTIFY_POLL_S)
            if player.get("now") is None:                      # no now-playing bar to read: as far as can be told
                return _ok(p, post="pressed Play; the player did not say it is playing")
            if i == 0:                                         # the other results that belong to the query
                more = spotify_scan(o, app, all_cards=True)
                tries += [(b, nm, nm, r) for (b, nm), r in zip(more.get("cards", []), more.get("card_rows", []))
                          if nm != played and _card_matches(q, nm)]
        if not pressed_any:
            return _fail(p, "could not press Play on any result")
        resumed = was == "play" and player.get("transport") == "pause" and player.get("transport_el") is not None
        if resumed:                                            # it went on with what was loaded before: pause it again
            o.perform(player["transport_el"])
        loaded = (player.get("now") or "")[:60]
        return _fail(p, f"Spotify did not start {q!r}: the player stayed on {loaded!r}"
                        + (" (paused again)" if resumed else "") + "; the search is left showing")

    def _spotify_start(self, button, row, pid) -> str:
        """Start one search result the way a person does (owner, 2026-12-15: "it should click the actual song
        in the search results"): the pointer goes to the result's own Play control and clicks it. Only that
        control is ever clicked (never the title, a link, or the library button next to it), and only while
        Spotify is the app in front, its window is on this Space, and the control is inside the window and
        its row (a click anywhere else would land in another app). Otherwise, or when the control has no
        frame (a row scrolled out of view), the accessibility press. Returns how: "click" | "press" | ""."""
        o = self.ops
        win = self._spotify_front(pid)
        bf, rf = _frame(o, button), _frame(o, row)
        if win is not None and bf and _inside(bf, win) and (rf is None or _inside(bf, rf)):
            x, y = bf[0] + bf[2] / 2, bf[1] + bf[3] / 2
            o.mouse_move(x, y)                               # a person's pointer is on the result first
            o.wait(SPOTIFY_HOVER_S)
            bf2 = _frame(o, button)                          # the list moved meanwhile: not this click
            if bf2 and abs(bf2[0] - bf[0]) < 2 and abs(bf2[1] - bf[1]) < 2:
                o.click(x, y)
                return "click"
        return "press" if o.perform(button) == 0 else ""

    def _spotify_front(self, pid):
        """The frame of Spotify's window once Spotify is the app in front with its window on this Space, else
        None. Right after "open spotify and play ...", Spotify is still coming to the front (or its window is
        on another Space until it does): wait for it (bounded), and ask for it once, before giving up."""
        o = self.ops
        until, asked = time.monotonic() + SPOTIFY_FRONT_S, False
        while True:
            front = o.front() or {}
            if front.get("pid") == pid:
                aw = o.attrs(o.app_element(pid), ("AXWindows", "AXMainWindow", "AXFocusedWindow"))
                if aw.get("AXWindows"):                      # empty: the window is on another Space
                    return _frame(o, aw.get("AXMainWindow") or aw.get("AXFocusedWindow") or aw["AXWindows"][0])
            now = time.monotonic()
            if now >= until:
                return None
            if not asked and now >= until - SPOTIFY_FRONT_S / 2:
                asked = True
                if self._is_win:
                    try:
                        o.activate("Spotify", timeout=2.0)
                    except Exception:
                        pass
                else:
                    o.run(["/usr/bin/open", "-b", SPOTIFY_BUNDLE])
            o.wait(SPOTIFY_POLL_S)

    # -- Spotify by looking at its window (fastcu.live.see): the picture stays in memory, only what was read
    # from it (text boxes, green circles) is used, and only a green Play circle is ever clicked.
    def _look(self, pid):
        if self.see is None or pid is None:
            return None
        try:
            return self.see.look(pid)
        except Exception:                                    # no eyes this time: the tree is still there
            return None

    def _see_click(self, pid, find) -> str:
        """Click the point that `find(look)` gives ((x, y, green circle or None), or None when the thing is
        no longer there), the way a person does: Spotify in front, the pointer on it first, then one click if
        it is still where it was (on the green circle, when one lights up under the pointer). Returns
        "click", "playing" (the circle shows Pause: it is already playing) or "" (nothing clicked)."""
        o = self.ops
        win = self._spotify_front(pid)
        look = self._look(pid)
        at = find(look) if win is not None and look is not None else None
        if at is None or not _inside((at[0] - 2, at[1] - 2, 4, 4), win):
            return ""
        if at[2] is not None and at[2].glyph == "pause":
            return "playing"
        o.mouse_move(at[0], at[1])
        o.wait(SPOTIFY_HOVER_S)
        look = self._look(pid)
        again = find(look) if look is not None else None
        if again is None or abs(again[0] - at[0]) > 6 or abs(again[1] - at[1]) > 6:
            return ""                                        # the page moved meanwhile: not this click
        disc = again[2] or SEE.disc_near(look, again[0], again[1])
        if disc is not None and disc.glyph == "pause":
            return "playing"
        x, y = (disc.cx, disc.cy) if disc is not None else again[:2]
        o.click(x, y)
        return "click"

    def _spotify_took(self, pid, app, before_ax, before_seen: str, words: str, find=None):
        """After a click: did the player take it up? True / False, or None when neither the tree nor the
        picture can tell. By the tree as before (`spotify_started`); else by the picture: the clicked circle
        now shows Pause, or the player's own button shows Pause and what is loaded changed or belongs to
        `words`."""
        o, until, told = self.ops, time.monotonic() + SPOTIFY_PLAYING_WAIT_S, None
        want = {w for w in _words(words) if w not in _QUERY_STOP and len(w) > 1}
        while True:
            player = spotify_scan(o, app, want_top=False)
            if player.get("now") is not None:
                told = bool(spotify_started(player, before_ax, words, ""))
            else:
                look = self._look(pid)
                if look is not None:
                    disc = find(look) if find is not None else None
                    now = _loaded(SEE.spotify_page(look, "")["now"])
                    if disc is not None and disc.glyph == "pause":
                        told = True
                    elif look.player:
                        told = look.player == "pause" and (now != _loaded(before_seen) or bool(now & want))
            if told or time.monotonic() >= until:
                return told
            o.wait(SPOTIFY_POLL_S)

    def _spotify_see_play(self, p: Plan, q: str, pid, app, scan: dict, page: dict, row: dict) -> Result:
        """The search results as seen: click the result's own Play (the first row's button, another row's
        cover), and check the player took it. Never a title, a link or the library button."""
        title, first = row["title"], row is page["rows"][0]

        def find(look):
            now = SEE.spotify_page(look, q)
            r = next((r for r in now["rows"] if r["title"] == title), None) if now["search"] else None
            return (r["play"][0], r["play"][1], r["disc"]) if r is not None and r["play"] is not None else None
        how = self._see_click(pid, find)
        name = "" if first else f" {title!r} (the top result is something else)"
        if how == "playing":
            return _ok(p, post=f"it is already playing{name}")
        if not how:
            return _fail(p, f"saw {row['text'][:60]!r} in Spotify's results but could not click its Play "
                            f"(Spotify is not in front, or the list moved)")

        def lit(look):
            at = find(look)
            return SEE.disc_near(look, at[0], at[1]) if at is not None else None
        took = self._spotify_took(pid, app, scan.get("now"), page["now"], q + " " + row["text"], lit)
        if took is False:
            return _fail(p, f"clicked Play on {row['text'][:60]!r}, but the player did not take it up; "
                            f"the search is left showing")
        return _ok(p, post=f"playing{name} (clicked the result on the screen)" if took else
                   f"clicked the Play of{name or ' the result'} on the screen; could not read the player")

    def _spotify_before(self, pid) -> dict:
        """What Spotify shows before a link is pressed: the page's own Play (by the tree and by the picture)
        and what the player has loaded, to tell the new page and a new track from the old ones."""
        app = self._spotify_tree(pid)
        scan = spotify_scan(self.ops, app)
        look = self._look(pid)
        return {"app": app, "top": (_frame(self.ops, scan.get("top")), scan.get("top_text")), "has_top":
                scan.get("top") is not None, "now": scan.get("now"),
                "disc": SEE.spotify_main_disc(look) if look is not None else None,
                "seen_now": SEE.spotify_page(look, "")["now"] if look is not None else ""}

    def _spotify_page_play(self, p: Plan, name: str, pid, before: dict) -> Result:
        """A link was pressed for "play <name>": its page opens. Wait (bounded) for the page's own Play (the
        first plain Play button in the tree, or the big green circle in the picture), click it, check."""
        o, t0, app = self.ops, time.monotonic(), before["app"]
        last, since, target, asked_at = None, t0, None, t0
        while target is None and time.monotonic() - t0 < SPOTIFY_PAGE_S:
            o.wait(SPOTIFY_POLL_S)
            now, cand, key = time.monotonic(), None, None
            scan = spotify_scan(o, app)
            if scan.get("nodes", 0) < SPOTIFY_TREE_NODES and now - asked_at >= SPOTIFY_REASK_S:
                asked_at = now
                self._spotify_tree(pid, again=True)
            if scan.get("top") is not None:
                key = ("tree", _frame(o, scan["top"]), scan.get("top_text"))
                if not before["has_top"] or key[1:] != before["top"]:
                    cand = ("tree", scan["top"])
            if cand is None:
                look = self._look(pid)
                disc = SEE.spotify_main_disc(look) if look is not None else None
                if disc is not None and not SEE.same_disc(disc, before["disc"]):
                    key, cand = ("seen", round(disc.cx / 6), round(disc.cy / 6)), ("seen", disc)
            if cand is None or key != last:
                last, since = (key if cand is not None else None), now
            elif now - since >= SPOTIFY_STABLE_S:
                target = cand
        if target is None:
            return _fail(p, f"opened {name[:60]!r}, but its page showed no Play button within "
                            f"{SPOTIFY_PAGE_S:.0f} s")
        find = None
        if target[0] == "tree":
            how = self._spotify_start(target[1], None, pid)
        else:
            def find(look):
                return SEE.spotify_main_disc(look)
            how = self._see_click(pid, lambda look: (lambda d: (d.cx, d.cy, d) if d is not None else None)(find(look)))
        if how == "playing":
            return _ok(p, post="opened its page; it is already playing")
        if not how:
            return _fail(p, f"opened {name[:60]!r}, but could not click its page's Play")
        took = self._spotify_took(pid, app, before["now"], before["seen_now"], name, find)
        if took is False:
            return _fail(p, f"opened {name[:60]!r} and clicked its Play, but the player did not take it up")
        return _ok(p, post="opened its page and started it" if took else
                   "opened its page and clicked its Play; could not read the player")

    # -- live text: begin / update / commit / cancel (every call returns a Result, never raises)
    def live(self, c: Candidate, screen: Screen, dry_run: bool = False) -> LiveText:
        """The live form of a free-text route on this screen (read-only checks). A route that cannot be
        typed live (no form, not allowed, a terminal that is not at an idle prompt) comes back in PREVIEW
        mode with the reason: the session then shows the text and runs the one-shot route at COMMIT.
        dry_run: Terminal is not asked whether its tab is busy (a dry run contacts no app; asking can
        raise a macOS permission prompt); the tab is taken as idle."""
        base = c.id if c.id in LIVE_FORMS or c.id in ROUTES or c.id in UNSUPPORTED_ROUTES else c.id.rsplit("-", 1)[0]
        front = screen.front.get("name") or ""
        app = ROUTES.get(base, (None, None))[1] or c.app or front
        form = LIVE_FORMS.get(base)
        if form is not None and self._is_win and base in WIN_LIVE_OPEN_KEY:
            from dataclasses import replace as _dc_replace
            form = _dc_replace(form, open_key=WIN_LIVE_OPEN_KEY[base])
        lt = LiveText(c.id, base, form or LiveForm(PREVIEW), PREVIEW,
                      LIVE_WHAT.get(base, c.text).format(app=front), app)
        lt.pid = screen.front.get("pid")
        lt.terminal = front.casefold() in TERMINAL_APPS or base == "route:terminal.run"
        if lt.terminal and base in ("route:type", "route:terminal.run"):
            lt.confirm_reason = "types into a terminal"
        if form is None:
            lt.reason = UNSUPPORTED_ROUTES.get(base) or f"route {base!r} has no live form"
            return lt
        if not self.allowed(lt):
            lt.reason = f"{app!r} is not in the allowed apps"
            return lt
        if form.mode == TYPE and lt.terminal:
            if not self._is_win and front.casefold() != "terminal":
                lt.reason = f"cannot check that {front or 'the front app'} is at an idle prompt"
                return lt
            busy = False if dry_run else self.ops.terminal_busy()
            if busy is not False:
                lt.reason = ("the front Terminal tab is busy (a command is running)" if busy
                             else "could not read whether the front Terminal tab is busy")
                return lt
        lt.mode = form.mode
        return lt

    def _live_do(self, lt: LiveText, what: str, fn, dry_run: bool) -> Result:
        t = time.perf_counter()
        if dry_run or not lt.typing:
            r = Result(DRY_RUN if dry_run else DONE, lt.candidate_id, "route", what)
        else:
            try:
                err = fn()
                r = Result(FAILED if err else DONE, lt.candidate_id, "route", what, reason=err or "")
            except Exception as e:             # an executor must never take the session down
                r = Result(FAILED, lt.candidate_id, "route", what, reason=f"{type(e).__name__}: {e}")
        r.ms = round((time.perf_counter() - t) * 1000, 1)
        return r

    def _caret_moved(self, lt: LiveText) -> str:
        """The field's caret is not where this run left it (someone clicked or typed): "" if it is, or
        if the field does not say (and in terminals, whose text view has no caret of its own)."""
        if lt.caret0 is None or lt.terminal:
            return ""
        sel = self.ops.selection(lt.el)
        want = lt.caret0 + len(lt.physical(lt.typed).encode("utf-16-le")) // 2
        if sel is not None and (sel[0] != want or sel[1] != 0):
            return "the cursor moved in the field"
        return ""

    def live_begin(self, lt: LiveText, dry_run: bool = True) -> Result:
        """START: prepare the place the text goes (a shortcut that opens the field, then check that a text
        field has the keyboard focus)."""
        def run():
            if lt.mode != TYPE:
                return ""
            if lt.form.open_key:
                self.ops.key(lt.form.open_key)
                self.ops.wait(0.3)
            if lt.form.open_key or lt.terminal:
                el = self.ops.focused_element(lt.pid)
                role = self.ops.attr(el, "AXRole") if el is not None else None
                if role not in TEXT_FIELD_ROLES:
                    return f"the focused element is not a text field ({role})"
            else:                                          # plain typing: the one obvious field may take the focus
                el, why = self._typing_target(lt.pid)
                if el is None:
                    return why
            lt.el = el
            sel = None if lt.terminal else self.ops.selection(el)
            if sel is not None and sel[1] != 0:
                return "text is selected in the field (typing would replace it)"
            lt.caret0 = sel[0] if sel is not None else None
            # a field just opened by the form's shortcut (a new note, a search) starts fresh: no guessed space
            lt.lead = "" if lt.terminal else self._lead_space(lt.pid, el, sel, guess=not lt.form.open_key)
            return ""
        return self._live_do(lt, f"[typing] start: {lt.what}" + (f" ({lt.form.open_key})" if lt.form.open_key else ""),
                             run, dry_run)

    def _lead_space(self, pid, el, sel, guess: bool = True) -> str:
        """" " when the text before the caret does not end in whitespace (two separate commands must not run
        together: "...snackshello"); "" at the start of the field or after whitespace. If the field does not say
        (no caret or no value), " " only when fastcu's own previous commit went into this same field."""
        value = self.ops.attr(el, "AXValue")
        if sel is not None and isinstance(value, str):
            if sel[0] <= 0:
                return ""
            units = value.encode("utf-16-le")
            if 2 * sel[0] <= len(units):
                before = units[2 * (sel[0] - 1): 2 * sel[0]].decode("utf-16-le", errors="ignore")
                if before:                            # half a surrogate pair reads as "": a character, no space
                    return "" if before.isspace() else " "
                return " "
        last = self.last_commit
        return " " if guess and last is not None and last[0] == pid and _same_element(last[1], el) else ""

    def live_update(self, lt: LiveText, text: str, dry_run: bool = True) -> Result:
        """TYPE: make the text this run typed equal `text`: delete the differing tail, type the new tail."""
        text = clean_text(text)
        old = lt.typed
        n, add = text_diff(lt.physical(old), lt.physical(text)) if lt.mode == TYPE else text_diff(old, text)

        def run():
            if lt.mode == REISSUE:
                if lt.form is not None and getattr(lt.form, "play", False):
                    # play: the words show in the capsule only; one search for the final words at the commit (a
                    # search per word left older results on screen when Play was pressed). The tree is asked
                    # for now: it takes seconds the first time.
                    self._spotify_tree()
                    return ""
                if text and text != old:
                    r = self._open_url_or_path("spotify:search:" + urllib.parse.quote(text))
                    if r.returncode != 0:
                        return (r.stderr or "").strip()[:200] or "open failed"
                return ""
            moved = self._caret_moved(lt)
            if moved:
                return moved
            if n:
                self.ops.backspace(n)
            if add:
                self.ops.type_text(add)
            return ""
        r = self._live_do(lt, f"[{'typing' if lt.typing else 'preview'}] {text}", run, dry_run)
        if r.status != FAILED:
            lt.typed = text
        return r

    def live_commit(self, lt: LiveText, dry_run: bool = True) -> Result:
        """COMMIT: Return where the route needs it (Terminal, Calendar's quick event); else nothing."""
        if lt.mode == REISSUE and lt.form.play:
            t = time.perf_counter()
            p = Plan(lt.candidate_id, "route", f"Spotify: play the top result for {lt.typed!r}", "Spotify")
            if dry_run:
                r = Result(DRY_RUN, lt.candidate_id, "route", "[play] " + lt.typed)
            elif not lt.typed:
                r = Result(FAILED, lt.candidate_id, "route", "[play]", reason="nothing to play")
            else:
                try:
                    r = self._spotify_play(p, lt.typed, search=True)
                except Exception as e:             # an executor must never take the session down
                    r = Result(FAILED, lt.candidate_id, "route", p.what, reason=f"{type(e).__name__}: {e}")
                r.what = "[play] " + lt.typed
            r.ms = round((time.perf_counter() - t) * 1000, 1)
            return r

        def run():
            if lt.mode == TYPE and lt.form.enter:
                self.ops.key("return")
            return ""
        r = self._live_do(lt, "[enter]" if lt.form.enter else "[commit] (no Enter)", run, dry_run)
        if lt.mode == TYPE and r.status == DONE and not lt.form.enter and lt.typed:
            self.last_commit = (lt.pid, lt.el)          # a next command typed into this field gets a space first
        return r

    def live_cancel(self, lt: LiveText, dry_run: bool = True) -> Result:
        """CANCEL: remove exactly what this run typed (and close the field where that is cheap and safe)."""
        n = len(lt.physical(lt.typed))

        def run():
            if lt.mode != TYPE:
                return ""
            moved = self._caret_moved(lt)
            if moved:
                return moved + ": the typed text was left"
            if n:
                self.ops.backspace(n)
            if lt.form.cancel_key:
                self.ops.key(lt.form.cancel_key)
            return ""
        left = f"; {lt.form.left}" if lt.form.left and lt.typing else ""
        r = self._live_do(lt, f"[cancel] removed {n} characters{left}" if lt.mode == TYPE else
                          f"[cancel]{left}", run, dry_run)
        if r.status != FAILED:
            lt.typed = ""
        return r


def _same_element(a, b) -> bool:
    """Two AX element references for the same element (CFEqual through pyobjc's ==)."""
    if a is None or b is None:
        return False
    try:
        return a is b or bool(a == b)
    except Exception:
        return False


SPOTIFY_BUNDLE = "com.spotify.client"
SPOTIFY_WAIT_S = 3.0              # from the search to the top result's Play button (Spotify fetches the results)
SPOTIFY_PLAYING_WAIT_S = 2.0      # from the press to the player's Pause
SPOTIFY_POLL_S = 0.12
SPOTIFY_STABLE_S = 0.4             # the top result unchanged this long after the search shows (not the last one's)
SPOTIFY_CARD_S = 1.2               # no top result with a Play button (a genre): a result card's own Play after this
SPOTIFY_TREE_NODES, SPOTIFY_TREE_S = 100, 4.0   # fewer nodes: the tree is not built yet; wait this much longer
_PLAYER_SIBLINGS = ("previous", "next", "skip back", "skip forward")
_NOW_BAR = "now playing bar"
SPOTIFY_REASK_S, SPOTIFY_REASKS = 0.6, 5   # a collapsed tree: ask again this often, at most this many times
SPOTIFY_RESEARCH_S = 2.0          # the page is not on this search after this long: search once more
SPOTIFY_SEE_RESEARCH_S = 1.2      # by the picture: the window still does not show this search: search once more
SPOTIFY_PAGE_S = 3.0              # from a link's press to its page's own Play button
SPOTIFY_FRONT_S = 2.0             # for Spotify to be the app in front with its window on this Space, before a click
SPOTIFY_HOVER_S = 0.15            # the pointer on a result: its Play control shows
SPOTIFY_TRIES = 3                 # the result pressed, then up to two more results that belong to the query
_TEXT_ROLES = ("AXTextField", "AXComboBox", "AXSearchField")


def _norm(s) -> str:
    return " ".join(str(s or "").replace("+", " ").split()).casefold()   # Spotify shows a search as kind+of+blue


def _label(a: dict) -> str:
    return _norm(a.get("AXDescription") or a.get("AXTitle") or "")


def spotify_scan(ops, app, want_top: bool = True, max_nodes: int = 6000, max_depth: int = 48,
                 all_cards: bool = False) -> dict:
    """One pass over Spotify's accessibility tree in document order, stopping as soon as it has what it needs:
      field      the value of the first search field (None: none found),
      top        the first button labelled exactly "Play" that is not the player's (the top result),
      transport  "play" / "pause": the player's own button (its siblings are Previous / Next),
      now        the texts of the now-playing bar (what is loaded in the player; None: no such bar found),
      nodes      how many elements were read,
      cards      (button, name) of the first result cards with their own button ("Play <name>"), in order.
    Card buttons ("Play <album>") are not the top result; they are the fallback when the top result has no
    Play button of its own (a genre), or when its Play does not start it (`all_cards`: read on past the top
    result to collect them). Element references only, nothing is kept."""
    out = {"field": None, "top": None, "top_text": "", "transport": None, "nodes": 0, "cards": [],
           "now": None, "transport_el": None}
    names = ("AXRole", "AXDescription", "AXTitle", "AXValue", "AXChildren")
    wins = list(ops.attrs(app, ("AXWindows",)).get("AXWindows") or [])
    if not wins:                                             # on another Space or full screen the list is empty
        aw = ops.attrs(app, ("AXMainWindow", "AXFocusedWindow"))
        wins = [w for w in (aw.get("AXMainWindow"), aw.get("AXFocusedWindow")) if w is not None][:1]
    out["top_row"], out["card_rows"] = None, []
    stack = [(w, 1, None, (), ()) for w in reversed(wins)]
    while stack and out["nodes"] < max_nodes:
        el, depth, parent_kids, anc, ups = stack.pop()
        a = ops.attrs(el, names)
        out["nodes"] += 1
        role = a.get("AXRole")
        if role == "AXApplication":                          # some trees loop back to the app
            continue
        if role in _TEXT_ROLES and out["field"] is None:
            out["field"] = a.get("AXValue") if isinstance(a.get("AXValue"), str) else ""
        if out["now"] is None and role != "AXButton" and _label(a).startswith(_NOW_BAR):
            out["now"] = _bar_text(ops, a)                   # what is loaded in the player (title, artist)
        if role == "AXButton" and _label(a) in ("play", "pause"):
            sib = [_label(ops.attrs(k, ("AXDescription", "AXTitle"))) for k in (parent_kids or [])]
            if any(x in _PLAYER_SIBLINGS for x in sib):
                out["transport"], out["transport_el"] = _label(a), el
            elif _label(a) == "play" and out["top"] is None:
                out["top"], out["top_row"] = el, _row_of(ups)
                out["top_text"] = _card_text(ops, el, anc)
            if all_cards:                                    # the result cards come after the top result: read on
                pass
            elif (out["top"] is not None or not want_top) and out["transport"] is not None:
                break
            elif want_top and out["top"] is not None and out["field"] is not None:
                break
        elif role == "AXButton" and want_top and _label(a).startswith("play ") and len(out["cards"]) < 12:
            out["cards"].append((el, _label(a)[5:]))         # a result card's own button: "Play Jazz Classics"
            out["card_rows"].append(_row_of(ups))
        kids = list(a.get("AXChildren") or [])
        if depth < max_depth:
            for k in reversed(kids):
                stack.append((k, depth + 1, kids, ((kids,) + anc)[:3], (((el, role),) + ups)[:6]))
    return out


def _row_of(ups):
    """The result a button sits in: its nearest row (the list layout: Row > Group > Cell > Group > Button), else
    its nearest cell, else its parent. The row first: the cell around a Play button is only as big as the
    button, so a check that the button lies inside it would always pass."""
    for want in ("AXRow", "AXCell"):
        for el, role in ups:
            if role == want:
                return el
    return ups[0][0] if ups else None


def _frame(ops, el):
    """(x, y, w, h) of an element on the screen, or None (no element, no size: a control shown only on hover)."""
    if el is None:
        return None
    pos, size = ops.attr(el, "AXPosition"), ops.attr(el, "AXSize")
    try:
        x, y, w, h = float(pos[0]), float(pos[1]), float(size[0]), float(size[1])
    except (TypeError, IndexError, ValueError):
        return None
    return (x, y, w, h) if w >= 4 and h >= 4 else None


def _inside(inner, outer) -> bool:
    cx, cy = inner[0] + inner[2] / 2, inner[1] + inner[3] / 2
    return outer[0] <= cx <= outer[0] + outer[2] and outer[1] <= cy <= outer[1] + outer[3]


def _bar_text(ops, bar: dict, max_nodes: int = 250) -> str:
    """The texts in the now-playing bar that are not buttons: the title and the artist of what is loaded."""
    texts, stack, n = [], list(bar.get("AXChildren") or []), 0
    while stack and n < max_nodes:
        el = stack.pop(0)
        n += 1
        a = ops.attrs(el, ("AXRole", "AXValue", "AXTitle", "AXDescription", "AXChildren"))
        if a.get("AXRole") not in ("AXButton", "AXSlider", "AXCheckBox", "AXMenuButton", "AXGroup"):
            for k in ("AXValue", "AXTitle", "AXDescription"):
                v = a.get(k)
                if isinstance(v, str) and v.strip():
                    texts.append(v.strip())
        stack.extend(list(a.get("AXChildren") or []))
    return " ".join(dict.fromkeys(texts))


def _loaded(text: str | None) -> set:
    """The words of what the player has loaded (times and numbers do not count: they change as it plays)."""
    return {w for w in _words(text or "") if len(w) > 1 and not w.isdigit()}


def says_play(words: str) -> bool:
    """The spoken step asks to play something: "play ...", "and play ...", "can you play ...", "listen to ..."."""
    return bool(re.match(r"\W*(?:(?:and|then|now|please|ok|okay|can you|could you|just)\s+)*"
                         r"(?:play|listen to|put on)\b", (words or "").casefold()))


def spotify_started(player: dict, before: str | None, query: str, pressed: str) -> bool | None:
    """After a press: does the player play what was asked for? True: it plays, and what is loaded changed with
    the press or belongs to the query / the pressed result. False: it does not play, or it went on with what
    was loaded before (the press did not start the result). None: the player shows no now-playing bar, so
    only "it plays" can be told."""
    if player.get("now") is None:
        return None
    now = _loaded(player["now"])
    want = {w for w in _words(query + " " + pressed) if w not in _QUERY_STOP and len(w) > 1}
    return player.get("transport") == "pause" and (now != _loaded(before) or bool(now & want))


def _card_text(ops, button, anc, max_nodes: int = 80) -> str:
    """The words of the card a Play button sits in (the top result's title and subtitle): the texts of its
    siblings' subtrees, else of its parent's or grandparent's siblings. "" when none is found."""
    for kids in anc:
        texts, stack, n = [], [k for k in kids if k is not button], 0
        while stack and n < max_nodes:
            el = stack.pop(0)
            n += 1
            a = ops.attrs(el, ("AXRole", "AXValue", "AXTitle", "AXDescription", "AXChildren"))
            if a.get("AXRole") == "AXButton" and _label(a) in ("play", "pause"):
                continue
            for k in ("AXValue", "AXTitle", "AXDescription"):
                v = a.get(k)
                if isinstance(v, str) and v.strip() and v.strip().casefold() not in ("top result",):
                    texts.append(v.strip())
            stack.extend(list(a.get("AXChildren") or []))
        if texts:
            return " ".join(dict.fromkeys(texts))
    return ""


_QUERY_STOP = frozenset("a an the by to of on in some song songs track tracks album albums music playlist "
                        "artist spotify play me my please".split())


def _words(s: str) -> set:
    return set(re.findall(r"[0-9a-zÀ-￿]+", _norm(s)))


def spotify_query(q: str) -> str:
    """What to search for: the words to play without a tail the slot value kept ("some jazz on on spotify",
    heard with a doubled word -> "some jazz"). Nothing else is touched ("hold on", "some nights" stay)."""
    w = q.split()
    if len(w) >= 3 and w[-1].lower() == "spotify":
        w.pop()
        while len(w) > 1 and w[-1].lower() in ("on", "in"):
            w.pop()
    return " ".join(w) or q


def result_matches(query: str, text: str) -> bool:
    """The top result belongs to the query: it shares a word with the query's content words (stop words such
    as "the", "some", "song" do not count). A query with no content words ("some music") takes any result."""
    want = {w for w in _words(query) if w not in _QUERY_STOP and len(w) > 1}
    return not want or bool(want & _words(text))


def _card_matches(query: str, name: str) -> bool:
    """A result card belongs to the query: it shares a content word with it. Unlike the top result, a query
    with no content words takes no card (there is nothing to tell the last search's cards from this one's)."""
    want = {w for w in _words(query) if w not in _QUERY_STOP and len(w) > 1}
    return bool(want & _words(name))


def find_folder(name: str, home: str | None = None) -> str | None:
    """A folder by spoken name: a path as said (~ expanded), else a folder of the home folder or
    one level below it whose name matches, case and spaces ignored."""
    home = home or os.path.expanduser("~")
    raw = os.path.expanduser(name.strip())
    if os.path.isabs(raw) and os.path.isdir(raw):
        return raw
    key = name.replace(" ", "").casefold()
    # "the downloads folder", "my documents directory": the spoken words around the name
    bare = re.sub(r"^(the|my)\s+|\s+(folder|directory)$", "", name.strip(), flags=re.I).replace(" ", "").casefold()
    keys = (key, bare) if bare and bare != key else (key,)
    for base in [home] + [os.path.join(home, d) for d in ("Documents", "Desktop", "Downloads")]:
        try:
            for d in sorted(os.listdir(base)):
                if d.replace(" ", "").casefold() in keys and os.path.isdir(os.path.join(base, d)):
                    return os.path.join(base, d)
        except OSError:
            continue
    return None
