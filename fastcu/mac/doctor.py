"""First thing to run on the Mac: checks every assumption the capture code makes.

  python -m fastcu.mac.doctor

Prints what pyobjc really returns for each kind of call (types and raw text), so that
if an assumption in ax.py is wrong on this machine it shows here, in one screen,
instead of as an empty capture. It prints the front app's name, roles, frames and
counts; it does not print window titles, labels or tab titles, and it writes no files.
"""
from __future__ import annotations

import os
import platform
import sys

from . import permissions as P
from . import tabs as tabs_mod
from . import tree as T
from .convert import menu_candidates, element_candidates
from .machine import _version
from .walk import Limits


def _show(label: str, value) -> None:
    print(f"  {label:34s} {value}")


def _raw(v) -> str:
    try:
        text = str(v)
    except Exception as e:
        text = f"<str() failed: {e}>"
    return f"{type(v).__name__}: {text[:110]!r}"


def main(argv=None) -> int:
    if sys.platform == "win32":
        from ..win.doctor import main as win_main
        return win_main(argv)
    print(f"fastcu.mac doctor  |  {platform.platform()}  |  python {platform.python_version()}")
    for dist in ("pyobjc-core", "pyobjc-framework-Cocoa", "pyobjc-framework-Quartz",
                 "pyobjc-framework-ApplicationServices", "rapidfuzz", "torch"):
        _show(dist, _version(dist) or "NOT INSTALLED")
    _show("launched from (best guess)", P.host_app() or "unknown")
    from .ax import MacReader, MacUnavailable, plain
    try:
        reader = MacReader()
    except MacUnavailable as e:
        print(f"PROBLEM: {e}")
        return 2
    ax, AS = reader.ax, reader.ax.AS
    problems: list[str] = []

    print("\n1. Accessibility permission")
    if not reader.trusted():
        reader.prompt_trust()
        print(P.accessibility_help())
        return P.EXIT_ACCESSIBILITY
    _show("AXIsProcessTrusted()", "True")

    print("\n2. Front app")
    front = reader.front()
    if not front:
        print("PROBLEM: no frontmost app found (AX focused application and NSWorkspace both failed)")
        return 1
    _show("front app", f"{front['name']} [{front['bundle_id']}] pid {front['pid']} via {front['via']}")
    _show("running apps", len(reader.running_apps()))
    app = ax.app_element(front["pid"])

    print("\n3. One attribute  (expect a pair: error code 0, then the value)")
    try:
        res = AS.AXUIElementCopyAttributeValue(app, "AXRole", None)
        _show("AXUIElementCopyAttributeValue", _raw(res))
        if not (isinstance(res, tuple) and len(res) == 2 and res[0] == 0):
            problems.append("single attribute call did not return (0, value)")
    except Exception as e:
        problems.append(f"single attribute call raised {type(e).__name__}: {e}")

    print("\n4. Several attributes in one call  (the third does not exist on purpose)")
    if ax.batch:
        try:
            res = AS.AXUIElementCopyMultipleAttributeValues(
                app, ["AXRole", "AXTitle", "AXNoSuchAttribute"], 0, None)
            _show("return value", _raw(res)[:60])
            err, values = res if isinstance(res, tuple) and len(res) == 2 else (res, None)
            for name, v in zip(("AXRole", "AXTitle", "AXNoSuchAttribute"), values or ()):
                _show(f"  {name}", f"{_raw(v)}  ->  {plain(v)!r}")
            if err != 0 or values is None or len(values) != 3:
                problems.append("batch call did not return (0, [3 values]); use --no-batch")
            elif plain(values[2]) is not None:
                problems.append("a missing attribute in a batch is not read as None; use --no-batch")
        except Exception as e:
            problems.append(f"batch call raised {type(e).__name__}: {e}; use --no-batch")
    else:
        _show("batch call", "not available in this pyobjc: single calls will be used (slower)")

    print("\n5. Focused window and its frame  (expect numbers after ->)")
    win = ax.attr_raw(app, "AXFocusedWindow")
    if win is None:
        win = ax.attr_raw(app, "AXMainWindow")
    if win is None:
        print(f"  no focused window (last AX error: {ax.last_error}); click a window and re-run")
    else:
        _show("window", _raw(win))
        got = {}
        for name in ("AXFrame", "AXPosition", "AXSize"):
            v = ax.attr_raw(win, name)
            got[name] = plain(v)
            _show(name, f"{_raw(v)}  ->  {got[name]!r}")
        if T.frame_of(got) is None:
            problems.append("could not read the window frame as numbers (see the raw text above)")

    print("\n6. Menu bar  (2 second walk)")
    tree, stats = reader.menu_tree(front["pid"], Limits(max_nodes=1500, budget_s=2.0))
    cands, extras, cstats = menu_candidates(tree, front["name"], front["bundle_id"])
    _show("nodes read / ms", f"{stats.get('nodes')} / {stats.get('ms')}"
          + (f"  (stopped by {stats['truncated']} limit)" if stats.get("truncated") else ""))
    _show("menus", ", ".join(cstats.get("tops") or []) or "none")
    _show("commands / with a shortcut", f"{len(cands)} / {sum(bool(c.detail) for c in cands)}")
    with_key = next((c for c in cands if c.detail and len(c.text) < 40), None)
    if with_key:
        ex = extras[with_key.id]
        _show("example shortcut", f"{with_key.text!r} -> {with_key.detail}   raw: "
              f"char={ex.get('cmd_char')!r} mods={ex.get('cmd_modifiers')} "
              f"key={ex.get('cmd_virtual_key')} glyph={ex.get('cmd_glyph')}")
    if not cands:
        problems.append(f"no menu commands read ({stats.get('error') or 'empty tree'})")
    elif not any(c.detail for c in cands):
        problems.append("menu commands were read but none has a shortcut: shortcut attributes "
                        "are not coming through")

    print("\n7. On-screen elements  (2 second walk)")
    info, stats = reader.window(front["pid"], Limits(max_nodes=1500, budget_s=2.0))
    cands, _, cstats = element_candidates((info or {}).get("tree"), front["name"])
    _show("nodes read / ms", f"{stats.get('nodes')} / {stats.get('ms')}"
          + (f"  (stopped by {stats['truncated']} limit)" if stats.get("truncated") else ""))
    _show("elements by role", cstats.get("by_role") or "none")
    _show("with a frame", f"{sum(1 for n in T.iter_nodes((info or {}).get('tree') or {}) if n.get('frame'))} nodes")
    if stats.get("error"):
        _show("note", stats["error"])

    print("\n8. Browser tabs through osascript")
    if not os.path.exists(tabs_mod.OSASCRIPT):
        problems.append(f"{tabs_mod.OSASCRIPT} not found")
    browsers = tabs_mod.running_browsers(reader.running_apps())
    if not browsers:
        _show("browsers running", "none of Safari, Google Chrome, Arc: nothing to check")
    for b in browsers:
        tabs, problem = tabs_mod.fetch_tabs(b, timeout=20.0)
        if problem and problem["kind"] in ("automation_denied", "timeout"):
            print(P.automation_help(b, timed_out=problem["kind"] == "timeout"))
            problems.append(f"Automation permission for {b}")
        elif problem:
            _show(b, f"{problem['kind']}: {problem['message'][:90]}")
            problems.append(f"tab script failed for {b}")
        else:
            _show(b, f"{len(tabs)} tabs, {sum(bool(t['url']) for t in tabs)} with a URL")

    print("\nAX errors seen:", ax.error_summary() or "none",
          f"| calls: {ax.calls} | batch in use: {ax.batch and ax.batch_failures < 3}")
    if problems:
        print("\nPROBLEMS:\n  - " + "\n  - ".join(problems))
        return 1
    print("\nAll checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
