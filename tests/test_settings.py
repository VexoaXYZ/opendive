"""fastcu.settings: defaults < file < environment < CLI flags, the file never holds a secret, the CLI."""
import os

import pytest

from fastcu import settings as S


def write(p, text):
    p.write_text(text, encoding="utf-8")
    return str(p)


def test_defaults_are_local(tmp_path):
    s = S.load(str(tmp_path / "none.toml"), env={})
    assert s["handoff.mode"] == "local" and s["handoff.provider"] == "openai-bedrock"
    assert s["handoff.model"] == "us.openai.gpt-6.1-sol" and s["handoff.max_steps"] == 20
    assert s["handoff.max_seconds"] == 180.0 and s["handoff.aws_region"] == ""
    assert set(s.sources.values()) == {"default"}
    assert s["ui.mode"] == "act"                       # the interface really acts unless told otherwise


def test_precedence_defaults_file_env_cli(tmp_path):
    f = write(tmp_path / "s.toml", '[handoff]\nmode = "online"\nmax_steps = 5\nmax_seconds = 60\nmodel = "m-file"\n')
    env = {"FASTCU_HANDOFF_MAX_STEPS": "7", "FASTCU_HANDOFF_MODEL": "m-env"}
    s = S.load(f, env=env, cli={"handoff.model": "m-cli"})
    assert s["handoff.mode"] == "online" and s.sources["handoff.mode"] == "file"
    assert s["handoff.max_steps"] == 7 and s.sources["handoff.max_steps"] == "env"
    assert s["handoff.model"] == "m-cli" and s.sources["handoff.model"] == "cli"
    assert s["handoff.max_seconds"] == 60.0 and isinstance(s["handoff.max_seconds"], float)
    assert s["handoff.provider"] == "openai-bedrock" and s.sources["handoff.provider"] == "default"


def test_path_from_environment_and_xdg(tmp_path):
    f = write(tmp_path / "x.toml", '[handoff]\nmode = "online"\n')
    assert S.default_path({"FASTCU_SETTINGS": f}) == f
    assert S.load(env={"FASTCU_SETTINGS": f})["handoff.mode"] == "online"
    assert S.default_path({"XDG_CONFIG_HOME": str(tmp_path)}) == str(tmp_path / "fastcu" / "settings.toml")
    assert S.default_path({}).endswith(os.path.join(".config", "fastcu", "settings.toml"))


@pytest.mark.parametrize("text, msg", [
    ('[handoff]\nmode = "cloud"\n', "must be one of"),
    ('[handoff]\nmax_steps = 0\n', "between"),
    ('[handoff]\nmax_steps = "many"\n', "must be int"),
    ('[handoff]\nwhat = 1\n', "unknown setting"),
    ('[handoff]\napi_key = "sk-not-a-real-key"\n', "looks like a secret"),
    ('[handoff\n', "not valid TOML"),
])
def test_bad_files_are_refused(tmp_path, text, msg):
    with pytest.raises(S.SettingsError, match=msg):
        S.load(write(tmp_path / "s.toml", text), env={})


def test_secret_never_echoed(tmp_path):
    secret = "sk-ant-THIS-MUST-NOT-APPEAR"
    with pytest.raises(S.SettingsError) as e:
        S.load(write(tmp_path / "s.toml", f'[handoff]\ntoken = "{secret}"\n'), env={})
    assert secret not in str(e.value)


def test_bad_env_and_cli(tmp_path):
    with pytest.raises(S.SettingsError, match="FASTCU_HANDOFF_MODE"):
        S.load(str(tmp_path / "n.toml"), env={"FASTCU_HANDOFF_MODE": "sometimes"})
    with pytest.raises(S.SettingsError, match="KEY=VALUE"):
        S.parse_assignments(["handoff.mode"])
    assert S.parse_assignments(["handoff.mode=online", " handoff.max_steps = 3"]) == \
        {"handoff.mode": "online", "handoff.max_steps": "3"}


def test_set_value_keeps_other_keys_and_round_trips(tmp_path):
    f = str(tmp_path / "d" / "s.toml")
    S.set_value("handoff.mode", "online", f)
    S.set_value("handoff.max_seconds", "90", f)
    s = S.load(f, env={})
    assert s["handoff.mode"] == "online" and s["handoff.max_seconds"] == 90.0
    with pytest.raises(S.SettingsError):
        S.set_value("handoff.secret_key", "x", f)
    assert "secret_key" not in open(f).read()


def test_cli_show_set_path(tmp_path, capsys, monkeypatch):
    f = str(tmp_path / "s.toml")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    for k in list(os.environ):
        if k.startswith("FASTCU_"):
            monkeypatch.delenv(k)
    monkeypatch.setenv("FASTCU_HANDOFF_PROVIDER", "anthropic")     # no key for it here: online cannot be used
    assert S.main(["--settings", f, "path"]) == 0
    assert capsys.readouterr().out.strip() == f
    assert S.main(["--settings", f, "show"]) == 0
    out = capsys.readouterr().out
    assert "handoff.mode = \"local\"    (default)" in out and "local only (nothing is sent" in out
    assert S.main(["--settings", f, "set", "handoff.mode", "online"]) == 0
    assert S.main(["--settings", f, "show"]) == 0
    out = capsys.readouterr().out
    assert "(file)" in out and "cannot be used" in out and "behaves as local" in out
    assert S.main(["--settings", f, "set", "handoff.mode", "maybe"]) == 2
    assert S.main(["--settings", f, "frobnicate"]) == 2


def test_cli_show_never_prints_a_key(tmp_path, capsys, monkeypatch):
    key = "sk-ant-api03-NEVER-PRINT-THIS"
    monkeypatch.setenv("ANTHROPIC_API_KEY", key)
    f = str(tmp_path / "s.toml")
    S.main(["--settings", f, "set", "handoff.mode", "online"])
    S.main(["--settings", f, "show"])
    assert key not in capsys.readouterr().out


def test_ui_mode_setting_and_its_precedence(tmp_path):
    none = str(tmp_path / "none.toml")
    assert S.load(none, env={})["ui.mode"] == "act" and S.env_name("ui.mode") == "FASTCU_UI_MODE"
    f = write(tmp_path / "s.toml", '[ui]\nmode = "show"\n')
    s = S.load(f, env={})
    assert s["ui.mode"] == "show" and s.sources["ui.mode"] == "file"
    s = S.load(f, env={"FASTCU_UI_MODE": "act"})
    assert s["ui.mode"] == "act" and s.sources["ui.mode"] == "env"
    s = S.load(f, env={"FASTCU_UI_MODE": "act"}, cli=S.parse_assignments(["ui.mode=show"]))
    assert s["ui.mode"] == "show" and s.sources["ui.mode"] == "cli"
    with pytest.raises(S.SettingsError, match="must be one of"):
        S.load(write(tmp_path / "bad.toml", '[ui]\nmode = "auto"\n'), env={})
    with pytest.raises(S.SettingsError, match="must be one of"):
        S.load(none, env={"FASTCU_UI_MODE": "dry"})
    p = S.set_value("ui.mode", "show", str(tmp_path / "w.toml"))
    assert '[ui]\nmode = "show"' in open(p).read() and S.load(p, env={})["ui.mode"] == "show"
    assert any(line.strip().startswith("ui.mode = ") for line in S.describe(S.load(none, env={}), env={}))
