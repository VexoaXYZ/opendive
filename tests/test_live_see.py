"""Looking at the screen (fastcu.live.see): the parts that need no Mac, on made-up pictures and lines."""
import numpy as np

from fastcu.live import see as S

FRAME = (100.0, 50.0, 400.0, 300.0)


def picture(scale=2):
    px = np.zeros((int(FRAME[3]) * scale, int(FRAME[2]) * scale + 8, 4), dtype=np.uint8)   # (padded rows are cut)
    px[..., :3] = 18
    px[..., 3] = 255
    return px[:, : int(FRAME[2]) * scale]


def disc(px, cx, cy, r, colour, glyph="play", scale=2):
    """A filled circle at (cx, cy) points inside the window, with a dark Play triangle or two Pause bars."""
    yy, xx = np.mgrid[0:px.shape[0], 0:px.shape[1]]
    X, Y, R = cx * scale, cy * scale, r * scale
    px[(xx - X) ** 2 + (yy - Y) ** 2 <= R * R, :3] = colour[::-1]
    g = R // 3
    if glyph == "play":
        for dy in range(-g, g + 1):
            px[Y + dy, X - g // 2: X - g // 2 + (g - abs(dy)) * 2 + 1, :3] = 0
    else:
        px[Y - g: Y + g, X - g: X - g // 3, :3] = 0
        px[Y - g: Y + g, X + g // 3: X + g, :3] = 0


GREEN, WHITE = (30, 215, 96), (255, 255, 255)


def test_find_discs_takes_spotifys_green_circles_and_tells_play_from_pause():
    px = picture()
    disc(px, 300, 120, 24, GREEN, "play")
    disc(px, 120, 200, 28, (59, 228, 119), "pause")              # the lighter green under the pointer
    disc(px, 200, 60, 8, GREEN, "play")                          # a small green mark: not a Play button
    px[400:520, 600:720, :3] = GREEN[::-1]                       # green cover art (a full square)
    px[10:14, 100:700, :3] = GREEN[::-1]                         # a progress line
    found = S.find_discs(px, FRAME)
    assert [(round(d.cx), round(d.cy), d.glyph) for d in found] == [(400, 170, "play"), (220, 250, "pause")]
    assert all(44 <= d.w <= 60 and 0.5 <= d.fill <= 0.86 for d in found)
    assert S.find_discs(picture(), FRAME) == []


def test_the_players_own_button_is_read_from_the_white_disc_at_the_centre():
    for glyph in ("play", "pause"):
        px = picture()
        disc(px, 200, 300 - 56, 16, WHITE, glyph)
        disc(px, 60, 300 - 56, 16, WHITE, "play")                # another white disc, not at the centre
        disc(px, 200, 100, 16, WHITE, "pause")                   # ... and one above the bar
        whites = S.find_discs(px, FRAME, white=True, last_pt=S.SPOTIFY_BAR_PT)
        assert S.spotify_player(whites, FRAME) == glyph
    assert S.spotify_player([], FRAME) == ""


def L(text, x, y, w=None, h=12):
    return S.Line(text, x, y, w or 7 * len(text), h)


WIN = (143.0, 77.0, 1234.0, 843.0)


def window_px(panel_right=923):
    """The window at one pixel per point: grey panels, a black gutter after the list's right edge."""
    px = np.full((843, 1234, 3), 18, dtype=np.uint8)
    px[:, panel_right - 143: panel_right - 143 + 8] = 0
    return px


def search_look(field="Q kind+of+blue", top="Kind Of Blue", discs=(), chips=("Albums", "Playlists", "Songs", "Artists"),
                panel_right=923):
    """The owner's Spotify, 2026-12-15: the search field reads "Q kind+of+blue" (the glass, + between words),
    the chip "All" is not read, the first row is tall with its title further right, the dot is read as "."."""
    lines = [L(field, 564, 98), L("MILES -_'", 200, 250), L("Album. Someone", 180, 300)]       # (the library)
    lines += [L(c, 310 + 80 * i, 168) for i, c in enumerate(chips)]
    lines += [L(top, 362.5, 237.5, 129.5, 18), L("Album. Miles Davis", 361.5, 267.5, 122.5, 10.5),
              L("MIiES", 340, 250), L("Kind Of Blue (Legacy Edition)", 322.5, 341, 206.5, 15.5),
              L("Album. Miles Davis", 321.5, 365), L("Time Out", 321.5, 533.5), L("Album. The Dave Brubeck Quartet", 321.5, 556.5),
              L("London Song", 232, 857), L("Ninajirachi", 232, 876), L("o:01", 541, 886), L("3:15", 954, 886)]
    return S.Look(WIN, lines, list(discs), small=window_px(panel_right))


def test_spotify_page_reads_the_search_page_its_rows_and_where_their_play_is():
    page = S.spotify_page(search_look(), "kind of blue")
    assert page["search"] and page["field"] == "Q kind+of+blue"
    assert [r["title"] for r in page["rows"]] == ["Kind Of Blue", "Kind Of Blue (Legacy Edition)", "Time Out"]
    assert page["top_text"] == "Kind Of Blue Album. Miles Davis"
    # the first row's Play: 40 pt left of the list's right edge, a little below the title's middle (883, 257)
    assert page["rows"][0]["play"] == (883.0, 257.0)
    # the other rows' Play is their cover, left of the title (285.5, 357)
    x, y = page["rows"][1]["play"]
    assert abs(x - 285.5) < 1 and abs(y - 357) < 1.5
    assert page["now"] == "London Song Ninajirachi"
    # a wider list (no panel at the right): the first row's Play moves with the list's edge
    assert S.spotify_page(search_look(panel_right=1360), "kind of blue")["rows"][0]["play"][0] == 1320.0
    # a green circle in a row (a hover) is found with it
    d = S.Disc(883, 257, 48, 48)
    assert S.spotify_page(search_look(discs=[d]), "kind of blue")["rows"][0]["disc"] is d
    # fast text recognition loses a letter or a space: still this search
    assert S.spotify_page(search_look(field="kindof blue"), "kind+of+blue")["search"]
    # another search, or Home (no Songs chip): not this search, no rows
    assert not S.spotify_page(search_look(field="Q tame+impala"), "kind of blue")["search"]
    home = S.spotify_page(search_look(field="What do you want to play.", chips=("All", "Music", "Podcasts")), "jazz")
    assert not home["search"] and home["rows"] == [] and home["top_text"] == ""


def test_spotify_main_disc_is_the_big_circle_in_the_page_not_the_bar():
    look = S.Look((143.0, 77.0, 1234.0, 843.0), [], [S.Disc(500, 120, 56, 56), S.Disc(420, 420, 56, 56),
                                                     S.Disc(900, 500, 32, 32), S.Disc(760, 880, 56, 56)])
    assert S.spotify_main_disc(look).cy == 420
    assert S.spotify_main_disc(S.Look(look.frame, [], [S.Disc(900, 500, 32, 32)])) is None
    assert S.same_disc(S.Disc(10, 10, 5, 5), S.Disc(12, 13, 5, 5)) and not S.same_disc(S.Disc(10, 10, 5, 5), None)


def test_alike_forgives_what_fast_recognition_loses():
    assert S.alike("What do you want to play.", "What do you want to play?")
    assert S.alike("blackbird bythe Beatles", "Blackbird by The Beatles") and S.alike("WARKESH", "DWARKESH")
    assert not S.alike("kind of blue", "time out") and not S.alike("", "x")


class _FakeQ:
    """Quartz as far as Seer.grab uses it; `fails` lists the capture kinds that return nothing."""
    kCGWindowImageBoundsIgnoreFraming, kCGWindowImageBestResolution = 1, 8
    kCGWindowListOptionIncludingWindow, kCGWindowListOptionOnScreenBelowWindow = 8, 4
    kCGWindowListOptionOnScreenOnly, kCGNullWindowID, CGRectNull = 1, 0, None

    def __init__(self, fails):
        self.fails, self.calls = fails, []

    @staticmethod
    def CGRectMake(*a):
        return a

    def CGWindowListCreateImage(self, rect, option, wid, opts):
        kind = {8: "window", 12: "below", 1: "screen"}[option]
        self.calls.append(kind)
        return None if kind in self.fails else ("image", kind)


def _seer(fails, onscreen=True, front=True):
    s = object.__new__(S.Seer)
    s.Q, s.onscreen = _FakeQ(fails), onscreen
    s.frontmost = lambda pid: front
    return s


def test_grab_falls_back_to_the_screen_in_the_windows_frame_when_the_window_alone_gives_nothing():
    frame = (143.0, 76.0, 1234.0, 843.0)
    assert _seer(()).grab(7, frame, 9) == ("image", "window")
    s = _seer(("window",))
    assert s.grab(7, frame, 9) == ("image", "below") and s.how == "below"      # our capsule above it left out
    s = _seer(("window", "below"))
    assert s.grab(7, frame, 9) == ("image", "screen") and s.how == "screen"
    assert _seer(("window", "below"), front=False).grab(7, frame, 9) is None  # another app could be on top
    s = _seer(("window",), onscreen=False)                                    # another Space: not on screen
    assert s.grab(7, frame, 9) is None and s.Q.calls == ["window"]
    assert _seer(("window",)).grab(7) is None                                 # no frame: the window only
