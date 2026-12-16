"""Shortcut decoding, AXValue parsing and the bounded tree walk (no macOS needed)."""
import pytest

from fastcu.mac import tree as T
from fastcu.mac.shortcuts import decode_shortcut, modifier_names, key_name
from fastcu.mac.walk import Limits, walk, walk_menu, walk_window, window_children, window_visit

from mac_fixtures import FakeBackend, safari_menubar, safari_window, to_ax


@pytest.mark.parametrize("char,mods,vkey,glyph,want", [
    ("N", 0, None, None, "cmd-N"),
    ("N", 1, None, None, "cmd-shift-N"),
    ("W", 2, None, None, "cmd-opt-W"),
    ("F", 4, None, None, "ctrl-cmd-F"),
    ("V", 3, None, None, "cmd-opt-shift-V"),
    ("n", 0, None, None, "cmd-N"),                 # always shown upper-case
    (",", 0, None, None, "cmd-,"),
    (" ", 4, None, None, "ctrl-cmd-space"),
    (None, 2, 53, 27, "cmd-opt-esc"),              # Force Quit: glyph and key code, no char
    (None, 0, 123, None, "cmd-left"),              # key code only
    (None, 0, None, 0x64, "cmd-left"),             # glyph only
    ("", 2, None, None, "cmd-opt-left"),     # AppKit arrow character
    ("\x7f", 0, None, None, "cmd-delete"),
    ("\r", 8, None, None, "return"),               # bit 8: command is NOT part of it
    (None, 8, 96, None, "F5"),
    ("F", 20, None, None, "fn-ctrl-cmd-F"),
    (None, 0, None, None, ""),                     # no shortcut: modifiers alone mean nothing
    ("", 0, None, None, ""),
    (None, 0, 0, None, ""),                        # key code 0 would be "A": never guessed
    (None, None, None, None, ""),
])
def test_decode_shortcut(char, mods, vkey, glyph, want):
    assert decode_shortcut(char, mods, vkey, glyph) == want


def test_modifier_order_and_bad_input():
    assert modifier_names(7) == ["ctrl", "cmd", "opt", "shift"]
    assert modifier_names(8) == [] and modifier_names(9) == ["shift"]
    assert modifier_names(None) == ["cmd"] and modifier_names("x") == ["cmd"]
    assert key_name(glyph=0x6F) == "F1" and key_name(glyph=0x7A) == "F12"
    assert key_name("\x01") == ""                  # unknown control character


def test_parse_axvalue():
    rect = "<AXValue 0x600003d5c0a0> {value = x:10.000000 y:38.500000 w:1200.000000 h:800.000000 type = kAXValueCGRectType}"
    assert T.parse_axvalue(rect) == [10.0, 38.5, 1200.0, 800.0]
    assert T.parse_axvalue("<AXValue 0x6x1> {value = x:-1440.000000 y:25.000000 type = kAXValueCGPointType}") == [-1440.0, 25.0]
    assert T.parse_axvalue("{value = w:30.000000 h:22.000000 type = kAXValueCGSizeType}") == [30.0, 22.0]
    assert T.parse_axvalue("{value = error:-25212 type = kAXValueAXErrorType}") is None
    assert T.parse_axvalue("{value = location:0 length:5 type = kAXValueCFRangeType}") is None
    assert T.parse_axvalue("<AXValueRef object at 0x10f0>") is None and T.parse_axvalue(None) is None


def test_frame_helpers():
    assert T.frame_of({"AXFrame": [1, 2, 3, 4]}) == [1.0, 2.0, 3.0, 4.0]
    assert T.frame_of({"AXPosition": [5, 6], "AXSize": [7, 8]}) == [5.0, 6.0, 7.0, 8.0]
    assert T.frame_of({"AXPosition": [5, 6]}) is None and T.frame_of({"AXFrame": "junk"}) is None
    assert T.overlaps([0, 0, 10, 10], [5, 5, 10, 10]) and not T.overlaps([0, 0, 10, 10], [10, 0, 5, 5])
    assert T.overlaps(None, [0, 0, 1, 1])          # unknown frame: not ruled out
    assert T.intersect([0, 0, 10, 10], [5, 5, 10, 10]) == [5, 5, 5, 5]
    assert T.scalar("x" * 500) == "x" * 200 and T.scalar(object()) is None and T.scalar(True) is True
    assert T.clean("  New \n Window ") == "New Window" and T.clean(None) == ""


def test_menu_walk_round_trips_the_fixture():
    bar = safari_menubar()
    tree, stats = walk_menu(FakeBackend(), to_ax(bar, T.MENU_ATTRS))
    titles = [n.get("title") for n in T.iter_nodes(tree) if n.get("role") == "AXMenuItem" and n.get("title")]
    want = [n.get("title") for n in T.iter_nodes(bar) if n.get("role") == "AXMenuItem" and n.get("title")]
    assert titles == want and "New Private Window" in titles
    assert stats["truncated"] is None and stats["failed"] == 1          # the one broken element
    item = next(n for n in T.iter_nodes(tree) if n.get("title") == "New Private Window")
    assert item["cmd_char"] == "N" and item["cmd_modifiers"] == 1 and item["enabled"] is True


def test_walk_stops_at_node_limit_and_keeps_shallow_levels():
    bar = to_ax(safari_menubar(), T.MENU_ATTRS)
    be = FakeBackend()
    tree, stats = walk_menu(be, bar, Limits(max_nodes=12))
    assert stats["truncated"] == "nodes" and stats["nodes"] == 12 and be.calls == 12
    assert stats["unread"] > 0
    tops = [c.get("title") for c in tree["children"]]
    assert tops == ["Apple", "Safari", "File", "Edit", "View", "History", "Window", "Help"]  # breadth first
    assert any(n.get("unread") for c in tree["children"] for n in c.get("children", []))
    assert list(T.iter_nodes({"unread": True})) == []


def test_walk_stops_at_time_budget():
    ticks = iter(range(1000))
    tree, stats = walk_menu(FakeBackend(), to_ax(safari_menubar(), T.MENU_ATTRS),
                            Limits(budget_s=5.0), clock=lambda: float(next(ticks)))
    assert stats["truncated"] == "time" and 1 <= stats["nodes"] < 10


def test_walk_survives_failing_elements_and_caps_children_and_depth():
    root = {"AXRole": "AXGroup", "AXChildren": [{"_boom": True}] + [{"AXRole": "AXButton", "AXTitle": f"b{i}"} for i in range(9)]}
    tree, stats = walk(FakeBackend(), root, attr_pairs=T.ELEMENT_ATTRS, limits=Limits(max_children=5))
    assert stats["failed"] == 1 and tree["children_dropped"] == 5 and len(tree["children"]) == 5
    assert [c.get("title") for c in tree["children"]] == [None, "b0", "b1", "b2", "b3"]
    deep = {"AXRole": "AXGroup", "AXChildren": [{"AXRole": "AXGroup", "AXChildren": [{"AXRole": "AXButton"}]}]}
    tree, stats = walk(FakeBackend(), deep, attr_pairs=T.ELEMENT_ATTRS, limits=Limits(max_depth=1))
    assert stats["depth_capped"] == 1 and "children" not in tree["children"][0]


def test_window_walk_prunes_and_flags():
    win = to_ax(safari_window(), T.ELEMENT_ATTRS)
    be = FakeBackend()
    tree, stats = walk_window(be, win)
    nodes = list(T.iter_nodes(tree))
    by_title = {n.get("title") or n.get("description"): n for n in nodes}
    assert tree["frame"] == [0, 25, 1440, 875]
    assert by_title["Compose"]["in_web"] is True and "in_web" not in by_title["Back"]
    assert by_title["Terms"]["offscreen"] is True                     # below the scroll area
    assert "children" not in by_title["Compose"]                      # labelled button: not opened
    older = next(n for n in nodes if n.get("role") == "AXButton" and n.get("children"))
    assert older["children"][0]["value"] == "Older"                   # unlabelled button: opened
    area = by_title["Message Body"]
    assert "children" not in area and area["value"].startswith("Hi Mum")
    assert stats["truncated"] is None and stats["nodes"] == be.calls


def test_window_children_prefers_visible_rows():
    raw = {"AXChildren": ["r1", "r2", "r3", "col"], "AXVisibleRows": ["r1", "r2"], "AXVisibleChildren": ["x"]}
    assert window_children({"role": "AXOutline"}, raw) == ["r1", "r2"]
    assert window_children({"role": "AXList"}, raw) == ["x"]
    assert window_children({"role": "AXGroup"}, raw) == ["r1", "r2", "r3", "col"]
    assert window_children({"role": "AXTable"}, {"AXChildren": ["a"], "AXVisibleRows": []}) == ["a"]


def test_window_visit_clips_to_scroll_area():
    state = {"clip": [0, 0, 100, 100], "in_web": False}
    node = {"role": "AXScrollArea"}
    go, child = window_visit(node, {"AXFrame": [0, 50, 100, 100]}, 1, state)
    assert go and child["clip"] == [0, 50, 100, 50]
    node = {"role": "AXButton", "title": "x"}
    go, _ = window_visit(node, {"AXPosition": [0, 500], "AXSize": [10, 10]}, 2, child)
    assert not go and node["offscreen"] is True and node["frame"] == [0, 500, 10, 10]
    node = {"role": "AXGroup"}                                         # zero size: unknown, keep going
    go, _ = window_visit(node, {"AXFrame": [0, 0, 0, 0]}, 2, child)
    assert go and "offscreen" not in node
    go, child = window_visit({"role": "AXWebArea"}, {}, 2, state)
    assert go and child["in_web"] is True
    assert window_visit({"role": "AXScrollBar"}, {}, 2, state)[0] is False
