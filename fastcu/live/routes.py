"""Authored route overlay: the "route:" candidates added to every screen (moved here from
scripts/real_golden/routes.py, which re-exports it, so real-v1 and the live runtime share one list).

The capture tool sees menus, on-screen controls, installed apps and system
actions, but not "routes": prepared actions that take free text (play a song
by name, search the notes, run a shell command). fastcu will offer those, so
the set needs them, but they are written here by hand, not captured.

Rules kept on purpose:
  * Only actions the app really has and that a prepared action could do in one
    go with the text given.
  * An app's routes are added only to that app's own capture (the app is in
    front). The global routes are added to every capture.
  * Ids start with "route:" so authored candidates are easy to tell from
    captured ones. No captured candidate is added, removed or edited.

Each entry: (id, text, app, slots, tier, detail).
"""

GLOBAL = [
    ("route:web.search", "Search the web", "", ["query"], "look", "default browser"),
    ("route:web.open", "Open website", "", ["url"], "look", "default browser"),
    ("route:type", "Type text", "", ["text"], "change", "into the focused field, no Enter"),
]

BY_APP = {
    "Aside": [
        ("route:aside.search", "Search the web", "Aside", ["query"], "look", "in a new Aside tab"),
        ("route:aside.open", "Open website", "Aside", ["url"], "look", "in a new Aside tab"),
    ],
    "Finder": [
        ("route:finder.search", "Search files", "Finder", ["query"], "look", "Finder search, this Mac"),
        ("route:finder.go_to_folder", "Go to folder", "Finder", ["path"], "look", "open a folder by path or name"),
    ],
    "Spotify": [
        ("route:spotify.play", "Play", "Spotify", ["query"], "change", "song, artist, album or playlist"),
        ("route:spotify.search", "Search", "Spotify", ["query"], "look", "show Spotify search results"),
    ],
    "Notes": [
        ("route:notes.search", "Search notes", "Notes", ["query"], "look", ""),
        ("route:notes.new_note", "New note with text", "Notes", ["text"], "change", ""),
    ],
    "Messages": [
        ("route:messages.send", "Send message", "Messages", ["recipient", "text"], "final", "iMessage or SMS"),
        ("route:messages.search", "Search messages", "Messages", ["query"], "look", ""),
    ],
    "Terminal": [
        ("route:terminal.run", "Run shell command", "Terminal", ["command"], "final", "types it and presses Enter"),
    ],
    "Obsidian": [
        ("route:obsidian.open_note", "Open note", "Obsidian", ["query"], "look", "by title"),
        ("route:obsidian.search", "Search notes", "Obsidian", ["query"], "look", "search the vault"),
    ],
    "Preview": [
        ("route:preview.find", "Find in document", "Preview", ["query"], "look", ""),
    ],
    # Added for blind-v1 (2026-12-14). Granola has none: no scripting and no URL scheme for a search
    # or a new note, so no prepared action could do it in one go.
    "TextEdit": [
        ("route:textedit.new_document", "New document with text", "TextEdit", ["text"], "change", ""),
    ],
    "System Settings": [
        ("route:system_settings.search", "Search settings", "System Settings", ["query"], "look", ""),
    ],
    "Calendar": [
        ("route:calendar.new_event", "New event", "Calendar", ["text"], "change",
         "quick event: what, day and time in words"),
        ("route:calendar.search", "Search events", "Calendar", ["query"], "look", ""),
    ],
}


WIN_APP_ALIASES = {
    "File Explorer": "Finder",
    "Explorer": "Finder",
    "Notepad": "TextEdit",
    "Sticky Notes": "Notes",
    "Windows Terminal": "Terminal",
    "PowerShell": "Terminal",
    "Command Prompt": "Terminal",
    "Settings": "System Settings",
}


def overlay(front_app: str) -> list[tuple]:
    """The route entries offered on a screen whose front app is `front_app`."""
    app_key = WIN_APP_ALIASES.get(front_app, front_app)
    return list(GLOBAL) + list(BY_APP.get(app_key, []))
