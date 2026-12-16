"""Zero-shot local scorer (SmallModel + BigModel) for running OpenDive out-of-the-box before the
private Kinglet checkpoints are public (or with --zeroshot).

Combines fast lexical/pattern matching (rapidfuzz) with optional semantic embeddings
(sentence-transformers all-MiniLM-L6-v2, public on Hugging Face) so voice commands work
locally on Windows and macOS with zero private weights.

Not a replacement for Kinglet's post-trained 2B model: mid-sentence acting still works through
the app-name fast path and memory skills ("open spotify", "go to gmail", "open downloads folder"),
while general commands act cleanly at end of speech / connectives.
"""
from __future__ import annotations

import math
import re
import time

from ..schema import HANDOFF, NONE, NOT_YET, Context
from .policy import row_from_scores

_ROUTE_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("route:type", re.compile(r"^(?:please\s+)?(?:type|write|dictate|enter|input|say)\b", re.I)),
    ("route:web.search", re.compile(r"^(?:please\s+)?(?:search(?:\s+(?:the\s+)?web|\s+google)?\s+for|google|look\s+up|search\s+for|search)\b", re.I)),
    ("route:web.open", re.compile(r"^(?:please\s+)?(?:go\s+to|visit|navigate\s+to|open\s+(?:the\s+)?(?:website|site|url))\b", re.I)),
    ("route:spotify.play", re.compile(r"^(?:please\s+)?(?:play|put\s+on|listen\s+to)\s+\S", re.I)),
    ("route:spotify.search", re.compile(r"^(?:please\s+)?(?:search|find)\s+.+\s+(?:on|in)\s+spotify\b", re.I)),
    ("route:notes.new_note", re.compile(r"^(?:please\s+)?(?:new|create|make|start)\s+(?:a\s+)?note\b", re.I)),
    ("route:textedit.new_document", re.compile(r"^(?:please\s+)?(?:new|create)\s+(?:a\s+)?document\b", re.I)),
    ("route:terminal.run", re.compile(r"^(?:please\s+)?(?:run|execute)\s+\S", re.I)),
    ("route:finder.go_to_folder", re.compile(r"^(?:please\s+)?(?:open|go\s+to)\s+(?:the\s+)?\S+\s+(?:folder|directory)\b", re.I)),
]

_SYS_KEYWORDS: dict[str, tuple[str, ...]] = {
    "sys:volume_up": ("volume up", "turn up volume", "turn the volume up", "louder", "increase volume", "raise volume"),
    "sys:volume_down": ("volume down", "turn down volume", "turn the volume down", "quieter", "lower volume", "decrease volume", "softer"),
    "sys:mute": ("mute", "unmute", "mute sound", "mute audio", "silence audio"),
    "sys:brightness_up": ("brightness up", "brighter", "increase brightness", "turn brightness up", "turn up brightness"),
    "sys:brightness_down": ("brightness down", "dimmer", "decrease brightness", "turn brightness down", "dim screen", "dim the screen"),
    "sys:play_pause": ("play pause", "pause music", "pause", "resume music", "resume playback", "stop music", "stop the music"),
    "sys:next_track": ("next track", "next song", "skip song", "skip track", "skip"),
    "sys:previous_track": ("previous track", "previous song", "last song", "go back a song"),
    "sys:dark_mode": ("dark mode", "light mode", "toggle dark mode", "switch theme"),
    "sys:wifi": ("wifi", "wi fi", "toggle wifi", "turn off wifi", "turn on wifi"),
    "sys:screenshot": ("take a screenshot", "screenshot", "capture screen"),
    "sys:screenshot_selection": ("screenshot selection", "snip", "snipping tool", "capture area"),
    "sys:show_desktop": ("show desktop", "hide windows", "go to desktop", "minimize all"),
    "sys:mission_control": ("mission control", "task view", "show all windows", "open windows"),
    "sys:spotlight": ("spotlight", "windows search", "search apps"),
    "sys:emoji_picker": ("emoji", "emoji picker", "insert emoji"),
    "sys:switch_app": ("switch app", "previous app", "alt tab", "last app"),
    "sys:system_settings": ("system settings", "open settings", "preferences", "windows settings"),
    "sys:force_quit": ("force quit", "task manager", "kill app"),
    "sys:lock_screen": ("lock screen", "lock computer", "lock my pc", "lock pc"),
    "sys:sleep_display": ("sleep display", "turn off screen", "screen off", "display off"),
    "sys:sleep": ("sleep", "put computer to sleep", "sleep pc"),
    "sys:empty_trash": ("empty trash", "empty recycle bin", "clear recycle bin"),
    "sys:notification_center": ("notification center", "notifications"),
    "sys:control_center": ("control center", "quick settings"),
}

_CLICK_PREFIX = re.compile(r"^(?:please\s+)?(?:click|press|tap|select|choose|hit|push|toggle|check|focus)\s+(?:on\s+)?(?:the\s+)?", re.I)
_OPEN_PREFIX = re.compile(r"^(?:please\s+)?(?:open|launch|start|switch\s+to|go\s+to|bring\s+up|show)\s+(?:the\s+)?", re.I)
_TAB_PREFIX = re.compile(r"^(?:please\s+)?(?:switch\s+to|go\s+to|open|show)\s+(?:the\s+)?(.+?)\s+tab$", re.I)


def _norm(s: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", (s or "").casefold()).split())


def _fuzzy_score(a: str, b: str) -> float:
    """0..1 similarity using rapidfuzz if installed, else token overlap."""
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    try:
        from rapidfuzz import fuzz
        return max(fuzz.WRatio(a, b), fuzz.token_set_ratio(a, b)) / 100.0
    except ImportError:
        wa, wb = set(a.split()), set(b.split())
        if not wa or not wb:
            return 0.0
        return len(wa & wb) / len(wa | wb)


def _score_candidates(context: Context, pending: str, embedder=None, cache: dict | None = None) -> dict[str, float]:
    q = _norm(pending)
    ids = [c.id for c in context.candidates]
    if not q:
        scores = {cid: -5.0 for cid in ids}
        scores[NOT_YET], scores[HANDOFF], scores[NONE] = 5.0, -5.0, -5.0
        return scores

    # Strip action verbs for matching element / menu / app / tab labels
    q_click = _norm(_CLICK_PREFIX.sub("", pending))
    q_open = _norm(_OPEN_PREFIX.sub("", pending))
    m_tab = _TAB_PREFIX.match(pending.strip())
    q_tab = _norm(m_tab.group(1)) if m_tab else ""
    is_click = bool(_CLICK_PREFIX.match(pending.strip()))
    is_open = bool(_OPEN_PREFIX.match(pending.strip()))

    raw: dict[str, float] = {}
    for c in context.candidates:
        cid = c.id
        base_id = cid.rsplit("-", 1)[0] if cid.startswith(("sys:", "route:")) and cid not in _SYS_KEYWORDS else cid
        label = _norm(c.text)
        detail = _norm(c.detail)
        s = 0.0

        if c.kind == "route":
            for rid, pat in _ROUTE_PATTERNS:
                if base_id == rid and pat.search(pending.strip()):
                    s = max(s, 0.92)
            # If front app is Spotify and user says "play ..."
            if base_id == "route:spotify.play" and re.match(r"^(?:please\s+)?(?:play|put\s+on)\s+\S", pending.strip(), re.I):
                s = max(s, 0.96)
            if base_id == "route:type" and re.match(r"^(?:please\s+)?(?:type|dictate)\s+\S", pending.strip(), re.I):
                s = max(s, 0.95)
        elif c.kind == "system":
            kws = _SYS_KEYWORDS.get(base_id, ())
            for kw in kws:
                if q == kw:
                    s = max(s, 0.98)
                elif kw in q and len(kw) >= 4:
                    s = max(s, 0.90)
                else:
                    s = max(s, _fuzzy_score(q, kw) * 0.85)
            s = max(s, _fuzzy_score(q, label) * 0.80)
        elif c.kind == "app":
            target = q_open if is_open else q
            if target == label:
                s = 0.95 if is_open else 0.72
            elif is_open and target:
                s = _fuzzy_score(target, label) * 0.88
            else:
                s = _fuzzy_score(q, label) * 0.55
        elif c.kind == "tab":
            target = q_tab or (q_open if is_open else q)
            if target:
                s = max(_fuzzy_score(target, label), _fuzzy_score(target, detail)) * (0.93 if q_tab else 0.78)
        elif c.kind == "element":
            target = q_click if is_click else q
            if target == label:
                s = 0.94 if is_click else 0.82
            else:
                s = _fuzzy_score(target, label) * (0.86 if is_click else 0.72)
        elif c.kind == "menu":
            leaf = _norm(c.text.split(" > ")[-1])
            target = q_click if is_click else q
            s = max(_fuzzy_score(target, leaf), _fuzzy_score(target, label)) * 0.82
        raw[cid] = s

    # Optional semantic boost from sentence-transformers when loaded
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
                raw[c.id] = max(raw.get(c.id, 0.0), float(sim) * 0.85)
        except Exception:
            pass

    # Convert 0..1 scores to logits with calibrated specials (@not_yet, @handoff, @none).
    # Keeping @not_yet near the top prevents noisy mid-sentence false triggers while letting
    # end-of-speech / connectives pick the winning candidate reliably.
    best_s = max(raw.values()) if raw else 0.0
    scale = 12.0
    logits = {cid: (v - 0.5) * scale for cid, v in raw.items()}
    # Strong exact command (e.g. "mute", "volume down", "click submit"): allow gate open
    logits[NOT_YET] = (max(0.76, best_s - 0.02) - 0.5) * scale
    logits[NONE] = (0.58 - 0.5) * scale
    logits[HANDOFF] = (0.45 - 0.5) * scale
    return logits


def _softmax_dict(logits: dict[str, float]) -> dict[str, float]:
    m = max(logits.values())
    exps = {k: math.exp(v - m) for k, v in logits.items()}
    z = sum(exps.values()) or 1.0
    return {k: v / z for k, v in exps.items()}


class ZeroShotSmall:
    """SmallModel using rapidfuzz + optional MiniLM embeddings (no private Kinglet weights needed)."""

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
