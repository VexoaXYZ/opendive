"""capture.py with a stand-in reader: orchestration, files, permissions (no macOS needed)."""
import json
import os
import sys
from datetime import datetime

import pytest

from fastcu.schema import load_contexts, validate
from fastcu.mac import capture as cap_mod
from fastcu.mac.capture import (Options, capture_once, write_capture, summary_line, new_context_id,
                                existing_ids, read_tour, time_parts, PermissionProblem, CaptureError)

from mac_fixtures import FakeReader, INSTALLED, TABS, WINDOW_TITLE

NOW = datetime(2026, 12, 4, 10, 15, 0)


def _capture(reader=None, opts=None, **kw):
    kw.setdefault("app_scanner", lambda: list(INSTALLED))
    kw.setdefault("tab_fetcher", lambda running, timeout: (list(TABS), []))
    kw.setdefault("now", NOW)
    return capture_once(reader or FakeReader(), opts or Options(), **kw)


def test_capture_builds_a_valid_context_and_sidecar():
    cap = _capture()
    ctx, side = cap.context, cap.sidecar
    assert ctx.id == "mac-safari-20261204-101500" and ctx.front_app == "Safari"
    assert ctx.window_title == WINDOW_TITLE and ctx.focused == "search field: Search mail"
    assert ctx.source == "mac_capture" and validate([], {ctx.id: ctx}) == []
    counts = side["counts"]
    assert set(counts) == {"menu", "element", "tab", "app", "system"} and counts["tab"] == 4
    assert counts["app"] == 5 and counts["system"] >= 30 and counts["menu"] > 40 and counts["element"] > 20
    assert set(side["candidates"]) == {c.id for c in ctx.candidates}
    for part in ("front", "apps_scan", "running_apps", "menu_walk", "element_walk", "tabs", "convert", "total"):
        assert side["timings_ms"][part] >= 0
    assert side["stats"]["menu_walk"]["nodes"] == 97 and side["stats"]["elements"]["kept"] == counts["element"]
    assert side["front"]["bundle_id"] == "com.apple.Safari" and side["captured_at"] == "2026-12-04T10:15:00"
    assert side["front"]["focused"]["role"] == "search field"
    assert cap.trees == {} and side["switches"] == [] and side["problems"] == []
    json.dumps(side)                                               # everything is plain data


def test_capture_options_reach_the_converters():
    base = _capture().sidecar["counts"]
    kept = _capture(opts=Options(keep_disabled=True)).sidecar["counts"]
    assert kept["menu"] > base["menu"] and kept["element"] > base["element"]
    assert _capture(opts=Options(max_elements=7)).sidecar["counts"]["element"] == 7
    called = []
    cap = _capture(opts=Options(tabs=False), tab_fetcher=lambda r, timeout: called.append(1) or ([], []))
    assert not called and "tab" not in cap.sidecar["counts"]
    cap = _capture(opts=Options(dump_trees=True))
    assert cap.trees["menu"]["role"] == "AXMenuBar" and cap.trees["window"]["role"] == "AXWindow"


def test_write_appends_and_loads_with_the_schema_loader(tmp_path):
    out = str(tmp_path / "captures")
    first = _capture()
    paths = write_capture(out, first)
    second = _capture(taken_ids=existing_ids(out))
    assert second.context.id == "mac-safari-20261204-101500-2"     # same second: still unique
    write_capture(out, second)
    assert sorted(os.listdir(out)) == [".gitignore", "contexts.jsonl",
                                       "mac-safari-20261204-101500-2.extra.json",
                                       "mac-safari-20261204-101500.extra.json"]
    assert open(os.path.join(out, ".gitignore")).read().split()[-1] == "*"   # folder ignores itself
    ctxs = load_contexts(os.path.join(out, "contexts.jsonl"))
    assert list(ctxs) == [first.context.id, second.context.id] and validate([], ctxs) == []
    side = json.load(open(paths[1]))
    assert side["context_id"] == first.context.id
    # extras live in the sidecar, not in the context line
    line = open(paths[0]).readline()
    assert set(json.loads(line)["candidates"][0]) == {"id", "kind", "text", "app", "detail", "tier", "slots"}
    assert "frame" not in line and "bundle_id" not in line
    trees = _capture(opts=Options(dump_trees=True), taken_ids=existing_ids(out))
    assert write_capture(out, trees)[-1].endswith(".tree.json")
    assert new_context_id("Visual Studio Code", now=NOW) == "mac-visual_studio_code-20261204-101500"


def test_missing_automation_permission_stops_the_capture():
    for kind in ("automation_denied", "timeout"):
        with pytest.raises(PermissionProblem) as e:
            _capture(tab_fetcher=lambda r, timeout: ([], [{"browser": "Safari", "kind": kind, "message": "x"}]))
        assert e.value.exit_code == 3 and "Safari" in str(e.value) and "Automation" in str(e.value)
    # an ordinary scripting error is recorded, not fatal
    cap = _capture(tab_fetcher=lambda r, timeout: ([], [{"browser": "Arc", "kind": "error", "message": "x"}]))
    assert cap.sidecar["problems"][0]["browser"] == "Arc" and "tabs Arc: error" in summary_line(cap)
    with pytest.raises(CaptureError):
        _capture(FakeReader(front=None))


def test_accessibility_switches_are_opt_in_and_put_back():
    r = FakeReader()
    _capture(r)
    assert r.flag_calls == []
    slept = []
    cap = _capture(r, Options(ax_manual=True, ax_enhanced=True, ax_wait=0.5), sleep=slept.append)
    assert r.flag_calls == [("AXManualAccessibility", True), ("AXEnhancedUserInterface", True),
                            ("AXManualAccessibility", False), ("AXEnhancedUserInterface", False)]
    assert slept == [0.5] and all(s["restored"] is True for s in cap.sidecar["switches"])
    r = FakeReader()
    r.flags["AXEnhancedUserInterface"] = True                      # already on (VoiceOver): left on
    _capture(r, Options(ax_enhanced=True, ax_wait=0), sleep=slept.append)
    assert r.flag_calls == [("AXEnhancedUserInterface", True)]

    class Boom(FakeReader):
        def window(self, pid, limits=None):
            raise RuntimeError("walk failed")
    r = Boom()
    with pytest.raises(RuntimeError):
        _capture(r, Options(ax_manual=True, ax_wait=0))
    assert r.flag_calls[-1] == ("AXManualAccessibility", False)     # restored even on failure


def test_summary_line_and_empty_trees():
    line = summary_line(_capture())
    assert line.startswith("mac-safari-20261204-101500") and "menu=" in line and "ms:" in line
    assert "tab=4" in line and "[" not in line
    empty = _capture(FakeReader(menu={"role": "AXMenuBar"}, window={"role": "AXWindow"}))
    assert "NO MENU ITEMS" in summary_line(empty) and "no on-screen elements" in summary_line(empty)
    assert not cap_mod._looks_untrusted(empty)
    empty.sidecar["stats"]["ax_errors"] = {"-25211 API disabled": 4}
    assert cap_mod._looks_untrusted(empty)


def test_read_tour_and_time_parts(tmp_path):
    f = tmp_path / "apps.txt"
    f.write_text("# my apps\nSafari\n\n  Spotify  \n#Notes\nVisual Studio Code\n")
    assert read_tour(str(f)) == ["Safari", "Spotify", "Visual Studio Code"]
    r = FakeReader()
    res = time_parts(r, repeats=3, app_scanner=lambda: list(INSTALLED),
                     tab_fetcher=lambda running, timeout: (list(TABS), []))
    assert res["front_app"] == "Safari" and r.walks == 6
    for part in ("front_app", "apps_scan", "running_apps", "menu_walk", "element_walk", "tabs"):
        assert len(res["parts"][part]["samples_ms"]) == 3
    assert res["parts"]["menu_walk"]["candidates"] > 40 and res["parts"]["apps_scan"]["apps"] == 4
    assert res["parts"]["tabs"]["tabs"] == 4
    assert WINDOW_TITLE not in json.dumps(res) and "Compose" not in json.dumps(res)   # numbers only
    res = time_parts(FakeReader(running=[]), repeats=1, app_scanner=lambda: [])
    assert "skipped" in res["parts"]["tabs"]


@pytest.mark.skipif(sys.platform in ("darwin", "win32"), reason="on macOS/Windows this would run a real capture")
def test_cli_refuses_politely_off_the_mac(capsys, tmp_path):
    code = cap_mod.main(["--out", str(tmp_path / "c")])
    assert code == 2 and "macOS" in capsys.readouterr().err
    assert not (tmp_path / "c").exists()                           # nothing written


def test_cli_parses_and_rejects_app_with_tour():
    assert cap_mod.main(["--app", "A", "--tour", "t.txt"]) == 1
    args = cap_mod.build_parser().parse_args(["--out", "captures/", "--delay", "3", "--app", "Spotify",
                                              "--keep-disabled", "--max-elements", "40"])
    assert args.delay == 3 and args.app == "Spotify" and args.keep_disabled and args.max_elements == 40
    assert not args.ax_manual and not args.ax_enhanced
