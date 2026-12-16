"""Capture one Context from the live Mac: what the computer offers right now.

  python -m fastcu.mac.capture --out captures/ --delay 3
  python -m fastcu.mac.capture --out captures/ --app "Spotify"
  python -m fastcu.mac.capture --out captures/ --tour apps.txt

Writes, inside --out only:

  contexts.jsonl            one schema Context per line (appended), loads with load_contexts
  <context_id>.extra.json   sidecar: per-candidate extras (frame, enabled, bundle id, url,
                            AX role ...), timings per part, walk statistics
  <context_id>.tree.json    only with --dump-trees: the raw neutral trees, for debugging
  .gitignore                "*", so the folder can never be committed by accident

PRIVACY: these files hold private content (mail subjects, tab titles, file names).
They stay in --out. Use `python -m fastcu.mac.share_safe` to make a copy that can
leave the machine.

This tool reads; it never clicks, types or presses keys. The only things it changes
are which app is in front (--app / --tour) and, only with --ax-manual / --ax-enhanced,
an app's accessibility switch (put back afterwards).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from dataclasses import dataclass, asdict, field
from datetime import datetime

from ..schema import Context
from . import convert as C
from . import permissions as P
from . import tabs as tabs_mod
from .apps import scan_apps
from .walk import Limits

TOOL_VERSION = 1
SELF_IGNORE = "# private captures: never commit\n*\n"


@dataclass
class Options:
    keep_disabled: bool = False
    max_elements: int = 150
    tabs: bool = True
    tab_timeout: float = 20.0
    menu_budget_s: float = 4.0
    menu_max_nodes: int = 4000
    element_budget_s: float = 3.0
    element_max_nodes: int = 2500
    dump_trees: bool = False
    ax_manual: bool = False        # set AXManualAccessibility on the front app (Electron)
    ax_enhanced: bool = False      # set AXEnhancedUserInterface on the front app (Chrome)
    ax_wait: float = 1.0           # seconds to let the app build its tree after a switch


class CaptureError(RuntimeError):
    pass


class PermissionProblem(RuntimeError):
    def __init__(self, message: str, exit_code: int):
        super().__init__(message)
        self.exit_code = exit_code


@dataclass
class Capture:
    context: Context
    sidecar: dict
    trees: dict = field(default_factory=dict)


def _ms(seconds: float) -> float:
    return round(seconds * 1000, 1)


def new_context_id(front_app: str, taken=(), now: datetime | None = None) -> str:
    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    base = f"mac-{C.slug(front_app, 24) or 'app'}-{stamp}"
    cid, n = base, 1
    while cid in taken:
        n += 1
        cid = f"{base}-{n}"
    return cid


def capture_once(reader, opts: Options | None = None, *, taken_ids=(), app_scanner=None,
                 tab_fetcher=None, clock=time.perf_counter,
                 now: datetime | None = None, sleep=time.sleep) -> Capture:
    """Read everything once and convert it. `reader` is ax.MacReader or a test double."""
    opts = opts or Options()
    app_scanner = app_scanner or scan_apps
    tab_fetcher = tab_fetcher or tabs_mod.fetch_all_tabs
    timings: dict[str, float] = {}
    t_all = clock()

    t = clock()
    front = reader.front()
    timings["front"] = _ms(clock() - t)
    if not front or not front.get("pid"):
        raise CaptureError("could not find the frontmost app")
    pid, app_name = front["pid"], front.get("name") or "Unknown"

    t = clock()
    installed = app_scanner()
    timings["apps_scan"] = _ms(clock() - t)

    t = clock()
    running = reader.running_apps()
    timings["running_apps"] = _ms(clock() - t)

    switches = _apply_switches(reader, pid, opts, sleep)
    try:
        t = clock()
        menu_tree, menu_stats = reader.menu_tree(
            pid, Limits(max_nodes=opts.menu_max_nodes, budget_s=opts.menu_budget_s))
        timings["menu_walk"] = _ms(clock() - t)

        t = clock()
        win, win_stats = reader.window(
            pid, Limits(max_nodes=opts.element_max_nodes, budget_s=opts.element_budget_s))
        timings["element_walk"] = _ms(clock() - t)
    finally:
        _restore_switches(reader, pid, switches)

    tabs, problems = [], []
    t = clock()
    if opts.tabs:
        tabs, problems = tab_fetcher(running, timeout=opts.tab_timeout)
    timings["tabs"] = _ms(clock() - t)
    for p in problems:
        if p.get("kind") in ("automation_denied", "timeout"):
            raise PermissionProblem(
                P.automation_help(p.get("browser", "the browser"), timed_out=p["kind"] == "timeout"),
                P.EXIT_AUTOMATION)

    t = clock()
    ids = C.Ids()
    menu_c, menu_x, menu_cs = C.menu_candidates(menu_tree, app_name, front.get("bundle_id", ""),
                                                keep_disabled=opts.keep_disabled, ids=ids)
    win = win or {}
    el_c, el_x, el_cs = C.element_candidates(win.get("tree"), app_name,
                                             max_elements=opts.max_elements,
                                             keep_disabled=opts.keep_disabled, ids=ids)
    tab_c, tab_x, _ = C.tab_candidates(tabs, ids=ids)
    app_c, app_x, app_cs = C.app_candidates(installed, running, ids=ids)
    sys_c, sys_x, _ = C.system_candidates(ids=ids)
    focused_text, focused_info = C.focused_summary(win.get("focused"))
    when = now or datetime.now()
    ctx, extras = C.build_context(
        new_context_id(app_name, taken_ids, when), app_name, win.get("title", ""), focused_text,
        [(menu_c, menu_x), (el_c, el_x), (tab_c, tab_x), (app_c, app_x), (sys_c, sys_x)],
        notes=f"mac capture {when.isoformat(timespec='seconds')}")
    timings["convert"] = _ms(clock() - t)
    timings["total"] = _ms(clock() - t_all)

    sidecar = {
        "context_id": ctx.id, "tool_version": TOOL_VERSION,
        "captured_at": when.isoformat(timespec="seconds"),
        "front": {"name": app_name, "bundle_id": front.get("bundle_id", ""), "pid": pid,
                  "via": front.get("via", ""), "window_title": win.get("title", ""),
                  "focused": focused_info},
        "timings_ms": timings,
        "counts": C.counts_by_kind(ctx.candidates),
        "stats": {"menu_walk": menu_stats, "element_walk": win_stats, "menu": menu_cs,
                  "elements": el_cs, "apps": app_cs,
                  "ax_errors": _ax_errors(reader), "ax_calls": _ax_calls(reader)},
        "options": asdict(opts), "switches": switches, "problems": problems,
        "candidates": extras,
    }
    trees = {"menu": menu_tree, "window": win.get("tree")} if opts.dump_trees else {}
    return Capture(ctx, sidecar, trees)


def _ax_errors(reader) -> dict:
    try:
        return reader.ax.error_summary()
    except Exception:
        return {}


def _ax_calls(reader):
    try:
        return int(reader.ax.calls)
    except Exception:
        return None


def _apply_switches(reader, pid, opts: Options, sleep) -> list[dict]:
    """Opt-in: ask the app to expose its full accessibility tree. Remembers what to undo."""
    done = []
    for on, name in ((opts.ax_manual, "AXManualAccessibility"),
                     (opts.ax_enhanced, "AXEnhancedUserInterface")):
        if not on:
            continue
        try:
            before = reader.get_app_flag(pid, name)
            err = reader.set_app_flag(pid, name, True)
        except Exception as e:
            before, err = None, f"exception:{type(e).__name__}"
        done.append({"attribute": name, "before": before if isinstance(before, bool) else None,
                     "set_error": err, "restored": None})
    if any(d["set_error"] == 0 for d in done) and opts.ax_wait > 0:
        sleep(opts.ax_wait)
    return done


def _restore_switches(reader, pid, switches: list[dict]) -> None:
    for d in switches:
        if d["set_error"] == 0 and d["before"] is not True:      # it was off (or unknown): turn off
            try:
                d["restored"] = reader.set_app_flag(pid, d["attribute"], False) == 0
            except Exception:
                d["restored"] = False


# ------------------------------------------------------------------ files

def existing_ids(out_dir: str) -> set[str]:
    path = os.path.join(out_dir, "contexts.jsonl")
    ids: set[str] = set()
    if os.path.exists(path):
        with open(path) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("//"):
                    try:
                        ids.add(json.loads(line)["id"])
                    except (json.JSONDecodeError, KeyError):
                        pass
    return ids


def prepare_out(out_dir: str) -> None:
    os.makedirs(out_dir, exist_ok=True)
    gi = os.path.join(out_dir, ".gitignore")
    if not os.path.exists(gi):
        with open(gi, "w") as f:
            f.write(SELF_IGNORE)


def write_capture(out_dir: str, cap: Capture) -> list[str]:
    """Append the context, write the sidecar (and trees). Returns the paths written."""
    prepare_out(out_dir)
    paths = [os.path.join(out_dir, "contexts.jsonl"),
             os.path.join(out_dir, f"{cap.context.id}.extra.json")]
    with open(paths[1], "w") as f:
        json.dump(cap.sidecar, f, ensure_ascii=False, indent=1)
    with open(paths[0], "a") as f:
        f.write(json.dumps(asdict(cap.context), ensure_ascii=False) + "\n")
    if cap.trees:
        paths.append(os.path.join(out_dir, f"{cap.context.id}.tree.json"))
        with open(paths[-1], "w") as f:
            json.dump(cap.trees, f, ensure_ascii=False)
    return paths


def summary_line(cap: Capture) -> str:
    s, c, t = cap.sidecar, cap.sidecar["counts"], cap.sidecar["timings_ms"]
    kinds = " ".join(f"{k}={c.get(k, 0)}" for k in ("app", "system", "menu", "element", "tab"))
    line = (f"{cap.context.id}  front={cap.context.front_app!r}  {kinds}  | ms: "
            f"apps {t['apps_scan']:.0f}  menu {t['menu_walk']:.0f}  elements {t['element_walk']:.0f}  "
            f"tabs {t['tabs']:.0f}  total {t['total']:.0f}")
    flags = []
    for part in ("menu_walk", "element_walk"):
        st = s["stats"].get(part) or {}
        if st.get("truncated"):
            flags.append(f"{part} cut short by {st['truncated']} limit")
        if st.get("error"):
            flags.append(f"{part}: {st['error']}")
    if not c.get("menu"):
        flags.append("NO MENU ITEMS (see README troubleshooting)")
    if not c.get("element"):
        flags.append("no on-screen elements")
    for p in s.get("problems") or []:
        flags.append(f"tabs {p.get('browser')}: {p.get('kind')}")
    return line + ("  [" + "; ".join(flags) + "]" if flags else "")


def read_tour(path: str) -> list[str]:
    """App names, one per line; blank lines and lines starting with # are skipped."""
    with open(path) as f:
        return [ln.strip() for ln in f if ln.strip() and not ln.strip().startswith("#")]


# ------------------------------------------------------------------ timing for bench.py

def time_parts(reader, repeats: int = 10, opts: Options | None = None, app_scanner=None,
               tab_fetcher=None, clock=time.perf_counter) -> dict:
    """Time each non-model part `repeats` times on whatever app is in front.

    Returns raw millisecond samples plus sizes; no labels or titles.
    """
    opts = opts or Options()
    app_scanner = app_scanner or scan_apps
    tab_fetcher = tab_fetcher or tabs_mod.fetch_all_tabs
    front = reader.front()
    if not front or not front.get("pid"):
        raise CaptureError("could not find the frontmost app")
    pid = front["pid"]
    out: dict = {"front_app": front.get("name", ""), "repeats": repeats, "parts": {}}
    running = reader.running_apps()

    def run(name, fn, size):
        samples, last = [], None
        for _ in range(repeats):
            t = clock()
            last = fn()
            samples.append(_ms(clock() - t))
        out["parts"][name] = {"samples_ms": samples, **size(last)}

    run("front_app", reader.front, lambda r: {})
    run("apps_scan", app_scanner, lambda r: {"apps": len(r or [])})
    run("running_apps", reader.running_apps, lambda r: {"apps": len(r or [])})
    run("menu_walk",
        lambda: reader.menu_tree(pid, Limits(max_nodes=opts.menu_max_nodes, budget_s=opts.menu_budget_s)),
        lambda r: {"nodes": (r[1] or {}).get("nodes"), "truncated": (r[1] or {}).get("truncated"),
                   "candidates": len(C.menu_candidates(r[0], front.get("name", ""))[0])})
    run("element_walk",
        lambda: reader.window(pid, Limits(max_nodes=opts.element_max_nodes,
                                          budget_s=opts.element_budget_s)),
        lambda r: {"nodes": (r[1] or {}).get("nodes"), "truncated": (r[1] or {}).get("truncated"),
                   "candidates": len(C.element_candidates((r[0] or {}).get("tree"),
                                                          front.get("name", ""))[0])})
    browsers = tabs_mod.running_browsers(running)
    if opts.tabs and browsers:
        run("tabs", lambda: tab_fetcher(running, timeout=opts.tab_timeout),
            lambda r: {"tabs": len(r[0]), "browsers": browsers,
                       "problems": [p.get("kind") for p in r[1]]})
    else:
        out["parts"]["tabs"] = {"skipped": "no supported browser is running" if opts.tabs
                                else "tabs disabled"}
    return out


# ------------------------------------------------------------------ command line

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m fastcu.mac.capture", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default="captures", help="folder for contexts.jsonl and sidecars")
    ap.add_argument("--delay", type=float, default=0.0,
                    help="seconds to wait first, so you can switch to the app you want captured")
    ap.add_argument("--app", help="bring this app to the front, then capture it")
    ap.add_argument("--tour", help="file with one app name per line; capture each in turn")
    ap.add_argument("--no-launch", action="store_true",
                    help="with --app/--tour: skip apps that are not already running")
    ap.add_argument("--settle", type=float, default=1.0,
                    help="seconds to wait after an app comes to the front (default 1)")
    ap.add_argument("--keep-disabled", action="store_true",
                    help="keep disabled menu items and controls")
    ap.add_argument("--max-elements", type=int, default=150, help="cap on on-screen elements")
    ap.add_argument("--no-tabs", action="store_true", help="do not ask browsers for their tabs")
    ap.add_argument("--tab-timeout", type=float, default=20.0)
    ap.add_argument("--menu-budget", type=float, default=4.0, help="seconds for the menu walk")
    ap.add_argument("--element-budget", type=float, default=3.0, help="seconds for the element walk")
    ap.add_argument("--menu-max-nodes", type=int, default=4000)
    ap.add_argument("--element-max-nodes", type=int, default=2500)
    ap.add_argument("--ax-timeout", type=float, default=1.0,
                    help="seconds one accessibility call may take before it is given up")
    ap.add_argument("--no-batch", action="store_true",
                    help="read attributes one call at a time (slower; for debugging)")
    ap.add_argument("--ax-manual", action="store_true",
                    help="opt-in: set AXManualAccessibility on the front app so Electron apps "
                         "expose their tree (switched back off afterwards)")
    ap.add_argument("--ax-enhanced", action="store_true",
                    help="opt-in: set AXEnhancedUserInterface on the front app so Chrome exposes "
                         "its page tree (switched back off afterwards; see README for side effects)")
    ap.add_argument("--ax-wait", type=float, default=1.0,
                    help="seconds to wait after --ax-manual/--ax-enhanced before reading")
    ap.add_argument("--dump-trees", action="store_true",
                    help="also write <id>.tree.json with the raw trees (private; for debugging)")
    return ap


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if args.app and args.tour:
        print("use --app or --tour, not both", file=sys.stderr)
        return 1
    if sys.platform == "win32":
        from ..win.apps import scan_apps_win
        from ..win.tabs import fetch_all_tabs_win
        from ..win.uia import WinReader, WinUnavailable
        from .ax import ActivationError
        try:
            reader = WinReader(message_timeout=args.ax_timeout, batch=not args.no_batch)
        except WinUnavailable as e:
            print(f"cannot capture: {e}", file=sys.stderr)
            return P.EXIT_NOT_MAC
        win_apps, win_tabs = scan_apps_win, fetch_all_tabs_win
    else:
        from .ax import MacReader, MacUnavailable, ActivationError
        try:
            reader = MacReader(message_timeout=args.ax_timeout, batch=not args.no_batch)
        except MacUnavailable as e:
            print(f"cannot capture: {e}", file=sys.stderr)
            return P.EXIT_NOT_MAC
        if not reader.trusted():
            reader.prompt_trust()
            print(P.accessibility_help(), file=sys.stderr)
            return P.EXIT_ACCESSIBILITY
        win_apps, win_tabs = None, None

    opts = Options(keep_disabled=args.keep_disabled, max_elements=args.max_elements,
                   tabs=not args.no_tabs, tab_timeout=args.tab_timeout,
                   menu_budget_s=args.menu_budget, menu_max_nodes=args.menu_max_nodes,
                   element_budget_s=args.element_budget, element_max_nodes=args.element_max_nodes,
                   dump_trees=args.dump_trees, ax_manual=args.ax_manual,
                   ax_enhanced=args.ax_enhanced, ax_wait=args.ax_wait)
    try:
        targets = read_tour(args.tour) if args.tour else [args.app]
    except OSError as e:
        print(f"cannot read --tour file: {e}", file=sys.stderr)
        return 1

    # Check the Automation permission before touching anything, so a missing one is
    # reported up front and no half-empty capture is written.
    if opts.tabs and sys.platform != "win32":
        _, problems = tabs_mod.fetch_all_tabs(reader.running_apps(), timeout=opts.tab_timeout)
        for p in problems:
            if p["kind"] in ("automation_denied", "timeout"):
                print(P.automation_help(p["browser"], timed_out=p["kind"] == "timeout"),
                      file=sys.stderr)
                return P.EXIT_AUTOMATION

    if args.delay > 0:
        print(f"capturing in {args.delay:g} s: switch to the app you want captured ...", flush=True)
        reader.pump(args.delay)

    original = reader.front()
    taken = existing_ids(args.out)
    written = failed = 0
    exit_code = 0
    activated = False
    for target in targets:
        try:
            if target:
                reader.activate(target, launch=not args.no_launch, settle=args.settle)
                activated = True
            cap = capture_once(reader, opts, taken_ids=taken, app_scanner=win_apps, tab_fetcher=win_tabs)
        except ActivationError as e:
            print(f"skipped {target!r}: {e}", file=sys.stderr)
            failed += 1
            continue
        except PermissionProblem as e:
            print(str(e), file=sys.stderr)
            exit_code = e.exit_code
            break
        except CaptureError as e:
            print(f"capture failed{f' for {target!r}' if target else ''}: {e}", file=sys.stderr)
            failed += 1
            continue
        if not reader.trusted() or _looks_untrusted(cap):
            print(P.accessibility_help(), file=sys.stderr)
            exit_code = P.EXIT_ACCESSIBILITY
            break
        if target and not _same_app(cap.context.front_app, target, reader):
            print(f"note: asked for {target!r} but the app in front was "
                  f"{cap.context.front_app!r}", file=sys.stderr)
        write_capture(args.out, cap)
        taken.add(cap.context.id)
        written += 1
        print(summary_line(cap), flush=True)

    if activated and original and original.get("name"):
        try:
            reader.activate(original.get("path") or original["name"], launch=False, settle=0)
        except ActivationError as e:
            print(f"could not return to {original['name']!r}: {e}", file=sys.stderr)
    if written:
        print(f"{written} capture(s) written to {os.path.abspath(args.out)} "
              f"(private: do not copy this folder off the machine; see share_safe)")
    if exit_code:
        return exit_code
    return 0 if written and not failed else 1


def _looks_untrusted(cap: Capture) -> bool:
    """Nothing read from the app and the API said "disabled" (-25211): a permission problem."""
    c = cap.sidecar["counts"]
    errs = cap.sidecar["stats"].get("ax_errors") or {}
    return (not c.get("menu") and not c.get("element")
            and any(str(k).startswith("-25211") for k in errs))


def _same_app(front_name: str, wanted: str, reader) -> bool:
    from .ax import app_matches
    f = reader.front() or {}
    return app_matches({"name": front_name}, wanted) or app_matches(f, wanted)


if __name__ == "__main__":
    sys.exit(main())
