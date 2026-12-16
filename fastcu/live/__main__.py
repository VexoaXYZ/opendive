"""python -m fastcu.live: say (type) explicit steps, the evaluated policy decides, the Mac acts.

  python -m fastcu.live                                  # typed REPL, DRY RUN, whenbig policy, balanced, gate 95
  python -m fastcu.live --eagerness careful --gate 98    # careful | balanced | eager; gate 95 | 98 (dev-fitted)
  python -m fastcu.live --policy endsignal               # the previous policy (acts at a connective / end of speech)
  python -m fastcu.live --line --wps 2.5 --async-2b < cmds.txt   # paced like speech, 2B beside listening
  python -m fastcu.live --execute --apps Finder,Notes,Spotify,system
  python -m fastcu.live --voice                          # microphone (Earlybird), 2B async; see docs/live.md "Voice"
  python -m fastcu.live --ui --voice                     # the macOS interface (docs/ui.md): it ACTS by default
  python -m fastcu.live --ui --show-me                   # the interface in Show me (dry run)
  python -m fastcu.live --voice --listen                 # only print the words heard (no Mac; Earlybird only)
  python -m fastcu.live --voice-file cmd.wav --listen    # a recording through the same path (any OS)
  python -m fastcu.live --summarize live_traces/session-....jsonl     # numbers only, safe to send
  python -m fastcu.live --export live_traces/session-....jsonl --out live_traces/case-1

Typed REPL: a word is fed when a space completes it; Enter = end of speech; Ctrl-C = drop
everything pending; "stop" then Enter = the same; Ctrl-D = quit. Final-tier actions and typing into
a terminal always ask y/n, also with --execute. See docs/live.md (first session runbook).
"""
from __future__ import annotations

import argparse
import json
import os
import queue
import sys
import time as time_mod

from . import brain as B
from .pairs import DEFAULT_PAIR
from .policy_whenbig import (DEFAULT_EAGERNESS, DEFAULT_GATE, DEFAULT_TEXT_CONNECTIVE, DEFAULT_TEXT_START,
                             DEFAULT_TEXT_TYPING, EAGERNESS, GATES, TEXT_CONNECTIVES, TEXT_STARTS)
from ..livetext import TYPING_MODES

DEFAULT_POLICY = "whenbig"             # the owner's choice: change here (or --policy)
POLICIES = ("whenbig", "endsignal", "old")   # "old" = "endsignal" (the name used before)


def _default_device() -> str:
    if sys.platform == "darwin":
        return "mps"
    try:
        import torch
        if torch.cuda.is_available():
            return "cuda"
    except Exception:
        pass
    return "cpu"


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m fastcu.live", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--execute", action="store_true",
                    help="really act (default without --ui: dry run, nothing is done; with --ui acting is the default)")
    ap.add_argument("--show-me", action="store_true",
                    help="--ui: start in Show me (a dry run: it points at what it would do and does nothing). "
                         "Without it the interface starts in the settings' ui.mode (default act)")
    ap.add_argument("--line", action="store_true", help="read whole lines instead of the per-key REPL")
    ap.add_argument("--apps", default="", help="allow-list: comma-separated app names; 'system' = system "
                                                "actions, 'web' = the default browser (default: no list)")
    ap.add_argument("--policy", choices=POLICIES, default=DEFAULT_POLICY,
                    help="whenbig (default): acts mid-sentence when the 2B says the action is clear; "
                         "endsignal (or old): the previous policy (waits for a connective or end of speech)")
    ap.add_argument("--eagerness", choices=EAGERNESS, default=DEFAULT_EAGERNESS,
                    help="whenbig act threshold, fitted on dev for 1 / 2 / 3%% wrong own fires (default %(default)s)")
    ap.add_argument("--gate", choices=GATES, default=DEFAULT_GATE,
                    help="whenbig gate recall %% (95: ~2.1 2B calls per command; 98: ~3.0)")
    ap.add_argument("--no-fast-path", action="store_true",
                    help="whenbig: turn off the app-name fast path (\"open spotify\" then waits for the 2B like "
                         "any other action; default: on, it opens the app at its name with no model call)")
    ap.add_argument("--hold-text", action="store_true",
                    help="whenbig: commands that take free text (play X, search for X, run X) act only at an end "
                         "signal (the pause or 'and'), never mid-sentence")
    ap.add_argument("--live-text", action="store_true",
                    help="whenbig: type free text (type X, search for X, run X, new note X ...) as it is said; Enter "
                         "(or the route's equivalent) waits for the end decision; docs/live.md \"Live text\"")
    ap.add_argument("--no-live-text", action="store_true",
                    help="--ui: do not type free text as it is said (with --ui, live text is on by default for a "
                         "pair that has live-text settings; without --ui it is on only with --live-text)")
    ap.add_argument("--text-connective", choices=TEXT_CONNECTIVES, default=DEFAULT_TEXT_CONNECTIVE,
                    help="--live-text: a connective while typing ('and', 'then') is text unless the words after it "
                         "act on their own as a new command (own); also when the end decision on them is "
                         "another action (own+end: can cut dictation), or when that end decision is a sure action "
                         "that takes no text (own+end@m, the default since 2026-12-14, results/typing-data-v1); always "
                         "text (text); ends the step as without live text (step)")
    ap.add_argument("--text-typing", choices=TYPING_MODES, default=DEFAULT_TEXT_TYPING,
                    help="--live-text: how the running text is shown: pointer (default since 2026-12-14: the text's "
                         "first word is chosen once and kept; fewer deletions with the slot filler runs/slots-v2/final, "
                         "results/typing-data-v1; without a learned filler it falls back to agree) or agree (the words "
                         "two successive fills agree on; the pair's fitted mode)")
    ap.add_argument("--text-start", choices=TEXT_STARTS, default=DEFAULT_TEXT_START,
                    help="--live-text: when typing starts: the pair's dev-fitted signal (fitted, default; needs the "
                         "pair's live-text settings file) or the hold point, where the 2B would act on its own (hold)")
    ap.add_argument("--no-end-floor", action="store_true",
                    help="whenbig: at an end signal always take the 2B's forced choice (default: words the 2B "
                         "is all but sure are no command, like a trailing 'please', do nothing)")
    ap.add_argument("--async-2b", action="store_true",
                    help="whenbig: run the 2B on a worker thread beside listening (one call in flight, one "
                         "waiting slot; what the voice path uses). Default: synchronous (each 2B call blocks)")
    ap.add_argument("--wps", type=float, default=0.0, help="--line: pace the words at this many per second")
    ap.add_argument("--small", default=None, help="bi-encoder run or checkpoint folder (default by --policy: "
                                                  f"{B.WHENBIG_SMALL} | {B.DEFAULT_SMALL})")
    ap.add_argument("--small-device", default="cpu", help="cpu | mps (the bi-encoder is 22M parameters)")
    ap.add_argument("--k", type=int, default=None,
                    help="options shown to the 2B (the small model's top k). whenbig: 16 (default; 266 vs 438 ms per "
                         "call on the Mac, as accurate offline) or 32; endsignal: 32 (the evaluated value)")
    ap.add_argument("--big", default=None, help="2B adapter folder, or a merged folder (scripts/merge_adapter.py), "
                                                f"or 'none' (no 2B: NOT the evaluated system); default by --policy: "
                                                f"{B.WHENBIG_BIG} | {B.DEFAULT_BIG}")
    ap.add_argument("--base", default="d1-2b")
    ap.add_argument("--no-fetch", action="store_true",
                    help="do not download missing default checkpoints or slot filler files (python -m "
                         "fastcu.live.weights does it by hand)")
    ap.add_argument("--pair", default=None,
                    help="whenbig: a model pair of fastcu/live/pairs.py (its small model, 2B adapter and dev-fitted "
                         f"settings file); default {DEFAULT_PAIR} (v2 = the pair before 2026-12-14, fitted for "
                         "--eagerness balanced). --small / --big still override the folders")
    ap.add_argument("--device", default=None, help="device for the 2B: mps | cuda | cpu (default: auto)")
    ap.add_argument("--zeroshot", action="store_true",
                    help="use the built-in local zero-shot matcher (rapidfuzz / MiniLM) instead of Kinglet checkpoints "
                         "(also used automatically when Kinglet weights are not present locally)")
    ap.add_argument("--semantic", action="store_true",
                    help="with --zeroshot: also load sentence-transformers/all-MiniLM-L6-v2 for semantic matching")
    ap.add_argument("--offset-file", default=B.DEFAULT_OFFSET, help="the when-model's dev threshold file")
    ap.add_argument("--wait-offset", type=float, default=None, help="override the offset (default: from the file)")
    ap.add_argument("--slots", default=None, help="learned slot filler checkpoint folder (default: "
                    "runs/slots-v2/final, fetched when missing; runs/slots-v1/final = the one before 2026-12-14); "
                    "'none' = the word-rule heuristic")
    ap.add_argument("--tabs", action="store_true", help="also capture browser tabs (Automation permission)")
    ap.add_argument("--trace-dir", default="live_traces", help="local trace folder (ignored by git)")
    ap.add_argument("--no-trace", action="store_true")
    ap.add_argument("--stop-word", default="stop")
    ap.add_argument("--settle", type=float, default=0.3, help="seconds to wait after an action before the next capture")
    ap.add_argument("--voice", action="store_true",
                    help="speak instead of typing: the microphone through Earlybird (pip install -e '.[voice]'); "
                         "implies --async-2b")
    ap.add_argument("--voice-file", metavar="WAV", default=None,
                    help="a recording (16 kHz mono WAV or anything soundfile reads) through the voice path, paced "
                         "in real time (--voice-fast: as fast as possible); implies --async-2b")
    ap.add_argument("--voice-fast", action="store_true", help="--voice-file: do not pace the audio")
    ap.add_argument("--listen", action="store_true",
                    help="voice: only print the words and ends heard, with times (no Mac, no command models; Earlybird only), then exit")
    ap.add_argument("--mic-device", default=None,
                    help="microphone: index or name as sounddevice lists them (--mic-device list prints them). "
                         "Not given: the system's default, except that a Bluetooth headset is passed over for the "
                         "computer's own microphone (it opens at once and sounds better); 'default': the system's "
                         "default whatever it is")
    ap.add_argument("--eos-ms", type=int, default=500, help="voice: silence that ends an utterance (ms)")
    ap.add_argument("--voice-save", nargs="?", const="", default=None, metavar="DIR",
                    help="voice: keep the audio of every utterance on this computer (one WAV each + manifest.jsonl; "
                         "default folder ~/Library/Application Support/OpenDive/recordings). Never sent anywhere; "
                         "for comparing speech models on your own voice. Off unless given")
    ap.add_argument("--no-see", action="store_true",
                    help="do not look at the screen: Spotify's results are found through the accessibility tree "
                         "only (by default the Spotify window is grabbed in memory and read on this Mac; "
                         "nothing is saved or sent)")
    ap.add_argument("--no-voice-final", action="store_true",
                    help="voice (with a memory in use): do not let the recogniser's final reading of a command "
                         "correct the step that is not acted on yet when it differs from the words emitted")
    ap.add_argument("--commit", default=None,
                    help="voice: when a heard word is final enough to act on. Presets (results/voice-v1): final "
                         "(default: the word is complete and the model 90%% sure of it or it was unchanged for 320 ms), "
                         "early (90%% sure or unchanged 320 ms, also mid-word: faster, more revised words), safe "
                         "(slower, fewest revisions); or a rule like s4, c0.9|s4, s4+done (fastcu/live/voice.py)")
    ap.add_argument("--asr", choices=("auto", "parakeet", "whisper", "earlybird"), default="auto",
                    help="voice: speech recognizer backend: auto (parakeet / whisper on Windows GPU when installed, "
                         "else earlybird), parakeet (NVIDIA Parakeet-TDT-0.6B-v2, fastest), whisper "
                         "(faster-whisper large-v3-turbo, best for regional accents + name biasing), or earlybird")
    ap.add_argument("--whisper-model", default=None,
                    help="voice (--asr whisper): faster-whisper model name (default: large-v3-turbo; e.g. distil-large-v3)")
    ap.add_argument("--earlybird", default=None,
                    help="voice: Earlybird weights, a Hugging Face repo or a local folder (default "
                         "sahilmahendrakar/Earlybird-29M, downloaded once into the HF cache)")
    ap.add_argument("--voice-threads", type=int, default=1, help="voice: CPU threads for Earlybird")
    ap.add_argument("--ui", action="store_true",
                    help="the macOS interface (docs/ui.md): a small capsule while listening, the target ring, a "
                         "menu-bar item. It ACTS by default (settings ui.mode; risky actions always ask); "
                         "--show-me starts in Show me (dry run)")
    ap.add_argument("--ui-shortcut", default="ctrl-opt-space",
                    help="--ui: the key that starts listening (and stops everything while active)")
    ap.add_argument("--ui-listen", action="store_true",
                    help="--ui: start listening at launch (as if the shortcut was pressed); with --voice-file the "
                         "file plays through the interface (a test of the voice path without a microphone)")
    ap.add_argument("--ui-keep-warm", type=float, default=180.0, metavar="S",
                    help="--ui: warm the 2B up whenever it has not run for S seconds, so macOS keeps its weights in "
                         "memory (one ~0.3 s call; 0: off; default 180)")
    ap.add_argument("--ui-type-shortcut", default="ctrl-opt-t",
                    help="--ui: the second key, which opens the capsule's text field for a typed command "
                         "(default ctrl-opt-t; 'none': no such key, click the capsule or use the menu)")
    ap.add_argument("--ui-hold", default="ctrl-opt",
                    help="--ui: modifier keys that listen only while they are held alone, and end the command when "
                         "let go (default ctrl-opt; 'none': off)")
    ap.add_argument("--settings", metavar="PATH", default=None,
                    help="fastcu settings file (default: $FASTCU_SETTINGS, else ~/.config/fastcu/settings.toml; "
                         "docs/handoff.md)")
    ap.add_argument("--set", metavar="KEY=VALUE", action="append", default=[], dest="set_",
                    help="override one setting for this run, e.g. --set handoff.mode=online (repeatable)")
    ap.add_argument("--local-only", action="store_true",
                    help="hand-offs stay local for this run whatever the settings say (nothing is sent online)")
    ap.add_argument("--memory", metavar="PATH", nargs="?", const="", default=None,
                    help="use the owner's memory file (fastcu.memory: people's emails, the names you use for apps "
                         "and sites) and the rules that read it: \"open my browser\", \"go to gmail\", \"write a "
                         "draft to sam\", \"remember that ...\". On with --ui; without --ui only with this flag. "
                         "PATH: another file than ~/.config/fastcu/memory.toml")
    ap.add_argument("--no-memory", action="store_true", help="--ui: run without the memory file and its rules")
    ap.add_argument("--no-name-bias", action="store_true",
                    help="--voice with the memory in use: do not lean the recogniser to known names (people, "
                         "sites, installed apps; fastcu/live/namebias.py)")
    ap.add_argument("--summarize", metavar="TRACE", help="print the shareable summary of a trace and exit")
    ap.add_argument("--export", metavar="TRACE", help="write a trace as a golden-format set (with --out) and exit")
    ap.add_argument("--out", default="", help="folder for --export")
    return ap


def make_handoff(a, extra_stop=None, env=None):
    """The hand-off controller from the settings (defaults < file < environment < --set). Raises
    fastcu.settings.SettingsError on a bad file or flag. Local unless handoff.mode is online and it can be used."""
    from .. import settings as ST
    from ..agent import Handoff
    cfg = ST.load(a.settings, env=env, cli=ST.parse_assignments(a.set_))
    return Handoff(cfg, local_only=a.local_only, env=env, extra_stop=extra_stop)


def ui_mode(a, values: dict) -> str:
    """The interface's start mode: --show-me > --execute > the settings' ui.mode (default "act")."""
    if a.show_me:
        return "show"
    if a.execute:
        return "act"
    return values.get("ui.mode", "act")


def handoff_line(ho) -> str:
    st = ho.status()
    if st["mode"] == "online":
        return f"hand-off: online ({st['label']}): screenshots, the front app's name and the command are sent"
    return "hand-off: local only (nothing is sent online)" + (f"; {ho.startup_note}" if ho.startup_note else "")


class NoBig:
    """--big none: the small model's own best candidate stands in for the 2B. NOT the evaluated
    system (that is 51.6%-era behaviour without the 2B); for checking capture and hands only."""

    def __init__(self, small):
        self.small = small

    def score(self, context, pending, shortlist):
        return self.small.score(context, pending)


def main(argv=None) -> int:
    a = build_parser().parse_args(argv)
    from . import trace as TR
    if a.summarize:
        print(json.dumps(TR.summarize(TR.read(a.summarize)), indent=1))
        return 0
    if a.export:
        if not a.out:
            print("--export needs --out FOLDER", file=sys.stderr)
            return 2
        n_ctx, n_cmd = TR.export(TR.read(a.export), a.out)
        print(f"wrote {n_ctx} contexts and {n_cmd} commands to {a.out} (gold = what the system did: review it)")
        return 0
    from ..settings import SettingsError
    try:
        handoff = make_handoff(a)
    except SettingsError as e:
        print(f"settings: {e}", file=sys.stderr)
        return 2
    voice = None
    if a.voice or a.voice_file:
        try:
            voice = make_voice_source(a)
        except Exception as e:
            from .voice import VoiceUnavailable
            if not isinstance(e, (VoiceUnavailable, ValueError, OSError)):
                raise
            print(f"voice: {e}", file=sys.stderr)
            return 2
        if voice is None:                   # --mic-device list
            return 0
        if a.listen:
            return listen(voice)

    from ..mac import permissions as P
    from .hands import Hands
    from .policy import Policy
    from .screen import Capturer
    from .session import Session
    from .speech import KeyboardSource, LineSource

    is_win = sys.platform == "win32"
    if a.device is None:
        a.device = _default_device()

    if is_win:
        from ..win.apps import scan_apps_win
        from ..win.tabs import fetch_all_tabs_win
        from ..win.uia import WinReader, WinUnavailable
        from .windows import WinOps
        try:
            reader = WinReader()
        except WinUnavailable as e:
            print(f"cannot run the live loop: {e}", file=sys.stderr)
            return P.EXIT_NOT_MAC
        ops = WinOps(reader)
        app_scanner, tab_fetcher = scan_apps_win, fetch_all_tabs_win
    else:
        from ..mac.ax import MacReader, MacUnavailable
        from .macos import MacOps
        try:
            reader = MacReader()
        except MacUnavailable as e:
            print(f"cannot run the live loop: {e}", file=sys.stderr)
            return P.EXIT_NOT_MAC
        if not reader.trusted():
            reader.prompt_trust()
            print(P.accessibility_help(), file=sys.stderr)
            return P.EXIT_ACCESSIBILITY
        ops = MacOps(reader)
        app_scanner, tab_fetcher = None, None
    if a.policy == "old":
        a.policy = "endsignal"
    whenbig = a.policy == "whenbig"
    if a.live_text and not whenbig:
        print("--live-text is for the whenbig policy", file=sys.stderr)
        return 2
    pair = None
    if a.pair:
        from .pairs import pair as model_pair
        if not whenbig:
            print("--pair is for the whenbig policy", file=sys.stderr)
            return 2
        try:
            pair = model_pair(a.pair)
        except ValueError as e:
            print(str(e), file=sys.stderr)
            return 2
    if a.ui and whenbig and not (a.no_live_text or a.hold_text or a.live_text):
        # the interface types free text as it is said: the default since the real typing check on the Mac
        # (2026-12-15); a pair without live-text settings (v2) keeps the old behaviour
        from .pairs import live_text_settings_path
        a.live_text = live_text_settings_path(a.pair or DEFAULT_PAIR) is not None
    use_zeroshot = bool(a.zeroshot)
    explicit_models = a.small is not None or a.big is not None
    a.small = a.small or (pair["small_ckpt"] if pair else B.WHENBIG_SMALL if whenbig else B.DEFAULT_SMALL)
    a.big = a.big or (pair["adapter"] if pair else B.WHENBIG_BIG if whenbig else B.DEFAULT_BIG)
    keyboard = None if a.ui or a.line or voice is not None or not sys.stdin.isatty() else KeyboardSource()
    asynchronous = whenbig and a.big != "none" and not use_zeroshot and (a.async_2b or voice is not None)
    if voice is not None and not asynchronous and not use_zeroshot:
        print("WARNING: voice with a synchronous policy: listening stalls during every 2B call "
              "(use the default whenbig policy with a 2B for the asynchronous path)", file=sys.stderr)
    try:
        offset, settings = None, None
        if whenbig and not use_zeroshot and not a.no_fetch:
            # a pair's default checkpoints that are missing: fetched from the private weights repo
            # (Hugging Face sign-in, no AWS) and checked against the sha256 in pairs.py
            from . import weights as WT
            from .pairs import pair as model_pair
            pname = a.pair or DEFAULT_PAIR
            pp = model_pair(pname)
            if (a.small, a.big) == (pp["small_ckpt"], pp["adapter"]) and "missing" in WT.status(pname).values():
                try:
                    WT.ensure(pname, log=lambda m: print(m, file=sys.stderr))
                except WT.WeightsError as e:
                    if not explicit_models:
                        print(f"note: Kinglet weights are not available locally ({e}). "
                              "Falling back to built-in zero-shot mode (--zeroshot).", file=sys.stderr)
                        use_zeroshot = True
                    else:
                        print(f"cannot fetch the models: {e}", file=sys.stderr)
                        return 2
        if whenbig:
            from .policy_whenbig import load_settings
            from .policy_whenbig import DEFAULT_OPTIONS
            a.k = a.k or DEFAULT_OPTIONS
            settings = load_settings(a.eagerness, a.gate, fast_path=not a.no_fast_path, options=a.k,
                                     end_floor=not a.no_end_floor, pair=a.pair or DEFAULT_PAIR,
                                     hold_text=a.hold_text, live_text=a.live_text,
                                     text_connective=a.text_connective, text_start=a.text_start,
                                     text_typing=a.text_typing)
            if not use_zeroshot and a.big != "none":
                try:
                    B.check_whenbig_adapter(a.big, a.small)
                except B.BrainError as e:
                    if not explicit_models and "not found at" in str(e):
                        print("note: Kinglet weights are not present locally; using built-in zero-shot mode (--zeroshot).",
                              file=sys.stderr)
                        use_zeroshot = True
                    else:
                        raise
        else:
            offset = a.wait_offset if a.wait_offset is not None else B.load_offset(a.offset_file)
        if use_zeroshot:
            from .zeroshot import ZeroShotBig, ZeroShotSmall
            small = ZeroShotSmall(k=a.k or 16, semantic=a.semantic).load()
            big, merged = ZeroShotBig(small), False
            asynchronous = False
            print(f"models: local zero-shot ({'MiniLM + rapidfuzz' if small.embedder else 'rapidfuzz'}; "
                  f"fast path + skills active)", file=sys.stderr)
        else:
            small = B.BiencWhen(a.small, device=a.small_device, k=a.k or 32).load()
            if a.big == "none":
                print("WARNING: --big none: no 2B, the small model picks too. This is NOT the evaluated system.",
                      file=sys.stderr)
                big, merged = NoBig(small), None
            else:
                big = B.D1Which(a.big, base=a.base, device=a.device).load()
                merged = big.merged
                print(f"2B loaded in {big.load_s:.1f} s ({'merged' if merged else 'adapter'}); warm-up "
                      f"{big.warm_up():.0f} ms", file=sys.stderr)
    except B.BrainError as e:
        print(f"cannot load the models: {e}", file=sys.stderr)
        return 2
    except ValueError as e:                 # e.g. --live-text on a pair without live-text settings
        print(str(e), file=sys.stderr)
        return 2

    allow = {x.strip() for x in a.apps.split(",") if x.strip()} or None
    # without --ui: dry run unless --execute (unchanged). With --ui: the interface acts by default (ui_mode)
    dry_run = (ui_mode(a, handoff.values) != "act") if a.ui else not a.execute
    trace = TR.Trace(None if a.no_trace else a.trace_dir)
    trace.log("session", dry_run=dry_run, device=a.device, small_device=a.small_device, merged=merged,
              wait_offset=offset, big=("none" if a.big == "none" else os.path.basename(os.path.normpath(a.big))),
              k=a.k, allow_apps_n=len(allow or ()), tabs=a.tabs, policy=a.policy,
              pair=(a.pair or DEFAULT_PAIR) if whenbig else None,
              eagerness=settings.eagerness if settings else None, gate=settings.gate if settings else None,
              theta=settings.theta if settings else None, tau=settings.tau if settings else None,
              big_mode=("async" if asynchronous else "sync") if whenbig else None,
              live_text=settings.live_text if settings else None,
              text_connective=settings.text_connective if settings and settings.live_text else None,
              text_start=settings.text_start if settings and settings.live_text else None,
              handoff_mode=handoff.mode, handoff_provider=handoff.values.get("handoff.provider"))
    ui = None
    if a.ui:                                # the interface sees every trace record and when the 2B is busy
        from ..ui.engine import ObservedBig, Translator
        ui_out = queue.Queue()
        ui = Translator(ui_out.put, mode="show" if dry_run else "act")
        big = ObservedBig(big, ui)
    events = queue.Queue() if asynchronous else None
    if whenbig:
        from .policy_whenbig import WhenbigPolicy
        from .session import BigWorker
        policy = WhenbigPolicy(small, big, settings, launch=BigWorker(big, events) if asynchronous else None)
    else:
        policy = Policy(small, big, wait_offset=offset)
    cap_kw = {}
    if app_scanner is not None:
        cap_kw["app_scanner"] = app_scanner
    if tab_fetcher is not None:
        cap_kw["tab_fetcher"] = tab_fetcher
    capturer = Capturer(reader, tabs=a.tabs, **cap_kw)
    from . import slots as SL
    slots_path = a.slots if a.slots is not None else SL.DEFAULT_LEARNED
    if not a.no_fetch and not use_zeroshot:  # a registered slot filler (pairs.py SLOT_FILLERS): fetched + sha256-checked
        from . import weights as WT
        try:
            WT.ensure_slot_filler(slots_path, log=lambda m: print(m, file=sys.stderr))
        except WT.WeightsError as e:
            if a.slots is None:
                print(f"note: learned slot filler unavailable ({e}); using heuristic word rule.", file=sys.stderr)
                slots_path = "none"
            else:
                print(f"cannot fetch the slot filler: {e} (--slots none: the word rule)", file=sys.stderr)
                return 2
    filler = None if (use_zeroshot and a.slots is None) else SL.load_learned(slots_path)
    if filler is None and a.slots not in (None, "none"):
        print(f"cannot load the slot filler {a.slots!r} (meta.json, encoder/, head.pt)", file=sys.stderr)
        return 2
    print(f"slots: {'learned (' + slots_path + ')' if filler else 'heuristic (word rule)'}", file=sys.stderr)
    trace.log("slots", source="learned" if filler else "heuristic",
              path="/".join(os.path.normpath(slots_path).split(os.sep)[-2:]) if filler else None)
    hands = Hands(ops, allow_apps=allow, slots=filler)
    if sys.platform in ("darwin", "win32") and not a.no_see:
        why = ""
        try:
            from .see import Seer, WinSeer
            eyes = WinSeer() if is_win else Seer()
            if eyes.allowed():
                hands.see = eyes
            else:
                why = "Screen Recording is not allowed for this terminal (nothing was asked for)"
        except Exception as e:                       # no Vision/PIL, no numpy: the accessibility tree alone
            why = f"{type(e).__name__}: {e}"
        print("eyes: " + ("on (Spotify's window is looked at in memory; nothing is saved or sent)"
                          if hands.see is not None else f"off ({why})"), file=sys.stderr)
        trace.log("eyes", on=hands.see is not None, why=why or None)
    if (a.ui or a.memory is not None) and not a.no_memory:
        from .. import memory as MEM, skills as SK
        mem = MEM.Memory.load(a.memory or None)
        SK.use(mem, SK.default_browser_name())
        print(f"memory: {mem.path} ({len(mem.people)} people, {len(mem.apps)} apps, {len(mem.sites)} sites)"
              + (f"  [{mem.problem}]" if mem.problem else ""))
        if getattr(voice, "listener", None) is not None:   # known names as they are written (skills.rewrite_heard)
            voice.listener.rewrite = SK.rewrite_heard
            voice.listener.revise_at_end = not a.no_voice_final    # the final reading corrects the unfinished step
        rec = getattr(voice, "rec", None)
        if rec is not None and hasattr(rec, "set_names") and not a.no_name_bias:
            def names_to_voice(first=False):           # known names: Earlybird leans to them (namebias.py)
                try:
                    apps = [x.get("name", "") for x in (capturer._scan() or [])]
                    n = rec.set_names(SK.known_names(apps))
                    if first:
                        print(f"voice: leans to {n} spellings of known names (people, sites, apps; --no-name-bias: off)",
                              file=sys.stderr)
                except Exception as e:                 # never a reason not to start
                    print(f"voice: known names not used ({type(e).__name__}: {e})", file=sys.stderr)
            names_to_voice(first=True)
            SK.on_change(names_to_voice)

    def ask(q: str) -> bool:
        if keyboard is not None:
            return keyboard.ask(q)
        try:
            return input(q + " [y/N] ").strip().lower() == "y"
        except EOFError:
            return False

    if keyboard is not None:                # the REPL: a key pressed while the online agent runs stops it
        from ..agent.handoff import terminal_key_pressed
        handoff.extra_stop = lambda: terminal_key_pressed(sys.stdin)
    sess = Session(policy, capturer, hands, trace=trace, ask=ask, dry_run=dry_run,
                   stop_words=(a.stop_word,), settle_s=a.settle, small=small, events=events, observer=ui,
                   handoff=handoff)
    mode = ("EXECUTE" if not dry_run else "SHOW ME (dry run; the menu's Act switches)" if a.ui
            else "DRY RUN (nothing is done; --execute to act)")
    how = (f"policy whenbig: {settings.describe()}, 2B {'async' if asynchronous else 'sync'}" if whenbig
           else f"policy endsignal: wait offset {offset:.2f}")
    print(f"fastcu live: {mode}. {how}. allow-list: {sorted(allow) if allow else 'none'}."
          + (f" trace: {trace.path}" if trace.path else ""), file=sys.stderr)
    print(handoff_line(handoff), file=sys.stderr)
    if ui is not None:
        from ..ui.engine import Engine
        if is_win:
            from ..ui import win as UI
            from .windows import screen_off_win as screen_off
        else:
            from ..ui import mac as UI
            from .macos import screen_off
        engine = Engine(sess, ui, voice=voice, screen_off=screen_off)
        engine.listen_at_start = a.ui_listen
        engine.keep_warm_s = a.ui_keep_warm
        return UI.run(engine, ui_out, shortcut=a.ui_shortcut,
                      type_shortcut="" if a.ui_type_shortcut.lower() in ("", "none", "off") else a.ui_type_shortcut,
                      hold="" if a.ui_hold.lower() in ("", "none", "off") else a.ui_hold)
    source = voice or keyboard or LineSource(sys.stdin, wps=a.wps)
    if voice is not None:
        print("listening: speak a command, pause to end it; Ctrl-C drops everything pending", file=sys.stderr)
    try:
        sess.run(source)
    except KeyboardInterrupt:
        sess.drop("ctrl-c")
    print(f"\nbye. trace: {trace.path}" if trace.path else "\nbye.", file=sys.stderr)
    return 0


def make_voice_source(a):
    """The voice SpeechSource from the CLI flags (raises voice.VoiceUnavailable with an install hint).
    None after --mic-device list."""
    from . import voice as V
    if a.mic_device == "list":
        print(V.list_devices())
        return None
    rule = V.CommitRule.parse(a.commit or V.DEFAULT_COMMIT)
    if a.voice_file:
        if not os.path.exists(a.voice_file):
            raise V.VoiceUnavailable(f"no such file: {a.voice_file}")
        audio = V.WavInput(a.voice_file, realtime=not a.voice_fast)
    else:
        V.MicInput.check()                  # before the model loads: fail fast without sounddevice
        audio = V.MicInput(device=a.mic_device, log=lambda s: print(s, file=sys.stderr))
    asr = getattr(a, "asr", "auto")
    if asr == "auto":
        if a.earlybird is not None or getattr(V.EarlybirdRecognizer, "__module__", "") != V.__name__:
            asr = "earlybird"
        elif sys.platform == "win32":
            import importlib.util as _iu
            if _iu.find_spec("onnx_asr") is not None:
                asr = "parakeet"
            elif _iu.find_spec("faster_whisper") is not None:
                asr = "whisper"
            else:
                asr = "earlybird"
        else:
            asr = "earlybird"
    if asr == "whisper":
        rec = V.FasterWhisperRecognizer(model=getattr(a, "whisper_model", None) or V.FasterWhisperRecognizer.DEFAULT_WHISPER)
        rec_label = f"Whisper ({rec.model})"
    elif asr == "parakeet":
        rec = V.ParakeetRecognizer()
        rec_label = f"Parakeet ({rec.model})"
    else:
        rec = V.EarlybirdRecognizer(a.earlybird or V.DEFAULT_MODEL, threads=a.voice_threads)
        rec_label = "Earlybird"
    t = time_mod.perf_counter()
    rec.load()
    ms = rec.warm_up()
    unit = "per 80 ms step" if asr == "earlybird" else "per 1 s decode"
    print(f"voice: {rec_label} loaded in {time_mod.perf_counter() - t:.1f} s (warm-up {ms:.0f} ms {unit}); commit "
          f"{a.commit or V.DEFAULT_COMMIT} ({rule.name}), end of speech after {a.eos_ms} ms; input "
          f"{a.voice_file or 'microphone ' + str(a.mic_device or '(default)')}", file=sys.stderr)
    src = V.VoiceSource(audio, rec, rule=rule, eos_ms=a.eos_ms, log=lambda s: print(s, file=sys.stderr))
    if a.voice_save is not None:
        src.recordings = V.Recordings(a.voice_save or None, info={"model": getattr(rec, "model", "")},
                                      log=src.log)
        print(f"voice: keeping the audio of each utterance in {src.recordings.folder} (this computer only)",
              file=sys.stderr)
    return src


def listen(source) -> int:
    """--listen: the events as the session would get them, with the time since the start."""
    t0 = time_mod.monotonic()
    try:
        for ev in source.events():
            print(f"{ev.t - t0:7.2f}s  {ev.kind}" + (f"  {ev.text}" if ev.text else ""), flush=True)
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
