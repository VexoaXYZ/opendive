"""`python -m opendive`: OpenDive with the microphone and the on-screen interface.

The same as `python -m fastcu.live --ui --voice`. Any other flag is passed through
(`python -m fastcu.live --help` lists them); `--no-voice` starts without the microphone (type with Control-Option-T).
"""
from __future__ import annotations

import sys

from fastcu.live.__main__ import main


def run(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    voice = "--no-voice" not in args
    args = [a for a in args if a != "--no-voice"]
    return main(["--ui"] + (["--voice"] if voice else []) + args)


if __name__ == "__main__":
    sys.exit(run())
