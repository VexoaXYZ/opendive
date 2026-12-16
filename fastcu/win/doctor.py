"""First thing to run on Windows: checks every assumption the capture and live layers make.

  python -m fastcu.win.doctor

Prints Windows dependencies, CUDA availability, foreground app, UI Automation tree walk,
installed apps scan, browser tabs, screenshot capability, and audio devices. Writes no files.
"""
from __future__ import annotations

import platform
import sys

from ..mac import tree as T
from ..mac.convert import element_candidates, menu_candidates
from ..mac.machine import _version, torch_facts
from ..mac.walk import Limits
from .apps import scan_apps_win
from .tabs import fetch_tabs_win, running_browsers_win


def _show(label: str, value) -> None:
    print(f"  {label:34s} {value}")


def main(argv=None) -> int:
    print(f"fastcu.win doctor  |  {platform.platform()}  |  python {platform.python_version()}")
    for dist in ("comtypes", "Pillow", "PySide6", "rapidfuzz", "torch", "transformers", "sounddevice", "soundfile"):
        _show(dist, _version(dist) or "NOT INSTALLED")
    tf = torch_facts()
    if tf.get("torch"):
        _show("CUDA available", "yes" if tf.get("cuda_available") else "no (CPU only)")

    from .uia import WinReader, WinUnavailable
    try:
        reader = WinReader()
    except WinUnavailable as e:
        print(f"PROBLEM: {e}")
        return 2

    problems: list[str] = []

    print("\n1. Foreground app")
    front = reader.front()
    if not front:
        print("PROBLEM: no foreground app found")
        return 1
    _show("front app", f"{front['name']} [{front['bundle_id']}] pid {front['pid']} via {front.get('via')}")
    running = reader.running_apps()
    _show("running window apps", len(running))

    print("\n2. Installed apps scan")
    apps = scan_apps_win()
    _show("installed apps found", len(apps))
    if apps:
        _show("sample", ", ".join(a["name"] for a in apps[:8]))

    print("\n3. Menu bar (2 second walk)")
    mtree, mstats = reader.menu_tree(front["pid"], Limits(max_nodes=1500, budget_s=2.0))
    mcands, _, mcstats = menu_candidates(mtree, front["name"], front["bundle_id"])
    _show("nodes read / ms", f"{mstats.get('nodes')} / {mstats.get('ms')}")
    _show("menus", ", ".join(mcstats.get("tops") or []) or "none (modern Windows apps may omit classic menu bars)")
    _show("menu commands", len(mcands))

    print("\n4. On-screen elements (2 second walk)")
    info, wstats = reader.window(front["pid"], Limits(max_nodes=1500, budget_s=2.0))
    ecands, _, ecstats = element_candidates((info or {}).get("tree"), front["name"])
    _show("nodes read / ms", f"{wstats.get('nodes')} / {wstats.get('ms')}"
          + (f"  (stopped by {wstats['truncated']} limit)" if wstats.get("truncated") else ""))
    _show("elements kept", len(ecands))
    _show("elements by role", ecstats.get("by_role") or "none")
    _show("with a frame", f"{sum(1 for n in T.iter_nodes((info or {}).get('tree') or {}) if n.get('frame'))} nodes")
    if wstats.get("error"):
        _show("note", wstats["error"])
        problems.append(f"window walk: {wstats['error']}")

    print("\n5. Browser tabs through UI Automation")
    browsers = running_browsers_win(running)
    if not browsers:
        _show("browsers running", "none of Chrome, Edge, Brave, Arc, Firefox, Vivaldi, Opera")
    for b, pids in browsers:
        tabs, prob = fetch_tabs_win(b, pids)
        if prob:
            _show(b, f"{prob['kind']}: {prob['message'][:90]}")
            problems.append(f"tabs failed for {b}")
        else:
            _show(b, f"{len(tabs)} tabs, {sum(bool(t['url']) for t in tabs)} with a URL")

    print("\n6. Screen capture (in-memory)")
    try:
        from ..live.windows import WinOps
        shot = WinOps(reader).screenshot()
        _show("screenshot", f"{shot.width}x{shot.height} PNG ({len(shot.png) // 1024} KB), screen {int(shot.points_w)}x{int(shot.points_h)}")
    except Exception as e:
        _show("screenshot", f"FAILED: {e}")
        problems.append(f"screenshot failed: {e}")

    print("\n7. Audio input (sounddevice)")
    try:
        import sounddevice as sd
        d_in = sd.default.device[0]
        devs = sd.query_devices()
        _show("default input", devs[d_in]["name"] if d_in is not None and 0 <= d_in < len(devs) else "none")
    except Exception as e:
        _show("sounddevice", f"unavailable: {e}")

    print("\nUIA errors seen:", reader.ax.error_summary() or "none", f"| calls: {reader.ax.calls}")
    if problems:
        print("\nPROBLEMS:\n  - " + "\n  - ".join(problems))
        return 1
    print("\nAll checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
