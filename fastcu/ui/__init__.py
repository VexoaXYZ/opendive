"""The interface: a small capsule while listening (HUD) and a target ring, driven by engine events (docs/ui.md).

    fastcu.ui.events   the wire format (events and commands, versioned)
    fastcu.ui.engine   session records -> events; commands -> session input; the engine thread
    fastcu.ui.labels   human labels ("Opened Spotify") and short failure reasons
    fastcu.ui.mac      the macOS shell (PyObjC; imported only on the Mac, by `python -m fastcu.live --ui`)
    fastcu/ui/hud/     the page: HTML + CSS + JS, no build step, no network
"""
