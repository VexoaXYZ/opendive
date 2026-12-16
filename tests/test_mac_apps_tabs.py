"""App folder scan, osascript tab plumbing, permission messages, machine facts (no macOS needed)."""
import json
import os
import plistlib
import subprocess

from fastcu.mac import tabs as tabs_mod
from fastcu.mac import permissions as P
from fastcu.mac import machine
from fastcu.mac.apps import scan_apps, bundle_info
from fastcu.mac.ax import app_matches, plain, _pair

from mac_fixtures import RUNNING


def _app(folder, name, bundle_id=None, binary_plist=False):
    path = folder / f"{name}.app" / "Contents"
    path.mkdir(parents=True)
    if bundle_id:
        fmt = plistlib.FMT_BINARY if binary_plist else plistlib.FMT_XML
        with open(path / "Info.plist", "wb") as f:
            plistlib.dump({"CFBundleIdentifier": bundle_id, "CFBundleName": name}, f, fmt=fmt)
    return path.parent


def test_scan_apps(tmp_path):
    apps, system, utils, home = (tmp_path / "Applications", tmp_path / "System" / "Applications",
                                 tmp_path / "System" / "Applications" / "Utilities", tmp_path / "home")
    _app(apps, "Spotify", "com.spotify.client")
    _app(apps, "Broken")                                           # no Info.plist
    _app(apps / "Adobe Suite", "Adobe Draw", "com.adobe.draw")     # one folder down
    _app(apps / "Adobe Suite" / "Deeper", "Too Deep", "x.y")       # two folders down: not scanned
    inner = _app(apps, "Outer", "com.outer")
    _app(inner / "Contents" / "Helpers", "Helper", "com.outer.helper")   # inside a bundle: never
    (apps / "notes.txt").write_text("x")
    _app(apps, ".Hidden", "x.hidden")
    _app(system, "Notes", "com.apple.Notes", binary_plist=True)
    _app(utils, "Terminal", "com.apple.Terminal")
    _app(home / "Applications", "Spotify", "com.other.spotify")    # same name: first one wins
    _app(home / "Applications", "My Tool", "me.tool")
    cryptex = tmp_path / "Cryptex"
    real = _app(cryptex, "Safari", "com.apple.Safari")
    try:
        os.symlink(real, apps / "Safari.app")                      # like /Applications/Safari.app
    except OSError:                                                # Windows without Developer Mode / admin
        _app(apps, "Safari", "com.apple.Safari")
    finder = _app(tmp_path / "CoreServices", "Finder", "com.apple.finder")
    roots = ((str(apps), "/Applications"), (str(system), "/System/Applications"),
             (str(utils), "/System/Applications/Utilities"), ("~/Applications", "~/Applications"),
             (str(tmp_path / "missing"), "missing"), (str(finder), "/System/Library/CoreServices"))
    found = scan_apps(roots, home=str(home))
    by = {a["name"]: a for a in found}
    assert set(by) == {"Spotify", "Broken", "Adobe Draw", "Outer", "Notes", "Terminal", "My Tool",
                       "Safari", "Finder"}
    assert by["Spotify"]["bundle_id"] == "com.spotify.client" and by["Spotify"]["root"] == "/Applications"
    assert by["Notes"]["bundle_id"] == "com.apple.Notes" and by["Broken"]["bundle_id"] == ""
    assert by["Safari"]["bundle_id"] == "com.apple.Safari" and by["My Tool"]["root"] == "~/Applications"
    assert by["Terminal"]["root"] == "/System/Applications"       # found one level down from there
    assert len(found) == len({a["name"] for a in found})
    assert bundle_info(str(tmp_path)) == {}
    assert scan_apps(roots, home=str(home), read_bundle_ids=False)[0]["bundle_id"] == ""


def test_tab_script_and_parsing():
    script = tabs_mod.jxa_script("Google Chrome")
    assert '"Google Chrome"' in script and '"chromium"' in script and "JSON.stringify" in script
    assert '"safari"' in tabs_mod.jxa_script("Safari")
    out = json.dumps({"tabs": [{"window": 1, "index": 2, "title": "Hi", "url": "https://a.b/c", "active": True},
                               {"window": 1, "index": 3, "title": None, "url": None}, "junk"]})
    tabs, err = tabs_mod.parse_output(out, "Arc")
    assert err == "" and tabs == [
        {"browser": "Arc", "window": 1, "index": 2, "title": "Hi", "url": "https://a.b/c", "active": True},
        {"browser": "Arc", "window": 1, "index": 3, "title": "", "url": "", "active": False}]
    assert tabs_mod.parse_output("not json", "Arc")[1].startswith("unreadable")
    assert tabs_mod.parse_output("", "Arc") == ([], "")
    assert tabs_mod.running_browsers(RUNNING) == ["Safari", "Google Chrome"]
    assert tabs_mod.running_browsers([{"name": "Arc", "bundle_id": ""}]) == ["Arc"]


def test_tab_error_classification():
    c = tabs_mod.classify_error
    assert c("execution error: Error: Not authorized to send Apple events to Safari. (-1743)") == "automation_denied"
    assert c("execution error: Error: AppleEvent timed out. (-1712)") == "timeout"
    assert c("execution error: Error: Application isn’t running. (-600)") == "not_running"
    assert c("execution error: Error: Can't get object. (-1728)") == "error" and c("") == "error"


def _runner(returncode=0, stdout="", stderr="", raises=None):
    calls = []

    def run(cmd, **kw):
        calls.append((cmd, kw))
        if raises:
            raise raises
        return subprocess.CompletedProcess(cmd, returncode, stdout, stderr)
    run.calls = calls
    return run


def test_fetch_tabs_with_fake_osascript():
    ok = _runner(stdout=json.dumps({"tabs": [{"window": 1, "index": 1, "title": "T", "url": "https://x.org/"}]}))
    tabs, problem = tabs_mod.fetch_tabs("Safari", timeout=3, runner=ok)
    assert problem is None and tabs[0]["title"] == "T"
    cmd, kw = ok.calls[0]
    assert cmd[:3] == ["/usr/bin/osascript", "-l", "JavaScript"] and kw["timeout"] == 3
    denied = _runner(1, stderr="execution error: Error: Not authorized to send Apple events to Safari. (-1743)")
    assert tabs_mod.fetch_tabs("Safari", runner=denied)[1]["kind"] == "automation_denied"
    inner = _runner(stdout=json.dumps({"error": "Error: Not authorized to send Apple events to Arc.", "tabs": []}))
    assert tabs_mod.fetch_tabs("Arc", runner=inner)[1]["kind"] == "automation_denied"
    slow = _runner(raises=subprocess.TimeoutExpired("osascript", 20))
    assert tabs_mod.fetch_tabs("Safari", runner=slow)[1]["kind"] == "timeout"
    gone = _runner(raises=FileNotFoundError("no osascript"))
    assert tabs_mod.fetch_tabs("Safari", runner=gone)[1]["kind"] == "error"
    tabs, problems = tabs_mod.fetch_all_tabs(RUNNING, runner=ok)
    assert len(tabs) == 2 and problems == [] and len(ok.calls) == 3      # only running browsers asked
    assert tabs_mod.fetch_all_tabs([], runner=ok) == ([], [])


def test_permission_messages_name_the_app_and_the_place():
    assert P.host_app({"__CFBundleIdentifier": "com.googlecode.iterm2"}) == "iTerm"
    assert P.host_app({"TERM_PROGRAM": "Apple_Terminal"}) == "Terminal"
    assert P.host_app({"__CFBundleIdentifier": "com.unknown.app"}) == "com.unknown.app"
    assert P.host_app({}) == ""
    msg = P.accessibility_help({"TERM_PROGRAM": "ghostty"})
    assert "Ghostty" in msg and "Privacy & Security > Accessibility" in msg and "nothing was captured" in msg
    assert "terminal app" in P.accessibility_help({})
    msg = P.automation_help("Safari", {"TERM_PROGRAM": "vscode"})
    assert "Visual Studio Code" in msg and "Automation" in msg and "> Safari" in msg and "--no-tabs" in msg
    assert "dialog" in P.automation_help("Arc", {}, timed_out=True)
    assert P.EXIT_ACCESSIBILITY != 0 and P.EXIT_AUTOMATION not in (0, P.EXIT_ACCESSIBILITY)


def test_app_matches():
    rec = {"name": "Google Chrome", "bundle_id": "com.google.Chrome", "path": "/Applications/Google Chrome.app"}
    for wanted in ("Google Chrome", "google chrome", "com.google.chrome", "Google Chrome.app",
                   "/Applications/Google Chrome.app", "/Applications/Google Chrome.app/"):
        assert app_matches(rec, wanted), wanted
    assert not app_matches(rec, "Chrome") and not app_matches(rec, "") and not app_matches(None, "x")
    assert app_matches({"name": "Code", "path": "/Applications/Visual Studio Code.app"}, "Visual Studio Code")


def test_plain_value_coercion_with_stand_ins():
    class AXValueRef:                    # what a pyobjc AXValue looks like to our code
        def __init__(self, text):
            self.text = text

        def __str__(self):
            return self.text

    class NSURL:
        def absoluteString(self):
            return "https://example.org/a"

    class AXUIElementRef:
        pass

    class NSArray:
        def __init__(self, items):
            self.items = items

        def count(self):
            return len(self.items)

        def objectAtIndex_(self, i):
            return self.items[i]

        def __iter__(self):
            return iter(self.items)

    rect = AXValueRef("<AXValue 0x1> {value = x:1.000000 y:2.000000 w:3.000000 h:4.000000 type = kAXValueCGRectType}")
    assert plain(rect) == [1.0, 2.0, 3.0, 4.0]
    assert plain(AXValueRef("<AXValue 0x1> {value = error:-25212 type = kAXValueAXErrorType}")) is None
    assert plain(NSURL()) == "https://example.org/a"
    el = AXUIElementRef()
    assert plain(el) is el and plain(NSArray([el, "a", 3])) == [el, "a", 3]
    assert plain("x" * 500) == "x" * 200 and plain(True) is True and plain(2.5) == 2.5 and plain(None) is None
    assert _pair((0, "v")) == (0, "v") and _pair(-25204) == (-25204, None) and _pair((0,)) == (0, None)


def test_machine_parsers_and_facts():
    s = machine.parse_sysctl("machdep.cpu.brand_string: Apple M4 Pro\nhw.memsize: 25769803776\nhw.perflevel0.physicalcpu: 10\n")
    assert s["machdep.cpu.brand_string"] == "Apple M4 Pro" and int(s["hw.memsize"]) / 2**30 == 24
    batt = machine.parse_pmset_batt("Now drawing from 'AC Power'\n -InternalBattery-0 (id=123)\t87%; charging; 0:40 remaining present: true\n")
    assert batt == {"power_source": "AC Power", "battery_percent": 87}
    assert machine.parse_pmset_batt("") == {}
    assert machine.parse_low_power(" hibernatemode        3\n lowpowermode         1\n") is True
    assert machine.parse_low_power(" lowpowermode         0\n") is False and machine.parse_low_power("x") is None
    facts = machine.machine_facts(with_torch=False)
    assert facts["python"] and facts["logical_cores"] >= 1 and machine.peak_rss_mb() > 1
    assert not {"hostname", "node", "user", "serial"} & set(facts)     # nothing that names the owner
