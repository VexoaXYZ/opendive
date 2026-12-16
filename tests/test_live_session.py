"""fastcu.live.session / speech / trace / __main__: the loop with scripted input on the simulated Mac,
with scripted models (the policy itself is tested in test_live_policy.py)."""
import io
import json

import pytest

from fastcu.live import __main__ as cli
from fastcu.live import hands as H
from fastcu.live import trace as TR
from fastcu.live.macos import MacOps
from fastcu.live.policy import Policy, row_from_scores
from fastcu.live.screen import Capturer
from fastcu.live.session import Session
from fastcu.live.speech import END, STOP, WORD, KeyboardSource, LineSource, VoiceSource, WordEvent
from fastcu.mac import ax
from fastcu.schema import HANDOFF, NONE, NOT_YET, load_commands, load_contexts, validate

from test_live_hands import finder_menubar, finder_window
from fake_macos import World


class Model:
    """pending -> {candidate id or special: score}; everything else low; unknown prefixes wait."""

    def __init__(self, table):
        self.table, self.calls = table, []

    def score(self, context, pending, shortlist=None):
        self.calls.append(pending)
        ids = [c.id for c in context.candidates]
        s = {**{i: -10.0 for i in ids}, NOT_YET: 0.0, HANDOFF: -9.0, NONE: -9.0}
        s.update({k: v for k, v in self.table.get(pending, {NOT_YET: 5.0}).items() if k in s})
        row = row_from_scores(s, ids)
        row["shortlist"] = ids[:32]
        return row


@pytest.fixture
def world(monkeypatch, tmp_path):
    w = World()
    w.add_app("Finder", "com.apple.finder", 400, finder_menubar(), finder_window(), front=True)
    w.launchable["Spotify"] = ("com.spotify.client", 700, None, None)
    w.install(monkeypatch)
    d = tmp_path / "Spotify.app"
    d.mkdir()
    w.installed = [{"name": "Spotify", "path": str(d), "root": str(tmp_path), "bundle_id": "com.spotify.client"}]
    return w


def make(world, tmp_path, small, big, dry_run=True, ask=None, allow=None):
    reader = ax.MacReader()
    out = []
    sess = Session(Policy(Model(small), Model(big)), Capturer(reader, app_scanner=lambda: world.installed),
                   H.Hands(MacOps(reader), allow_apps=allow), trace=TR.Trace(str(tmp_path / "traces")),
                   out=out.append, ask=ask, dry_run=dry_run, settle_s=0)
    return sess, out


NF = "menu:finder.file.new_folder"
TRASH = "menu:finder.finder.empty_trash"


def say(sess, line):
    sess.run(LineSource([line]))


def test_dry_run_decides_and_does_nothing(world, tmp_path):
    sess, out = make(world, tmp_path, {"new folder": {NF: 9.0}}, {"new folder": {NF: 0.9}})
    say(sess, "new folder")
    text = "\n".join(out)
    assert "-> wait" in text and f"-> {NF}" in text and "[dry_run] menu File > New Folder" in text
    assert world.performed == []
    ev = TR.read(sess.trace.path)
    assert [e["event"] for e in ev][:3] == ["capture", "word", "decision"]
    assert {"capture", "word", "decision", "plan", "result", "end"} <= {e["event"] for e in ev}
    assert all("t" in e for e in ev)


def test_execute_acts_and_the_next_step_gets_a_fresh_capture(world, tmp_path):
    small = {"open spotify": {"app:Spotify": 3.0, NOT_YET: 4.0}, "and new folder": {NF: 9.0}}
    big = {"open spotify": {"app:Spotify": 0.9}, "and new folder": {NF: 0.9}}
    sess, out = make(world, tmp_path, small, big, dry_run=False)
    say(sess, "open spotify and new folder")
    assert world.opened == ["Spotify"]                  # decided at "and", one word late
    caps = [e for e in TR.read(sess.trace.path) if e["event"] == "capture"]
    assert [c["front"]["name"] for c in caps] == ["Finder", "Spotify"]
    dec = [e for e in TR.read(sess.trace.path) if e["event"] == "decision" and e["terminal"]]
    assert dec[0]["late"] == "connective" and dec[0]["carry"] == ["and"]
    assert sess.policy.context is None                  # command over: everything reset


def test_confirm_gate_asks_even_when_executing(world, tmp_path):
    small = {"empty the trash": {TRASH: 9.0}}
    big = {"empty the trash": {TRASH: 0.9}}
    asked = []
    sess, out = make(world, tmp_path, small, big, dry_run=False, ask=lambda q: asked.append(q) or False)
    say(sess, "empty the trash")
    assert asked and "irreversible" in asked[0] and world.performed == []
    assert any("[declined]" in o for o in out)
    sess2, _ = make(world, tmp_path, small, big, dry_run=False, ask=lambda q: True)
    say(sess2, "empty the trash")
    assert world.performed == [("Empty Trash…", "AXPress")]


def test_stop_word_and_ctrl_c_drop_everything(world, tmp_path):
    sess, out = make(world, tmp_path, {}, {})
    say(sess, "new folder stop")
    assert any("[stopped: stop word]" in o for o in out) and not any("[dry_run]" in o for o in out)
    sess.on_event(WordEvent(WORD, "new"))
    sess.on_event(WordEvent(STOP))
    assert sess.policy.context is None and sess.words == []
    # "stop" followed by another word is an ordinary word of the command
    m = Model({})
    sess.policy.small = m
    say(sess, "stop the music")
    assert "stop the" in m.calls and "stop the music" in m.calls


def test_handoff_takes_the_rest_of_the_command(world, tmp_path):
    small = {"plan my": {NONE: -9.0, HANDOFF: 1.0, NOT_YET: 5.0}}
    big = {"plan my": {HANDOFF: 0.9}}
    sess, out = make(world, tmp_path, small, big)
    sess.run(LineSource(["plan my and book a trip"]))
    text = "\n".join(out)
    assert "[hand-off] needs reasoning" in text and "'plan my and book a trip'" in text


def test_stale_screen_is_captured_and_decided_again(world, tmp_path, monkeypatch):
    sess, out = make(world, tmp_path, {"new folder": {NF: 9.0}}, {"new folder": {NF: 0.9}}, dry_run=False)
    world.launchable["Notes"] = ("com.apple.Notes", 800, None, None)
    real_plan = sess.hands.plan

    def plan_then_switch(*a, **k):
        p = real_plan(*a, **k)
        if not world.opened:
            ax.MacReader().activate("Notes")             # someone switched apps before the action
        return p
    monkeypatch.setattr(sess.hands, "plan", plan_then_switch)
    say(sess, "new folder")
    assert any(e["event"] == "stale" for e in TR.read(sess.trace.path))
    assert world.performed == []                        # Notes has no New Folder: nothing done
    assert any("screen changed" in o for o in out)


def test_allow_list_blocks(world, tmp_path):
    sess, out = make(world, tmp_path, {"new folder": {NF: 9.0}}, {"new folder": {NF: 0.9}}, dry_run=False,
                     allow={"Spotify"})
    say(sess, "new folder")
    assert world.performed == [] and any("[blocked]" in o for o in out)


def test_keyboard_source_words_backspace_enter_ctrl_c():
    chars = iter("opn\x7fen  spotify\rx\x03")
    ks = KeyboardSource(stream=io.StringIO(""), out=io.StringIO())
    evs = [(e.kind, e.text) for e in ks._read(lambda: next(chars, ""))]
    assert evs == [(WORD, "open"), (WORD, "spotify"), (END, ""), (STOP, "")]
    ks2 = KeyboardSource(stream=io.StringIO("y"), out=io.StringIO())
    assert ks2.ask("ok?") is True


def test_line_source_and_voice_source():
    evs = [(e.kind, e.text) for e in LineSource(["open notes\n", "\n", "go"]).events()]
    assert evs == [(WORD, "open"), (WORD, "notes"), (END, ""), (WORD, "go"), (END, "")]
    from fastcu.live import voice
    assert VoiceSource is voice.VoiceSource          # the real source (tests/test_live_voice.py)


def test_trace_summary_has_no_text_and_export_makes_a_valid_set(world, tmp_path):
    sess, _ = make(world, tmp_path, {"new folder": {NF: 9.0}}, {"new folder": {NF: 0.9}})
    say(sess, "new folder")
    say(sess, "nothing here")
    ev = TR.read(sess.trace.path)
    s = TR.summarize(ev)
    assert s["commands"] == 2 and s["words"] == 4 and s["results"] == {"menu:dry_run": 1}
    blob = json.dumps(s)
    assert "folder" not in blob and "Finder" not in blob and "New Folder" not in blob
    assert s["ms"]["small"]["n"] >= 4
    out = tmp_path / "case"
    assert TR.export(ev, str(out)) == (2, 2)
    cmds = load_commands(str(out / "commands.jsonl"))
    ctx = load_contexts(str(out / "contexts.jsonl"))
    assert validate(cmds, ctx) == [] and cmds[0].steps[0].gold.candidate_ids == [NF]
    assert (out / ".gitignore").read_text().strip().endswith("*")
    assert (tmp_path / "traces" / ".gitignore").exists()


def test_cli_summarize_export_and_no_mac(world, tmp_path, capsys, monkeypatch):
    sess, _ = make(world, tmp_path, {"new folder": {NF: 9.0}}, {"new folder": {NF: 0.9}})
    say(sess, "new folder")
    assert cli.main(["--summarize", sess.trace.path]) == 0
    assert json.loads(capsys.readouterr().out)["commands"] == 1
    assert cli.main(["--export", sess.trace.path, "--out", str(tmp_path / "x")]) == 0
    monkeypatch.setattr("sys.platform", "linux")         # first: on a Mac --voice would really start (models, mic)
    assert cli.main(["--voice"]) == 2
    assert cli.main(["--line"]) == 2                    # not a Mac: explains and exits


def test_route_slot_values_and_their_source_are_printed_before_acting(world, tmp_path):
    WS = "route:web.search"
    sess, out = make(world, tmp_path, {"search the web for cats": {WS: 9.0}}, {"search the web for cats": {WS: 0.9}})
    say(sess, "search the web for cats")
    i = next(i for i, o in enumerate(out) if "[slots]" in o)
    assert out[i] == "  [slots] {'query': 'cats'} (heuristic)"
    assert any("[dry_run]" in o for o in out[i + 1:])
    plan = next(e for e in TR.read(sess.trace.path) if e["event"] == "plan")
    assert plan["slots_source"] == "heuristic" and plan["slots"] == {"query": "cats"}


# ---------------------------------------------------------------- the whenbig policy in the session

from fastcu.live.policy_whenbig import WhenbigPolicy, load_settings  # noqa: E402
from fastcu.live.session import BigAnswer, BigWorker  # noqa: E402

SPOT = "app:Spotify"
FIN = "app:Finder"            # the second step: on the Spotify screen (no Finder menus there)
WB_SMALL = {"open spotify": {SPOT: 9.0}, "and open finder": {FIN: 9.0}, "empty the trash": {TRASH: 9.0}}
WB_BIG = {"open spotify": {SPOT: 0.9, NOT_YET: 0.01}, "and open finder": {FIN: 0.9, NOT_YET: 0.01},
          "open": {NOT_YET: 0.9}, "and": {NOT_YET: 0.9}, "and open": {NOT_YET: 0.9},
          "empty the trash": {TRASH: 0.9, NOT_YET: 0.5}}


def make_wb(world, tmp_path, launch=None, dry_run=False, ask=None, big=None):
    reader = ax.MacReader()
    out = []
    pol = WhenbigPolicy(Model(WB_SMALL), big or Model(WB_BIG), load_settings("balanced", "95", fast_path=False, pair="v2"), launch=launch)
    sess = Session(pol, Capturer(reader, app_scanner=lambda: world.installed),
                   H.Hands(MacOps(reader), allow_apps=None), trace=TR.Trace(str(tmp_path / "traces")),
                   out=out.append, ask=ask, dry_run=dry_run, settle_s=0)
    return sess, out


def test_whenbig_session_acts_mid_sentence_and_says_so(world, tmp_path):
    sess, out = make_wb(world, tmp_path)
    say(sess, "open spotify and open finder")
    text = "\n".join(out)
    assert world.opened == ["Spotify", "Finder"]
    line = next(o for o in out if "-> app:Spotify" in o)
    assert "gate open" in line and "2B: app:Spotify" in line and "ACTED ON ITS OWN" in line and "late" not in line
    assert "gate closed" in text                          # "open": the 2B is not asked
    ev = TR.read(sess.trace.path)
    fires = [e for e in ev if e["event"] == "fire"]
    assert [(f["candidate"], f["deciding_word"], f["own"], f["words_after"]) for f in fires][0] == (SPOT, 2, True, 0)
    assert fires[0]["word_to_action_ms"] is not None and fires[0]["word_to_action_ms"] >= 0
    s = TR.summarize(ev)
    assert s["earliness"]["actions"] == 2 and s["earliness"]["own"] == 2 and s["earliness"]["own_share"] == 1.0
    assert s["earliness"]["big_calls"] >= 2 and s["earliness"]["stale_answers_dropped"] == 0
    assert "spotify" not in json.dumps(s).lower()


def test_whenbig_session_async_answer_after_the_connective_still_fires(world, tmp_path):
    """Deterministic async: the test plays the worker. The answer for 'open spotify' arrives after
    'and' was heard; it still fires, and 'and' starts the next step on a fresh capture."""
    import queue
    started = []
    sess, out = make_wb(world, tmp_path, launch=started.append)
    sess.events = queue.Queue()
    for w in ["open", "spotify", "and"]:
        sess.dispatch(WordEvent(WORD, w))
    assert world.opened == [] and [m.pending for m in started] == ["open spotify"]
    m = started[0]
    sess.dispatch(BigAnswer(m, sess.policy.big.score(m.context, m.pending), 400.0))
    assert world.opened == ["Spotify"]
    caps = [e for e in TR.read(sess.trace.path) if e["event"] == "capture"]
    assert len(caps) == 2                                # "and" re-heard on a fresh screen
    fire = next(e for e in TR.read(sess.trace.path) if e["event"] == "fire")
    assert fire["own"] and fire["deciding_word"] == 2 and fire["words_after"] == 1
    for w in ["open", "finder"]:
        sess.dispatch(WordEvent(WORD, w))
    m2 = started[-1]
    assert m2.pending == "and open finder"
    sess.dispatch(WordEvent(END))
    assert sess.ending and sess.policy.waiting()
    sess.dispatch(WordEvent(WORD, "next"))                # a new command waits for this one to end
    assert sess.deferred
    sess.dispatch(BigAnswer(m2, sess.policy.big.score(m2.context, m2.pending), 400.0))
    assert not sess.ending and sess.policy.context is None
    assert world.opened == ["Spotify", "Finder"]


def test_whenbig_session_drops_a_stale_answer(world, tmp_path):
    import queue
    started = []
    sess, out = make_wb(world, tmp_path, launch=started.append)
    sess.events = queue.Queue()
    sess.dispatch(WordEvent(WORD, "open"))
    sess.dispatch(WordEvent(WORD, "spotify"))
    sess.dispatch(WordEvent(STOP))                       # Ctrl-C: the pending step is reset
    m = started[0]
    sess.dispatch(BigAnswer(m, sess.policy.big.score(m.context, m.pending), 400.0))
    assert world.opened == [] and any("too late: dropped" in o for o in out)
    assert TR.summarize(TR.read(sess.trace.path))["earliness"]["stale_answers_dropped"] == 1


class SlowBig(Model):
    """A 2B that takes 50 ms (Event.wait: the fake Mac patches time.sleep away)."""

    def score(self, context, pending, shortlist=None):
        import threading
        threading.Event().wait(0.05)
        return super().score(context, pending, shortlist)


def test_whenbig_session_async_with_a_real_worker_thread(world, tmp_path):
    import queue
    events = queue.Queue()
    big = SlowBig(WB_BIG)
    sess, out = make_wb(world, tmp_path, launch=BigWorker(big, events), big=big)
    sess.events = events
    sess.run(LineSource(["open spotify and open finder"]))
    assert sess.policy.context is None
    assert world.opened == ["Spotify", "Finder"]
    s = TR.summarize(TR.read(sess.trace.path))
    assert s["commands"] == 1 and s["earliness"]["actions"] == 2


def test_whenbig_session_async_confirmation_is_the_next_word(world, tmp_path):
    import queue
    events = queue.Queue()
    big = SlowBig(WB_BIG)
    sess, out = make_wb(world, tmp_path, launch=BigWorker(big, events), big=big)
    sess.events = events
    sess.run(LineSource(["empty the trash", "y"]))
    assert world.performed == [("Empty Trash…", "AXPress")]
    conf = [e for e in TR.read(sess.trace.path) if e["event"] == "confirm"]
    assert conf and conf[0]["answer"] is True
    events2 = queue.Queue()
    sess2, _ = make_wb(world, tmp_path, launch=BigWorker(big, events2), big=big)
    sess2.events = events2
    world.performed.clear()
    sess2.run(LineSource(["empty the trash", "no"]))
    assert world.performed == []
    events3 = queue.Queue()                              # paced: the answer is said after the question
    sess3, out3 = make_wb(world, tmp_path, launch=BigWorker(big, events3), big=big)
    sess3.events = events3
    sess3.run(LineSource(["empty the trash", "yes"], wps=20, eos_s=0.1))
    assert world.performed == [("Empty Trash…", "AXPress")] and sess3.policy.context is None


def test_line_source_paces_words_like_speech():
    slept = []
    evs = list(LineSource(["a b"], wps=2.5, eos_s=0.5, sleep=slept.append).events())
    assert [e.kind for e in evs] == [WORD, WORD, END] and slept == [0.4, 0.4, 0.5]


def test_cli_has_the_whenbig_flags():
    a = cli.build_parser().parse_args([])
    assert (a.policy, a.eagerness, a.gate, a.async_2b, a.pair) == ("whenbig", "eager", "95", False, None)
    assert (cli.DEFAULT_POLICY, cli.DEFAULT_EAGERNESS, cli.DEFAULT_GATE, cli.DEFAULT_PAIR) == ("whenbig", "eager", "95", "v3a")
    a = cli.build_parser().parse_args(["--policy", "endsignal", "--eagerness", "careful", "--gate", "98",
                                       "--async-2b"])
    assert (a.policy, a.eagerness, a.gate, a.async_2b) == ("endsignal", "careful", "98", True)
    assert cli.build_parser().parse_args(["--policy", "old"]).policy == "old"     # the earlier name
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["--eagerness", "reckless"])


class _Loaded:
    """Stands in for brain.BiencWhen / D1Which in a whole `python -m fastcu.live` run."""

    def __init__(self, model):
        self.model, self.merged, self.load_s = model, False, 0.0

    def load(self):
        return self

    def warm_up(self):
        return 0.0

    def score(self, *a):
        return self.model.score(*a)


@pytest.mark.parametrize("extra", [[], ["--async-2b"]])
def test_cli_whole_run_with_the_whenbig_policy(world, tmp_path, monkeypatch, capsys, extra):
    from fastcu.live import brain as B
    monkeypatch.setattr(B, "BiencWhen", lambda *a, **k: _Loaded(Model(WB_SMALL)))
    monkeypatch.setattr(B, "D1Which", lambda *a, **k: _Loaded(SlowBig(WB_BIG)))
    monkeypatch.setattr(B, "check_whenbig_adapter", lambda *a: {})
    from fastcu.live import screen
    real = screen.Capturer
    monkeypatch.setattr(screen, "Capturer", lambda reader, **k: real(reader, app_scanner=lambda: world.installed, **k))
    monkeypatch.setattr("sys.stdin", io.StringIO("open spotify and open finder\n"))
    rc = cli.main(["--line", "--execute", "--slots", "none", "--no-fetch", "--trace-dir", str(tmp_path / "t")] + extra)
    assert rc == 0 and world.opened == ["Spotify", "Finder"]
    err = capsys.readouterr().err
    assert "policy whenbig: eagerness eager" in err and ("2B async" if extra else "2B sync") in err
    trace = next((tmp_path / "t").glob("session-*.jsonl"))
    assert cli.main(["--summarize", str(trace)]) == 0
    s = json.loads(capsys.readouterr().out)
    assert s["config"]["policy"] == "whenbig" and s["config"]["big_mode"] == ("async" if extra else "sync")
    assert s["earliness"]["actions"] == 2 and s["earliness"]["own_share"] == 1.0


