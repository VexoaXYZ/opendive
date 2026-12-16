"""Windows port tests: UI Automation reader, app scanner, WinOps, Windows Hands dispatch,
zero-shot matcher, Windows HUD helpers, and live dry-run integration."""
from __future__ import annotations

import os
import subprocess
import sys

import pytest

from fastcu.live import hands as H
from fastcu.live import routes as R
from fastcu.live import windows as W
from fastcu.live import zeroshot as ZS
from fastcu.live.screen import Screen
from fastcu.mac.ax import app_matches
from fastcu.schema import Candidate, Context, NOT_YET
from fastcu.ui import win as UIW
from fastcu.win import apps as WA


# ------------------------------------------------------------------ pure Windows helpers (run on any OS)

def test_friendly_exe_name_and_app_matches():
    assert WA.friendly_exe_name("chrome.exe") == "Google Chrome"
    assert WA.friendly_exe_name("msedge.exe") == "Microsoft Edge"
    assert WA.friendly_exe_name("Spotify.exe") == "Spotify"
    assert WA.friendly_exe_name("WindowsTerminal.exe") == "Terminal"
    assert WA.friendly_exe_name("explorer.exe") == "File Explorer"
    assert WA.friendly_exe_name("custom.exe", "My Custom App (64-bit)") == "My Custom App"
    assert app_matches({"name": "Spotify", "bundle_id": "spotify", "path": r"C:\Apps\Spotify.exe"}, "spotify")
    assert app_matches({"name": "Spotify", "bundle_id": "spotify", "path": r"C:\Apps\Spotify.exe"}, r"C:\Apps\Spotify.exe")
    assert app_matches({"name": "Notepad", "bundle_id": "notepad", "path": r"C:\Windows\notepad.exe"}, "Notepad")


def test_scan_apps_win_with_custom_start_menu(tmp_path):
    sm = tmp_path / "StartMenu"
    sm.mkdir()
    (sm / "Spotify.lnk").write_bytes(b"")
    (sm / "Uninstall Spotify.lnk").write_bytes(b"")
    (sm / "ReadMe.lnk").write_bytes(b"")
    sub = sm / "Tools"
    sub.mkdir()
    (sub / "My Tool (64-bit).lnk").write_bytes(b"")
    apps = WA.scan_apps_win(roots=[(str(sm), "TestMenu")])
    names = {a["name"] for a in apps}
    assert "Spotify" in names
    assert "My Tool" in names
    assert "Uninstall Spotify" not in names
    assert "ReadMe" not in names
    assert "File Explorer" in names and "Notepad" in names and "Settings" in names


def test_parse_win_combo_and_hotkey_specs():
    vk, mods, flags = W.parse_win_combo("ctrl-shift-t")
    assert vk == ord("T") and mods == [0x11, 0x10] and flags != 0
    vk_cmd, mods_cmd, _ = W.parse_win_combo("cmd-a")
    assert vk_cmd == ord("A") and mods_cmd == [0x11]  # Cmd maps to Ctrl on Windows
    vk_win, mods_win, _ = W.parse_win_combo("win-shift-s")
    assert vk_win == ord("S") and mods_win == [0x5B, 0x10]
    with pytest.raises(ValueError):
        W.parse_win_combo("ctrl-nonexistent")

    assert UIW.win_shortcut_label("ctrl-opt-space") == "Ctrl+Alt+Space"
    assert UIW.win_shortcut_label("ctrl-opt-t") == "Ctrl+Alt+T"
    assert UIW.win_hold_label("ctrl-opt") == "Ctrl+Alt"
    mod_mask, hk_vk = UIW.win_hotkey_spec("ctrl-opt-space")
    assert (mod_mask & UIW.MOD_CONTROL) and (mod_mask & UIW.MOD_ALT) and hk_vk == 0x20
    boot = UIW.win_boot_script("ctrl-opt-space")
    assert "Ctrl+Alt+Space" in boot and UIW.CMD_PREFIX in boot


def test_place_ring_win_multimonitor_hidpi():
    # Primary: 0..2560 x 0..1440 at 1.25x DPR; Secondary: 2560..4480 x 0..1080 at 1.0x DPR
    screens = [(0.0, 0.0, 2560.0, 1440.0, 1.25), (2560.0, 0.0, 1920.0, 1080.0, 1.0)]
    i, rect = UIW.place_ring_win([125.0, 250.0, 100.0, 50.0], screens)
    assert i == 0 and rect == [100.0, 200.0, 80.0, 40.0]
    i2, rect2 = UIW.place_ring_win([2700.0, 100.0, 80.0, 40.0], screens)
    assert i2 == 1 and rect2 == [140.0, 100.0, 80.0, 40.0]


def test_routes_windows_app_aliases():
    for app_name, expected_route in (
        ("File Explorer", "route:finder.go_to_folder"),
        ("Notepad", "route:textedit.new_document"),
        ("Windows Terminal", "route:terminal.run"),
        ("PowerShell", "route:terminal.run"),
        ("Settings", "route:system_settings.search"),
    ):
        ids = {r[0] for r in R.overlay(app_name)}
        assert expected_route in ids


def test_hands_windows_dispatch_and_shortcuts():
    class FakeWinOps:
        platform = "win32"

        def __init__(self):
            self.sys_calls = []
            self.opened = []
            self.keys = []
            self.typed = []

        def front(self):
            return {"name": "Notepad", "bundle_id": "notepad", "pid": 42}

        def system_action(self, slug, shot_dir="~/Desktop"):
            self.sys_calls.append(slug)
            return True, f"did {slug}"

        def open_target(self, target, app=None):
            self.opened.append((target, app))
            return subprocess.CompletedProcess(["startfile"], 0, "", "")

        def key(self, combo):
            self.keys.append(combo)

        def type_text(self, text):
            self.typed.append(text)

        def terminal_busy(self):
            return False

    ops = FakeWinOps()
    hands = H.Hands(ops)
    ctx = Context(
        id="win-1",
        front_app="Notepad",
        candidates=[
            Candidate(id="sys:volume_down", kind="system", text="Volume down", tier="change"),
            Candidate(id="sys:airdrop", kind="system", text="Turn AirDrop on or off", tier="change"),
            Candidate(id="route:web.search", kind="route", text="Search the web", slots=["query"], tier="look"),
            Candidate(id="route:textedit.new_document", kind="route", text="New document with text", slots=["text"], tier="change"),
        ],
    )
    screen = Screen(ctx, {}, {"name": "Notepad", "bundle_id": "notepad", "pid": 42})

    # Supported Windows system action
    r = hands.execute(hands.plan(ctx.candidates[0], screen, "volume down"), dry_run=False)
    assert r.status == H.DONE and ops.sys_calls == ["volume_down"]

    # macOS-only system action reported cleanly as unsupported on Windows
    r_ad = hands.execute(hands.plan(ctx.candidates[1], screen, "airdrop"), dry_run=False)
    assert r_ad.status == H.UNSUPPORTED

    # Web search uses open_target instead of /usr/bin/open
    r_web = hands.execute(hands.plan(ctx.candidates[2], screen, "google weather"), dry_run=False)
    assert r_web.status == H.DONE and ops.opened and "google.com/search?q=weather" in ops.opened[0][0]

    # Live form on Windows translates cmd-n -> ctrl-n
    lt = hands.live(ctx.candidates[3], screen, dry_run=True)
    assert lt.form.open_key == "ctrl-n"

    # Windows Terminal is recognized as a terminal requiring confirmation
    term_ctx = Context(id="win-term", front_app="Windows Terminal", candidates=[
        Candidate(id="route:terminal.run", kind="route", text="Run shell command", slots=["command"], tier="final"),
    ])
    term_screen = Screen(term_ctx, {}, {"name": "Windows Terminal", "bundle_id": "windowsterminal", "pid": 99})
    p_term = hands.plan(term_ctx.candidates[0], term_screen, "run dir")
    assert p_term.confirm_reason == "types into a terminal"


def test_zeroshot_scores_commands():
    ctx = Context(
        id="zs-1",
        front_app="Spotify",
        candidates=[
            Candidate(id="app:Notepad", kind="app", text="Notepad", tier="look"),
            Candidate(id="sys:mute", kind="system", text="Mute or unmute sound", tier="change"),
            Candidate(id="sys:volume_down", kind="system", text="Volume down", tier="change"),
            Candidate(id="el:submit-1", kind="element", text="Submit", detail="button", tier="change"),
            Candidate(id="route:spotify.play", kind="route", text="Play", app="Spotify", slots=["query"], tier="change"),
            Candidate(id="route:type", kind="route", text="Type text", slots=["text"], tier="change"),
        ],
    )
    small = ZS.ZeroShotSmall(k=16, semantic=False).load()
    big = ZS.ZeroShotBig(small)

    for cmd, expected in (
        ("mute", "sys:mute"),
        ("turn the volume down", "sys:volume_down"),
        ("open notepad", "app:Notepad"),
        ("click submit", "el:submit-1"),
        ("play kind of blue", "route:spotify.play"),
        ("type hello world", "route:type"),
    ):
        s_row = small.score(ctx, cmd)
        b_row = big.score(ctx, cmd, s_row["shortlist"])
        assert b_row["best_cand"] == expected, f"{cmd!r} -> {b_row['best_cand']!r} (expected {expected!r})"
    # Empty utterance waits
    assert small.score(ctx, "")["fixed"][NOT_YET] > 0

    # Regression: noisy/unrecognized speech must NEVER misfire destructive system actions or random UI clicks
    from fastcu.live.policy_whenbig import WhenbigPolicy, load_settings
    from fastcu.schema import NONE

    noisy_ctx = Context(
        id="zs-noisy",
        front_app="Google Chrome",
        candidates=[
            Candidate(id="app:Notepad", kind="app", text="Notepad", tier="look"),
            Candidate(id="sys:lock_screen", kind="system", text="Lock screen", tier="change"),
            Candidate(id="sys:brightness_down", kind="system", text="Brightness down", tier="change"),
            Candidate(id="sys:mute", kind="system", text="Mute or unmute sound", tier="change"),
            Candidate(id="el:gmail-row", kind="element", text="Unread, Stripe, Talking about your invoice", detail="row", tier="change"),
            Candidate(id="tab:yt", kind="tab", text="YouTube", detail="youtube.com", tier="look"),
        ],
    )
    pol = WhenbigPolicy(small, big, load_settings("balanced"))
    for bad in ("all permed you my", "play the end of the world", "talking about you", "open or pad", "2.30 node js nvidia app"):
        pol.begin(noisy_ctx)
        ds = []
        for w in bad.split():
            ds.extend(pol.hear(w))
        ds.extend(pol.end_of_speech())
        acts = [d.answer for d in ds if d.acts]
        assert not acts, f"False positive on {bad!r}: fired {acts!r}"
        terms = [d.answer for d in ds if d.terminal]
        assert terms and terms[-1] == NONE

    # Punctuated transcripts (Parakeet/Whisper) still match tabs & apps cleanly
    pol.begin(noisy_ctx)
    ds = []
    for w in ("Switch", "to", "YouTube", "tab."):
        ds.extend(pol.hear(w))
    ds.extend(pol.end_of_speech())
    assert [d.answer for d in ds if d.acts] == ["tab:yt"]


def test_whisper_and_parakeet_streaming_adapters():
    import numpy as np
    from fastcu.live import voice as V

    # Test _text_to_hyp holds back the potentially unfinished trailing word mid-speech and strips outer punctuation
    assert V._text_to_hyp("Open Spotify.", final=False) == [("Open", 0.95)]
    assert V._text_to_hyp("Open Spotify.", final=True) == [("Open", 0.99), ("Spotify", 0.99)]
    assert V._text_to_hyp("Go to google.com!", final=True) == [("Go", 0.99), ("to", 0.99), ("google.com", 0.99)]
    assert V._is_repetitive(["node", "js", "node", "js", "node", "js"]) is True
    assert V._is_repetitive(["open", "spotify", "and", "play", "jazz", "now"]) is False

    # Test FasterWhisperRecognizer streaming lifecycle & hallucination filtering
    class FakeSeg:
        def __init__(self, text, no_speech_prob=0.05, compression_ratio=1.1, avg_logprob=-0.2):
            self.text = text
            self.no_speech_prob = no_speech_prob
            self.compression_ratio = compression_ratio
            self.avg_logprob = avg_logprob

    class FakeWM:
        def __init__(self):
            self.calls = 0

        def transcribe(self, audio, **kw):
            self.calls += 1
            if self.calls == 1:
                return [FakeSeg("open youtube")], None
            return [FakeSeg("open youtube")], None

    wrec = V.FasterWhisperRecognizer(decode_every=2)
    wrec.wm = FakeWM()
    wrec.start()
    silence = np.zeros(V.STEP, dtype=np.float32)
    assert wrec.feed(silence) == [[]]                      # silence never triggers decode
    speech = np.full(V.STEP, 0.1, dtype=np.float32)
    assert wrec.feed(speech) == [[]]
    assert wrec.feed(speech) == [[]]
    assert wrec.feed(speech) == [[("open", 0.95)]]         # 0.32s with speech -> emits stable prefix
    assert wrec.finish() == [("open", 0.99), ("youtube", 0.99)]

    # Test ParakeetRecognizer streaming lifecycle & silence gating with fake onnx_asr model
    class FakePM:
        def __init__(self):
            self.calls = 0

        def recognize(self, audio, sample_rate=16000):
            self.calls += 1
            return "Turn the volume down."

    prec = V.ParakeetRecognizer(decode_every=1)
    prec.pm = FakePM()
    prec.start()
    assert prec.feed(silence) == [[]]                      # silence never invokes ONNX runtime
    assert prec.pm.calls == 0
    assert prec.finish() == []
    prec.start()
    prec.feed(speech)
    prec.feed(speech)
    out = prec.feed(speech)
    assert out == [[("Turn", 0.95), ("the", 0.95), ("volume", 0.95)]]
    assert prec.finish() == [("Turn", 0.99), ("the", 0.99), ("volume", 0.99), ("down", 0.99)]


# ------------------------------------------------------------------ live Windows-only integration tests

@pytest.mark.skipif(sys.platform != "win32", reason="Windows-only live integration tests")
def test_live_windows_reader_ops_and_cli_dry_run():
    from fastcu.live import __main__ as cli
    from fastcu.live.see import WinSeer
    from fastcu.win.uia import WinReader
    from fastcu import skills as SK

    reader = WinReader()
    assert reader.trusted() is True
    front = reader.front()
    assert front is not None and front["pid"] > 0 and front["name"]
    assert len(reader.running_apps()) >= 1
    assert len(WA.scan_apps_win()) >= 10
    assert W.screen_off_win() == ""

    ops = W.WinOps(reader)
    shot = ops.screenshot()
    assert shot.width > 0 and shot.height > 0 and shot.png.startswith(b"\x89PNG")

    seer = WinSeer()
    assert seer.allowed() is True

    # Default browser detection works (returns a string or None, never raises)
    browser = SK.default_browser_name()
    assert browser is None or isinstance(browser, str)

    # Full CLI dry-run through real Windows UIA capture + zero-shot policy (does NOT act!)
    import io
    old_stdin = sys.stdin
    try:
        sys.stdin = io.StringIO("turn the volume down\nmute\nopen notepad\n")
        rc = cli.main(["--line", "--zeroshot", "--no-trace", "--no-fetch"])
        assert rc == 0
    finally:
        sys.stdin = old_stdin
