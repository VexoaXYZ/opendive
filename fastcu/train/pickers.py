"""Trained checkpoints as harness pickers: `python -m fastcu.evaluate --models stream@runs/<name>`.

`family@path`: path is a run folder (its best/ checkpoint is used) or a checkpoint folder
(e.g. runs/<name>/last). The family named must match the checkpoint's family.
`runs/<name>/cal` is the run's checkpoint with the dev-fitted wait offset of
fastcu.train.calibrate added to every @not_yet score (a folder holding calibration.json).

Query style: every trained family reads the pending words alone (the state, where used,
comes through its own channel). If FASTCU_QUERY is set to anything but "heard" the
adapter refuses, rather than silently reading a different input than it was trained on.
"""
from __future__ import annotations

import json
import os

from ..schema import NOT_YET
from .checkpoint import build_from, resolve_dir

FAMILY_NAMES = ("stream", "bienc", "crossenc")


def label(family: str, path: str) -> str:
    """File-name-safe model label: <family>-<run folder>[-<checkpoint>] (best is implied)."""
    d = os.path.normpath(path)
    base = os.path.basename(d)
    if base in ("best", "last", "cal"):
        run = os.path.basename(os.path.dirname(d))
        return f"{family}-{run}" + ("" if base == "best" else f"-{base}")
    return f"{family}-{base}"


def load_picker(family: str, path: str, device: str = "cpu"):
    from ..models._common import resolve_device
    q = os.environ.get("FASTCU_QUERY")
    if q and q != "heard":
        raise ValueError(f"{family}@{path}: trained on the pending words alone; run evaluate with "
                         f"--query heard (FASTCU_QUERY is {q!r})")
    device = resolve_device(device)
    cal = None
    cal_file = os.path.join(path, "calibration.json")
    if os.path.exists(cal_file):
        with open(cal_file) as f:
            cal = json.load(f)
        fam, model, cfg, meta = build_from(os.path.join(os.path.dirname(os.path.normpath(path)),
                                                        cal["base"]), device)
    else:
        fam, model, cfg, meta = build_from(path, device)
    if cfg["family"] != family:
        raise ValueError(f"{path} holds a {cfg['family']!r} checkpoint, not {family!r}")
    p = fam.make_picker(model, device, label(family, path))
    base_info = p.info

    def info():
        d = base_info()
        d.update({"checkpoint": resolve_dir(path) if cal is None else path,
                  "checkpoint_step": meta.get("step"), "selected_by": meta.get("selected_by")})
        if cal is not None:
            d["wait_offset"] = {k: cal.get(k) for k in ("base", "wait_offset", "chosen_by", "fitted_on")}
        return d
    p.info = info
    if cal is not None:
        offset = float(cal["wait_offset"])
        raw_score = p.score

        def score(moment):
            s = raw_score(moment)
            s[NOT_YET] = s[NOT_YET] + offset
            return s
        p.score = score
    return p
