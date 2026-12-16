"""Words for the two macOS permissions these tools need. Pure Python.

macOS gives a permission to the app that is *responsible* for the Python process:
the terminal app (or the Claude desktop app) that launched it, not Python itself.
"""
from __future__ import annotations

import os

EXIT_NOT_MAC = 2
EXIT_ACCESSIBILITY = 2
EXIT_AUTOMATION = 3

_BUNDLE_NAMES = {
    "com.apple.Terminal": "Terminal", "com.googlecode.iterm2": "iTerm",
    "com.microsoft.VSCode": "Visual Studio Code", "com.microsoft.VSCodeInsiders": "Visual Studio Code - Insiders",
    "dev.warp.Warp-Stable": "Warp", "com.mitchellh.ghostty": "Ghostty",
    "net.kovidgoyal.kitty": "kitty", "org.alacritty": "Alacritty",
    "com.github.wez.wezterm": "WezTerm", "dev.zed.Zed": "Zed",
    "com.todesktop.230313mzl4w4u92": "Cursor", "com.anthropic.claudefordesktop": "Claude",
    "co.zeit.hyper": "Hyper", "com.jetbrains.pycharm": "PyCharm",
}
_TERM_PROGRAMS = {"Apple_Terminal": "Terminal", "iTerm.app": "iTerm", "vscode": "Visual Studio Code",
                  "WarpTerminal": "Warp", "ghostty": "Ghostty", "WezTerm": "WezTerm",
                  "kitty": "kitty", "Hyper": "Hyper", "zed": "Zed"}


def host_app(env=None) -> str:
    """Best guess at the app that owns this process's permissions, "" when unknown."""
    env = os.environ if env is None else env
    b = env.get("__CFBundleIdentifier", "")
    if b in _BUNDLE_NAMES:
        return _BUNDLE_NAMES[b]
    t = env.get("TERM_PROGRAM", "")
    if t in _TERM_PROGRAMS:
        return _TERM_PROGRAMS[t]
    return b or ""


def _who(env=None) -> str:
    h = host_app(env)
    if h:
        return (f"{h} (the app that launched this Python process; if Claude Code started it, "
                f"that is the terminal or desktop app Claude Code runs in)")
    return ("the app that launched this Python process: your terminal app (Terminal, iTerm, "
            "Ghostty, VS Code ...) or the Claude desktop app if Claude Code runs there")


def accessibility_help(env=None) -> str:
    return (
        "Accessibility permission is missing, so nothing was captured.\n"
        f"  Who needs it:  {_who(env)}\n"
        "  Where:         System Settings > Privacy & Security > Accessibility\n"
        "  How:           switch that app on (use + to add it if it is not listed),\n"
        "                 then quit and reopen that app and run this command again.\n"
        "  A system dialog asking for this may have just appeared; it leads to the same place."
    )


def automation_help(browser: str, env=None, timed_out: bool = False) -> str:
    first = (f"No answer from {browser} within the time limit: macOS is probably showing a dialog "
             f"asking to let this app control {browser}. Nothing was captured."
             if timed_out else
             f"Automation permission is missing for {browser}, so its tabs cannot be read. "
             "Nothing was captured.")
    return (
        f"{first}\n"
        f"  Who needs it:  {_who(env)}\n"
        f"  Where:         System Settings > Privacy & Security > Automation > that app > {browser}\n"
        "  How:           switch it on and run this command again. If there is no such row,\n"
        "                 run `tccutil reset AppleEvents` once and re-run to get the dialog back.\n"
        "  Or:            run with --no-tabs to capture without browser tabs."
    )
