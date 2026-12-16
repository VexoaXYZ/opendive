"""The trainable model families and what the trainer needs from each.

A family turns augmented views of screens (data.View) into scored option lists; the
trainer owns the loss (losses.multi_positive_nll, optional distillation), the optimiser,
evaluation and checkpoints, so every family is trained and judged the same way. To add a
family (e.g. a post-trained d1-omni), subclass Family and register it in FAMILIES.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import torch
from torch import nn


@dataclass
class Scored:
    """Logits of some moments over one option list (candidates in view order, then SPECIALS)."""
    logits: torch.Tensor          # (B, K)
    option_ids: list[str]         # K
    moments: list                 # B schema.Moment


@dataclass
class Output:
    scored: list[Scored]
    extra_loss: torch.Tensor | None = None      # e.g. the slot pointer loss, already weighted
    logs: dict = field(default_factory=dict)


class Family:
    name = "family"
    DEFAULTS: dict = {}           # the config's `model` section
    COMMON_OVERRIDES: dict = {}   # family-specific changes to the common defaults
    eval_prefilter: str | None = None

    def __init__(self, cfg: dict):
        self.cfg = cfg

    def build(self) -> nn.Module:
        raise NotImplementedError

    def encoder_params(self, model: nn.Module) -> list[nn.Parameter]:
        """Parameters that get lr_encoder (pretrained). Everything else gets lr_head."""
        raise NotImplementedError

    def prepare(self, data, device) -> None:
        """Per-run precompute before training (e.g. shortlists). Default: nothing."""

    def forward(self, model: nn.Module, views: list, train: bool) -> Output:
        raise NotImplementedError

    def make_picker(self, model: nn.Module, device: str, name: str):
        raise NotImplementedError

    def dev_extra(self, model: nn.Module, picker, moments: list) -> dict:
        """Extra dev metrics (slot exact match for StreamPicker). Default: none."""
        return {}

    def param_counts(self, model: nn.Module) -> dict:
        enc = {id(p) for p in self.encoder_params(model)}
        n_enc = sum(p.numel() for p in model.parameters() if id(p) in enc)
        n_all = sum(p.numel() for p in model.parameters())
        return {"encoder": n_enc, "head": n_all - n_enc, "total": n_all}


def families() -> dict[str, type[Family]]:
    """name -> Family class. Imported here (not at module top) because the family modules
    import this one."""
    from .stream import StreamFamily
    from .biencoder import BiEncoderFamily
    from .crossenc import CrossEncoderFamily
    return {f.name: f for f in (StreamFamily, BiEncoderFamily, CrossEncoderFamily)}


def get_family(name: str) -> type[Family]:
    fams = families()
    if name not in fams:
        raise ValueError(f"unknown model family {name!r}; use one of {sorted(fams)}")
    return fams[name]
