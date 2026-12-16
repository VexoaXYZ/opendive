"""Browser tabs through `osascript` (JavaScript for Automation).

No macOS Python package is needed: this only shells out to /usr/bin/osascript, and
only for browsers that are already running (asking a closed browser would launch it).
The scripts read tab titles and URLs; they never change anything.
"""
from __future__ import annotations

import json
import subprocess

OSASCRIPT = "/usr/bin/osascript"

# name -> (bundle ids, flavour)
BROWSERS = {
    "Safari": (("com.apple.Safari",), "safari"),
    "Google Chrome": (("com.google.Chrome",), "chromium"),
    "Arc": (("company.thebrowser.Browser",), "chromium"),
}

_JXA = r"""
function run() {
  var appName = %(app)s, flavor = %(flavor)s;
  var app = Application(appName);
  var out = [], wins = [];
  try { wins = app.windows(); } catch (e) { return JSON.stringify({error: String(e), tabs: []}); }
  for (var i = 0; i < wins.length; i++) {
    var w = wins[i], titles = [], urls = [], active = -1;
    try {
      titles = (flavor === "safari") ? w.tabs.name() : w.tabs.title();
      urls = w.tabs.url();
    } catch (e) {
      // the one-call form failed: ask tab by tab
      titles = []; urls = [];
      try {
        var ts = w.tabs();
        for (var k = 0; k < ts.length; k++) {
          var tt = "", uu = "";
          try { tt = (flavor === "safari") ? ts[k].name() : ts[k].title(); } catch (e3) {}
          try { uu = ts[k].url(); } catch (e4) {}
          titles.push(tt); urls.push(uu);
        }
      } catch (e5) { continue; }
    }
    if (!titles || !titles.length) { continue; }
    if (!urls) { urls = []; }
    try {
      active = (flavor === "safari") ? w.currentTab.index() : w.activeTabIndex();
    } catch (e) {
      try { active = w.tabs.id().indexOf(w.activeTab.id()) + 1; } catch (e2) {}
    }
    for (var j = 0; j < titles.length; j++) {
      out.push({window: i + 1, index: j + 1, title: titles[j] || "", url: urls[j] || "",
                active: (j + 1) === active});
    }
  }
  return JSON.stringify({tabs: out});
}
"""


def jxa_script(browser: str) -> str:
    flavor = BROWSERS[browser][1]
    return _JXA % {"app": json.dumps(browser), "flavor": json.dumps(flavor)}


def classify_error(stderr: str, returncode: int | None = None) -> str:
    """automation_denied | not_running | timeout | error"""
    s = stderr or ""
    if "-1743" in s or "Not authorized to send Apple events" in s or "not allowed to send" in s.lower():
        return "automation_denied"
    if "-1712" in s or "timed out" in s.lower():
        return "timeout"
    if "-600" in s or "isn’t running" in s or "isn't running" in s:
        return "not_running"
    return "error"


def parse_output(stdout: str, browser: str) -> tuple[list[dict], str]:
    """(tabs, error text). Each tab: browser, window, index, title, url, active."""
    try:
        d = json.loads((stdout or "").strip() or "{}")
    except json.JSONDecodeError as e:
        return [], f"unreadable osascript output: {e}"
    tabs = []
    for t in d.get("tabs") or []:
        if not isinstance(t, dict):
            continue
        tabs.append({"browser": browser, "window": t.get("window"), "index": t.get("index"),
                     "title": str(t.get("title") or ""), "url": str(t.get("url") or ""),
                     "active": bool(t.get("active"))})
    return tabs, str(d.get("error") or "")


def running_browsers(running: list[dict]) -> list[str]:
    """Supported browsers among the running apps (matched by bundle id, then by name)."""
    bundles = {r.get("bundle_id") for r in running}
    names = {r.get("name") for r in running}
    return [b for b, (ids, _) in BROWSERS.items() if any(i in bundles for i in ids) or b in names]


def fetch_tabs(browser: str, timeout: float = 20.0, runner=subprocess.run) -> tuple[list[dict], dict | None]:
    """(tabs, problem). problem is None or {"browser", "kind", "message"}."""
    try:
        r = runner([OSASCRIPT, "-l", "JavaScript", "-e", jxa_script(browser)],
                   capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return [], {"browser": browser, "kind": "timeout",
                    "message": f"osascript gave no answer in {timeout:.0f} s"}
    except OSError as e:
        return [], {"browser": browser, "kind": "error", "message": f"cannot run osascript: {e}"}
    if r.returncode != 0:
        return [], {"browser": browser, "kind": classify_error(r.stderr, r.returncode),
                    "message": (r.stderr or "").strip()[:300]}
    tabs, err = parse_output(r.stdout, browser)
    if err:
        return tabs, {"browser": browser, "kind": classify_error(err), "message": err[:300]}
    return tabs, None


def fetch_all_tabs(running: list[dict], timeout: float = 20.0, runner=subprocess.run):
    """Tabs of every supported browser that is running. Returns (tabs, problems)."""
    tabs, problems = [], []
    for b in running_browsers(running):
        got, problem = fetch_tabs(b, timeout=timeout, runner=runner)
        tabs.extend(got)
        if problem:
            problems.append(problem)
    return tabs, problems
