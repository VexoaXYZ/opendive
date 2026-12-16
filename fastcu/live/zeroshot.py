"""Zero-shot local scorer (SmallModel + BigModel) for running OpenDive out-of-the-box before the
private Kinglet checkpoints are public (or with --zeroshot).

Combines strict high-precision pattern & fuzzy matching (rapidfuzz) with optional semantic
embeddings (sentence-transformers all-MiniLM-L6-v2) so voice commands work locally on Windows
and macOS with zero private weights — and never fire random actions on unrecognized speech.
"""
from __future__ import annotations

import math
import re
import time

from ..schema import HANDOFF, NONE, NOT_YET, Context
from .policy import row_from_scores

_ROUTE_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("route:type", re.compile(r"^(?:please\s+)?(?:type|write|dictate|enter|input)\s+\S", re.I)),
    ("route:web.search", re.compile(r"^(?:please\s+)?(?:search(?:\s+(?:the\s+)?web|\s+google)?\s+for|google|look\s+up|search\s+for)\s+\S", re.I)),
    ("route:web.open", re.compile(r"^(?:please\s+)?(?:go\s+to|visit|navigate\s+to|open\s+(?:the\s+)?(?:website|site|url))\s+\S", re.I)),
    ("route:spotify.play", re.compile(r"^(?:please\s+)?(?:play|put\s+on|listen\s+to)\s+\S", re.I)),
    ("route:spotify.search", re.compile(r"^(?:please\s+)?(?:search|find)\s+.+\s+(?:on|in)\s+spotify\b", re.I)),
    ("route:notes.new_note", re.compile(r"^(?:please\s+)?(?:new|create|make|start)\s+(?:a\s+)?note\b", re.I)),
    ("route:textedit.new_document", re.compile(r"^(?:please\s+)?(?:new|create)\s+(?:a\s+)?document\b", re.I)),
    ("route:terminal.run", re.compile(r"^(?:please\s+)?(?:run|execute)\s+(?:the\s+)?(?:command\s+)?\S", re.I)),
    ("route:finder.go_to_folder", re.compile(r"^(?:please\s+)?(?:open|go\s+to)\s+(?:the\s+)?\S+\s+(?:folder|directory)\b", re.I)),
]

_SYS_KEYWORDS: dict[str, tuple[str, ...]] = {
    "sys:volume_up": ("volume up", "turn up volume", "turn the volume up", "turn up the volume", "louder", "increase volume", "raise volume"),
    "sys:volume_down": ("volume down", "turn down volume", "turn the volume down", "turn down the volume", "quieter", "lower volume", "decrease volume", "softer"),
    "sys:mute": ("mute", "unmute", "mute sound", "mute audio", "mute volume", "unmute sound", "unmute audio"),
    "sys:brightness_up": ("brightness up", "increase brightness", "turn brightness up", "turn up brightness", "turn the brightness up"),
    "sys:brightness_down": ("brightness down", "decrease brightness", "turn brightness down", "turn down brightness", "turn the brightness down", "dim screen", "dim the screen"),
    "sys:play_pause": ("play pause", "pause music", "pause", "resume music", "resume playback", "stop music", "stop the music"),
    "sys:next_track": ("next track", "next song", "skip song", "skip track", "skip this song"),
    "sys:previous_track": ("previous track", "previous song", "last song", "go back a song"),
    "sys:dark_mode": ("dark mode", "light mode", "toggle dark mode", "switch theme", "turn on dark mode", "turn off dark mode"),
    "sys:wifi": ("toggle wifi", "turn off wifi", "turn on wifi", "turn off wi fi", "turn on wi fi"),
    "sys:screenshot": ("take a screenshot", "screenshot", "capture screen"),
    "sys:screenshot_selection": ("screenshot selection", "snip", "snipping tool", "capture area"),
    "sys:show_desktop": ("show desktop", "show the desktop", "hide windows", "go to desktop", "minimize all windows"),
    "sys:mission_control": ("mission control", "task view", "show all windows"),
    "sys:spotlight": ("spotlight", "windows search", "search apps"),
    "sys:emoji_picker": ("emoji picker", "open emoji", "insert emoji", "show emoji"),
    "sys:switch_app": ("switch app", "switch window", "previous app", "alt tab", "last app"),
    "sys:system_settings": ("system settings", "open settings", "windows settings", "open system settings"),
    "sys:force_quit": ("force quit", "task manager", "open task manager"),
    "sys:lock_screen": ("lock screen", "lock the screen", "lock computer", "lock my pc", "lock pc"),
    "sys:sleep_display": ("sleep display", "turn off screen", "turn off display", "screen off", "display off"),
    "sys:sleep": ("sleep computer", "put computer to sleep", "put my pc to sleep", "sleep pc"),
    "sys:empty_trash": ("empty trash", "empty the trash", "empty recycle bin", "empty the recycle bin"),
    "sys:notification_center": ("notification center", "open notifications", "show notifications"),
    "sys:control_center": ("control center", "quick settings", "open quick settings"),
}

# System actions that must NEVER fire on loose fuzzy similarity (exact / phrase match only)
_STRICT_SYSTEM = frozenset((
    "sys:lock_screen", "sys:sleep", "sys:sleep_display", "sys:empty_trash",
    "sys:wifi", "sys:dark_mode", "sys:brightness_up", "sys:brightness_down",
    "sys:mute", "sys:force_quit",
))

_CLICK_PREFIX = re.compile(r"^(?:please\s+)?(?:click|press|tap|select|choose|hit|push|toggle|check|focus)\s+(?:on\s+)?(?:the\s+)?", re.I)
_OPEN_PREFIX = re.compile(r"^(?:please\s+)?(?:open|launch|start|switch\s+to|go\s+to|bring\s+up|show)\s+(?:the\s+)?", re.I)
_TAB_PREFIX = re.compile(r"^(?:please\s+)?(?:switch\s+to|go\s+to|open|show)\s+(?:the\s+)?(.+?)\s+tab$", re.I)
_LEAD_STRIP = re.compile(r"^(?:(?:and|then|please|can\s+you|could\s+you|hey|ok|okay)\s+)+", re.I)


def _norm(s: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", (s or "").casefold()).split())


def _strict_ratio(a: str, b: str) -> float:
    """0..1 whole-string similarity (never treats a single shared word like 'my' as a 100% match)."""
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    try:
        from rapidfuzz import fuzz
        return fuzz.ratio(a, b) / 100.0
    except ImportError:
        wa, wb = set(a.split()), set(b.split())
        return len(wa & wb) / len(wa | wb) if (wa and wb) else 0.0


def _score_candidates(context: Context, pending: str, embedder=None, cache: dict | None = None) -> dict[str, float]:
    q_raw = _LEAD_STRIP.sub("", (pending or "").strip()).rstrip(".!?,;:")
    q = _norm(q_raw)
    ids = [c.id for c in context.candidates]
    if not q:
        scores = {cid: -5.0 for cid in ids}
        scores[NOT_YET], scores[HANDOFF], scores[NONE] = 5.0, -5.0, -5.0
        return scores

    is_click = bool(_CLICK_PREFIX.match(q_raw))
    is_open = bool(_OPEN_PREFIX.match(q_raw))
    q_click = _norm(_CLICK_PREFIX.sub("", q_raw)) if is_click else ""
    q_open = _norm(_OPEN_PREFIX.sub("", q_raw)) if is_open else ""
    m_tab = _TAB_PREFIX.match(q_raw)
    q_tab = _norm(m_tab.group(1)) if m_tab else ""

    raw: dict[str, float] = {}
    for c in context.candidates:
        cid = c.id
        base_id = cid.rsplit("-", 1)[0] if cid.startswith(("sys:", "route:")) and cid not in _SYS_KEYWORDS else cid
        label = _norm(c.text)
        detail = _norm(c.detail)
        s = 0.0

        if c.kind == "route":
            for rid, pat in _ROUTE_PATTERNS:
                if base_id == rid and pat.search(q_raw):
                    s = max(s, 0.94)
            if base_id == "route:spotify.play" and re.match(r"^(?:play|put\s+on|listen\s+to)\s+\S", q_raw, re.I):
                s = max(s, 0.97)
            if base_id == "route:type" and re.match(r"^(?:type|dictate)\s+\S", q_raw, re.I):
                s = max(s, 0.96)
        elif c.kind == "system":
            kws = _SYS_KEYWORDS.get(base_id, ())
            for kw in kws:
                if q == kw:
                    s = max(s, 0.99)
                elif len(kw.split()) >= 2 and kw in q and abs(len(q) - len(kw)) <= 12:
                    s = max(s, 0.92)
                elif base_id not in _STRICT_SYSTEM:
                    s = max(s, _strict_ratio(q, kw) * 0.88)
            if base_id not in _STRICT_SYSTEM:
                s = max(s, _strict_ratio(q, label) * 0.82)
        elif c.kind == "app":
            if is_open and q_open:
                if q_open == label:
                    s = 0.96
                elif len(q_open) >= 3:
                    s = _strict_ratio(q_open, label) * 0.90
        elif c.kind == "tab":
            target = q_tab or (q_open if is_open else "")
            if target and len(target) >= 3:
                if target in label or (detail and target in detail):
                    s = 0.92 if q_tab else 0.84
                else:
                    s = max(_strict_ratio(target, label), _strict_ratio(target, detail)) * (0.90 if q_tab else 0.78)
        elif c.kind == "element":
            # Only click an on-screen UI element when the user explicitly used a click/press verb
            # (prevents casual speech from clicking random inbox rows or buttons).
            if is_click and q_click:
                if q_click == label:
                    s = 0.96
                elif len(q_click) >= 3 and q_click in label and len(label) <= len(q_click) + 20:
                    s = 0.88
                else:
                    s = _strict_ratio(q_click, label) * 0.88
        elif c.kind == "menu":
            leaf = _norm(c.text.split(" > ")[-1])
            target = q_click if is_click else q
            if target == leaf:
                s = 0.92
            elif is_click and q_click:
                s = max(_strict_ratio(q_click, leaf), _strict_ratio(q_click, label)) * 0.86
        raw[cid] = s

    # Optional semantic boost from sentence-transformers when explicitly enabled (--semantic)
    if embedder is not None and context.candidates:
        try:
            key = context.id
            if cache is not None and key in cache:
                c_embs = cache[key]
            else:
                texts = [c.render() for c in context.candidates]
                c_embs = embedder.encode(texts, normalize_embeddings=True, show_progress_bar=False)
                if cache is not None:
                    if len(cache) >= 4:
                        cache.pop(next(iter(cache)))
                    cache[key] = c_embs
            q_emb = embedder.encode([pending], normalize_embeddings=True, show_progress_bar=False)[0]
            sims = (c_embs @ q_emb).tolist()
            for c, sim in zip(context.candidates, sims):
                if c.id not in _STRICT_SYSTEM:
                    raw[c.id] = max(raw.get(c.id, 0.0), float(sim) * 0.88)
        except Exception:
            pass

    # High @none threshold (0.82): never fire a random action on unrecognized / noisy speech.
    best_s = max(raw.values()) if raw else 0.0
    scale = 14.0
    logits = {cid: (v - 0.5) * scale for cid, v in raw.items()}
    logits[NOT_YET] = (max(0.84, best_s - 0.02) - 0.5) * scale
    logits[NONE] = (0.82 - 0.5) * scale
    logits[HANDOFF] = (0.45 - 0.5) * scale
    return logits


def _softmax_dict(logits: dict[str, float]) -> dict[str, float]:
    m = max(logits.values())
    exps = {k: math.exp(v - m) for k, v in logits.items()}
    z = sum(exps.values()) or 1.0
    return {k: v / z for k, v in exps.items()}


class ZeroShotSmall:
    """SmallModel using strict rapidfuzz + optional MiniLM embeddings (no private Kinglet weights needed)."""

    def __init__(self, k: int = 16, semantic: bool = False):
        self.k = k
        self.semantic = semantic
        self.embedder = None
        self._cache: dict = {}
        self.screen_ms: dict[str, float] = {}

    def load(self) -> "ZeroShotSmall":
        if self.semantic and self.embedder is None:
            try:
                from sentence_transformers import SentenceTransformer
                self.embedder = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2", device="cpu")
            except Exception:
                self.embedder = None
        return self

    def warm(self, context: Context) -> float:
        t = time.perf_counter()
        if self.embedder is not None and context.id not in self._cache and context.candidates:
            texts = [c.render() for c in context.candidates]
            self._cache[context.id] = self.embedder.encode(texts, normalize_embeddings=True, show_progress_bar=False)
        ms = (time.perf_counter() - t) * 1000
        self.screen_ms[context.id] = ms
        return ms

    def score(self, context: Context, pending: str) -> dict:
        scores = _score_candidates(context, pending, self.embedder, self._cache)
        ids = [c.id for c in context.candidates]
        row = row_from_scores(scores, ids)
        order = sorted(range(len(ids)), key=lambda i: (-scores[ids[i]], i))
        row["shortlist"] = [ids[i] for i in order[:self.k]]
        return row


class ZeroShotBig:
    """BigModel companion to ZeroShotSmall: converts logits to calibrated probabilities for WhenbigPolicy."""

    merged = False

    def __init__(self, small: ZeroShotSmall):
        self.small = small
        self.load_s = 0.0

    def score(self, context: Context, pending: str, shortlist: list[str] | None) -> dict:
        cands = context.candidates
        if shortlist is not None:
            keep = set(shortlist)
            cands = [c for c in cands if c.id in keep]
        from dataclasses import replace
        sub_ctx = replace(context, candidates=cands)
        logits = _score_candidates(sub_ctx, pending, self.small.embedder, self.small._cache)
        probs = _softmax_dict(logits)
        ids = [c.id for c in cands]
        row = row_from_scores(probs, ids)
        row["slot_p"] = {c.id: probs[c.id] for c in cands if c.slots}
        return row

    def warm_up(self, context: Context | None = None) -> float:
        return 0.0
