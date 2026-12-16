"""Installed applications on Windows, found by scanning Start Menu shortcuts, Registry App Paths,
well-known system apps, and UWP Start Apps.

Returns the same [{"name", "path", "root", "bundle_id"}] schema as fastcu.mac.apps.scan_apps.
"""
from __future__ import annotations

import os
import re
import sys

# Curated Windows built-in apps that people open by name (always available even without Start Menu .lnk).
# (display name, launch target, bundle_id)
BUILTIN_APPS: tuple[tuple[str, str, str], ...] = (
    ("File Explorer", "explorer.exe", "explorer"),
    ("Settings", "ms-settings:", "systemsettings"),
    ("Notepad", "notepad.exe", "notepad"),
    ("Calculator", "calc.exe", "calculator"),
    ("Terminal", "wt.exe", "windowsterminal"),
    ("PowerShell", "powershell.exe", "powershell"),
    ("Command Prompt", "cmd.exe", "cmd"),
    ("Task Manager", "taskmgr.exe", "taskmgr"),
    ("Paint", "mspaint.exe", "mspaint"),
    ("Snipping Tool", "ms-screenclip:", "snippingtool"),
    ("Control Panel", "control.exe", "control"),
)

# Shortcuts in Start Menu that are not real apps (uninstallers, help docs, URLs, setup wizards).
_SKIP_NAME = re.compile(
    r"\b(uninstall|readme|read me|help|manual|documentation|release notes|license|"
    r"website|web site|homepage|visit |support|troubleshoot|repair|modify|remove|"
    r"configure|command prompt for|developer command|x64 native|x86 native)\b",
    re.IGNORECASE,
)

# Normalize common Windows shortcut names so spoken commands match naturally.
_CLEAN_SUFFIX = re.compile(r"\s+\((?:64-bit|32-bit|x64|x86|user)\)$", re.IGNORECASE)


def _clean_app_name(name: str) -> str:
    name = _CLEAN_SUFFIX.sub("", name.strip())
    return " ".join(name.split())


def _bundle_id(name: str, path: str = "") -> str:
    """Stable lowercase identifier for a Windows app (exe stem or slugged name)."""
    if path and path.lower().endswith(".exe"):
        return os.path.splitext(os.path.basename(path))[0].casefold()
    return re.sub(r"[^a-z0-9]+", "", name.casefold())


def _start_menu_roots() -> list[tuple[str, str]]:
    roots: list[tuple[str, str]] = []
    prog_data = os.environ.get("ProgramData") or r"C:\ProgramData"
    appdata = os.environ.get("APPDATA") or os.path.expanduser(r"~\AppData\Roaming")
    for folder, label in (
        (os.path.join(prog_data, "Microsoft", "Windows", "Start Menu", "Programs"), "StartMenu/AllUsers"),
        (os.path.join(appdata, "Microsoft", "Windows", "Start Menu", "Programs"), "StartMenu/User"),
    ):
        if os.path.isdir(folder):
            roots.append((folder, label))
    return roots


def _scan_registry_app_paths() -> list[dict]:
    """Read HKLM/HKCU App Paths (installed .exe entries like chrome.exe, msedge.exe, WINWORD.EXE)."""
    if sys.platform != "win32":
        return []
    import winreg
    out: list[dict] = []
    subkey = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"
    for hive, label in ((winreg.HKEY_CURRENT_USER, "HKCU/AppPaths"), (winreg.HKEY_LOCAL_MACHINE, "HKLM/AppPaths")):
        try:
            root = winreg.OpenKey(hive, subkey)
        except OSError:
            continue
        try:
            i = 0
            while True:
                try:
                    exe_key = winreg.EnumKey(root, i)
                    i += 1
                except OSError:
                    break
                if not exe_key.lower().endswith(".exe"):
                    continue
                try:
                    with winreg.OpenKey(root, exe_key) as k:
                        val, _ = winreg.QueryValueEx(k, "")
                except OSError:
                    continue
                path = str(val or "").strip().strip('"')
                if not path or not os.path.exists(path):
                    continue
                stem = os.path.splitext(exe_key)[0]
                friendly = _EXE_FRIENDLY.get(stem.casefold(), stem)
                out.append({"name": friendly, "path": path, "root": label, "bundle_id": stem.casefold()})
        finally:
            winreg.CloseKey(root)
    return out


_EXE_FRIENDLY = {
    "chrome": "Google Chrome",
    "msedge": "Microsoft Edge",
    "firefox": "Firefox",
    "brave": "Brave",
    "arc": "Arc",
    "opera": "Opera",
    "vivaldi": "Vivaldi",
    "spotify": "Spotify",
    "code": "Visual Studio Code",
    "code - insiders": "Visual Studio Code - Insiders",
    "cursor": "Cursor",
    "obsidian": "Obsidian",
    "discord": "Discord",
    "slack": "Slack",
    "notion": "Notion",
    "winword": "Microsoft Word",
    "excel": "Microsoft Excel",
    "powerpnt": "Microsoft PowerPoint",
    "outlook": "Outlook",
    "olk": "Outlook",
    "onenote": "OneNote",
    "ms-teams": "Microsoft Teams",
    "teams": "Microsoft Teams",
    "vlc": "VLC",
    "7zfm": "7-Zip",
    "notepad++": "Notepad++",
    "wt": "Terminal",
    "windowsterminal": "Terminal",
    "explorer": "File Explorer",
    "notepad": "Notepad",
    "mspaint": "Paint",
    "calc": "Calculator",
    "calculatorapp": "Calculator",
    "snippingtool": "Snipping Tool",
    "screenclippinghost": "Snipping Tool",
    "systemsettings": "Settings",
    "taskmgr": "Task Manager",
    "devenv": "Visual Studio",
    "pycharm64": "PyCharm",
    "idea64": "IntelliJ IDEA",
    "steam": "Steam",
    "blender": "Blender",
    "obs64": "OBS Studio",
    "zoom": "Zoom",
    "telegram": "Telegram",
    "whatsapp": "WhatsApp",
    "signal": "Signal",
    "alacritty": "Alacritty",
    "wezterm-gui": "WezTerm",
    "warp": "Warp",
}


def friendly_exe_name(exe_name: str, description: str = "") -> str:
    """Turn 'chrome.exe' or 'Spotify.exe' into the name a person says ('Google Chrome', 'Spotify')."""
    stem = os.path.splitext(os.path.basename(exe_name or ""))[0]
    if not stem:
        return description or ""
    low = stem.casefold()
    if low in _EXE_FRIENDLY:
        return _EXE_FRIENDLY[low]
    if description:
        d = _clean_app_name(description)
        if d and len(d) <= 48 and not d.lower().endswith(".exe"):
            return d
    return stem[:1].upper() + stem[1:] if stem.islower() else stem


def _scan_uwp_packages() -> list[dict]:
    """Quick scan of well-known Store / UWP apps (Spotify, WhatsApp, Photos, Clock, Sticky Notes, etc.)
    via %LOCALAPPDATA%\\Packages without spawning PowerShell."""
    if sys.platform != "win32":
        return []
    pkgs_dir = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Packages")
    if not os.path.isdir(pkgs_dir):
        return []
    known = {
        "SpotifyAB.SpotifyMusic": ("Spotify", "SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify"),
        "Microsoft.MicrosoftStickyNotes": ("Sticky Notes", "Microsoft.MicrosoftStickyNotes_8wekyb3d8bbwe!App"),
        "Microsoft.Windows.Photos": ("Photos", "Microsoft.Windows.Photos_8wekyb3d8bbwe!App"),
        "Microsoft.WindowsAlarms": ("Clock", "Microsoft.WindowsAlarms_8wekyb3d8bbwe!App"),
        "Microsoft.WindowsCamera": ("Camera", "Microsoft.WindowsCamera_8wekyb3d8bbwe!App"),
        "Microsoft.WindowsCalculator": ("Calculator", "Microsoft.WindowsCalculator_8wekyb3d8bbwe!App"),
        "Microsoft.WindowsTerminal": ("Terminal", "Microsoft.WindowsTerminal_8wekyb3d8bbwe!App"),
        "Microsoft.OutlookForWindows": ("Outlook", "Microsoft.OutlookForWindows_8wekyb3d8bbwe!Microsoft.OutlookforWindows"),
        "Microsoft.WindowsSoundRecorder": ("Sound Recorder", "Microsoft.WindowsSoundRecorder_8wekyb3d8bbwe!App"),
        "Microsoft.ScreenSketch": ("Snipping Tool", "Microsoft.ScreenSketch_8wekyb3d8bbwe!App"),
        "5319275A.WhatsAppDesktop": ("WhatsApp", "5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App"),
        "Microsoft.Todos": ("Microsoft To Do", "Microsoft.Todos_8wekyb3d8bbwe!App"),
        "Microsoft.Paint": ("Paint", "Microsoft.Paint_8wekyb3d8bbwe!App"),
        "Microsoft.WindowsNotepad": ("Notepad", "Microsoft.WindowsNotepad_8wekyb3d8bbwe!App"),
        "Microsoft.ZuneMusic": ("Media Player", "Microsoft.ZuneMusic_8wekyb3d8bbwe!Microsoft.ZuneMusic"),
    }
    out: list[dict] = []
    try:
        entries = {e.name for e in os.scandir(pkgs_dir) if e.is_dir()}
    except OSError:
        return []
    for prefix, (name, aumid) in known.items():
        if any(e.startswith(prefix + "_") for e in entries):
            out.append({
                "name": name,
                "path": f"shell:AppsFolder\\{aumid}",
                "root": "StoreApps",
                "bundle_id": _bundle_id(name),
            })
    return out


def scan_apps_win(roots=None, max_depth: int = 3) -> list[dict]:
    """[{"name", "path", "root", "bundle_id"}], first occurrence of a name wins."""
    out: list[dict] = []
    seen: set[str] = set()

    def add(name: str, path: str, root_label: str, bundle_id: str = "") -> None:
        name = _clean_app_name(name)
        if not name or _SKIP_NAME.search(name):
            return
        key = name.casefold()
        if key in seen:
            return
        seen.add(key)
        out.append({
            "name": name,
            "path": path,
            "root": root_label,
            "bundle_id": bundle_id or _bundle_id(name, path),
        })

    # 1. Curated Windows built-in apps first (direct executables like notepad.exe / calc.exe / wt.exe
    #    launch reliably and match foreground window names cleanly instead of shell:AppsFolder AUMIDs)
    for name, target, bid in BUILTIN_APPS:
        add(name, target, "Windows", bid)

    # 2. Start Menu .lnk shortcuts (most accurate user-facing app names; os.startfile opens .lnk directly)
    scan_roots = _start_menu_roots() if roots is None else roots

    def visit(folder: str, label: str, depth: int) -> None:
        try:
            entries = sorted(os.scandir(folder), key=lambda e: e.name.lower())
        except OSError:
            return
        for e in entries:
            if e.name.startswith("."):
                continue
            try:
                if e.is_dir():
                    if depth < max_depth:
                        visit(e.path, label, depth + 1)
                elif e.name.lower().endswith(".lnk"):
                    add(e.name[:-4], e.path, label)
            except OSError:
                continue

    for folder, label in scan_roots:
        visit(folder, label, 1)

    # 3. Well-known Store / UWP packages (e.g. Spotify, WhatsApp from Microsoft Store)
    for rec in _scan_uwp_packages():
        add(rec["name"], rec["path"], rec["root"], rec["bundle_id"])

    # 4. Registry App Paths
    for rec in _scan_registry_app_paths():
        add(rec["name"], rec["path"], rec["root"], rec["bundle_id"])

    return out
