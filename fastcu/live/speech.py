"""Where the words come from. The session reads WordEvents from a source:

    word   a word the person has finished (typed: completed by a space; voice: a word the
           recognizer's commit rule judged final, fastcu/live/voice.py)
    end    end of speech (typed: Enter; voice: eos_ms of silence after the utterance)
    stop   drop everything pending at once (Ctrl-C)

Every source emits words in order, each once, and one `end` per utterance. The voice source
(VoiceSource, in voice.py: microphone or WAV -> Earlybird -> commit rule) emits a word once its
rule says it is final; the recognizer can still change its mind afterwards (measured: about 4% of
words with the default rule, results/voice-v1/README.md), and an emitted word is not taken back.
"""
from __future__ import annotations

import sys
import time
from dataclasses import dataclass, field
from typing import Iterable, Iterator, Protocol

WORD, END, STOP = "word", "end", "stop"
REVISE = "revise"     # voice, right before `end`: the command's words as the recogniser finally read them (text)


@dataclass
class WordEvent:
    kind: str                     # word | end | stop | revise
    text: str = ""
    t: float = field(default_factory=time.monotonic)


class SpeechSource(Protocol):
    def events(self) -> Iterator[WordEvent]: ...


class LineSource:
    """Whole lines (--line mode, piped input, tests): each line is fed word by word, then `end`.
    `wps` > 0 paces the words like speech (words per second; end of speech `eos_s` after the last
    word), so a piped list of commands exercises the timing of the live loop."""

    def __init__(self, lines: Iterable[str], wps: float = 0.0, eos_s: float = 0.5, sleep=time.sleep):
        self.lines, self.wps, self.eos_s, self.sleep = lines, wps, eos_s, sleep

    def events(self) -> Iterator[WordEvent]:
        for line in self.lines:
            line = line.rstrip("\n")
            if line.strip() == "":
                continue
            for w in line.split():
                if self.wps > 0:
                    self.sleep(1.0 / self.wps)
                yield WordEvent(WORD, w)
            if self.wps > 0:
                self.sleep(self.eos_s)
            yield WordEvent(END)


class KeyboardSource:
    """The typed REPL: a word is fed when a space completes it, Enter is end of speech, Backspace
    edits the word being typed, Ctrl-C is `stop`, Ctrl-D quits. Needs a terminal (tty)."""

    PROMPT = "> "

    def __init__(self, stream=None, out=None):
        self.stream = stream or sys.stdin
        self.out = out or sys.stdout

    def events(self) -> Iterator[WordEvent]:
        if sys.platform == "win32":
            import msvcrt

            def getch() -> str:
                ch = msvcrt.getwch()
                if ch in ("\x00", "\xe0"):            # arrow / function key prefix: consume scan code
                    msvcrt.getwch()
                    return "\x00"
                return ch
            yield from self._read(getch)
            return
        import termios
        import tty
        fd = self.stream.fileno()
        old = termios.tcgetattr(fd)
        try:
            tty.setcbreak(fd)
            attrs = termios.tcgetattr(fd)
            attrs[3] &= ~termios.ISIG                 # Ctrl-C arrives as a character, not SIGINT
            termios.tcsetattr(fd, termios.TCSANOW, attrs)
            yield from self._read(lambda: self.stream.read(1))
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old)

    def _read(self, getch) -> Iterator[WordEvent]:
        word = ""
        self._echo(self.PROMPT)
        while True:
            ch = getch()
            if ch in ("", "\x04"):                    # Ctrl-D / end of input
                return
            if ch == "\x03":
                word = ""
                self._echo("^C\n")
                yield WordEvent(STOP)
                self._echo(self.PROMPT)
            elif ch in ("\r", "\n"):
                self._echo("\n")
                if word:
                    yield WordEvent(WORD, word)
                word = ""
                yield WordEvent(END)
                self._echo(self.PROMPT)
            elif ch in (" ", "\t"):
                self._echo(" ")
                if word:
                    yield WordEvent(WORD, word)
                word = ""
            elif ch in ("\x7f", "\b"):
                if word:
                    word = word[:-1]
                    self._echo("\b \b")
            elif ch.isprintable():
                word += ch
                self._echo(ch)

    def ask(self, question: str) -> bool:
        """One key: y = yes, anything else = no (used by the confirm gate)."""
        self._echo(f"{question} [y/N] ")
        if sys.platform == "win32" and self.stream is sys.stdin:
            import msvcrt
            ch = msvcrt.getwch()
        else:
            ch = self.stream.read(1)
        self._echo((ch if ch.isprintable() else "") + "\n")
        return ch.lower() == "y"

    def _echo(self, s: str) -> None:
        self.out.write(s)
        self.out.flush()


def __getattr__(name):
    """`VoiceSource` lives in voice.py (numpy and, when used, the speech model); imported on first use so
    the typed paths never load it."""
    if name == "VoiceSource":
        from .voice import VoiceSource
        return VoiceSource
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
