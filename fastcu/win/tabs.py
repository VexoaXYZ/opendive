"""Browser tabs on Windows through UI Automation (no AppleScript or permissions needed).

Reads TabItem controls from running Chromium (Chrome, Edge, Brave, Arc, Vivaldi, Opera) and Firefox windows.
Returns the same [{"browser", "window", "index", "title", "url", "active"}] list as fastcu.mac.tabs.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import sys

from .uia import (
    UIA_CONTROL_TYPE_PROP,
    UIA_SELECTION_ITEM_PATTERN,
    UIA_VALUE_PATTERN,
    _is_regular_window,
    _load_uia,
    _window_pid,
)

# Browser display name -> executable stems (lowercase, without .exe)
WIN_BROWSERS: dict[str, tuple[str, ...]] = {
    "Google Chrome": ("chrome",),
    "Microsoft Edge": ("msedge",),
    "Brave": ("brave",),
    "Arc": ("arc",),
    "Firefox": ("firefox",),
    "Vivaldi": ("vivaldi",),
    "Opera": ("opera",),
}


def running_browsers_win(running: list[dict]) -> list[tuple[str, list[int]]]:
    """Supported browsers among running apps -> [(browser_name, [pids])]."""
    by_bid: dict[str, list[int]] = {}
    by_name: dict[str, list[int]] = {}
    for r in running:
        pid = r.get("pid")
        if not pid:
            continue
        bid = (r.get("bundle_id") or "").casefold()
        nm = (r.get("name") or "").casefold()
        if bid:
            by_bid.setdefault(bid, []).append(int(pid))
        if nm:
            by_name.setdefault(nm, []).append(int(pid))
    out = []
    for browser, stems in WIN_BROWSERS.items():
        pids: list[int] = []
        for s in stems:
            pids.extend(by_bid.get(s, ()))
        if not pids:
            pids.extend(by_name.get(browser.casefold(), ()))
        if pids:
            out.append((browser, list(dict.fromkeys(pids))))
    return out


def _windows_for_pids(pids: set[int]) -> list[int]:
    if sys.platform != "win32":
        return []
    u32 = ctypes.windll.user32
    out: list[int] = []
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, _):
        if _is_regular_window(hwnd) and _window_pid(hwnd) in pids:
            out.append(int(hwnd))
        return True

    u32.EnumWindows(WNDENUMPROC(cb), 0)
    return out


def _address_bar_url(uia, mod, win_el) -> str:
    """Active tab URL from the browser's Edit control (address bar), or ''."""
    try:
        cond = uia.CreatePropertyCondition(UIA_CONTROL_TYPE_PROP, 50004)  # Edit
        edits = win_el.FindAll(4, cond)  # TreeScope_Descendants
        if not edits:
            return ""
        for i in range(min(edits.Length, 12)):
            ed = edits.GetElement(i)
            name = str(ed.CurrentName or "").casefold()
            if any(k in name for k in ("address", "search", "url", "location")):
                pat = ed.GetCurrentPattern(UIA_VALUE_PATTERN)
                if pat:
                    val = str(pat.QueryInterface(mod.IUIAutomationValuePattern).CurrentValue or "").strip()
                    if val and ("." in val or "://" in val):
                        return val if "://" in val else "https://" + val
    except Exception:
        pass
    return ""


def fetch_tabs_win(browser: str, pids: list[int]) -> tuple[list[dict], dict | None]:
    if sys.platform != "win32":
        return [], None
    try:
        uia, mod = _load_uia()
    except Exception as e:
        return [], {"browser": browser, "kind": "error", "message": str(e)}
    hwnds = _windows_for_pids(set(pids))
    tabs: list[dict] = []
    tab_cond = uia.CreatePropertyCondition(UIA_CONTROL_TYPE_PROP, 50019)  # TabItem
    for w_idx, hwnd in enumerate(hwnds, 1):
        try:
            win_el = uia.ElementFromHandle(hwnd)
            if not win_el:
                continue
            items = win_el.FindAll(4, tab_cond)  # TreeScope_Descendants
            if not items or items.Length == 0:
                continue
            active_url = _address_bar_url(uia, mod, win_el)
            for t_idx in range(min(items.Length, 100)):
                ti = items.GetElement(t_idx)
                title = str(ti.CurrentName or "").strip()
                if not title:
                    continue
                active = False
                try:
                    pat = ti.GetCurrentPattern(UIA_SELECTION_ITEM_PATTERN)
                    if pat:
                        active = bool(pat.QueryInterface(mod.IUIAutomationSelectionItemPattern).CurrentIsSelected)
                except Exception:
                    pass
                tabs.append({
                    "browser": browser,
                    "window": w_idx,
                    "index": t_idx + 1,
                    "title": title,
                    "url": active_url if active else "",
                    "active": active,
                    "hwnd": hwnd,
                })
        except Exception:
            continue
    return tabs, None


def fetch_all_tabs_win(running: list[dict], timeout: float = 20.0) -> tuple[list[dict], list[dict]]:
    tabs, problems = [], []
    for browser, pids in running_browsers_win(running):
        got, prob = fetch_tabs_win(browser, pids)
        tabs.extend(got)
        if prob:
            problems.append(prob)
    return tabs, problems


def switch_tab_win(reader, browser: str, window: int, index: int, title: str = "") -> bool:
    """Bring browser window to front and select the tab at (window, index) via UIA."""
    if sys.platform != "win32":
        return False
    running = reader.running_apps()
    matches = [pids for b, pids in running_browsers_win(running) if b.casefold() == browser.casefold()]
    if not matches:
        return False
    hwnds = _windows_for_pids(set(matches[0]))
    if not hwnds or not (1 <= int(window) <= len(hwnds)):
        return False
    hwnd = hwnds[int(window) - 1]
    reader._focus_hwnd(hwnd)
    try:
        uia, mod = _load_uia()
        win_el = uia.ElementFromHandle(hwnd)
        tab_cond = uia.CreatePropertyCondition(UIA_CONTROL_TYPE_PROP, 50019)
        items = win_el.FindAll(4, tab_cond)
        if not items or items.Length == 0:
            return False
        target = None
        if 1 <= int(index) <= items.Length:
            cand = items.GetElement(int(index) - 1)
            if not title or title.casefold() in str(cand.CurrentName or "").casefold():
                target = cand
        if target is None and title:
            for i in range(items.Length):
                cand = items.GetElement(i)
                if title.casefold() in str(cand.CurrentName or "").casefold():
                    target = cand
                    break
        if target is None:
            return False
        pat = target.GetCurrentPattern(UIA_SELECTION_ITEM_PATTERN)
        if pat:
            pat.QueryInterface(mod.IUIAutomationSelectionItemPattern).Select()
            return True
    except Exception:
        return False
    return False
