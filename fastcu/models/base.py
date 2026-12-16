"""Picker interface. Every model under test implements this and nothing else."""
from __future__ import annotations

import os

from ..schema import Moment, Candidate, SPECIALS, SPECIAL_TEXT


class Picker:
    """Scores every option of a Moment. Higher score = better answer.

    `score` must return a float for every id in `moment.option_ids()`:
    all candidates of the context plus the three fixed answers.
    Scores only need to be comparable inside one Moment.
    """
    name: str = "picker"
    # True when the model's scores are probabilities (sum to 1 over options).
    calibrated: bool = False

    def load(self) -> None:  # heavy setup: weights, tokenizers
        pass

    def score(self, moment: Moment) -> dict[str, float]:
        raise NotImplementedError

    def warm(self, contexts) -> None:
        """Optional, untimed: precompute per-context work the product would do once when a
        context is captured (e.g. embed every candidate label). Called by evaluate.py with
        the full contexts before scoring, so a shortlisted run is not billed for it."""
        pass

    def info(self) -> dict:
        """Free-form facts for the report: params, license, repo id, device."""
        return {}


def option_texts(moment: Moment) -> list[tuple[str, str]]:
    """(option id, text shown to the model) for every option, in a fixed order."""
    out = [(c.id, c.render()) for c in moment.context.candidates]
    out += [(s, SPECIAL_TEXT[s]) for s in SPECIALS]
    return out


QUERY_STYLES = ("full", "heard")


def query_style() -> str:
    """How the words heard are presented to a model (env FASTCU_QUERY, set by evaluate --query).

    full   front app, window and focus, then the words heard (the product's full state).
    heard  only the words heard. Untrained rerankers and embedders match text to text, and
           the state line drowns the few words that matter (measured 2026-12-05: 19% -> 69%
           top-1 for the 22M cross-encoder). Both are run so no model is judged on a
           format that happens to hurt it.
    """
    s = os.environ.get("FASTCU_QUERY", "full").strip() or "full"
    if s not in QUERY_STYLES:
        raise ValueError(f"FASTCU_QUERY must be one of {QUERY_STYLES}, got {s!r}")
    return s


def instruction_text(moment: Moment) -> str:
    """The text describing what the person has said so far, in the active query style."""
    if query_style() == "heard":
        return moment.pending
    return f'{moment.context.line()} | Heard so far: "{moment.pending}"'
