"""A live capture of the screen: the same Context the models were evaluated on (fastcu.mac.capture
plus the route overlay of fastcu.live.routes), and for every candidate what is needed to act on it.

What the hands need, per kind (all in `Screen.extras[candidate id]`, from fastcu.mac.convert's
sidecar fields, plus the element handle the walk keeps in live mode):

  app      bundle_id, path, running                 -> `open -a <path>`
  menu     path ["File", "New Folder"], bundle_id, the AX handle   -> AXPress (re-found by path if stale)
  element  the AX handle, frame, role, enabled       -> AXPress / focus (coordinates only as a fallback)
  tab      browser, window, index, url               -> JXA: make it the window's current tab
  system   the slug (from the id)                    -> fastcu.live.hands.SYSTEM
  route    the route id and its slots                -> fastcu.live.hands.ROUTES

Never written to disk by itself; the session's trace log keeps the Context (screen text: local only).
"""
from __future__ import annotations

import itertools
import time
from dataclasses import dataclass, field, replace

from ..mac import capture as CAP
from ..mac import tree as T
from ..mac.apps import scan_apps
from ..schema import Candidate, Context
from . import routes as R

_N = itertools.count(1)


@dataclass
class Screen:
    context: Context
    extras: dict[str, dict]
    front: dict                       # name, bundle_id, pid of the front app at capture time
    timings_ms: dict = field(default_factory=dict)

    def candidate(self, cid: str) -> Candidate | None:
        return next((c for c in self.context.candidates if c.id == cid), None)

    def handle(self, cid: str):
        return (self.extras.get(cid) or {}).get(T.HANDLE)


def with_routes(ctx: Context, extras: dict) -> tuple[Context, dict]:
    """The route overlay for the front app, appended after the captured candidates (as real-v1)."""
    have = {c.id for c in ctx.candidates}
    cands = list(ctx.candidates)
    extras = dict(extras)
    for cid, text, app, slots, tier, detail in R.overlay(ctx.front_app):
        if cid in have:
            continue
        cands.append(Candidate(id=cid, kind="route", text=text, app=app, detail=detail, tier=tier, slots=list(slots)))
        extras[cid] = {"route": cid}
    return replace(ctx, candidates=cands, source="live+routes"), extras


class Capturer:
    """Captures the front app. The app scan is done once per session (apps rarely change; pass
    rescan_apps=True to redo it); browser tabs only when asked (they cost an osascript call per
    browser and an Automation permission)."""

    def __init__(self, reader, tabs: bool = False, options: CAP.Options | None = None, rescan_apps: bool = False,
                 app_scanner=scan_apps, tab_fetcher=None):
        self.reader = reader
        self.reader.keep_handles = True
        self.opts = options or CAP.Options(tabs=tabs)
        self.opts.tabs = tabs
        self._apps = None
        self.rescan_apps = rescan_apps
        self.app_scanner = app_scanner
        self.tab_fetcher = tab_fetcher
        self.taken: set[str] = set()

    def _scan(self):
        if self._apps is None or self.rescan_apps:
            self._apps = self.app_scanner()
        return self._apps

    def capture(self) -> Screen:
        t = time.perf_counter()
        kw = {"tab_fetcher": self.tab_fetcher} if self.tab_fetcher else {}
        cap = CAP.capture_once(self.reader, self.opts, taken_ids=self.taken, app_scanner=self._scan, **kw)
        ctx, extras = with_routes(cap.context, cap.sidecar["candidates"])
        ctx = replace(ctx, id=f"live{next(_N)}-{ctx.id}")     # unique per capture (the models cache by id)
        self.taken.add(cap.context.id)
        timings = dict(cap.sidecar["timings_ms"])
        timings["capture_total"] = round((time.perf_counter() - t) * 1000, 1)
        front = {k: cap.sidecar["front"].get(k) for k in ("name", "bundle_id", "pid")}
        return Screen(ctx, extras, front, timings)
