"""Installed applications, found by listing folders. Pure Python (no macOS package).

Reads only directory names and each bundle's Contents/Info.plist.
"""
from __future__ import annotations

import os
import plistlib

# (folder, short label kept in the sidecar)
DEFAULT_ROOTS = (
    ("/Applications", "/Applications"),
    ("/System/Applications", "/System/Applications"),
    ("/System/Applications/Utilities", "/System/Applications/Utilities"),
    ("~/Applications", "~/Applications"),
    # Safari lives in a cryptex on recent macOS; /Applications/Safari.app points at it.
    ("/System/Cryptexes/App/System/Applications", "/System/Applications"),
    # Finder is an app people name, but it is not in any Applications folder.
    ("/System/Library/CoreServices/Finder.app", "/System/Library/CoreServices"),
)


def bundle_info(app_path: str) -> dict:
    """CFBundleIdentifier and names from Info.plist; {} when unreadable."""
    try:
        with open(os.path.join(app_path, "Contents", "Info.plist"), "rb") as f:
            p = plistlib.load(f)
    except Exception:
        return {}
    return {k: str(p[k]) for k in ("CFBundleIdentifier", "CFBundleName", "CFBundleDisplayName")
            if p.get(k)}


def _app_record(path: str, root_label: str, read_bundle_ids: bool) -> dict:
    name = os.path.basename(path.rstrip("/"))[: -len(".app")]
    rec = {"name": name, "path": path, "root": root_label, "bundle_id": ""}
    if read_bundle_ids:
        rec["bundle_id"] = bundle_info(path).get("CFBundleIdentifier", "")
    return rec


def scan_apps(roots=DEFAULT_ROOTS, home: str | None = None, max_depth: int = 2,
              read_bundle_ids: bool = True) -> list[dict]:
    """[{"name", "path", "root", "bundle_id"}], first occurrence of a name wins.

    Looks `max_depth` folders deep (so "/Applications/Adobe X/Adobe X.app" is found)
    and never looks inside an .app bundle.
    """
    home = home or os.path.expanduser("~")
    out: list[dict] = []
    seen: set[str] = set()

    def visit(folder: str, label: str, depth: int) -> None:
        try:
            entries = sorted(os.scandir(folder), key=lambda e: e.name.lower())
        except OSError:
            return
        for e in entries:
            if e.name.startswith("."):
                continue
            try:
                is_dir = e.is_dir()          # follows symlinks (Safari.app is one)
            except OSError:
                continue
            if not is_dir:
                continue
            if e.name.endswith(".app"):
                add(e.path, label)
            elif depth < max_depth:
                visit(e.path, label, depth + 1)

    def add(path: str, label: str) -> None:
        rec = _app_record(path, label, read_bundle_ids)
        key = rec["name"].casefold()
        if rec["name"] and key not in seen:
            seen.add(key)
            out.append(rec)

    for root, label in roots:
        root = os.path.join(home, root[2:]) if root.startswith("~/") else root
        if root.endswith(".app"):
            if os.path.isdir(root):
                add(root, label)
        else:
            visit(root, label, 1)
    return out
