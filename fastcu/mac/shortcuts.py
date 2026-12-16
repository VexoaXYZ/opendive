"""Decode a menu item's keyboard shortcut from its accessibility attributes.

Pure Python. The accessibility API describes a shortcut with up to four values:

  AXMenuItemCmdChar        the character, e.g. "N" (absent for keys with no character)
  AXMenuItemCmdModifiers   bit field: 1 shift, 2 option, 4 control, 8 "no command".
                           Command is implied unless bit 8 is set, so 0 means cmd only.
  AXMenuItemCmdVirtualKey  hardware key code, used for keys without a character
  AXMenuItemCmdGlyph       Carbon menu glyph code (Menus.h), e.g. 0x64 left arrow

Output looks like "cmd-shift-N", "ctrl-cmd-F", "cmd-opt-esc"; "" when there is no shortcut.
"""
from __future__ import annotations

MOD_SHIFT, MOD_OPTION, MOD_CONTROL, MOD_NO_COMMAND = 1, 2, 4, 8
# Not in the Carbon headers. Recent macOS has globe/fn shortcuts (Window > Fill is
# fn-ctrl-F); bit 16 is our best guess for how AX reports them. UNVERIFIED: the raw
# number is always kept in the sidecar so a wrong guess loses nothing.
MOD_FN = 16

_CHAR_NAMES = {
    " ": "space", "\r": "return", "\n": "return", "\x03": "enter", "\t": "tab",
    "\x1b": "esc", "\x7f": "delete", "\x08": "delete",
    "←": "left", "→": "right", "↑": "up", "↓": "down",
    "⇥": "tab", "↩": "return", "⌫": "delete", "⌦": "forward-delete",
    "⎋": "esc", "␣": "space",
}

# AppKit function-key characters (NSUpArrowFunctionKey = 0xF700 and so on).
_FUNCTION_CHARS = {0xF700: "up", 0xF701: "down", 0xF702: "left", 0xF703: "right",
                   0xF728: "forward-delete", 0xF729: "home", 0xF72B: "end",
                   0xF72C: "pageup", 0xF72D: "pagedown", 0xF739: "clear", 0xF746: "help"}
_FUNCTION_CHARS.update({0xF704 + i: f"F{i + 1}" for i in range(20)})

# Carbon menu glyphs (HIToolbox/Menus.h).
_GLYPH_NAMES = {0x02: "tab", 0x03: "tab", 0x04: "enter", 0x09: "space", 0x0A: "forward-delete",
                0x0B: "return", 0x0C: "return", 0x0D: "return", 0x17: "delete", 0x1B: "esc",
                0x1C: "clear", 0x62: "pageup", 0x64: "left", 0x65: "right", 0x66: "home",
                0x67: "help", 0x68: "up", 0x69: "end", 0x6A: "down", 0x6B: "pagedown",
                0x6E: "power", 0x8C: "eject"}
_GLYPH_NAMES.update({0x6F + i: f"F{i + 1}" for i in range(12)})     # F1..F12
_GLYPH_NAMES.update({0x87: "F13", 0x88: "F14", 0x89: "F15",
                     0x8F: "F16", 0x90: "F17", 0x91: "F18", 0x92: "F19"})

# Virtual key codes, only for keys that have no character. Letter keys are left out
# on purpose: a missing value could read as 0, and key code 0 is the letter A.
_VKEY_NAMES = {36: "return", 76: "enter", 48: "tab", 49: "space", 51: "delete", 53: "esc",
               117: "forward-delete", 123: "left", 124: "right", 125: "down", 126: "up",
               115: "home", 119: "end", 116: "pageup", 121: "pagedown", 71: "clear", 114: "help",
               122: "F1", 120: "F2", 99: "F3", 118: "F4", 96: "F5", 97: "F6", 98: "F7",
               100: "F8", 101: "F9", 109: "F10", 103: "F11", 111: "F12",
               105: "F13", 107: "F14", 113: "F15", 106: "F16", 64: "F17", 79: "F18", 80: "F19"}


def _int(v) -> int | None:
    if isinstance(v, bool) or v is None:
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def modifier_names(mask) -> list[str]:
    """Modifier names in a fixed order: fn, ctrl, cmd, opt, shift."""
    m = _int(mask) or 0
    out = []
    if m & MOD_FN:
        out.append("fn")
    if m & MOD_CONTROL:
        out.append("ctrl")
    if not m & MOD_NO_COMMAND:
        out.append("cmd")
    if m & MOD_OPTION:
        out.append("opt")
    if m & MOD_SHIFT:
        out.append("shift")
    return out


def key_name(cmd_char=None, virtual_key=None, glyph=None) -> str:
    """Name of the key itself, "" when the item has no shortcut."""
    if isinstance(cmd_char, str) and cmd_char:
        c = cmd_char
        if c in _CHAR_NAMES:
            return _CHAR_NAMES[c]
        if len(c) == 1 and ord(c) in _FUNCTION_CHARS:
            return _FUNCTION_CHARS[ord(c)]
        if c.isprintable() and c.strip() and not (len(c) == 1 and 0xF700 <= ord(c) <= 0xF8FF):
            return c.upper() if len(c) == 1 else c
    g = _int(glyph)
    if g in _GLYPH_NAMES:
        return _GLYPH_NAMES[g]
    k = _int(virtual_key)
    if k in _VKEY_NAMES:
        return _VKEY_NAMES[k]
    return ""


def decode_shortcut(cmd_char=None, cmd_modifiers=None, cmd_virtual_key=None, cmd_glyph=None) -> str:
    key = key_name(cmd_char, cmd_virtual_key, cmd_glyph)
    if not key:
        return ""
    return "-".join(modifier_names(cmd_modifiers) + [key])
