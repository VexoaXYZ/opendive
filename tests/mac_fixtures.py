"""Hand-written neutral trees shaped like real accessibility (AX) output.

`safari_menubar()` is an app menu bar: Apple menu with Recent Items, nested submenus,
disabled items, separators (menu items with no title), duplicate titles, an empty
(lazy) submenu and menus that list private things (History, Window, Open Recent).

`safari_window()` is a browser window showing a mail page: toolbar, tab strip, a web
area with links, buttons, a search field, mail rows, off-screen and zero-size nodes.

Used by tests/test_mac_*.py. No test here needs macOS.
"""
from __future__ import annotations

from fastcu.mac import tree as T

PRIVATE_STRINGS = (
    "jane", "Appleseed", "Stripe", "invoice", "4821", "Mum", "Dinner", "Quarterly",
    "mail.google.com", "u/0", "Tax return", "notes.txt", "Hacker News", "sk_live",
    "item?id", "Sunday", "example.com", "ycombinator.com/item", "Budget 2026", "xlsx",
)


# ------------------------------------------------------------------ menu bar

def mi(title, char=None, mods=0, enabled=True, vkey=None, glyph=None, mark=None, sub=None):
    n = {"role": "AXMenuItem", "enabled": enabled}
    if title:
        n["title"] = title
    if char is not None:
        n["cmd_char"] = char
    if char is not None or vkey is not None or glyph is not None:
        n["cmd_modifiers"] = mods
    else:
        n["cmd_modifiers"] = 0          # AX reports 0 modifiers even without a shortcut
    if vkey is not None:
        n["cmd_virtual_key"] = vkey
    if glyph is not None:
        n["cmd_glyph"] = glyph
    if mark:
        n["mark_char"] = mark
    if sub is not None:
        n["children"] = [{"role": "AXMenu", "title": title, "enabled": True, "children": sub}]
    return n


def sep():
    return {"role": "AXMenuItem", "enabled": False, "cmd_modifiers": 0}


def top(title, items):
    return {"role": "AXMenuBarItem", "title": title, "enabled": True,
            "children": [{"role": "AXMenu", "title": title, "enabled": True, "children": items}]}


def safari_menubar():
    return {"role": "AXMenuBar", "children": [
        top("Apple", [
            mi("About This Mac"), sep(),
            mi("System Settings…"), mi("App Store…"), sep(),
            mi("Recent Items", sub=[mi("Safari"), mi("Notes"), sep(),
                                    mi("Tax return 2025.pdf"), sep(), mi("Clear Menu")]),
            sep(),
            mi("Force Quit…", mods=2, vkey=53, glyph=27), sep(),
            mi("Sleep"), mi("Restart…"), mi("Shut Down…"), sep(),
            mi("Lock Screen", "Q", 4),
            mi("Log Out Jane Appleseed…", "Q", 1),
        ]),
        top("Safari", [
            mi("About Safari"), sep(),
            mi("Settings…", ","), sep(),
            mi("Services", sub=[]), sep(),
            mi("Hide Safari", "H"), mi("Hide Others", "H", 2), mi("Show All", enabled=False), sep(),
            mi("Quit Safari", "Q"),
        ]),
        top("File", [
            mi("New Window", "N"), mi("New Private Window", "N", 1), mi("New Tab", "T"),
            mi("Open File…", "O"),
            mi("Open Recent", sub=[mi("Quarterly report 2026.pdf"), mi("notes.txt"), sep(),
                                   mi("Clear Menu", enabled=False)]),
            sep(),
            mi("Close Window", "W", 1), mi("Close Tab", "W"),
            mi("Save As…", "S", 1, enabled=False), sep(),
            mi("Share", sub=[mi("Mail"), mi("Messages"), mi("AirDrop"),
                             mi("More", sub=[mi("Edit Extensions…")])]),
            mi("Export as PDF…"), sep(),
            mi("Print…", "P"),
        ]),
        top("Edit", [
            mi("Undo", "Z", enabled=False), mi("Redo", "Z", 1, enabled=False), sep(),
            mi("Cut", "X", enabled=False), mi("Copy", "C"), mi("Paste", "V"), mi("Delete"),
            mi("Select All", "A"), sep(),
            mi("Find", sub=[mi("Find…", "F"), mi("Find Next", "G"), mi("Find Previous", "G", 1),
                            mi("Use Selection for Find", "E", enabled=False)]),
            mi("Emoji & Symbols", " ", 4),
        ]),
        top("View", [
            mi("Show Tab Bar"), mi("Show Sidebar", "L", 1), mi("Show Sidebar"), sep(),
            mi("Enter Full Screen", "F", 4), mi("Zoom In", "+"), mi("Actual Size", "0"), sep(),
            mi("Stop", "."), mi("Reload Page", "R"),
        ]),
        top("History", [
            mi("Show All History", "Y"), mi("Back", "["), sep(),
            mi("Stripe invoice #4821-0093"), mi("Hacker News"),
        ]),
        top("Window", [
            mi("Minimize", "M"), mi("Zoom"), mi("Move Tab to New Window", enabled=False), sep(),
            mi("Bring All to Front"), sep(),
            mi("Inbox (1,204) - jane@example.com - Gmail", mark="✓"), mi("Hacker News"),
        ]),
        top("Help", [mi("Safari Help", "?"), {"unread": True}]),
    ]}


# ------------------------------------------------------------------ browser window

WINDOW_TITLE = "Inbox (1,204) - jane@example.com - Gmail"
WINDOW_FRAME = [0, 25, 1440, 875]


def el(role, frame=None, children=None, **kw):
    n = {"role": role}
    n.update({k: v for k, v in kw.items() if v is not None})
    if frame is not None:
        n["frame"] = list(frame)
    if children is not None:
        n["children"] = children
    return n


def web(n):
    """Mark a subtree as being inside a web area, as the walker does."""
    n["in_web"] = True
    for c in n.get("children") or ():
        web(c)
    return n


def mail_row(y, text, offscreen=False):
    row = el("AXRow", [300, y, 1100, 40], subrole="AXTableRow", children=[
        el("AXCell", [300, y, 900, 40], children=[el("AXStaticText", [310, y, 800, 40], value=text)]),
        el("AXCell", [1200, y, 200, 40], children=[
            el("AXButton", [1210, y, 40, 40], title="Archive"),
            el("AXButton", [1260, y, 40, 40], title="Delete"),
        ]),
    ])
    if offscreen:
        row = el("AXRow", [300, y, 1100, 40], subrole="AXTableRow")
        row["offscreen"] = True
    return row


def safari_window():
    page = web(el("AXWebArea", [0, 100, 1440, 3000], title=WINDOW_TITLE, children=[
        el("AXLink", [20, 110, 100, 40], title="Gmail", url="https://mail.google.com/mail/u/0/#inbox"),
        el("AXTextField", [300, 110, 700, 40], subrole="AXSearchField", placeholder="Search mail",
           focused=True),
        el("AXButton", [20, 170, 140, 50], title="Compose"),
        el("AXLink", [20, 240, 200, 30], title="Inbox", url="https://mail.google.com/mail/u/0/#inbox"),
        el("AXLink", [20, 270, 200, 30], title="Starred"),
        el("AXLink", [20, 300, 200, 30], description="Sent"),
        el("AXCheckBox", [300, 170, 30, 30], description="Select all", value=0),
        el("AXTable", [300, 210, 1100, 500], children=[
            mail_row(210, "Stripe — Your invoice #4821-0093 is ready"),
            mail_row(250, "Mum — Dinner on Sunday?"),
            mail_row(2000, "old mail", offscreen=True),
        ]),
        el("AXStaticText", [1200, 110, 200, 30], value="jane@example.com"),
        el("AXButton", [300, 720, 80, 30], children=[el("AXStaticText", [300, 720, 80, 30], value="Older")]),
        el("AXButton", [400, 720, 30, 30]),                                  # no label anywhere
        el("AXButton", [500, 720, 0, 0], title="Hidden helper"),            # zero size
        el("AXLink", [20, 2400, 100, 20], title="Terms"),                    # below the window
        el("AXTextArea", [300, 760, 800, 100], description="Message Body",
           value="Hi Mum, Sunday works for me."),
        el("AXTextField", [300, 870, 300, 25], value="sk_live_secret_value"),
        el("AXButton", [1150, 760, 90, 40], title="Send"),
        el("AXButton", [1250, 760, 90, 40], title="Discard draft", enabled=False),
        el("AXGroup", [0, 100, 1440, 800], children=[{"unread": True}]),
    ]))
    return el("AXWindow", WINDOW_FRAME, title=WINDOW_TITLE, subrole="AXStandardWindow", children=[
        el("AXButton", [10, 30, 14, 14], subrole="AXCloseButton"),
        el("AXButton", [30, 30, 14, 14], subrole="AXMinimizeButton"),
        el("AXButton", [50, 30, 14, 14], subrole="AXFullScreenButton"),
        el("AXToolbar", [0, 25, 1440, 50], children=[
            el("AXButton", [80, 30, 30, 30], description="Back"),
            el("AXButton", [115, 30, 30, 30], description="Forward", enabled=False),
            el("AXTextField", [300, 30, 800, 30], description="Smart Search Field",
               value="https://mail.google.com/mail/u/0/#inbox"),
            el("AXButton", [1110, 30, 30, 30], description="Reload this page"),
            el("AXButton", [1150, 30, 30, 30], title="Share"),
            el("AXMenuButton", [1190, 30, 30, 30], description="Sidebar"),
            el("AXPopUpButton", [1230, 30, 70, 30], description="Zoom", value="100%"),
            el("AXPopUpButton", [1310, 30, 90, 30], value="Reader View"),
        ]),
        el("AXTabGroup", [0, 75, 1440, 25], children=[
            el("AXRadioButton", [0, 75, 400, 25], subrole="AXTabButton", title=WINDOW_TITLE, value=1),
            el("AXRadioButton", [400, 75, 400, 25], subrole="AXTabButton", title="Hacker News", value=0),
            el("AXRadioButton", [800, 75, 400, 25], title="Budget 2026.xlsx - Google Sheets", value=0),
            el("AXButton", [1400, 75, 25, 25], description="New Tab"),
        ]),
        el("AXSplitGroup", [0, 100, 1440, 800], children=[
            el("AXScrollArea", [0, 100, 1440, 800], children=[page]),
        ]),
    ])


FOCUSED = {"role": "AXTextField", "subrole": "AXSearchField", "placeholder": "Search mail",
           "value": "invoice from Stripe"}

TABS = [
    {"browser": "Safari", "window": 1, "index": 1, "title": WINDOW_TITLE,
     "url": "https://mail.google.com/mail/u/0/#inbox", "active": True},
    {"browser": "Safari", "window": 1, "index": 2, "title": "Hacker News",
     "url": "https://news.ycombinator.com/item?id=4821", "active": False},
    {"browser": "Safari", "window": 1, "index": 3, "title": "Budget 2026.xlsx - Google Sheets",
     "url": "https://docs.google.co.uk/spreadsheets/d/abc", "active": False},
    {"browser": "Google Chrome", "window": 1, "index": 1, "title": "New Tab",
     "url": "chrome://newtab/", "active": True},
]

INSTALLED = [
    {"name": "Safari", "path": "/Applications/Safari.app", "root": "/Applications",
     "bundle_id": "com.apple.Safari"},
    {"name": "Spotify", "path": "/Applications/Spotify.app", "root": "/Applications",
     "bundle_id": "com.spotify.client"},
    {"name": "Notes", "path": "/System/Applications/Notes.app", "root": "/System/Applications",
     "bundle_id": "com.apple.Notes"},
    {"name": "Terminal", "path": "/System/Applications/Utilities/Terminal.app",
     "root": "/System/Applications/Utilities", "bundle_id": "com.apple.Terminal"},
]

RUNNING = [
    {"name": "Safari", "bundle_id": "com.apple.Safari", "pid": 501, "regular": True,
     "path": "/Applications/Safari.app"},
    {"name": "Google Chrome", "bundle_id": "com.google.Chrome", "pid": 502, "regular": True,
     "path": "/Applications/Google Chrome.app"},
    {"name": "Dock", "bundle_id": "com.apple.dock", "pid": 300, "regular": False,
     "path": "/System/Library/CoreServices/Dock.app"},
]

FRONT = {"name": "Safari", "bundle_id": "com.apple.Safari", "pid": 501,
         "path": "/Applications/Safari.app", "via": "ax"}


# ------------------------------------------------------------------ fakes

def to_ax(node: dict, pairs) -> dict:
    """A neutral node as a fake AX element: a dict keyed by AX attribute names."""
    if node.get("unread"):
        return {"_boom": True}
    e = {attr: node[key] for attr, key in pairs if key in node}
    if "frame" in node:
        e["AXFrame"] = list(node["frame"])
    if "children" in node:
        e[T.CHILDREN] = [to_ax(c, pairs) for c in node["children"]]
    return e


class FakeBackend:
    """Stands in for ax.AXBackend: elements are dicts keyed by attribute name."""

    def __init__(self):
        self.calls = 0

    def attrs(self, element, names):
        self.calls += 1
        if element.get("_boom"):
            raise RuntimeError("AX call failed")
        return {n: element.get(n) for n in names}


class FakeReader:
    """Stands in for ax.MacReader in capture tests."""

    def __init__(self, menu=None, window=None, front=FRONT, running=RUNNING, focused=FOCUSED):
        self._menu = safari_menubar() if menu is None else menu
        self._window = safari_window() if window is None else window
        self._front, self._running, self._focused = front, running, focused
        self.flags: dict[str, bool] = {}
        self.flag_calls: list[tuple[str, bool]] = []
        self.walks = 0

    def trusted(self):
        return True

    def front(self):
        return dict(self._front) if self._front else None

    def running_apps(self):
        return [dict(r) for r in self._running]

    def menu_tree(self, pid, limits=None):
        self.walks += 1
        return self._menu, {"nodes": 97, "truncated": None, "ms": 12.5}

    def window(self, pid, limits=None):
        self.walks += 1
        return ({"title": WINDOW_TITLE, "tree": self._window, "focused": self._focused},
                {"nodes": 60, "truncated": None, "ms": 30.0})

    def get_app_flag(self, pid, name):
        return self.flags.get(name, False)

    def set_app_flag(self, pid, name, value):
        self.flags[name] = value
        self.flag_calls.append((name, value))
        return 0
