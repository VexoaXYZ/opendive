"""Neutral trees and plain lists in, schema Candidates out. Pure Python.

Every function returns (candidates, extras, stats):

  candidates  list[Candidate] with the schema's fixed fields only
  extras      {candidate id: dict} for the sidecar file (frame, enabled, AX role,
              bundle id, url, raw shortcut fields and so on)
  stats       counts of what was skipped and why

Ids are stable and unique inside one context:

  app:<Name>   sys:<slug>   tab:<n>   el:<slug>-<n>
  menu:<app slug>.<menu path slugs>      e.g. menu:safari.file.new_window
  menu:apple.<slug>                      items of the Apple menu, the same in every app
"""
from __future__ import annotations

import json
import os
import re
from urllib.parse import urlsplit

from ..schema import Candidate, Context, SPECIALS
from . import tree as T
from .shortcuts import decode_shortcut

# ------------------------------------------------------------------ tiers

# Small on purpose: words that clearly mean "cannot be taken back".
FINAL_WORDS = ("send", "delete", "erase", "empty trash", "pay", "post", "publish",
               "end meeting", "purchase", "place order")
_FINAL_RE = re.compile(r"(?<![A-Za-z])(?:" + "|".join(re.escape(w).replace(r"\ ", r"\s+")
                                                      for w in FINAL_WORDS) + r")(?![A-Za-z])",
                       re.IGNORECASE)


def default_tier(kind: str, label: str) -> str:
    """look for apps and tabs; final when the label has an irreversible word; else change."""
    if kind in ("app", "tab"):
        return "look"
    return "final" if _FINAL_RE.search(label or "") else "change"


# ------------------------------------------------------------------ ids

def slug(text: str, max_len: int = 48) -> str:
    """Lower-case, letters and digits kept (any script), everything else one underscore."""
    s = re.sub(r"[^\w]+", "_", (text or "").lower(), flags=re.UNICODE).strip("_")
    return s[:max_len].rstrip("_")


class Ids:
    """Hands out ids that are unique inside one context."""

    def __init__(self, taken=()):
        self.used = set(taken) | set(SPECIALS)
        self._n: dict[str, int] = {}

    def unique(self, base: str) -> str:
        """`base` itself when free, else base-2, base-3 ..."""
        cid, n = base, 1
        while cid in self.used:
            n += 1
            cid = f"{base}-{n}"
        self.used.add(cid)
        return cid

    def numbered(self, base: str) -> str:
        """Always numbered: base-1, base-2 ..."""
        while True:
            self._n[base] = self._n.get(base, 0) + 1
            cid = f"{base}-{self._n[base]}"
            if cid not in self.used:
                self.used.add(cid)
                return cid


# ------------------------------------------------------------------ apps

def app_candidates(installed: list[dict], running: list[dict] = (), ids: Ids | None = None):
    """Installed apps plus regular running apps that the scan did not find.

    installed: [{"name", "path", "bundle_id", "root"}]   (apps.scan_apps)
    running:   [{"name", "bundle_id", "pid", "regular", "path"}]
    """
    ids = ids or Ids()
    run_names = {r.get("name", "").casefold() for r in running if r.get("name")}
    run_bundles = {r.get("bundle_id") for r in running if r.get("bundle_id")}
    cands, extras = [], {}
    seen_names: set[str] = set()
    seen_bundles: set[str] = set()
    stats = {"installed": 0, "running_only": 0, "duplicates": 0}

    def add(name, bundle_id, path, root, is_running, source):
        key = name.casefold()
        if not name or key in seen_names or (bundle_id and bundle_id in seen_bundles):
            stats["duplicates"] += 1
            return
        seen_names.add(key)
        if bundle_id:
            seen_bundles.add(bundle_id)
        cid = ids.unique(f"app:{name}")
        cands.append(Candidate(id=cid, kind="app", text=name, tier=default_tier("app", name)))
        extras[cid] = {"bundle_id": bundle_id or "", "path": path or "", "root": root or "",
                       "running": bool(is_running), "source": source}
        stats["installed" if source == "scan" else "running_only"] += 1

    for a in installed:
        name = T.clean(a.get("name"))
        b = a.get("bundle_id") or ""
        add(name, b, a.get("path"), a.get("root"),
            name.casefold() in run_names or (b and b in run_bundles), "scan")
    for r in running:
        if r.get("regular", True):
            add(T.clean(r.get("name")), r.get("bundle_id") or "", r.get("path"), "", True, "running")
    return cands, extras, stats


# ------------------------------------------------------------------ system actions

SYSTEM_ACTIONS_FILE = os.path.join(os.path.dirname(__file__), "system_actions.json")


def load_system_actions(path: str = SYSTEM_ACTIONS_FILE) -> list[dict]:
    with open(path) as f:
        return json.load(f)["actions"]


def system_candidates(actions: list[dict] | None = None, ids: Ids | None = None):
    ids = ids or Ids()
    actions = load_system_actions() if actions is None else actions
    cands, extras = [], {}
    for a in actions:
        cid = ids.unique(f"sys:{a['slug']}")
        cands.append(Candidate(id=cid, kind="system", text=a["text"], detail=a.get("detail", ""),
                               tier=a.get("tier", "change")))
        extras[cid] = {"source": "system_actions.json"}
    return cands, extras, {"actions": len(cands)}


# ------------------------------------------------------------------ tabs

def url_host(url: str) -> str:
    """Host of a web address; "" for anything that is not http(s) (file:, about:, chrome:)."""
    try:
        parts = urlsplit(url or "")
        return (parts.hostname or "").lower() if parts.scheme in ("http", "https") else ""
    except ValueError:
        return ""


def tab_candidates(tabs: list[dict], ids: Ids | None = None):
    """tabs: [{"browser", "window", "index", "title", "url", "active"}] (tabs.fetch_tabs)."""
    ids = ids or Ids()
    cands, extras = [], {}
    for n, t in enumerate(tabs, 1):
        url = t.get("url") or ""
        host = url_host(url)
        title = T.clean(t.get("title")) or host or "Untitled tab"
        if len(title) > 120:
            title = title[:119] + "…"
        cid = ids.unique(f"tab:{n}")
        cands.append(Candidate(id=cid, kind="tab", text=title, app=t.get("browser", ""),
                               detail=host, tier=default_tier("tab", title)))
        extras[cid] = {"url": url, "browser": t.get("browser", ""), "window": t.get("window"),
                       "index": t.get("index"), "active": bool(t.get("active"))}
    return cands, extras, {"tabs": len(cands)}


# ------------------------------------------------------------------ menu bar

MENU_ITEM_ROLES = {"AXMenuItem", "AXMenuBarItem"}


def _submenu(item: dict):
    """The items below a menu item: None when it has no submenu, [] when the submenu is empty."""
    kids = [k for k in (item.get("children") or ()) if isinstance(k, dict) and not k.get("unread")]
    menus = [k for k in kids if k.get("role") == "AXMenu"]
    if menus:
        out = []
        for m in menus:
            out.extend(k for k in (m.get("children") or ()) if isinstance(k, dict))
        return out
    direct = [k for k in kids if k.get("role") in MENU_ITEM_ROLES]
    return direct or None


def menu_candidates(menubar: dict | None, app_name: str, bundle_id: str = "",
                    keep_disabled: bool = False, ids: Ids | None = None):
    """Leaf commands of the menu bar as "File > New Window".

    Skipped: separators, submenu headings (not commands themselves), the Apple
    menu's submenus (Recent Items: private and not a command list), and disabled
    items unless keep_disabled.
    """
    ids = ids or Ids()
    app_slug = slug(app_name) or "app"
    cands: list[Candidate] = []
    extras: dict[str, dict] = {}
    stats = {"items": 0, "separators": 0, "disabled_skipped": 0, "submenus": 0,
             "recent_items_skipped": 0, "unpopulated_submenus": [], "unread": 0, "tops": []}
    if not isinstance(menubar, dict):
        return cands, extras, stats

    def walk(items, path, slugs, apple):
        emitted = []            # (candidate id, section)
        section = 0
        for it in items:
            if it.get("unread"):
                stats["unread"] += 1
                continue
            if it.get("role") not in MENU_ITEM_ROLES:
                continue
            title = T.clean(it.get("title"))
            if not title:
                stats["separators"] += 1
                section += 1
                continue
            enabled = it.get("enabled") is not False
            sub = _submenu(it)
            here, here_slugs = path + [title], slugs + [slug(title) or "item"]
            if sub is not None:
                if apple:
                    stats["recent_items_skipped"] += len(sub)
                    continue
                if not sub:
                    stats["unpopulated_submenus"].append(" > ".join(here))
                    continue
                if not enabled and not keep_disabled:
                    stats["disabled_skipped"] += 1
                    continue
                stats["submenus"] += 1
                walk(sub, here, here_slugs, apple)
                continue
            if not enabled and not keep_disabled:
                stats["disabled_skipped"] += 1
                continue
            shortcut = decode_shortcut(it.get("cmd_char"), it.get("cmd_modifiers"),
                                       it.get("cmd_virtual_key"), it.get("cmd_glyph"))
            base = "menu:" + ".".join((["apple"] + here_slugs[1:]) if apple
                                      else ([app_slug] + here_slugs))
            cid = ids.unique(base)
            cands.append(Candidate(id=cid, kind="menu", text=" > ".join(here),
                                   app="" if apple else app_name, detail=shortcut,
                                   tier=default_tier("menu", title)))
            ex = {"enabled": enabled, "ax_role": it.get("role"), "path": here,
                  "bundle_id": "" if apple else bundle_id, "section": section}
            for k in ("cmd_char", "cmd_modifiers", "cmd_virtual_key", "cmd_glyph", "mark_char"):
                if it.get(k) not in (None, ""):
                    ex[k] = it[k]
            if it.get("mark_char"):
                ex["checked"] = True
            if T.HANDLE in it:                    # live runtime only (walk keep_handles)
                ex[T.HANDLE] = it[T.HANDLE]
            extras[cid] = ex
            emitted.append((cid, section))
            stats["items"] += 1
        # The last separator-delimited group of a menu is where AppKit lists open
        # windows (Window menu) and documents; share_safe uses this flag.
        if emitted:
            last = max(s for _, s in emitted)
            for cid, s in emitted:
                extras[cid]["last_section"] = bool(last > 0 and s == last)

    tops = [k for k in (menubar.get("children") or ()) if isinstance(k, dict)]
    for i, top in enumerate(tops):
        if top.get("unread") or top.get("role") not in MENU_ITEM_ROLES:
            continue
        title = T.clean(top.get("title")) or ("Apple" if i == 0 else f"Menu {i + 1}")
        if top.get("enabled") is False and not keep_disabled:
            stats["disabled_skipped"] += 1
            continue
        stats["tops"].append(title)
        walk(_submenu(top) or [], [title], [slug(title) or f"menu_{i + 1}"], apple=(i == 0))
    return cands, extras, stats


# ------------------------------------------------------------------ on-screen elements

ROLE_NAMES = {
    "AXButton": "button", "AXLink": "link", "AXTextField": "text field",
    "AXTextArea": "text area", "AXSearchField": "search field", "AXComboBox": "combo box",
    "AXCheckBox": "checkbox", "AXRadioButton": "radio button", "AXMenuButton": "menu button",
    "AXPopUpButton": "pop-up button", "AXRow": "row", "AXDisclosureTriangle": "disclosure triangle",
    "AXSlider": "slider", "AXSwitch": "switch", "AXToggle": "toggle", "AXTab": "tab",
}
SUBROLE_NAMES = {"AXSearchField": "search field", "AXSecureTextField": "password field",
                 "AXTabButton": "tab", "AXSwitch": "switch", "AXToggle": "toggle"}
TEXT_ROLES = {"text field", "text area", "search field", "combo box", "password field"}
WINDOW_BUTTONS = {"AXCloseButton": "Close window", "AXMinimizeButton": "Minimize window",
                  "AXZoomButton": "Zoom window", "AXFullScreenButton": "Full screen",
                  "AXToolbarButton": "Show or hide toolbar"}
MAX_LABEL = 80
_NUMERIC = re.compile(r"^\s*-?\d+(?:[.,]\d+)?\s*%?\s*$")


def role_name(node: dict, parent_role: str = "") -> str | None:
    """Human role of an actionable node, None when the node is not a candidate."""
    role = node.get("role") or ""
    base = ROLE_NAMES.get(role)
    if base is None:
        return None
    sub = node.get("subrole") or ""
    if sub in SUBROLE_NAMES:
        return SUBROLE_NAMES[sub]
    if role == "AXRadioButton" and parent_role == "AXTabGroup":
        return "tab"
    return base


def descendant_text(node: dict, max_depth: int = 4) -> str:
    """First readable text below a node (a row's title, an unlabeled button's caption)."""
    stack = [(c, 1) for c in reversed(node.get("children") or ())]
    while stack:
        n, d = stack.pop()
        if not isinstance(n, dict) or n.get("unread"):
            continue
        role = n.get("role")
        if role in ("AXStaticText", "AXTextField", "AXHeading", "AXCell", "AXLink", "AXButton"):
            for key in (("value", "title", "description") if role in ("AXStaticText", "AXTextField")
                        else ("title", "description")):
                v = n.get(key)
                if isinstance(v, str) and T.clean(v):
                    return T.clean(v)
        if d < max_depth:
            stack.extend((c, d + 1) for c in reversed(n.get("children") or ()))
    return ""


def element_label(node: dict, role: str) -> tuple[str, str]:
    """(label, where it came from). Order: title, description, help, [placeholder], value."""
    order = [("title", node.get("title")), ("description", node.get("description")),
             ("help", node.get("help"))]
    if role in TEXT_ROLES:
        order.append(("placeholder", node.get("placeholder")))
    if role != "password field":
        order.append(("value", node.get("value")))
    for source, v in order:
        if isinstance(v, str) and T.clean(v):
            if source == "value" and _NUMERIC.match(v):
                continue                          # "1", "50%": a state, not a label
            return T.clean(v), source
    sub = node.get("subrole") or ""
    if sub in WINDOW_BUTTONS:
        return WINDOW_BUTTONS[sub], "subrole"
    text = descendant_text(node)
    if text:
        return text, ("row_text" if role == "row" else "child_text")
    if role in TEXT_ROLES:
        return role, "role"                       # an unlabeled field is still a target
    return "", ""


def _priority(role: str, in_web: bool) -> int:
    """Lower is kept first when the cap bites: app chrome, then web controls, then links/rows."""
    if role in ("link", "row"):
        return 2
    return 1 if in_web else 0


def element_candidates(window: dict | None, app_name: str, max_elements: int = 150,
                       keep_disabled: bool = False, ids: Ids | None = None):
    """Visible actionable elements of the focused window."""
    ids = ids or Ids()
    stats = {"found": 0, "kept": 0, "duplicates": 0, "unlabeled": 0, "disabled_skipped": 0,
             "offscreen": 0, "dropped_by_cap": 0, "by_role": {}}
    if not isinstance(window, dict):
        return [], {}, stats
    win_frame = window.get("frame")
    found: list[dict] = []
    index: dict[tuple[str, str], dict] = {}

    # (node, parent role, inside a row)
    stack = [(window, "", False)]
    while stack:
        node, parent_role, in_row = stack.pop()
        if not isinstance(node, dict) or node.get("unread"):
            continue
        role = role_name(node, parent_role)
        frame = node.get("frame")
        visible = not node.get("offscreen")
        if visible and frame is not None:
            visible = T.has_area(frame) and T.overlaps(frame, win_frame)
        if role is not None and node is not window and not (in_row and role in TEXT_ROLES):
            if not visible:
                stats["offscreen"] += 1
            elif node.get("enabled") is False and not keep_disabled:
                stats["disabled_skipped"] += 1
            else:
                label, source = element_label(node, role)
                if not label:
                    stats["unlabeled"] += 1
                else:
                    stats["found"] += 1
                    truncated = len(label) > MAX_LABEL
                    if truncated:
                        label = label[: MAX_LABEL - 1].rstrip() + "…"
                    key = (role, label.casefold())
                    if key in index:
                        index[key]["duplicates"] += 1
                        stats["duplicates"] += 1
                    else:
                        rec = {"label": label, "role": role, "source": source, "node": node,
                               "duplicates": 0, "truncated": truncated, "order": len(found),
                               "in_web": bool(node.get("in_web"))}
                        index[key] = rec
                        found.append(rec)
        if node.get("offscreen"):
            continue
        r = node.get("role") or ""
        for c in reversed(node.get("children") or ()):
            stack.append((c, r, in_row or r == "AXRow"))

    if len(found) > max_elements:
        stats["dropped_by_cap"] = len(found) - max_elements
        keep = sorted(found, key=lambda e: (_priority(e["role"], e["in_web"]), e["order"]))
        found = sorted(keep[:max_elements], key=lambda e: e["order"])

    cands, extras = [], {}
    for e in found:
        node = e["node"]
        cid = ids.numbered("el:" + (slug(e["label"], 40) or slug(e["role"]) or "item"))
        cands.append(Candidate(id=cid, kind="element", text=e["label"], app=app_name,
                               detail=e["role"], tier=default_tier("element", e["label"])))
        ex = {"role": e["role"], "ax_role": node.get("role"), "label_source": e["source"],
              "enabled": node.get("enabled") is not False, "in_web": e["in_web"],
              "frame": node.get("frame"), "duplicates": e["duplicates"]}
        if node.get("subrole"):
            ex["subrole"] = node["subrole"]
        if e["truncated"]:
            ex["label_truncated"] = True
        if node.get("focused"):
            ex["focused"] = True
        if e["role"] == "link" and isinstance(node.get("url"), str):
            ex["url"] = node["url"]
        v = node.get("value")
        if e["role"] not in TEXT_ROLES and isinstance(v, (bool, int, float)):
            ex["state"] = v
        if T.HANDLE in node:                      # live runtime only (walk keep_handles)
            ex[T.HANDLE] = node[T.HANDLE]
        extras[cid] = ex
        stats["by_role"][e["role"]] = stats["by_role"].get(e["role"], 0) + 1
    stats["kept"] = len(cands)
    return cands, extras, stats


# ------------------------------------------------------------------ focus and context

_FOCUS_ROLES = {"AXWebArea": "web page", "AXTable": "table", "AXOutline": "list", "AXList": "list",
                "AXStaticText": "text", "AXScrollArea": "scroll area", "AXWindow": "window",
                "AXGroup": "group"}


def plain_role(ax_role: str, subrole: str = "") -> str:
    """"AXStaticText" -> "static text"; known roles get their usual name."""
    if subrole in SUBROLE_NAMES:
        return SUBROLE_NAMES[subrole]
    if ax_role in ROLE_NAMES:
        return ROLE_NAMES[ax_role]
    if ax_role in _FOCUS_ROLES:
        return _FOCUS_ROLES[ax_role]
    name = ax_role[2:] if ax_role.startswith("AX") else ax_role
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name).lower()


def focused_summary(node: dict | None) -> tuple[str, dict]:
    """("search field: Search", info for the sidecar). Never uses the element's value."""
    if not isinstance(node, dict) or not node.get("role"):
        return "", {}
    role = plain_role(node["role"], node.get("subrole") or "")
    label = ""
    for key in ("title", "description", "placeholder"):
        if T.clean(node.get(key)):
            label = T.clean(node.get(key))[:MAX_LABEL]
            break
    info = {"role": role, "ax_role": node["role"], "label": label}
    if node.get("subrole"):
        info["subrole"] = node["subrole"]
    return (f"{role}: {label}" if label else role), info


KIND_ORDER = ("menu", "element", "tab", "app", "system")


def build_context(context_id: str, front_app: str, window_title: str, focused: str,
                  groups: list[tuple[list[Candidate], dict]], notes: str = "") -> tuple[Context, dict]:
    """Join candidate groups into one Context plus the per-candidate sidecar dict."""
    cands: list[Candidate] = []
    extras: dict[str, dict] = {}
    seen: set[str] = set()
    for group, ex in groups:
        for c in group:
            if c.id in seen:
                raise ValueError(f"duplicate candidate id {c.id}; build all groups with one Ids()")
            seen.add(c.id)
            cands.append(c)
            extras[c.id] = dict(ex.get(c.id) or {})
    ctx = Context(id=context_id, front_app=front_app, window_title=window_title, focused=focused,
                  candidates=cands, source="mac_capture", notes=notes)
    return ctx, extras


def counts_by_kind(candidates) -> dict[str, int]:
    out: dict[str, int] = {}
    for c in candidates:
        out[c.kind] = out.get(c.kind, 0) + 1
    return out
