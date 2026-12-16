"""The real models behind the policy's two interfaces (fastcu.live.policy.SmallModel / BigModel).

Two model pairs: the whenbig policy (default; fastcu.live.policy_whenbig) uses the pilot-v2 small model
runs/rc-v2-bienc-s13 as gate + shortlist and the whenbig-v1 adapter (results/whenbig-v1/wb-d1-2b-v1/
run/best, trained to answer @not_yet; `check_whenbig_adapter` refuses any other); the previous policy
uses runs/pv1-bienc-fw3 + the posttrain-v1 adapter. The rows carry the raw numbers the whenbig rules
read: the small row's fixed @not_yet logit and best candidate logit (gate margin) and the 2B row's
probabilities of the best candidate and of @not_yet (act margin); fastcu.whenbig defines both.

  small  BiencWhen   the trained bi-encoder (runs/pv1-bienc-fw3 or runs/rc-v2-bienc-s13): when + the top-K shortlist,
                     from ONE forward per word. The screen's candidate vectors are encoded once
                     per capture (cached by context id); each word costs one query encode.
  big    D1Which     the post-trained d1-2b on the shortlist: the base from the hub (pinned
                     revision) + the LoRA adapter (results/posttrain-v1/pt-d1-2b-k32/run/best),
                     or a MERGED checkpoint made by scripts/merge_adapter.py (the adapter folded
                     into the base weights: no LoRA layers at inference, and the model's own
                     inference path can fuse its projections again).

Both are loaded through the same code the offline evaluation used (fastcu.train.pickers.load_picker,
fastcu.posttrain.model.load_posttrained_picker), so a moment scores as it did in the decision files.
The query style is the one both were trained on: the pending words of the step alone ("heard").

Devices: cpu | mps | cuda. d1-2b is GPU-only in this repo (no CPU run is supported: 1.9B float32 is
too slow for the loop); on the Mac use --device mps. Nothing here downloads anything except the
d1-2b base from the Hugging Face hub on first use (public model; see docs/live.md).
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, replace

from ..schema import SPECIALS, Context
from . import pairs as _pairs
from .policy import row_from_scores

DEFAULT_SMALL = "runs/pv1-bienc-fw3"                        # the previous policy ("--policy old")
DEFAULT_BIG = "results/posttrain-v1/pt-d1-2b-k32/run/best"
DEFAULT_OFFSET = "results/pilot-v1-rl/dev/pv1-bienc-fw3.threshold-u1.json"
_PAIR = _pairs.pair()                                       # the live model pair (fastcu/live/pairs.py)
WHENBIG_SMALL = _PAIR["small_ckpt"]                         # gate + shortlist of the whenbig policy
WHENBIG_BIG = _PAIR["adapter"]                              # d1-2b adapter trained to answer @not_yet
WHENBIG_SMALL_S3 = _PAIR["small_s3"]
WHENBIG_BIG_S3 = _PAIR["adapter_s3"]
MERGED_WEIGHTS = "merged_weights.safetensors"
MERGED_INFO = "merged.json"
QUERY = "heard"                  # what both models were trained on: the step's pending words


class BrainError(RuntimeError):
    """A model could not be loaded; the message says what to do."""


@dataclass
class _Probe:
    """What the pickers read from a Moment (screen and pending words) and nothing else."""
    context: Context
    pending: str

    def option_ids(self) -> list[str]:
        return [c.id for c in self.context.candidates] + list(SPECIALS)


def _need(path: str, what: str, hint: str) -> None:
    if not os.path.exists(path):
        raise BrainError(f"{what} not found at {path!r}. {hint}")


# ---------------------------------------------------------------- small: the trained bi-encoder

class BiencWhen:
    """SmallModel: scores every candidate + the three fixed answers; returns a decision row with
    the top-K shortlist (ties in screen order, as fastcu.prefilter.Shortlister.rank)."""

    def __init__(self, path: str = DEFAULT_SMALL, device: str = "cpu", k: int = 32, keep_screens: int = 4):
        self.path, self.device, self.k, self.keep_screens = path, device, k, keep_screens
        self.picker = None
        self.screen_ms: dict[str, float] = {}

    def load(self) -> "BiencWhen":
        if self.picker is not None:
            return self
        _need(self.path, "bi-encoder checkpoint", "Copy runs/pv1-bienc-fw3/best (model.pt, config.yaml, "
              "meta.json) to the Mac, or pass --small PATH.")
        if os.path.exists(os.path.join(self.path, "calibration.json")):
            raise BrainError(f"{self.path} is a calibrated folder; give the run or its best/ checkpoint: "
                             "the wait offset is applied by the policy (--wait-offset), not by the checkpoint")
        os.environ["FASTCU_QUERY"] = QUERY
        from ..train.pickers import load_picker
        try:
            self.picker = load_picker("bienc", self.path, device=self.device)
        except (FileNotFoundError, ValueError) as e:
            raise BrainError(f"cannot load the bi-encoder from {self.path!r}: {e}") from e
        return self

    def warm(self, context: Context) -> float:
        """Encode the screen's candidates once (call right after a capture). Returns ms."""
        self.load()
        cache = self.picker._screens
        if context.id not in cache:
            t = time.perf_counter()
            self.picker.warm([context])
            self.screen_ms[context.id] = (time.perf_counter() - t) * 1000
            while len(cache) > self.keep_screens:        # live screens are many and used once
                cache.pop(next(iter(cache)))
        return self.screen_ms.get(context.id, 0.0)

    def score(self, context: Context, pending: str) -> dict:
        self.warm(context)
        scores = self.picker.score(_Probe(context, pending))
        ids = [c.id for c in context.candidates]
        row = row_from_scores(scores, ids)
        order = sorted(range(len(ids)), key=lambda i: (-scores[ids[i]], i))
        row["shortlist"] = [ids[i] for i in order[:self.k]]
        return row


# ---------------------------------------------------------------- big: d1-2b + adapter (or merged)

def is_merged(path: str) -> bool:
    return os.path.exists(os.path.join(path, MERGED_WEIGHTS))


class D1Which:
    """BigModel: the post-trained d1 picker on the shortlisted candidates (screen order kept, as
    fastcu.prefilter.reduce_moment). `path`: an adapter folder (or run folder) or a merged folder."""

    def __init__(self, path: str = DEFAULT_BIG, base: str = "d1-2b", device: str = "mps"):
        self.path, self.base, self.device = path, base, device
        self.picker = None
        self.merged = None
        self.load_s = None

    def load(self) -> "D1Which":
        if self.picker is not None:
            return self
        os.environ["FASTCU_QUERY"] = QUERY
        t = time.perf_counter()
        _need(self.path, "2B adapter or merged folder",
              "Copy the adapter folder (adapter_model.safetensors, adapter_config.json, posttrain.json) "
              "to the Mac (docs/live.md), or pass --big PATH.")
        try:
            if is_merged(self.path):
                self.picker, self.merged = load_merged_picker(self.base, self.path, self.device), True
            else:
                from ..posttrain.model import load_posttrained_picker
                self.picker, self.merged = load_posttrained_picker(self.base, self.path, device=self.device), False
                self.picker.load()
        except ImportError as e:
            raise BrainError(f"the {self.base} model code needs packages that are missing ({e}); "
                             "install transformers>=5.19, peft, torchvision, pillow") from e
        except FileNotFoundError as e:
            raise BrainError(str(e)) from e
        except RuntimeError as e:
            if "GPU" in str(e) or "gpu" in str(e):
                raise BrainError(f"{self.base} needs --device mps (Mac) or cuda: {e}") from e
            raise
        self.load_s = time.perf_counter() - t
        return self

    def score(self, context: Context, pending: str, shortlist: list[str] | None) -> dict:
        self.load()
        if shortlist is not None:
            keep = set(shortlist)
            context = replace(context, candidates=[c for c in context.candidates if c.id in keep])
        scores = self.picker.score(_Probe(context, pending))
        row = row_from_scores(scores, [c.id for c in context.candidates])
        # p of the routes with slots (live text: fastcu.livetext.send_guard_blocks reads the two-slot ones)
        row["slot_p"] = {c.id: scores[c.id] for c in context.candidates if c.slots}
        return row

    def warm_up(self, context: Context | None = None) -> float:
        """One untimed call so the first real word does not pay for kernel set-up. Returns ms."""
        from ..schema import Candidate
        ctx = context or Context(id="warm-up", front_app="Finder", candidates=[
            Candidate(id=f"x{i}", kind="menu", text=f"File > Item {i}") for i in range(32)])
        t = time.perf_counter()
        self.score(ctx, "open the file", None)
        return (time.perf_counter() - t) * 1000


def adapter_info(path: str) -> dict:
    """The adapter's posttrain.json (for a merged folder: the copy kept in merged.json)."""
    if is_merged(path):
        with open(os.path.join(path, MERGED_INFO)) as f:
            return json.load(f).get("posttrain") or {}
    from ..posttrain.model import POSTTRAIN_INFO, adapter_dir
    try:
        folder = adapter_dir(path)
    except FileNotFoundError as e:
        raise BrainError(str(e)) from e
    with open(os.path.join(folder, POSTTRAIN_INFO)) as f:
        return json.load(f)


def check_whenbig_adapter(path: str, small_path: str) -> dict:
    """The whenbig policy needs a 2B trained to answer @not_yet, behind the small model it was trained
    with (its shortlist). Returns the adapter's info; BrainError otherwise."""
    _need(path, "whenbig 2B adapter", f"aws s3 cp --recursive {WHENBIG_BIG_S3} {WHENBIG_BIG}/ (docs/live.md; "
                                      f"other pairs: fastcu/live/pairs.py)")
    info = adapter_info(path)
    if info.get("not_yet") != "train":
        raise BrainError(f"{path}: this adapter was not trained to answer @not_yet (not_yet={info.get('not_yet')!r}); "
                         f"the whenbig policy needs a whenbig adapter ({WHENBIG_BIG}) or --policy old")
    run = os.path.normpath(small_path)
    name = os.path.basename(os.path.dirname(run)) if os.path.basename(run) == "best" else os.path.basename(run)
    short = (info.get("shortlist") or "").split(":")[0].rstrip("/")       # "bienc@runs/<run>[:k]"
    if short and not short.endswith(name):
        raise BrainError(f"{path} was trained behind the shortlist {short!r}, but the small model is {small_path!r}")
    return info


# ---------------------------------------------------------------- merging (scripts/merge_adapter.py)

def merged_weights(model, adapter_folder: str) -> dict:
    """W + (alpha / r) * B @ A for every LoRA module of the adapter, computed in float32 from the
    base `model`'s weights (a freshly loaded base, no LoRA injected) and cast back to their dtype.
    Strict: every adapter module must exist in the base, with matching shapes."""
    import torch
    from safetensors.torch import load_file
    from ..posttrain.model import ADAPTER_CONFIG, ADAPTER_WEIGHTS
    with open(os.path.join(adapter_folder, ADAPTER_CONFIG)) as f:
        lc = json.load(f)
    scale = float(lc["alpha"]) / float(lc["r"])
    sd = load_file(os.path.join(adapter_folder, ADAPTER_WEIGHTS))
    mods = sorted({k.rsplit(".lora_", 1)[0] for k in sd})
    params = dict(model.named_parameters())
    out = {}
    for m in mods:
        a, b = sd.get(f"{m}.lora_A.weight"), sd.get(f"{m}.lora_B.weight")
        if a is None or b is None:
            raise ValueError(f"{adapter_folder}: {m} has lora_A or lora_B missing")
        w = params.get(f"{m}.weight")
        if w is None:
            raise ValueError(f"{adapter_folder}: adapter module {m} is not a module of the base model")
        delta = b.float() @ a.float()
        if delta.shape != w.shape:
            raise ValueError(f"{m}: adapter delta {tuple(delta.shape)} vs weight {tuple(w.shape)}")
        out[f"{m}.weight"] = (w.detach().float().cpu() + scale * delta).to(w.dtype).contiguous()
    if len(out) * 2 != len(sd):
        raise ValueError(f"{adapter_folder}: {len(sd)} tensors for {len(out)} modules")
    return out


def apply_merged(model, tensors: dict) -> None:
    """Load merged weights into a freshly loaded base BEFORE its first call: d1's inference engine
    fuses plain linears into one matmul when it is first built, after which these names are gone."""
    if "engine" in getattr(model, "__dict__", {}):
        raise RuntimeError("the model's inference engine is already built; load merged weights first")
    params = dict(model.named_parameters())
    missing = [k for k in tensors if k not in params]
    if missing:
        raise ValueError(f"{len(missing)} merged tensors match no base weight, e.g. {missing[:3]}")
    import torch
    with torch.no_grad():
        for k, v in tensors.items():
            if params[k].shape != v.shape:
                raise ValueError(f"{k}: merged {tuple(v.shape)} vs base {tuple(params[k].shape)}")
            params[k].copy_(v.to(params[k].device, params[k].dtype))


def load_merged_picker(base: str, folder: str, device: str):
    """The untrained base picker (same prompt, readout and dtype as the evaluation) with the merged
    weights of `folder` loaded into it."""
    from safetensors.torch import load_file
    from ..posttrain.model import label, make_base_picker
    with open(os.path.join(folder, MERGED_INFO)) as f:
        info = json.load(f)
    if info.get("base") != base:
        raise ValueError(f"{folder} holds weights merged for {info.get('base')!r}, not {base!r}")
    if info.get("query") != QUERY:
        raise ValueError(f"{folder}: adapter trained with query {info.get('query')!r}, the live loop uses {QUERY!r}")
    picker = make_base_picker(base, device)
    picker.load()
    apply_merged(picker.model, load_file(os.path.join(folder, MERGED_WEIGHTS)))
    picker.model.eval()
    picker.name = label(base, folder) + "-merged"
    return picker


def load_offset(path: str = DEFAULT_OFFSET) -> float:
    """The when-model's dev-fitted wait offset (A1). Refuses anything not fitted on dev."""
    _need(path, "wait-offset file", "Copy results/pilot-v1-rl/dev/pv1-bienc-fw3.threshold-u1.json, "
          "or pass --wait-offset NUMBER.")
    with open(path) as f:
        d = json.load(f)
    if d.get("fitted_on") != "dev split":
        raise BrainError(f"{path}: the wait offset must be fitted on the dev split")
    return float(d["wait_offset"])
