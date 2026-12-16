"""fastcu's user settings: one small TOML file, merged as defaults < file < environment < CLI flags.

    python -m fastcu.settings show                       # every key, its value and where it came from
    python -m fastcu.settings set handoff.mode online    # writes the settings file
    python -m fastcu.settings path                       # where the file is

The file (default ~/.config/fastcu/settings.toml, or $XDG_CONFIG_HOME/fastcu/settings.toml; the environment
variable FASTCU_SETTINGS or the CLI flag `--settings` of `python -m fastcu.live` names another one):

    [handoff]
    mode = "local"            # "local" (default): nothing is ever sent to an online model
                              # "online": hand-offs go to the online agent (needs credentials, docs/handoff.md)
    provider = "openai-bedrock"  # default. "anthropic" (ANTHROPIC_API_KEY) | "bedrock" (Claude on Amazon Bedrock) |
                              # "openai-bedrock" (OpenAI models on Amazon Bedrock); both Bedrock ones use
                              # the AWS credential chain
    model = "us.openai.gpt-6.1-sol"  # when not set: the provider's default (DEFAULT_MODELS)
    max_steps = 20            # hard limit: tool calls the agent may make per hand-off
    max_seconds = 180         # hard limit: wall-clock seconds per hand-off
    aws_region = ""           # the Bedrock providers; empty: AWS_REGION / AWS_DEFAULT_REGION

    [ui]
    mode = "act"              # the interface (`python -m fastcu.live --ui`) starts in "act" (default: it really
                              # does things; risky actions still always ask) or "show" (Show me: a dry run)

The file NEVER holds a secret: a key that looks like one is refused. API keys come from the environment
(ANTHROPIC_API_KEY), Bedrock credentials from the AWS SDK's usual chain. Nothing here prints a secret.

Environment overrides: FASTCU_HANDOFF_MODE, FASTCU_HANDOFF_PROVIDER, FASTCU_HANDOFF_MODEL,
FASTCU_HANDOFF_MAX_STEPS, FASTCU_HANDOFF_MAX_SECONDS, FASTCU_HANDOFF_AWS_REGION, FASTCU_UI_MODE.
"""
from __future__ import annotations

import os
import sys
import tomllib
from dataclasses import dataclass, field

ENV_PATH = "FASTCU_SETTINGS"
LOCAL, ONLINE = "local", "online"
ANTHROPIC, BEDROCK, OPENAI_BEDROCK = "anthropic", "bedrock", "openai-bedrock"
PROVIDERS = (ANTHROPIC, BEDROCK, OPENAI_BEDROCK)
ACT, SHOW = "act", "show"
DEFAULT_PROVIDER = OPENAI_BEDROCK             # the provider when the user turns online on without choosing one
DEFAULT_MODEL = "claude-opus-5-5"        # the claude-api skill's default model (2026-12-15)
# handoff.model when the user did not set it, per provider. OpenAI on Bedrock: the strongest OpenAI vision model
# this account could keep invoking on 2026-12-15 (results/handoff-openai-v1/README.md); others (gpt-6.1-terra,
# the Astra line) need an AWS Marketplace subscription first.
DEFAULT_MODELS = {ANTHROPIC: DEFAULT_MODEL, BEDROCK: DEFAULT_MODEL, OPENAI_BEDROCK: "us.openai.gpt-6.1-sol"}

# key -> (default, kind, check). kind: str | int | float
SCHEMA: dict[str, tuple] = {
    "handoff.mode": (LOCAL, str, (LOCAL, ONLINE)),
    "handoff.provider": (DEFAULT_PROVIDER, str, PROVIDERS),
    "handoff.model": (DEFAULT_MODEL, str, None),
    "handoff.max_steps": (20, int, (1, 200)),
    "handoff.max_seconds": (180, float, (5, 3600)),
    "handoff.aws_region": ("", str, None),
    "ui.mode": (ACT, str, (ACT, SHOW)),
}
SECRET_WORDS = ("key", "secret", "token", "password", "credential")


class SettingsError(ValueError):
    """A settings file, variable or flag that is not valid (the message says which and why)."""


def env_name(key: str) -> str:
    return "FASTCU_" + key.replace(".", "_").upper()


def default_path(env=None) -> str:
    env = os.environ if env is None else env
    if env.get(ENV_PATH):
        return os.path.expanduser(env[ENV_PATH])
    base = env.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "fastcu", "settings.toml")


def parse_value(key: str, value, where: str):
    """A value for `key` from a file / variable / flag (strings are converted), checked against SCHEMA."""
    if key not in SCHEMA:
        if any(w in key.lower() for w in SECRET_WORDS):
            raise SettingsError(f"{where}: {key!r} looks like a secret; settings never hold secrets "
                                "(set ANTHROPIC_API_KEY in the environment, or use the AWS credential chain)")
        raise SettingsError(f"{where}: unknown setting {key!r} (known: {', '.join(SCHEMA)})")
    _, kind, check = SCHEMA[key]
    try:
        if kind is int:
            if isinstance(value, bool) or (isinstance(value, float) and not value.is_integer()):
                raise ValueError
            v = int(value)
        elif kind is float:
            if isinstance(value, bool):
                raise ValueError
            v = float(value)
        else:
            if not isinstance(value, str):
                raise ValueError
            v = value.strip()
    except (TypeError, ValueError):
        raise SettingsError(f"{where}: {key} must be {kind.__name__}, got {value!r}") from None
    if isinstance(check, tuple) and kind is str and v not in check:
        raise SettingsError(f"{where}: {key} must be one of {', '.join(check)}, got {v!r}")
    if isinstance(check, tuple) and kind in (int, float) and not (check[0] <= v <= check[1]):
        raise SettingsError(f"{where}: {key} must be between {check[0]} and {check[1]}, got {v!r}")
    if key == "handoff.model" and not v:
        raise SettingsError(f"{where}: handoff.model must not be empty")
    return v


def _flatten(d: dict, where: str, prefix: str = "") -> dict:
    out = {}
    for k, v in d.items():
        name = f"{prefix}{k}"
        if isinstance(v, dict):
            out.update(_flatten(v, where, name + "."))
        else:
            out[name] = v
    return out


def read_file(path: str) -> dict:
    """The file's settings, flat and checked ({} when there is no file)."""
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "rb") as f:
            raw = tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        raise SettingsError(f"{path}: not valid TOML ({e})") from None
    return {k: parse_value(k, v, path) for k, v in _flatten(raw, path).items()}


@dataclass
class Settings:
    values: dict
    sources: dict                       # key -> "default" | "file" | "env" | "cli"
    path: str
    notes: list = field(default_factory=list)

    def __getitem__(self, key: str):
        return self.values[key]

    def get(self, key: str, default=None):
        return self.values.get(key, default)


def load(path: str | None = None, env=None, cli: dict | None = None) -> Settings:
    """defaults < file < environment < cli (a {key: value} dict, e.g. from `--set KEY=VALUE`)."""
    env = os.environ if env is None else env
    path = os.path.expanduser(path) if path else default_path(env)
    values = {k: spec[0] for k, spec in SCHEMA.items()}
    sources = {k: "default" for k in SCHEMA}
    for k, v in read_file(path).items():
        values[k], sources[k] = v, "file"
    for k in SCHEMA:
        if env.get(env_name(k)) not in (None, ""):
            values[k], sources[k] = parse_value(k, env[env_name(k)], f"${env_name(k)}"), "env"
    for k, v in (cli or {}).items():
        values[k], sources[k] = parse_value(k, v, "command line"), "cli"
    if sources["handoff.model"] == "default":         # a model nobody chose follows the provider
        values["handoff.model"] = DEFAULT_MODELS[values["handoff.provider"]]
    return Settings(values, sources, path)


def parse_assignments(items: list[str]) -> dict:
    """["handoff.mode=online", ...] (the --set flag) -> {key: value as given}."""
    out = {}
    for it in items or []:
        if "=" not in it:
            raise SettingsError(f"--set {it!r}: expected KEY=VALUE")
        k, v = it.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def _toml_value(v) -> str:
    if isinstance(v, str):
        return '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def dumps(values: dict) -> str:
    """Flat {key: value} -> TOML, one table per prefix (only the keys given)."""
    tables: dict[str, list[str]] = {}
    for k in sorted(values):
        t, name = k.rsplit(".", 1)
        tables.setdefault(t, []).append(f"{name} = {_toml_value(values[k])}")
    return "# fastcu settings (python -m fastcu.settings). Never put a secret here.\n" + "".join(
        f"\n[{t}]\n" + "\n".join(lines) + "\n" for t, lines in tables.items())


def set_value(key: str, value, path: str | None = None, env=None) -> str:
    """Write one setting to the file (other keys in it kept). Returns the path."""
    path = os.path.expanduser(path) if path else default_path(env)
    v = parse_value(key, value, "set")
    current = read_file(path)
    current[key] = v
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(dumps(current))
    os.replace(tmp, path)
    return path


def describe(s: Settings, env=None) -> list[str]:
    """`show`: every key with its value and source, and what the online hand-off would need (never a secret)."""
    env = os.environ if env is None else env
    lines = [f"settings file: {s.path}" + ("" if os.path.exists(s.path) else " (not there: defaults)")]
    for k in SCHEMA:
        lines.append(f"  {k} = {_toml_value(s.values[k])}    ({s.sources[k]})")
    from .agent.client import availability
    ok, why = availability(s.values, env)
    if s.values["handoff.mode"] == LOCAL:
        lines.append("hand-off: local only (nothing is sent to an online model)")
    else:
        lines.append("hand-off: online, ready" if ok else f"hand-off: online is set but cannot be used: {why} "
                     "(fastcu behaves as local)")
    return lines


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    path = None
    if argv[:1] == ["--settings"] and len(argv) >= 2:
        path, argv = argv[1], argv[2:]
    cmd = argv[0] if argv else "show"
    try:
        if cmd == "show" and len(argv) <= 1:
            print("\n".join(describe(load(path))))
        elif cmd == "path" and len(argv) == 1:
            print(os.path.expanduser(path) if path else default_path())
        elif cmd == "set" and len(argv) == 3:
            p = set_value(argv[1], argv[2], path)
            print(f"{argv[1]} = {_toml_value(parse_value(argv[1], argv[2], 'set'))}  (written to {p})")
        else:
            print("usage: python -m fastcu.settings [--settings FILE] [show | path | set KEY VALUE]", file=sys.stderr)
            return 2
    except SettingsError as e:
        print(f"settings: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
