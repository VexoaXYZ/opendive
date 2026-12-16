"""The neutral tree: what the accessibility reading layer hands to the converters.

Pure Python. A node is a plain dict. Menu nodes carry

    role, title, enabled, cmd_char, cmd_modifiers, cmd_virtual_key, cmd_glyph,
    mark_char, children

and window nodes carry

    role, subrole, title, description, help, value, placeholder, enabled, focused,
    url, frame ([x, y, w, h] in screen points), in_web, offscreen, children

Keys with no value are simply absent. A node with "unread": True was queued but
never read (time or node limit); converters skip it.
"""
from __future__ import annotations

import re

# (accessibility attribute, neutral key)
MENU_ATTRS = (
    ("AXRole", "role"), ("AXTitle", "title"), ("AXEnabled", "enabled"),
    ("AXMenuItemCmdChar", "cmd_char"), ("AXMenuItemCmdModifiers", "cmd_modifiers"),
    ("AXMenuItemCmdVirtualKey", "cmd_virtual_key"), ("AXMenuItemCmdGlyph", "cmd_glyph"),
    ("AXMenuItemMarkChar", "mark_char"),
)
ELEMENT_ATTRS = (
    ("AXRole", "role"), ("AXSubrole", "subrole"), ("AXTitle", "title"),
    ("AXDescription", "description"), ("AXHelp", "help"), ("AXValue", "value"),
    ("AXPlaceholderValue", "placeholder"), ("AXEnabled", "enabled"),
    ("AXFocused", "focused"), ("AXURL", "url"),
)
CHILDREN = "AXChildren"
# Key of a node's live element handle, only when a walk is asked to keep them (fastcu.live).
HANDLE = "_ax"
# Fetched with every window node, used to compute `frame` and to pick children.
ELEMENT_EXTRA = ("AXFrame", "AXPosition", "AXSize", CHILDREN, "AXVisibleRows", "AXVisibleChildren")

MAX_TEXT = 200

_NUM = r"(-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)"
_AXVALUE_FIELD = re.compile(r"(?<![A-Za-z0-9])([xywh]):\s*" + _NUM)


def parse_axvalue(text: str) -> list[float] | None:
    """Numbers out of an AXValue description.

    "<AXValue 0x6000> {value = x:10.000000 y:38.000000 w:1200.000000 h:800.000000
    type = kAXValueCGRectType}" -> [10.0, 38.0, 1200.0, 800.0]. A point gives
    [x, y], a size [w, h]; an error value or anything else gives None.
    """
    if not isinstance(text, str) or "kAXValueAXErrorType" in text:
        return None
    got = {k: float(v) for k, v in _AXVALUE_FIELD.findall(text)}
    if all(k in got for k in "xywh"):
        return [got["x"], got["y"], got["w"], got["h"]]
    if "x" in got and "y" in got:
        return [got["x"], got["y"]]
    if "w" in got and "h" in got:
        return [got["w"], got["h"]]
    return None


def _nums(v, n: int) -> list[float] | None:
    if isinstance(v, (list, tuple)) and len(v) == n:
        try:
            return [float(x) for x in v]
        except (TypeError, ValueError):
            return None
    return None


def frame_of(raw: dict) -> list[float] | None:
    """[x, y, w, h] from AXFrame, or from AXPosition plus AXSize."""
    f = _nums(raw.get("AXFrame"), 4)
    if f:
        return f
    p, s = _nums(raw.get("AXPosition"), 2), _nums(raw.get("AXSize"), 2)
    if p and s:
        return p + s
    return None


def has_area(f) -> bool:
    return bool(f) and f[2] > 0 and f[3] > 0


def intersect(a, b):
    """Overlap of two frames; either may be None (unknown), which means no limit."""
    if not a:
        return b
    if not b:
        return a
    x0, y0 = max(a[0], b[0]), max(a[1], b[1])
    x1, y1 = min(a[0] + a[2], b[0] + b[2]), min(a[1] + a[3], b[1] + b[3])
    return [x0, y0, max(0.0, x1 - x0), max(0.0, y1 - y0)]


def overlaps(a, b) -> bool:
    if not a or not b:
        return True
    return has_area(intersect(a, b))


def scalar(v, max_text: int = MAX_TEXT):
    """Keep only JSON-friendly leaf values; anything else (an element, a range) is None."""
    if v is None or isinstance(v, bool):
        return v
    if isinstance(v, str):
        s = str(v)
        return s if len(s) <= max_text else s[:max_text]
    if isinstance(v, int):
        return int(v)
    if isinstance(v, float):
        return float(v)
    return None


def clean(text) -> str:
    """One line, single spaces, no surrounding blanks."""
    if not isinstance(text, str):
        return ""
    return " ".join(text.split())


def iter_nodes(node: dict):
    """Pre-order walk over read nodes."""
    if not isinstance(node, dict) or node.get("unread"):
        return
    yield node
    for c in node.get("children") or ():
        yield from iter_nodes(c)
