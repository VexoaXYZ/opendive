"""Looking at the screen (owner, 2026-12-15: "can we have it just look at the screen and click").

One app window is grabbed IN MEMORY (Quartz), its text is read on the device (Apple's Vision), and filled
green circles (Spotify's Play buttons) are found by colour. Nothing is written to disk, nothing is kept after
the call, nothing leaves the Mac. It needs the Screen Recording permission the terminal already has; it never
asks for it (`allowed()` only reads the state).

Measured on the owner's Mac (M4 Pro, macOS 26.5, Spotify 1234x843 pt at 2x): the grab 16 ms, the text at the
fast level 22 ms (39 lines; small slips such as a lost letter or space, so compare loosely), at the accurate
level 123 ms. The grab also works while the window is behind another one.

Two halves: `Seer` (the Mac calls; imported lazily, so this module loads anywhere) and pure functions over
what was seen (`find_discs`, `spotify_page`), which the tests drive with made-up pictures and lines.
"""
from __future__ import annotations

import difflib
import re
import time
from dataclasses import dataclass, field


@dataclass
class Line:
    """One recognised line of text; the box in screen points, origin top-left."""
    text: str
    x: float
    y: float
    w: float
    h: float

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2


@dataclass
class Disc:
    """A filled green circle (Spotify's Play / Pause button); centre and size in screen points.
    glyph: "play" (dark at its centre: the triangle), "pause" (green at its centre: the gap between the two
    bars), "" (cannot tell)."""
    cx: float
    cy: float
    w: float
    h: float
    fill: float = 0.75
    glyph: str = "play"


@dataclass
class Look:
    frame: tuple                                   # the window: (x, y, w, h) in screen points
    lines: list = field(default_factory=list)
    discs: list = field(default_factory=list)
    player: str = ""                               # Spotify's own button, from the picture: "play" | "pause" | ""
    small: object = None                           # the picture at one pixel per point (B, G, R), in memory only
    ms: float = 0.0


# ---------------------------------------------------------------------------------------------- the Mac calls
class Seer:
    """Grab + read. Raises ImportError / RuntimeError at construction when the Mac cannot do it (no PyObjC, no
    Vision, no numpy): the caller then works without eyes."""

    def __init__(self):
        import numpy
        import objc
        import Quartz
        self.np, self.Q = numpy, Quartz
        try:
            import Vision  # noqa: F401  (pyobjc-framework-Vision, when installed)
        except ImportError:                          # not installed in the owner's venv: the framework itself
            objc.loadBundle("Vision", {}, bundle_path="/System/Library/Frameworks/Vision.framework",
                            scan_classes=False)
        self.Request = objc.lookUpClass("VNRecognizeTextRequest")
        self.Handler = objc.lookUpClass("VNImageRequestHandler")

    def allowed(self) -> bool:
        """Screen Recording already granted? Read-only: never raises the macOS prompt."""
        try:
            return bool(self.Q.CGPreflightScreenCaptureAccess())
        except Exception:
            return False

    def window(self, pid):
        """(window id, frame) of the app's main window: its largest ordinary window (Spotify also owns thin
        strips at the top of each display), one on this screen first. None when it has none."""
        Q = self.Q
        best = None
        for w in Q.CGWindowListCopyWindowInfo(Q.kCGWindowListExcludeDesktopElements, Q.kCGNullWindowID) or []:
            if w.get(Q.kCGWindowOwnerPID) != pid or w.get(Q.kCGWindowLayer, 0) != 0:
                continue
            b = w.get(Q.kCGWindowBounds) or {}
            fr = (float(b.get("X", 0)), float(b.get("Y", 0)), float(b.get("Width", 0)), float(b.get("Height", 0)))
            if fr[2] < 200 or fr[3] < 200:
                continue
            key = (bool(w.get(Q.kCGWindowIsOnscreen)), fr[2] * fr[3])
            if best is None or key > best[0]:
                best = (key, int(w.get(Q.kCGWindowNumber)), fr)
        if best is None:
            return None
        self.onscreen = best[0][0]                   # for grab()'s fallbacks: only a window that is on screen
        return best[1], best[2]

    def grab(self, window_id, frame=None, pid=None):
        """The window's picture. The window alone first; that call returns nothing at times on macOS 26 (seen
        2026-12-15 for every window for minutes, while a grab of the screen worked), so then, for a window that is
        on screen, the screen in its frame with only the windows at and below it (ours above it, the capsule,
        are left out), and last, when the app is the one in front, the screen in its frame as it is."""
        Q = self.Q
        opts = Q.kCGWindowImageBoundsIgnoreFraming | Q.kCGWindowImageBestResolution
        image = Q.CGWindowListCreateImage(Q.CGRectNull, Q.kCGWindowListOptionIncludingWindow, window_id, opts)
        self.how = "window"
        if image is not None or frame is None or not getattr(self, "onscreen", False):
            return image
        rect = Q.CGRectMake(*frame)
        image = Q.CGWindowListCreateImage(rect, Q.kCGWindowListOptionOnScreenBelowWindow
                                          | Q.kCGWindowListOptionIncludingWindow, window_id, Q.kCGWindowImageBestResolution)
        self.how = "below"
        if image is not None or pid is None or not self.frontmost(pid):
            return image
        self.how = "screen"
        return Q.CGWindowListCreateImage(rect, Q.kCGWindowListOptionOnScreenOnly, Q.kCGNullWindowID,
                                         Q.kCGWindowImageBestResolution)

    def frontmost(self, pid) -> bool:
        try:
            import AppKit
            app = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
            return app is not None and int(app.processIdentifier()) == int(pid)
        except Exception:
            return False

    def pixels(self, image):
        """The picture as a (height, width, 4) array of B, G, R, A bytes (rows are padded: cut by bytes per row)."""
        Q, np = self.Q, self.np
        w, h, bpr = Q.CGImageGetWidth(image), Q.CGImageGetHeight(image), Q.CGImageGetBytesPerRow(image)
        data = Q.CGDataProviderCopyData(Q.CGImageGetDataProvider(image))
        try:
            flat = np.frombuffer(data, dtype=np.uint8)
        except Exception:
            flat = np.frombuffer(bytes(data), dtype=np.uint8)
        return flat[: h * bpr].reshape(h, bpr)[:, : w * 4].reshape(h, w, 4)

    def read(self, image, frame, accurate: bool = False) -> list:
        """The text in the picture, as Lines in screen points (Vision's boxes are 0..1 from the bottom left)."""
        req = self.Request.alloc().init()
        req.setRecognitionLevel_(0 if accurate else 1)          # VNRequestTextRecognitionLevel: accurate 0, fast 1
        req.setUsesLanguageCorrection_(False)
        handler = self.Handler.alloc().initWithCGImage_options_(image, {})
        handler.performRequests_error_([req], None)
        fx, fy, fw, fh = frame
        out = []
        for ob in req.results() or []:
            cands = ob.topCandidates_(1)
            if not cands:
                continue
            b = ob.boundingBox()
            out.append(Line(str(cands[0].string()), fx + b.origin.x * fw,
                            fy + (1.0 - b.origin.y - b.size.height) * fh, b.size.width * fw, b.size.height * fh))
        out.sort(key=lambda l: (round(l.y / 4), l.x))
        return out

    def look(self, pid, accurate: bool = False, discs: bool = True) -> Look | None:
        """One look at the app's main window. None: no window, or no picture (no permission)."""
        t = time.perf_counter()
        win = self.window(pid)
        if win is None:
            return None
        image = self.grab(win[0], win[1], pid)
        if image is None or self.Q.CGImageGetWidth(image) < 8:
            return None
        look = Look(win[1], self.read(image, win[1], accurate))
        if discs:
            px = self.pixels(image)
            scale = max(1, int(round(px.shape[1] / max(win[1][2], 1.0))))
            look.small = px[::scale, ::scale, :3]
            look.discs = find_discs(px, win[1])
            look.player = spotify_player(find_discs(px, win[1], white=True, last_pt=SPOTIFY_BAR_PT), win[1])
        look.ms = round((time.perf_counter() - t) * 1000, 1)
        return look


class WinSeer:
    """Windows equivalent of Seer: grabs an app window in memory (Win32 PrintWindow / ImageGrab)
    and finds Spotify's green Play discs & white player bar disc with pure numpy."""

    def __init__(self):
        import numpy
        from PIL import ImageGrab  # noqa: F401
        self.np = numpy

    def allowed(self) -> bool:
        return True

    def window(self, pid):
        import ctypes
        from ctypes import wintypes
        from ..win.uia import _is_regular_window, _window_pid, set_dpi_aware
        set_dpi_aware()
        u32 = ctypes.windll.user32
        best = None
        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def cb(hwnd, _):
            nonlocal best
            if not _is_regular_window(hwnd) or _window_pid(hwnd) != int(pid):
                return True
            rect = wintypes.RECT()
            if not u32.GetWindowRect(hwnd, ctypes.byref(rect)):
                return True
            w, h = float(rect.right - rect.left), float(rect.bottom - rect.top)
            if w < 200 or h < 200:
                return True
            fr = (float(rect.left), float(rect.top), w, h)
            area = w * h
            if best is None or area > best[0]:
                best = (area, int(hwnd), fr)
            return True

        u32.EnumWindows(WNDENUMPROC(cb), 0)
        return (best[1], best[2]) if best else None

    def grab_pixels(self, hwnd: int, frame):
        from PIL import ImageGrab
        x, y, w, h = frame
        bbox = (int(x), int(y), int(x + w), int(y + h))
        img = ImageGrab.grab(bbox=bbox, all_screens=True).convert("RGBA")
        arr = self.np.asarray(img, dtype=self.np.uint8)
        # RGBA -> BGRA to match Quartz layout expected by find_discs / panel_right
        return arr[..., [2, 1, 0, 3]]

    def look(self, pid, accurate: bool = False, discs: bool = True) -> Look | None:
        t = time.perf_counter()
        win = self.window(pid)
        if win is None:
            return None
        px = self.grab_pixels(win[0], win[1])
        if px is None or px.shape[1] < 8 or px.shape[0] < 8:
            return None
        look = Look(win[1], [])
        if discs:
            scale = max(1, int(round(px.shape[1] / max(win[1][2], 1.0))))
            look.small = px[::scale, ::scale, :3]
            look.discs = find_discs(px, win[1])
            look.player = spotify_player(find_discs(px, win[1], white=True, last_pt=SPOTIFY_BAR_PT), win[1])
        look.ms = round((time.perf_counter() - t) * 1000, 1)
        return look


# ------------------------------------------------------------------------------------------- what was seen
DISC_MIN_PT, DISC_MAX_PT = 24.0, 76.0


def find_discs(px, frame, min_pt: float = DISC_MIN_PT, max_pt: float = DISC_MAX_PT, white: bool = False,
               last_pt: float = 0.0) -> list:
    """Filled green circles in a B, G, R, A picture of the window at `frame`: Spotify's Play buttons (green
    #1ED760, lighter under the pointer). A circle fills about three quarters of its box, less its dark glyph;
    cover art that happens to be green is a full square or no circle at all and is left out.
    white: white circles instead (the player's own Play / Pause in the now-playing bar: a white 32 pt disc);
    last_pt: only the bottom `last_pt` points of the window are searched (0: all of it)."""
    import numpy as np
    H, W = px.shape[:2]
    fx, fy, fw, fh = frame
    s = max(1, int(round(W / max(fw, 1.0))))                      # picture pixels per screen point
    small = px[::s, ::s, :3].astype(np.int16)                     # one pixel per point
    if last_pt and small.shape[0] > last_pt:
        fy, small = fy + small.shape[0] - int(last_pt), small[small.shape[0] - int(last_pt):]
    b, g, r = small[..., 0], small[..., 1], small[..., 2]
    mask = (r > 232) & (g > 232) & (b > 232) if white else (r < 110) & (g > 170) & (b < 160) & (g - r > 90)
    ys, xs = np.nonzero(mask)
    if len(ys) == 0:
        return []
    cell = 4
    keys = (ys // cell).astype(np.int64) * 100000 + xs // cell
    uniq, inv = np.unique(keys, return_inverse=True)
    index = {int(k): i for i, k in enumerate(uniq)}
    comp = [-1] * len(uniq)
    n = 0
    for i, k in enumerate(uniq):                                  # connected groups of occupied cells
        if comp[i] >= 0:
            continue
        comp[i], todo = n, [int(k)]
        while todo:
            c = todo.pop()
            for d in (-100001, -100000, -99999, -1, 1, 99999, 100000, 100001):
                j = index.get(c + d)
                if j is not None and comp[j] < 0:
                    comp[j] = n
                    todo.append(c + d)
        n += 1
    of = np.asarray(comp)[inv]
    out = []
    for k in range(n):
        sel = of == k
        cnt = int(sel.sum())
        if cnt < 0.4 * min_pt * min_pt:
            continue
        x0, x1, y0, y1 = int(xs[sel].min()), int(xs[sel].max()), int(ys[sel].min()), int(ys[sel].max())
        w, h = x1 - x0 + 1, y1 - y0 + 1
        if not (min_pt <= w <= max_pt and min_pt <= h <= max_pt and 0.8 <= w / h <= 1.25):
            continue
        fill = cnt / float(w * h)
        corners = mask[y0, x0] or mask[y0, x1] or mask[y1, x0] or mask[y1, x1]
        if not 0.5 <= fill <= 0.86 or corners:
            continue
        cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
        mid = small[max(cy - 1, 0): cy + 2, max(cx - 1, 0): cx + 2]
        glyph = "pause" if mask[max(cy - 1, 0): cy + 2, max(cx - 1, 0): cx + 2].mean() > 0.5 else \
            "play" if mid.max() < 110 else ""
        out.append(Disc(fx + (x0 + x1 + 1) / 2.0, fy + (y0 + y1 + 1) / 2.0, float(w), float(h), round(fill, 2), glyph))
    out.sort(key=lambda d: (d.cy, d.cx))
    return out


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").casefold()).strip()


def alike(a: str, b: str, floor: float = 0.8) -> bool:
    """The same words, give or take what fast text recognition loses (a letter, a space, a question mark)."""
    a, b = norm(a), norm(b)
    if not a or not b:
        return False
    return a == b or a.replace(" ", "") == b.replace(" ", "") or \
        difflib.SequenceMatcher(None, a, b).ratio() >= floor


SPOTIFY_TOP_PT = 130.0           # the top bar (Home, the search field) ends above this
SPOTIFY_BAR_PT = 92.0            # the now-playing bar at the bottom
SPOTIFY_CHIPS = {"songs", "artists", "albums", "playlists", "podcasts shows", "profiles", "genres moods",
                 "audiobooks", "episodes"}
# every result row has a second line that starts with its kind ("Album • Miles Davis"; the dot is read as ".")
SPOTIFY_KIND = re.compile(r"^(album|song|single|ep|playlist|artist|podcast|episode|audiobook|show|genre|profile|"
                          r"video|music video|compilation)\b", re.I)
# where a row's own Play control is, from its recognised title (owner's Mac, 2026-12-15, list layout): the
# first row is tall, its Play is a 48 pt button near the list's right edge; the other rows' Play is their cover
SPOTIFY_TOP_PLAY_FROM_EDGE, SPOTIFY_TOP_PLAY_DY = 40.0, 10.5
SPOTIFY_ROW_PLAY_DX, SPOTIFY_ROW_PLAY_DY = -37.0, 8.0


def panel_right(look: Look, x: float, y: float) -> float | None:
    """The right edge of the panel that holds the point: Spotify's panels are separated by black gutters.
    From `x` to the right along `y`, the first run of 4 or more black points (or the window's edge)."""
    px = look.small
    if px is None:
        return None
    fx, fy, fw, fh = look.frame
    r, c = int(round(y - fy)), int(round(x - fx))
    if not (0 <= r < px.shape[0] and 0 <= c < px.shape[1]):
        return None
    rows = px[max(r - 3, 0): r + 4, c:, :3].max(axis=2).max(axis=0)      # black on every one of 7 rows
    run = 0
    for i, v in enumerate(rows):
        run = run + 1 if v <= 8 else 0
        if run >= 4:
            return fx + c + i - 3
    return fx + px.shape[1] - (run if run else 0)


def spotify_page(look: Look, q: str) -> dict:
    """Spotify's window as seen, for the search `q`:
      field     the text of the search field at the top ("" when it does not read the query),
      search    the search page for `q` is showing (the field reads it and the filter chips are there),
      rows      the result rows in order: {"title", "text" (title + kind line), "at" (a point on the title,
                for the pointer), "play" (the centre of the row's own Play control, None when it cannot be
                placed), "disc" (a green circle in the row, if one shows), "y" (its band)},
      top_text  the first row's text ("" when there is none),
      now       the texts at the left of the now-playing bar (what is loaded)."""
    fx, fy, fw, fh = look.frame
    bar_y = fy + fh - SPOTIFY_BAR_PT
    out = {"field": "", "search": False, "rows": [], "top_text": "", "now": ""}
    want = norm(q.replace("+", " "))
    for l in look.lines:
        if l.y < fy + SPOTIFY_TOP_PT and want:
            got = re.sub(r"^[a-z0-9] (?=\S)", "", norm(l.text))       # the magnifier glass is read as a letter
            if alike(got, want) or alike(l.text, want):
                out["field"] = l.text
                break
    out["now"] = " ".join(l.text for l in sorted(look.lines, key=lambda l: (round(l.y / 4), l.x))
                          if l.cy >= bar_y and l.cx < fx + fw * 0.3)
    songs = next((l for l in look.lines if norm(l.text) == "songs" and fy + 40 < l.cy < bar_y), None)
    chips = [l for l in look.lines if songs is not None and abs(l.cy - songs.cy) <= 8
             and (norm(l.text) in SPOTIFY_CHIPS or norm(l.text) == "all")]
    if songs is None or len(chips) < 2:
        return out
    out["search"] = bool(out["field"])
    left = min(l.x for l in chips) - (20 if any(norm(l.text) == "all" for l in chips) else 64)
    below = max(l.y + l.h for l in chips) + 2
    area = sorted((l for l in look.lines if l.y >= below and l.cy < bar_y and l.x >= left),
                  key=lambda l: (l.y, l.x))
    rows = []
    for k in area:
        if not SPOTIFY_KIND.match(k.text.strip()):
            continue
        above = [t for t in area if t is not k and abs(t.x - k.x) <= 10 and 8 <= k.y - t.y <= 44
                 and not SPOTIFY_KIND.match(t.text.strip())]
        if not above:
            continue
        t = max(above, key=lambda t: t.y)
        rows.append({"title": t.text, "text": f"{t.text} {k.text}", "at": (t.x + min(t.w, 60) / 2, t.cy),
                     "line": t, "y": (t.y - 20, k.y + k.h + 20)})
    tall = len(rows) >= 2 and rows[0]["line"].x > rows[1]["line"].x + 16
    for i, row in enumerate(rows):
        t = row.pop("line")
        if i == 0 and tall:
            edge = panel_right(look, t.x + t.w, t.cy + SPOTIFY_TOP_PLAY_DY)
            row["play"] = (edge - SPOTIFY_TOP_PLAY_FROM_EDGE, t.cy + SPOTIFY_TOP_PLAY_DY) if edge else None
        else:
            row["play"] = (t.x + SPOTIFY_ROW_PLAY_DX, t.cy + SPOTIFY_ROW_PLAY_DY)
        y0, y1 = row["y"]
        row["disc"] = next((d for d in look.discs if y0 <= d.cy <= y1 and d.cx > left and d.cy < bar_y), None)
        if i == 0 and row["disc"] is not None:               # the first row's Play shows (Spotify is in front)
            row["play"] = (row["disc"].cx, row["disc"].cy)
    out["rows"] = rows
    out["top_text"] = rows[0]["text"] if rows else ""
    return out


def disc_near(look: Look, x: float, y: float, within: float = 30.0):
    """The green circle at the point (the Play control lit up under the pointer), or None."""
    near = [d for d in look.discs if abs(d.cx - x) <= within and abs(d.cy - y) <= within]
    return min(near, key=lambda d: abs(d.cx - x) + abs(d.cy - y)) if near else None


def spotify_player(whites: list, frame) -> str:
    """What the player's own button shows, from the white discs found in the now-playing bar: it sits at the
    window's horizontal centre (owner's Mac: a 32 pt white disc; a dark centre is the Play triangle, a white
    centre the gap between the Pause bars). "play": paused or nothing started; "pause": it is playing."""
    mid = frame[0] + frame[2] / 2
    near = [d for d in whites if abs(d.cx - mid) <= 24 and d.w <= 44]
    return near[0].glyph if near else ""


def spotify_main_disc(look: Look, min_pt: float = 40.0):
    """The big green Play of a page (an album, a show, an episode, a playlist): the topmost large circle in
    the main part of the window, above the now-playing bar. None when the page shows none."""
    fx, fy, fw, fh = look.frame
    discs = [d for d in look.discs if d.w >= min_pt and fy + 76 < d.cy < fy + fh - SPOTIFY_BAR_PT]
    return discs[0] if discs else None


def same_disc(a, b, tol: float = 4.0) -> bool:
    return a is not None and b is not None and abs(a.cx - b.cx) <= tol and abs(a.cy - b.cy) <= tol
