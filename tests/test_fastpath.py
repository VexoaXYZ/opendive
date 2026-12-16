"""fastcu.fastpath: the app-name fast path ("open spotify" -> Spotify at "spotify", no model call)."""
import pytest

from fastcu import fastpath as F
from fastcu.schema import Candidate, load_commands, load_contexts, expand

CANDS = [Candidate("app:Spotify", "app", "Spotify", tier="look"),
         Candidate("app:System Settings", "app", "System Settings", tier="look"),
         Candidate("app:Music", "app", "Music", tier="look"),
         Candidate("menu:finder.file.open", "menu", "File > Open"),
         Candidate("menu:music.x", "menu", "Music")]


@pytest.mark.parametrize("words,want", [
    ("open spotify", "app:Spotify"), ("Open Spotify,", "app:Spotify"), ("and open spotify", "app:Spotify"),
    ("and then launch spotify", "app:Spotify"), ("could you open spotify", "app:Spotify"),
    ("um switch over to system settings", "app:System Settings"), ("go to music", "app:Music"),
    ("open the spotify app", "app:Spotify"), ("open spotify app", "app:Spotify"), ("pull up my music app", "app:Music"),
    ("open", None), ("spotify", None), ("open the spotify", None), ("open spot", None), ("open system", None),
    ("play spotify", None), ("open spotify settings", None), ("open file", None), ("close spotify", None),
    ("open the music folder", None), ("and", None), ("", None)])
def test_app_hit(words, want):
    assert F.app_hit(CANDS, words.split()) == want


def test_only_app_candidates_count():
    assert F.app_hit([c for c in CANDS if c.kind != "app"], ["open", "music"]) is None




def test_app_names_as_a_recogniser_writes_them():
    """Voice only (the policy asks after app_hit, with the owner's memory in use). From a probe of Earlybird on
    synthetic speech and the owner's try-out (2026-12-15): names come back split or one sound off."""
    from fastcu.schema import Candidate
    apps = ["Arc", "Aside", "CapCut", "Cap", "TextEdit", "Messages", "Steam", "System Settings", "Automator",
            "Mail", "Granola", "Spotify", "Preview", "zoom.us"]
    cands = [Candidate(id=f"app:{a.lower().replace(' ', '-')}", kind="app", text=a, tier="look") for a in apps]

    def heard(text):
        return F.app_heard(cands, text.split())
    assert heard("open cap cut") == ("app:capcut", "letters") and heard("open text edit") == ("app:textedit", "letters")
    assert heard("open a side") == ("app:aside", "letters") and heard("launch pre view") == ("app:preview", "letters")
    assert heard("open ark") == ("app:arc", "sound") and heard("open massages") == ("app:messages", "near")
    assert heard("and then open grandola") == ("app:granola", "near")
    assert heard("open the cap cut app") == ("app:capcut", "letters") and heard("open zoom") == ("app:zoom.us", "letters")
    for text in ("open system", "open text", "open the ark", "open a sign", "open door", "open",
                 "play ark", "open mail box", "open settings", "open automata"):
        assert heard(text) is None, text
