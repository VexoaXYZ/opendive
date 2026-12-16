"""Bounded breadth-first walk over an accessibility tree.

Pure Python: it talks to a `backend` that has one method,

    backend.attrs(element, names) -> {name: plain value or None}

where child attributes come back as lists of opaque element handles. On the Mac
the backend is `ax.AXBackend`; tests use a fake one over plain dicts.

The walk is breadth-first so that when the node limit or the time budget is hit,
what is lost is the deepest part of the tree, not a whole branch. One failing
element never stops the walk: its node is kept with whatever was read.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, asdict
import time

from . import tree as T


@dataclass
class Limits:
    max_nodes: int = 3000
    budget_s: float = 4.0
    max_depth: int = 60
    max_children: int = 400     # per node; a table can report tens of thousands of rows


# Roles whose children are noise for our purpose (scroll bar parts, text runs, open menus).
NO_DESCEND = {"AXScrollBar", "AXStaticText", "AXTextField", "AXTextArea", "AXImage",
              "AXPopUpButton", "AXMenuButton", "AXSlider", "AXValueIndicator", "AXMenu",
              "AXColumn", "AXComboBox", "AXIncrementor", "AXProgressIndicator",
              "AXBusyIndicator", "AXRuler", "AXSplitter", "AXGrowArea"}
# Controls that normally carry their own label; children are read only when they do not.
LABEL_BEARING = {"AXButton", "AXLink", "AXCheckBox", "AXRadioButton", "AXDisclosureTriangle"}
# Containers that clip what is visible inside them.
CLIP_ROLES = {"AXWindow", "AXScrollArea", "AXSheet", "AXDrawer", "AXPopover"}
ROW_PARENTS = {"AXTable", "AXOutline"}
VISIBLE_CHILD_PARENTS = {"AXTable", "AXOutline", "AXList", "AXBrowser", "AXGrid"}


def walk(backend, root, *, attr_pairs, extra_names=(T.CHILDREN,), limits: Limits | None = None,
         visit=None, children_of=None, state=None, clock=time.perf_counter, keep_handles: bool = False):
    """Read the tree under `root`. Returns (tree, stats).

    keep_handles: also keep each node's element handle under T.HANDLE (fastcu.live acts on it).
    Off by default: a tree with handles is not JSON (capture never sets it).

    visit(node, raw, depth, state) -> (descend, child_state)   may add keys to node
    children_of(node, raw) -> list of element handles
    """
    limits = limits or Limits()
    names = [a for a, _ in attr_pairs] + [n for n in extra_names]
    t0 = clock()
    tree: dict = {}
    queue = deque([(root, tree, 0, state)])
    nodes = failed = depth_capped = children_dropped = 0
    deepest = 0
    truncated = None
    while queue:
        if nodes >= limits.max_nodes:
            truncated = "nodes"
            break
        if clock() - t0 > limits.budget_s:
            truncated = "time"
            break
        el, node, depth, st = queue.popleft()
        node.pop("unread", None)
        if keep_handles:
            node[T.HANDLE] = el
        try:
            raw = backend.attrs(el, names) or {}
        except Exception:               # one bad element must never abort a capture
            raw = {}
            failed += 1
        nodes += 1
        deepest = max(deepest, depth)
        for attr, key in attr_pairs:
            v = T.scalar(raw.get(attr))
            if v is not None and v != "":
                node[key] = v
        descend, child_state = (True, st)
        if visit is not None:
            try:
                descend, child_state = visit(node, raw, depth, st)
            except Exception:
                failed += 1
        if not descend:
            continue
        try:
            kids = children_of(node, raw) if children_of else raw.get(T.CHILDREN)
        except Exception:
            kids, failed = None, failed + 1
        if not isinstance(kids, (list, tuple)) or not kids:
            continue
        if depth + 1 > limits.max_depth:
            depth_capped += 1
            continue
        if len(kids) > limits.max_children:
            node["children_dropped"] = len(kids) - limits.max_children
            children_dropped += node["children_dropped"]
            kids = kids[: limits.max_children]
        node["children"] = []
        for k in kids:
            child: dict = {"unread": True}
            node["children"].append(child)
            queue.append((k, child, depth + 1, child_state))
    unread = len(queue)                 # still queued: never read, flagged "unread"
    stats = {"nodes": nodes, "unread": unread, "truncated": truncated, "deepest": deepest,
             "failed": failed, "depth_capped": depth_capped, "children_dropped": children_dropped,
             "ms": round((clock() - t0) * 1000, 1), "limits": asdict(limits)}
    return tree, stats


def walk_menu(backend, menubar, limits: Limits | None = None, clock=time.perf_counter, keep_handles: bool = False):
    return walk(backend, menubar, attr_pairs=T.MENU_ATTRS, limits=limits, clock=clock, keep_handles=keep_handles)


def window_visit(node: dict, raw: dict, depth: int, state):
    """Decide whether to read below a window node; record frame, in_web, offscreen."""
    state = state or {}
    clip, in_web = state.get("clip"), bool(state.get("in_web"))
    frame = T.frame_of(raw)
    if frame:
        node["frame"] = [round(x, 1) for x in frame]
    if in_web:
        node["in_web"] = True
    role = node.get("role", "")
    if depth > 0 and T.has_area(frame) and clip and not T.overlaps(frame, clip):
        node["offscreen"] = True
        return False, state
    new_clip = T.intersect(clip, frame) if role in CLIP_ROLES and T.has_area(frame) else clip
    new_web = in_web or role == "AXWebArea"
    child_state = {"clip": new_clip, "in_web": new_web}
    if role in NO_DESCEND:
        return False, child_state
    if role in LABEL_BEARING and (T.clean(node.get("title")) or T.clean(node.get("description"))):
        return False, child_state
    return True, child_state


def window_children(node: dict, raw: dict):
    """Prefer the visible rows of a table and the visible children of a list."""
    role = node.get("role", "")
    if role in ROW_PARENTS and raw.get("AXVisibleRows"):
        return raw["AXVisibleRows"]
    if role in VISIBLE_CHILD_PARENTS and raw.get("AXVisibleChildren"):
        return raw["AXVisibleChildren"]
    return raw.get(T.CHILDREN)


def walk_window(backend, window, limits: Limits | None = None, clock=time.perf_counter, keep_handles: bool = False):
    limits = limits or Limits(max_nodes=2500, budget_s=3.0)
    return walk(backend, window, attr_pairs=T.ELEMENT_ATTRS, extra_names=T.ELEMENT_EXTRA,
                limits=limits, visit=window_visit, children_of=window_children,
                state={"clip": None, "in_web": False}, clock=clock, keep_handles=keep_handles)
